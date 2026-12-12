"""Render the approved subtitle emphasis as large lettering behind the presenter."""

from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from scripts.package_paths import PACKAGE_ROOT
from . import bold_subtitles, broll_component_executor, segment_render, visual_strategy


FPS, WIDTH, HEIGHT = segment_render.FPS, segment_render.WIDTH, segment_render.HEIGHT
_MATTE_WIDTH, _MATTE_HEIGHT = 432, 768
_MATTE_SCRIPT = PACKAGE_ROOT / "scripts/render_person_matte.swift"
_DISPLAY_FONT = PACKAGE_ROOT / "vendor/adu-motion-video/assets/fonts/NotoSansSC.ttf"
_HOLD_FRAMES = round(2.4 * FPS)
_STROKE_VISIBILITY_TARGET = .70
_COMPACT_MIN_GAIN = .06
_NON_KEYWORDS = frozenset({"还有", "哪个", "这个", "那个", "现在", "已经", "就是", "然后", "可以", "需要", "怎么", "为什么"})
_QUANTITY = re.compile(r"(?<![零〇一二两三四五六七八九十百千万亿\d])"
                       r"[零〇一二两三四五六七八九十百千万亿\d]+(?:小时|分钟|个月|次|遍|天|秒|件|份|年|倍)")
_NEGATED_ACTION = re.compile(r"^[\u3400-\u9fff]不[上到下完动开住起过清懂进了]")


class BehindKeywordsError(RuntimeError):
    """The timed rear lettering could not be rendered."""


@dataclass(frozen=True)
class Keyword:
    text: str
    start: int
    end: int
    fit: str = "default"


@dataclass(frozen=True)
class IllustratedSegment:
    path: Path
    start: int
    frames: int


def _short_keyword(text: str) -> str | None:
    text = text.strip(" ，、。；：！？,.!?:;\t")
    if 2 <= len(text) <= 3 and text.isalnum():
        return text
    if re.fullmatch(r"[\u3400-\u9fff]\s*[A-Za-z]{2}|[A-Za-z]{2}\s*[\u3400-\u9fff]", text):
        return text
    from .subtitles_v2 import _chinese_word_phrases

    quantities = [match.group() for match in _QUANTITY.finditer(text)]
    # A short potential complement needs the verb that precedes it to carry meaning.
    action = _NEGATED_ACTION.match(text)
    if action:
        return action.group()
    words = _chinese_word_phrases(text)
    candidates = [word for word in (*quantities, *words)
                  if 2 <= len(word) <= 3 and word.isalnum() and word not in _NON_KEYWORDS]
    return candidates[0] if candidates else None


