"""Composite authored outgoing cuts without changing the body or voice clock."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Mapping


FPS = 24
_EDITORIAL = frozenset({"continuous", "cut", "match", "motion"})
_EFFECTS = frozenset({"dissolve", "occlusion"})


class StoryboardTransitionError(ValueError):
    """An authored transition cannot fit its approved neighboring pictures."""


@dataclass(frozen=True)
class TransitionWindow:
    shot_id: str
    next_shot_id: str
    kind: str
    start_frame: int
    boundary_frame: int
    end_frame: int
    direction: str | None
    segment_id: str
    next_segment_id: str

    @property
    def frames(self) -> int:
        return self.end_frame - self.start_frame


def transition_windows(plan: Mapping) -> tuple[TransitionWindow, ...]:
    """Use half of each authored duration on either side of its fixed cut."""
    rows = plan["rows"]
    windows = []
    for index, row in enumerate(rows):
        transition = row["transition"]
        kind, frames = transition["kind"], transition["frames"]
        if kind in _EDITORIAL:
            if frames != 0:
                raise StoryboardTransitionError("editorial cuts cannot add effect frames")
            continue
        if kind not in _EFFECTS or type(frames) is not int or frames < 2:
            raise StoryboardTransitionError("transition needs a supported kind and at least two frames")
        if index + 1 == len(rows):
            raise StoryboardTransitionError("the final picture has no outgoing transition handles")
        following = rows[index + 1]
        boundary = row["end_frame"]
        before, after = frames // 2, frames - frames // 2
        if (boundary != following["start_frame"]
                or before > boundary - row["start_frame"]
                or after > following["end_frame"] - boundary):
            raise StoryboardTransitionError("transition window exceeds its adjacent shot handles")
        direction = transition.get("direction")
        if kind == "occlusion" and direction not in {"left", "right", "up", "down"}:
            raise StoryboardTransitionError("occlusion needs its authored reveal direction")
        window = TransitionWindow(row["shot_id"], following["shot_id"], kind,
                                  boundary - before, boundary, boundary + after,
                                  direction, row["segment_id"], following["segment_id"])
        if windows and window.start_frame < windows[-1].end_frame:
            raise StoryboardTransitionError("authored transition windows overlap")
        windows.append(window)
    return tuple(windows)


def _stable_avatar(window: TransitionWindow, segments: Mapping) -> dict | None:
    left = segments[window.segment_id]["shot_recipe"]["composition"]
    right = segments[window.next_segment_id]["shot_recipe"]["composition"]
    if left["presenter_mode"] != "bottom_window" or right["presenter_mode"] != "bottom_window":
        return None
    previous, following = left["avatar"], right["avatar"]
    if (previous.get("continuation") is not True or "entrance" in following
            or previous["profile"] != following["profile"]
            or previous["position"] != following["position"]
            or previous["crop"]["size"] != following["crop"]["size"]):
        return None
    return previous


def transition_schedule(plan: Mapping, visual_plan: Mapping) -> list[dict]:
    """Describe only effects actually applied to the approved body pictures."""
    segments = {segment["segment_id"]: segment for segment in visual_plan["segments"]}
    return [{"shot_id": window.shot_id, "next_shot_id": window.next_shot_id,
             "kind": window.kind, "start_frame": window.start_frame,
             "boundary_frame": window.boundary_frame, "end_frame": window.end_frame,
             "direction": window.direction,
             "avatar_preserved": _stable_avatar(window, segments) is not None}
            for window in transition_windows(plan)]


@dataclass(frozen=True)
class TransitionClip:
    path: Path
    start_frame: int
    frames: int


def _filter_graph(window: TransitionWindow, avatar: dict | None) -> str:
    before = window.boundary_frame - window.start_frame
    after = window.end_frame - window.boundary_frame
    progress = f"min(1,T*24/{window.frames - 1})"
    if window.kind == "dissolve":
        expression = f"A*(1-({progress}))+B*({progress})"
    else:
        axis, extent = ("X", "W") if window.direction in {"left", "right"} else ("Y", "H")
        coordinate = axis if window.direction in {"left", "up"} else f"{extent}-1-{axis}"
        expression = f"if(lte(T,0),A,if(lte({coordinate},({extent}-1)*({progress})),B,A))"
    filters = [
        f"[0:v]fps=24,trim=end_frame={before},setpts=PTS-STARTPTS,setsar=1,"
        f"format=gbrp,tpad=stop={after}:stop_mode=clone,trim=end_frame={window.frames}[outgoing]",
        f"[1:v]fps=24,trim=end_frame={after},setpts=PTS-STARTPTS,setsar=1,"
        f"format=gbrp,tpad=start={before}:start_mode=clone,trim=end_frame={window.frames}[incoming]",
        f"[outgoing][incoming]blend=all_expr='{expression}':shortest=1[transition]",
    ]
    if avatar is not None:
        extent = avatar["profile"]["diameter"] + 2 * avatar["profile"]["border_width"]
        x, y = avatar["position"]["x"], avatar["position"]["y"]
        filters.extend((
            f"[2:v]fps=24,trim=end_frame={window.frames},setpts=PTS-STARTPTS,"
            f"crop={extent}:{extent}:{x}:{y}:exact=1,format=rgba,"
            "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
            "a='if(lte(hypot(X-W/2,Y-H/2),W/2-2),255,0)'[stable_avatar]",
            f"[transition][stable_avatar]overlay={x}:{y}:eof_action=pass:shortest=1:format=rgb[result]",
        ))
    else:
        filters.append("[transition]null[result]")
    return ";".join(filters)


def render_transitions(visual: Path, plan: Mapping, visual_plan: Mapping,
                       workspace: Path) -> list[TransitionClip]:
    """Render short boundary patches from real media, retaining all original frames.

    Native scenes have no out-of-shot handles. Only the missing half of each
    boundary is edge-held; the original action and audio keep their timestamps.
    """
    segments = {segment["segment_id"]: segment for segment in visual_plan["segments"]}
    clips = []
    for index, window in enumerate(transition_windows(plan)):
        avatar = _stable_avatar(window, segments)
        before = window.boundary_frame - window.start_frame
        after = window.end_frame - window.boundary_frame
        source_spans = [(window.start_frame, before), (window.boundary_frame, after)]
        if avatar is not None:
            source_spans.append((window.start_frame, window.frames))
        inputs = []
        for start, frames in source_spans:
            inputs.extend(("-threads", "1", "-ss", f"{start / FPS:.9f}",
                           "-t", f"{frames / FPS:.9f}", "-reinit_filter", "0", "-i", str(visual)))
        output = workspace / f"boundary-{index:03d}.mkv"
        command = ["ffmpeg", "-hide_banner", "-nostdin", "-xerror", "-v", "error", *inputs,
                   "-filter_complex_threads", "1", "-filter_complex", _filter_graph(window, avatar),
                   "-map", "[result]", "-an", "-frames:v", str(window.frames),
                   "-c:v", "ffv1", "-threads", "1", "-pix_fmt", "gbrp", "-y", str(output)]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=180)
            probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                    "-count_frames", "-show_entries", "stream=nb_read_frames",
                                    "-of", "csv=p=0", str(output)],
                                   check=True, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            error = StoryboardTransitionError(f"could not render outgoing transition for {window.shot_id}")
            if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
                stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else exc.stderr
                error.add_note(stderr.strip())
            raise error from exc
        if probe.stdout.strip() != str(window.frames):
            raise StoryboardTransitionError(f"transition media lacks the approved frames for {window.shot_id}")
        clips.append(TransitionClip(output, window.start_frame, window.frames))
    return clips


def insert_transitions(command: list[str], clips: list[TransitionClip]) -> None:
    """Apply picture patches before captions, numbering, and opening offset."""
    if not clips:
        return
    index = command.index("-filter_complex")
    body, separator, rest = command[index + 1].partition("[v];")
    if not separator:
        raise StoryboardTransitionError("preview lacks the body-before-subtitles transition hook")
    input_index = command[:index].count("-i")
    filters = [body + "[transition_body]"]
    inputs, previous = [], "transition_body"
    for number, clip in enumerate(clips):
        inputs.extend(("-threads", "1", "-i", str(clip.path)))
        filters.append(f"[{input_index + number}:v]setpts=PTS-STARTPTS+{clip.start_frame}/(24*TB)[boundary_{number}]")
        filters.append(f"[{previous}][boundary_{number}]overlay=0:0:eof_action=pass:shortest=0:"
                       f"enable='gte(n,{clip.start_frame})*lt(n,{clip.start_frame + clip.frames})'[transition_body_{number}]")
        previous = f"transition_body_{number}"
    command[index + 1] = ";".join((*filters, f"[{previous}]null[v]", rest))
    command[index:index] = inputs
