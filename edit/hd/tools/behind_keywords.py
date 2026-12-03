"""Render the approved subtitle emphasis as large lettering behind the presenter."""

from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from scripts.package_paths import PACKAGE_ROOT
from . import bold_subtitles, broll_component_executor, segment_render


FPS, WIDTH, HEIGHT = segment_render.FPS, segment_render.WIDTH, segment_render.HEIGHT
_MATTE_WIDTH, _MATTE_HEIGHT = 432, 768
_MATTE_SCRIPT = PACKAGE_ROOT / "scripts/render_person_matte.swift"
_DISPLAY_FONT = PACKAGE_ROOT / "vendor/adu-motion-video/assets/fonts/NotoSansSC.ttf"
_NON_KEYWORDS = frozenset({"还有", "哪个", "这个", "那个", "现在", "已经", "就是", "然后", "可以", "需要", "怎么", "为什么"})
_QUANTITY = re.compile(r"(?<![零〇一二两三四五六七八九十百千万亿\d])"
                       r"[零〇一二两三四五六七八九十百千万亿\d]+(?:小时|分钟|个月|次|遍|天|秒|件|份|年|倍)")


class BehindKeywordsError(RuntimeError):
    """The timed rear lettering could not be rendered."""


@dataclass(frozen=True)
class Keyword:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class IllustratedSegment:
    path: Path
    start: int
    frames: int


def _short_keyword(text: str) -> str | None:
    text = text.strip(" ，、。；：！？,.!?:;\t")
    if 2 <= len(text) <= 3 and text.isalnum():
        return text
    from .subtitles_v2 import _chinese_word_phrases

    quantities = [match.group() for match in _QUANTITY.finditer(text)]
    words = _chinese_word_phrases(text)
    candidates = [word for word in (*quantities, *words)
                  if 2 <= len(word) <= 3 and word.isalnum() and word not in _NON_KEYWORDS]
    return candidates[0] if candidates else None


def keyword_windows(visual_plan: dict, subtitle_plan: dict) -> dict[str, list[Keyword]]:
    segments = {segment["segment_id"]: segment for segment in visual_plan["segments"]}
    spoken = {cue["cue_id"]: cue for cue in subtitle_plan["renderer_input"]["cues"]}
    windows: dict[str, list[Keyword]] = {}
    for cue in subtitle_plan["render_plan"]["cues"]:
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
        # Use the spoken short word inside the caption's active emphasis.
        offset = round(float(segment["start"]) * FPS)
        start = max(offset, math.ceil(float(words[0]["start"]) * FPS - 1e-7))
        end = min(round(float(segment["end"]) * FPS), math.ceil(float(cue["end"]) * FPS), start + 33,
                  max(start + 20, math.ceil(float(words[-1]["end"]) * FPS) + 6))
        if start < end:
            windows.setdefault(cue["segment_id"], []).append(
                Keyword(short, start - offset, end - offset)
            )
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