def keyword_windows(visual_plan: dict, subtitle_plan: dict, *,
                    storyboard_plan: dict | None = None) -> dict[str, list[Keyword]]:
    segments = {segment["segment_id"]: segment for segment in visual_plan["segments"]}
    rows = ([row for row in storyboard_plan["rows"] if row.get("segment_id") is not None]
            if storyboard_plan is not None else [])
    covered = {row["segment_id"] for row in rows}
    spoken = {cue["cue_id"]: cue for cue in subtitle_plan["renderer_input"]["cues"]}
    anchors: dict[str, list[tuple[int, Keyword]]] = {}
    for cue in subtitle_plan["render_plan"]["cues"]:
        if cue["segment_id"] in covered:
            continue
        if not cue["emphasis_words"]:
            continue
        segment = segments[cue["segment_id"]]
        composition = segment["shot_recipe"]["composition"]
        if composition["presenter_mode"] != "full_frame":
            continue
        original = cue["emphasis_words"][0]
        short = _short_keyword(original)
        if short is None:
            continue
        native_cue = spoken[cue["id"]]
        offset_start = original.index(short)
        left = native_cue["emphasis"]["text_start"] + len(original[:offset_start].encode("utf-16-le")) // 2
        right = left + len(short.encode("utf-16-le")) // 2
        words = [word for word in native_cue["words"] if word["text_start"] < right and word["text_end"] > left]
        offset = round(float(segment["start"]) * FPS)
        cue_start = max(0, math.ceil(float(cue["start"]) * FPS - 1e-7) - offset)
        word_start = math.ceil(float(words[0]["start"]) * FPS - 1e-7) - offset
        word_end = math.ceil(float(words[-1]["end"]) * FPS - 1e-7) - offset
        anchors.setdefault(cue["segment_id"], []).append((cue_start, Keyword(short, word_start, word_end)))

    windows: dict[str, list[Keyword]] = {}
    for segment_id, entries in anchors.items():
        segment = segments[segment_id]
        length = round(float(segment["end"]) * FPS) - round(float(segment["start"]) * FPS)
        limits = [cue_start for cue_start, _ in entries[1:]] + [length]
        for (cue_start, word), limit in zip(entries, limits, strict=True):
            # Give the word about 2.4 seconds. Near a cut, start in the same spoken phrase.
            start = max(cue_start, min(word.start, limit - _HOLD_FRAMES))
            end = min(limit, max(start + _HOLD_FRAMES, word.end + 3))
            if start < end:
                windows.setdefault(segment_id, []).append(Keyword(word.text, start, end))
    for row in rows:
        segment = segments[row["segment_id"]]
        if row["rear_keywords"] and segment["shot_recipe"]["composition"]["presenter_mode"] != "full_frame":
            raise BehindKeywordsError("approved rear words require a full-frame presenter")
        offset = round(float(segment["start"]) * FPS)
        for word in row["rear_keywords"]:
            windows.setdefault(row["segment_id"], []).append(Keyword(
                word.get("display", word["text"]), word["start_frame"] - offset,
                word["end_frame"] - offset, word.get("fit", "default"),
            ))
    for entries in windows.values():
        entries.sort(key=lambda word: word.start)
    return windows


def _run(command, message: str, **options) -> None:
    try:
        subprocess.run(command, check=True, stderr=subprocess.PIPE, timeout=240, **options)
    except (OSError, subprocess.SubprocessError) as error:
        failure = BehindKeywordsError(message)
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            failure.add_note(error.stderr.decode("utf-8", "replace").strip())
        raise failure from error


def _person_mattes(arroll: Path, start: float, keys: list[Keyword], temp: Path) -> dict[int, Image.Image]:
    frame_set = sorted({frame for key in keys for frame in range(key.start, key.end)})
    select = "+".join(f"between(n,{key.start},{key.end - 1})" for key in keys)
    raw = temp / "person-input.bgra"
    _run([
        "ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-ss", f"{start:.6f}", "-i", str(arroll),
        "-an", "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"tpad=stop_mode=clone:stop_duration=1,trim=end_frame={frame_set[-1]+1},"
        f"select='{select}',scale={_MATTE_WIDTH}:{_MATTE_HEIGHT}:flags=lanczos",
        "-fps_mode", "passthrough", "-pix_fmt", "bgra", "-f", "rawvideo", str(raw),
    ], "could not read the keyword frames from the edited A-roll")
    masks = temp / "person-mattes.gray"
    with masks.open("wb") as output:
        _run(["/usr/bin/swift", str(_MATTE_SCRIPT), str(_MATTE_WIDTH), str(_MATTE_HEIGHT), str(raw)],
             "local person segmentation failed", stdout=output)
    with masks.open("rb") as source:
        width, height = (int(value) for value in source.readline().split())
        pixels = source.read()
    area = width * height
    if len(pixels) != area * len(frame_set):
        raise BehindKeywordsError("person mask frames differ from the keyword clock")
    return {frame: Image.frombytes("L", (width, height), pixels[index*area:(index+1)*area])
            for index, frame in enumerate(frame_set)}


def _phrase_ink(text: str) -> Image.Image:
    font = ImageFont.truetype(str(_DISPLAY_FONT), size=600)
    font.set_variation_by_axes([900])
    weight = 4
    if not bold_subtitles._font_supports(font, text):
        font = ImageFont.truetype(str(bold_subtitles.find_cjk_font(text)), size=600)
        weight = 14
    left, top, right, bottom = font.getbbox(text, stroke_width=weight)
    ink = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(ink).text((-left, -top), text, fill=255, font=font, stroke_width=weight)
    return ink.crop(ink.getbbox())


def _spaced_ink(glyphs: list[Image.Image], split: int, width: int) -> tuple[Image.Image, list[tuple[int, int]]]:
    tracking = 20
    broad_gap = width - sum(glyph.width for glyph in glyphs) - tracking * (len(glyphs) - 2)
    gaps = [broad_gap if index + 1 == split else tracking for index in range(len(glyphs) - 1)]
    ink = Image.new("L", (width, max(glyph.height for glyph in glyphs)))
    columns = []
    x = 0
    for glyph, gap in zip(glyphs, (*gaps, 0)):
        ink.paste(glyph, (x, (ink.height - glyph.height) // 2))
        columns.append((x, x + glyph.width))
        x += glyph.width + gap
    left_end = columns[split - 1][1]
    right_start = columns[split][0]
    left_group = ink.crop((0, 0, left_end, ink.height))
    right_group = ink.crop((right_start, 0, width, ink.height))
    ink.paste(_inward_perspective(left_group, left=True), (0, 0))
    ink.paste(_inward_perspective(right_group, left=False), (right_start, 0))
    return ink, columns


def _inward_perspective(glyph: Image.Image, left: bool) -> Image.Image:
    """Tilt one side of the title toward the center before applying the person matte."""
    width, height = glyph.size
    inset = round(height * 0.165)
    target = ([(0, 0), (width, inset), (width, height - inset), (0, height)] if left
              else [(0, inset), (width, 0), (width, height), (0, height - inset)])
    source = [(0, 0), (width, 0), (width, height), (0, height)]
    matrix, values = [], []
    for (x, y), (u, v) in zip(target, source):
        matrix.extend(((x, y, 1, 0, 0, 0, -u * x, -u * y),
                       (0, 0, 0, x, y, 1, -v * x, -v * y)))
        values.extend((u, v))
    coefficients = np.linalg.solve(np.asarray(matrix), np.asarray(values))
    return glyph.transform(glyph.size, Image.Transform.PERSPECTIVE, coefficients,
                           Image.Resampling.BICUBIC)


def _stroke_regions(ink: np.ndarray, left: int, right: int) -> list[tuple[slice, slice, float]]:
    """Keep character components independently visible even when most total ink survives."""
    mid_x, mid_y = (left + right) // 2, ink.shape[0] // 2
    total = float(ink[:, left:right].sum())
    regions = []
    for rows in (slice(0, mid_y), slice(mid_y, None)):
        for columns in (slice(left, mid_x), slice(mid_x, right)):
            mass = float(ink[rows, columns].sum())
            if mass >= max(1.0, total * .08):
                regions.append((rows, columns, mass))
    return regions


def _fit_perspective_pair(
    originals: list[Image.Image], crown: int, free: np.ndarray,
    person: np.ndarray, boards: np.ndarray, factor: int, *, compact: bool = False,
) -> tuple[Image.Image, int, int, float] | None:
    """Fit each character against its own side of the moving silhouette."""
    max_width = max(glyph.width for glyph in originals)
    max_height = max(glyph.height for glyph in originals)
    placements = []
    stroke_visibility = []
    regular_sizes = ((.30, .27), (.25, .29), (.20, .315), (.165, .323))
    centers = range(crown + 255, min(crown + 465, 1160), factor * 5)
    if compact:
        # Keep the ink next to the face where the silhouette is narrower than the shoulders.
        center = max(round(HEIGHT * .388), crown + round(HEIGHT * .12))
        centers = (min(center, 1150),)
    for index, original in enumerate(originals):
        left = index == 0
        widths = (.22, .21, .20) if left else (.194, .175, .16, .148)
        sizes = tuple((width, .21875) for width in widths) if compact else regular_sizes
        best = None
        for width_ratio, height_ratio in sizes:
            width_scale = original.width / max_width
            height_scale = original.height / max_height
            glyph_width = round(WIDTH * width_ratio * width_scale / factor) * factor
            glyph_height = round(HEIGHT * height_ratio * height_scale / factor) * factor
            glyph = _inward_perspective(
                original.resize((glyph_width, glyph_height), Image.Resampling.LANCZOS), left=left
            )
            w, h = glyph.width // factor, glyph.height // factor
            ink = np.asarray(glyph.resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32)
            ink_total = max(1, ink.sum())
            inner_width = max(1, round(w * .45))
            inner = slice(w - inner_width, w) if left else slice(0, inner_width)
            inner_total = max(1, ink[:, inner].sum())
            regions = _stroke_regions(ink, 0, w)
            for margin in (5, 9, 13):
                x = margin if left else free.shape[1] - margin - w
                for center_y in centers:
                    y = math.ceil(max(visual_strategy.PHONE_TOP_SAFE_Y, center_y - glyph.height // 2) / factor)
                    area = np.s_[y:y + h, x:x + w]
                    shown = ink * free[area]
                    visible = shown.sum() / ink_total
                    inner_visible = shown[:, inner].sum() / inner_total
                    weakest = min((shown[rows, cols].sum() / mass for rows, cols, mass in regions),
                                  default=visible)
                    overlap = (ink * person[area]).sum() / ink_total
                    collision = (ink * boards[area]).sum() / ink_total
                    score = (visible + .85 * inner_visible + .16 * width_ratio / .30
                             + .13 * min(1, overlap / .18) - 6 * collision
                             - .06 * abs(center_y - (crown + 335)) / 100 - .004 * (margin - 5))
                    score += .75 * weakest
                    if best is None or score > best[0]:
                        best = (score, glyph, x * factor, y * factor, weakest)
        if best is None:
            return None
        placements.append(best[1:4])
        stroke_visibility.append(best[4])

    x = min(glyph_x for _, glyph_x, _ in placements)
    y = min(top for _, _, top in placements)
    right = max(glyph_x + glyph.width for glyph, glyph_x, _ in placements)
    bottom = max(top + glyph.height for glyph, _, top in placements)
    ink = Image.new("L", (right - x, bottom - y))
    for glyph, glyph_x, top in placements:
        ink.paste(glyph, (glyph_x - x, top - y))
    return ink, x, y, min(stroke_visibility)


def _felt_tokens(text: str) -> list[str]:
    tokens = list("".join(text.split()))
    if len(tokens) == 3:
        groups = re.findall(r"[A-Za-z]+|[^A-Za-z\s]", text)
        if len(groups) == 2:
            return groups
    return tokens


def _felt_title(key: Keyword, crown: int) -> tuple[Image.Image, int, int]:
    """Center the ink in equal screen cells, leaving occlusion to the live matte."""
    from . import keyword_felt

    originals = [_phrase_ink(token) for token in _felt_tokens(key.text)]
    count = len(originals)
    cell = WIDTH / count
    height = round(HEIGHT * (.295 if key.fit == "compact" else .33))
    width = 2 * round(cell * .445)
    max_height = max(glyph.height for glyph in originals)
    padding = 8  # Loose fibers around the ink.
    row = Image.new("L", (WIDTH, height + 2 * padding))
    for index, original in enumerate(originals):
        if original.height * 2 < max_height:
            framed = Image.new("L", (original.width, max_height))
            framed.paste(original, (0, (max_height - original.height) // 2))
            original = framed
        center = round((index + .5) * cell)
        glyph = original.resize((width, height), Image.Resampling.LANCZOS)
        if center != WIDTH // 2:
            glyph = _inward_perspective(glyph, left=center < WIDTH // 2)
        else:
            glyph = glyph.resize((width, round(height * .78)), Image.Resampling.LANCZOS)
        row.paste(glyph, (center - width // 2, padding + (height - glyph.height) // 4))
    top = crown - (round(.43 * height) if count == 3 else round(.20 * height))
    seed = sum((index + 1) * ord(char) for index, char in enumerate(key.text))
    return keyword_felt.render(row, seed), 0, max(visual_strategy.PHONE_TOP_SAFE_Y, top - padding)


def _behind_title(key: Keyword, mattes: dict[int, Image.Image], panels, *,
                  style: str = "plain") -> tuple[Image.Image, int, int] | None:
    """Fit the wide headline across the presenter at face and shoulder height."""
    factor = 4
    width, height = WIDTH // factor, HEIGHT // factor
    midpoint = (key.start + key.end - 1) // 2
    middle = mattes[midpoint]
    core = middle.point(lambda value: 255 if value >= 160 else 0).getbbox()
    crown = 300 if core is None else round(core[1] * HEIGHT / middle.height)
    if style == "felt":
        return _felt_title(key, crown)
    samples = {
        key.start + round(index * (key.end - key.start - 1) / 6) for index in range(7)
    }
    silhouettes = np.stack([
        np.asarray(mattes[index].resize((width, height), Image.Resampling.BILINEAR), dtype=np.float32)
        for index in sorted(samples)
    ])
    person = (0.65 * np.median(silhouettes, axis=0) + 0.35 * silhouettes.max(axis=0)) / 255
    front = Image.new("L", (width, height))
    draw = ImageDraw.Draw(front)
    for panel in panels:
        if panel.start < key.end and key.start < panel.end:
            draw.rectangle(((panel.x - 12) // factor, (panel.y - 7) // factor,
                            (panel.x + panel.width + 12) // factor,
                            (panel.y + panel.height + 25) // factor), fill=255)
    boards = np.asarray(front, dtype=np.float32) / 255
    free = (1 - person) * (1 - boards)
    tokens = list("".join(key.text.split()))
    originals = [_phrase_ink(token) for token in tokens]
    two_chinese = len(tokens) == 2 and all("\u3400" <= char <= "\u9fff" for char in tokens)
    if two_chinese:
        compact = key.fit == "compact"
        pair = _fit_perspective_pair(originals, crown, free, person, boards, factor, compact=compact)
        if pair is not None and not compact and pair[3] < _STROKE_VISIBILITY_TARGET:
            narrower = _fit_perspective_pair(originals, crown, free, person, boards, factor, compact=True)
            if narrower is not None and narrower[3] >= pair[3] + _COMPACT_MIN_GAIN:
                pair = narrower
        placement = pair[:3] if pair is not None else None
    else:
        placement = _fit_group(originals, crown, free, person, boards, factor)
    if placement is None:
        return None
    shaped, x, y = placement
    title = Image.new("RGBA", shaped.size, (255, 255, 255, 255))
    title.putalpha(shaped)
    return title, x, y


def _fit_group(
    originals: list[Image.Image], crown: int, free: np.ndarray,
    person: np.ndarray, boards: np.ndarray, factor: int,
) -> tuple[Image.Image, int, int] | None:
    width = free.shape[1]
    letter_height = round(HEIGHT * .255)
    scale_y = letter_height / max(glyph.height for glyph in originals)
    condensed = .60 if len(originals) == 2 else .50
    best = None
    for title_width in (WIDTH - 40, WIDTH - 84):
        scale_x = min(scale_y * condensed, (title_width - 150) / sum(glyph.width for glyph in originals))
        glyphs = [glyph.resize((round(glyph.width * scale_x), round(glyph.height * scale_y)),
                               Image.Resampling.LANCZOS) for glyph in originals]
        for split in range(1, len(glyphs)):
            shaped, columns = _spaced_ink(glyphs, split, title_width)
            ink_width, ink_height = (math.ceil(dimension / factor) for dimension in shaped.size)
            ink = np.asarray(shaped.resize((ink_width, ink_height), Image.Resampling.BILINEAR), dtype=np.float32)
            ink_total = ink.sum()
            ranges = [(round(left * ink_width / shaped.width), round(right * ink_width / shaped.width))
                      for left, right in columns]
            regions = [region for left, right in ranges for region in _stroke_regions(ink, left, right)]
            last_y = min(1320 - shaped.height, crown + 465) // factor
            top_margin = crown + 65
            first_y = math.ceil(max(visual_strategy.PHONE_TOP_SAFE_Y, top_margin) / factor)
            positions = range(first_y, last_y + 1, 5)
            for y in positions:
                center_y = y * factor + shaped.height / 2
                for x in range(16 // factor, width - ink_width - 16 // factor + 1, 3):
                    area = np.s_[y:y + ink_height, x:x + ink_width]
                    shown = ink * free[area]
                    visible = shown.sum() / ink_total
                    overlap = (ink * person[area]).sum() / ink_total
                    collision = (ink * boards[area]).sum() / ink_total
                    letter_readability = min(
                        (shown[rows, cols].sum() / mass for rows, cols, mass in regions), default=visible
                    )
                    center_x = x * factor + shaped.width / 2
                    pose_shift = abs(center_y - (crown + 385)) / 540 + abs(center_x - WIDTH / 2) / WIDTH
                    depth = min(1, overlap / .24)
                    score = (1.8 * visible + 2.0 * letter_readability + 0.55 * depth
                             + 2.4 * shaped.width / WIDTH - 8 * collision - pose_shift)
                    if best is None or score > best[0]:
                        best = (score, shaped, x * factor, y * factor)
    return best[1:] if best is not None else None


def _lettering_frames(keys: list[Keyword], mattes: dict[int, Image.Image], frames: int, panels, *, style: str = "plain"):
    blank = Image.new("RGBA", (WIDTH, HEIGHT)).tobytes()
    person_opacity = [round(255 * min(1, max(0, (value - 68) / 108))) for value in range(256)]
    cursor = 0
    for key in keys:
        for _ in range(cursor, key.start):
            yield blank
        placement = _behind_title(key, mattes, panels, style=style)
        cursor = key.end
        if placement is None:
            for _ in range(key.start, key.end):
                yield blank
            continue
        title, x, y = placement
        title_alpha = title.getchannel("A")
        for frame in range(key.start, key.end):
            travel = max(0, 1 - (frame - key.start) / 5)
            top = y + round(25 * travel ** 3)
            mask = mattes[frame].point(person_opacity).resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
            outside_person = ImageChops.invert(mask.crop((x, top, x + title.width, top + title.height)))
            alpha = ImageChops.multiply(title_alpha, outside_person)
            opacity = min(1 - .32 * travel, (key.end - frame) / 4)
            title.putalpha(alpha.point(lambda value: round(value * opacity)))
            layer = Image.new("RGBA", (WIDTH, HEIGHT))
            layer.paste(title, (x, top))
            yield layer.tobytes()
    for _ in range(cursor, frames):
        yield blank


def _render_lettering(path: Path, keys: list[Keyword], mattes: dict[int, Image.Image], frames: int, panels, *,
                      style: str = "plain") -> None:
    command = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-f", "rawvideo",
               "-pixel_format", "rgba", "-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", str(FPS),
               "-i", "pipe:0", "-an", "-c:v", "qtrle", "-pix_fmt", "argb", str(path)]
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE) as encoder:
            try:
                for frame in _lettering_frames(keys, mattes, frames, panels, style=style):
                    encoder.stdin.write(frame)
                encoder.stdin.close()
                message = encoder.stderr.read()
                if encoder.wait() != 0:
                    raise BehindKeywordsError("could not encode behind-person lettering: " + message.decode(errors="replace"))
            except BaseException:
                encoder.kill()
                raise
    except OSError as error:
        raise BehindKeywordsError("could not write behind-person lettering") from error


def render_segments(arroll: Path, visual_plan: dict, subtitle_plan: dict,
                    asset_manifest: dict, job_dir: Path, workspace: Path, *, style: str = "plain",
                    storyboard_plan: dict | None = None) -> list[IllustratedSegment]:
    """Recompose affected A-roll spans with lettering beneath the approved front overlays."""
    windows = keyword_windows(visual_plan, subtitle_plan, storyboard_plan=storyboard_plan)
    if not windows:
        return []
    assets = {item["segment_id"]: item for item in asset_manifest["segments"]}
    illustrated = []
    for segment in visual_plan["segments"]:
        segment_id = segment["segment_id"]
        if segment_id not in windows:
            continue
        start = float(segment["start"])
        record = assets[segment_id]
        frames = record["frames"]
        recipe = segment["shot_recipe"]
        components = tuple(broll_component_executor.ComponentArtifact(**item)
                           for item in record["component_artifacts"])
        paths = tuple(job_dir / component.job_path for component in components)
        output = workspace / f"{segment_id}-behind-words.mp4"
        with TemporaryDirectory(prefix="word-layer-", dir=workspace) as directory:
            temp = Path(directory)
            letters = temp / "lettering.mov"
            keys = windows[segment_id]
            placements, panels = segment_render._automatic_overlay_layouts(recipe, components, paths)
            if (style == "felt" and len(panels) == 1 and not panels[0].anchored
                    and panels[0].x <= WIDTH // 2 < panels[0].x + panels[0].width
                    and any(len(_felt_tokens(key.text)) == 3 and key.start < panels[0].end and key.end > panels[0].start
                            for key in keys)):
                # 三等分时，中格夹在头发和上方贴片之间。让贴片与背板一起移到字幕上方。
                panel = panels[0]
                new_top = round(HEIGHT * .59)
                shift = new_top - panel.y
                if shift > 0 and new_top + panel.height <= round(HEIGHT * .73):
                    placements = {cid: replace(p, y=p.y + shift) for cid, p in placements.items()}
                    panels = (replace(panel, y=new_top),)
            _render_lettering(letters, keys, _person_mattes(arroll, start, keys, temp), frames, panels, style=style)
            graph = segment_render.build_filter_graph(recipe, components, frames=frames,
                overlay_layouts=placements, overlay_panels=panels, behind_person_text=True)
            _run(segment_render._ffmpeg_command(arroll, paths, components, graph, output, start, frames,
                                               behind_person_text=letters),
                 f"could not compose behind-person lettering in {segment_id}")
        illustrated.append(IllustratedSegment(output, round(start * FPS), frames))
    return illustrated


def insert_segments(command: list[str], segments: list[IllustratedSegment]) -> None:
    """Splice the illustrated A-roll spans into the body before its subtitle track."""
    if not segments:
        return
    index = command.index("-filter_complex")
    input_index = command[:index].count("-i")
    body, _, rest = command[index + 1].partition("[v];")
    filters = [body + "[original_body]"]
    previous = "original_body"
    inputs = []
    for number, segment in enumerate(segments):
        label = f"illustrated_{number}"
        inputs.extend(("-threads", "1", "-i", str(segment.path)))
        filters.append(f"[{input_index + number}:v]fps={FPS},setpts=PTS-STARTPTS+{segment.start}/({FPS}*TB)[{label}]")
        filters.append(f"[{previous}][{label}]overlay=0:0:eof_action=pass:"
                       f"enable='gte(n,{segment.start})*lt(n,{segment.start + segment.frames})'[body_{number}]")
        previous = f"body_{number}"
    command[index + 1] = ";".join((*filters, f"[{previous}]null[v]", rest))
    command[index:index] = inputs