def _spaced_ink(glyphs: list[Image.Image], wide_gap_after: int) -> tuple[Image.Image, list[tuple[int, int]]]:
    gaps = [340 if index == wide_gap_after else 24 for index in range(len(glyphs) - 1)]
    ink = Image.new("L", (sum(glyph.width for glyph in glyphs) + sum(gaps),
                          max(glyph.height for glyph in glyphs)))
    columns = []
    x = 0
    for glyph, gap in zip(glyphs, (*gaps, 0)):
        ink.paste(glyph, (x, (ink.height - glyph.height) // 2))
        columns.append((x, x + glyph.width))
        x += glyph.width + gap
    return ink, columns


def _behind_title(key: Keyword, mattes: dict[int, Image.Image], panels) -> tuple[Image.Image, int, int] | None:
    """Fit the wide headline across the presenter at face and shoulder height."""
    factor = 4
    width, height = WIDTH // factor, HEIGHT // factor
    midpoint = (key.start + key.end - 1) // 2
    middle = mattes[midpoint]
    silhouette = ImageChops.lighter(middle, ImageChops.lighter(mattes[key.start], mattes[key.end - 1]))
    person = np.asarray(silhouette.resize((width, height), Image.Resampling.BILINEAR), dtype=np.float32) / 255
    core = middle.point(lambda value: 255 if value >= 160 else 0).getbbox()
    crown = 300 if core is None else round(core[1] * HEIGHT / middle.height)
    front = Image.new("L", (width, height))
    draw = ImageDraw.Draw(front)
    for panel in panels:
        if panel.start < key.end and key.start < panel.end:
            draw.rectangle(((panel.x - 12) // factor, (panel.y - 7) // factor,
                            (panel.x + panel.width + 12) // factor,
                            (panel.y + panel.height + 25) // factor), fill=255)
    boards = np.asarray(front, dtype=np.float32) / 255
    free = (1 - person) * (1 - boards)
    phrase = _phrase_ink(key.text)
    count = len(key.text)
    options = [(phrase, [(round(i * phrase.width / count), round((i + 1) * phrase.width / count))
                         for i in range(count)])]
    if count == 3:
        glyphs = [_phrase_ink(character) for character in key.text]
        options.extend(_spaced_ink(glyphs, gap) for gap in (0, 1))
    best = None
    for shaped, columns in options:
        for width_ratio in (.96, .92, .86):
            scale = min(WIDTH * width_ratio / shaped.width, HEIGHT * .245 / shaped.height)
            title_size = (round(shaped.width * scale), round(shaped.height * scale))
            ink_width, ink_height = (math.ceil(dimension / factor) for dimension in title_size)
            ink = np.asarray(shaped.resize((ink_width, ink_height), Image.Resampling.BILINEAR), dtype=np.float32)
            ink_total = ink.sum()
            ranges = [slice(round(left * ink_width / shaped.width), round(right * ink_width / shaped.width))
                      for left, right in columns]
            letter_totals = [max(1, ink[:, column].sum()) for column in ranges]
            last_y = min(1240 - title_size[1], crown + 465) // factor
            positions = range(max(48, crown + 55) // factor, last_y + 1, 7)
            for y in positions:
                center_y = y * factor + title_size[1] / 2
                for x in range(16 // factor, width - ink_width - 16 // factor + 1, 3):
                    area = np.s_[y:y + ink_height, x:x + ink_width]
                    shown = ink * free[area]
                    visible = shown.sum() / ink_total
                    overlap = (ink * person[area]).sum() / ink_total
                    collision = (ink * boards[area]).sum() / ink_total
                    letter_readability = min(shown[:, column].sum() / total
                                             for column, total in zip(ranges, letter_totals))
                    center_x = x * factor + title_size[0] / 2
                    pose_shift = abs(center_y - (crown + 385)) / 440 + abs(center_x - WIDTH / 2) / WIDTH
                    depth = min(1, overlap / .28)
                    score = (2.1 * visible + 1.45 * letter_readability + 1.05 * depth + 2.4 * width_ratio
                             - 4.5 * collision - pose_shift)
                    if best is None or score > best[0]:
                        best = (score, shaped, title_size, x * factor, y * factor)
    if best is None:
        return None
    _, shaped, title_size, x, y = best
    title = Image.new("RGBA", title_size, (255, 255, 255, 255))
    title.putalpha(shaped.resize(title_size, Image.Resampling.LANCZOS))
    return title, x, y


def _lettering_frames(keys: list[Keyword], mattes: dict[int, Image.Image], frames: int, panels):
    blank = Image.new("RGBA", (WIDTH, HEIGHT)).tobytes()
    person_opacity = [round(255 * min(1, max(0, (value - 68) / 108))) for value in range(256)]
    cursor = 0
    for key in keys:
        for _ in range(cursor, key.start):
            yield blank
        placement = _behind_title(key, mattes, panels)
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
            opacity = min(1 - .32 * travel, (key.end - frame) / 5)
            title.putalpha(alpha.point(lambda value: round(value * opacity)))
            layer = Image.new("RGBA", (WIDTH, HEIGHT))
            layer.paste(title, (x, top))
            yield layer.tobytes()
    for _ in range(cursor, frames):
        yield blank


def _render_lettering(path: Path, keys: list[Keyword], mattes: dict[int, Image.Image], frames: int, panels) -> None:
    command = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-f", "rawvideo",
               "-pixel_format", "rgba", "-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", str(FPS),
               "-i", "pipe:0", "-an", "-c:v", "qtrle", "-pix_fmt", "argb", str(path)]
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE) as encoder:
            try:
                for frame in _lettering_frames(keys, mattes, frames, panels):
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
                    asset_manifest: dict, job_dir: Path, workspace: Path) -> list[IllustratedSegment]:
    """Recompose affected A-roll spans with lettering beneath the approved front overlays."""
    windows = keyword_windows(visual_plan, subtitle_plan)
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
            _render_lettering(letters, keys, _person_mattes(arroll, start, keys, temp), frames, panels)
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
