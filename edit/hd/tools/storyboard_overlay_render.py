"""Insert continuous native alpha layers after cuts and before body captions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Mapping

from . import segment_render


class StoryboardOverlayError(ValueError):
    """An approved native layer cannot cover its authored body window."""


@dataclass(frozen=True)
class Overlay:
    path: Path
    start_frame: int
    end_frame: int
    component_id: str
    sha256: str
    safe_zone: Mapping[str, int] | None = None


def insert_overlays(command: list[str], overlays: list[Overlay]) -> None:
    """Add each full native clip once to the existing single-encode command.

    Paths and SHA identities must already have passed the caller's approval checks.
    The body at ``[v]`` must contain cuts/transitions and no baked copies of these
    layers. Windows use body frames, before the opening's offset. The original
    native clip starts at frame zero and keeps running across every covered cut.
    """
    if not overlays:
        return
    index = command.index("-filter_complex")
    body, separator, rest = command[index + 1].partition("[v];")
    if not separator:
        raise StoryboardOverlayError("preview lacks the body-before-subtitles overlay hook")
    components, artifacts, paths = [], [], []
    for overlay in overlays:
        start, end = overlay.start_frame, overlay.end_frame
        if (type(start) is not int or type(end) is not int or not 0 <= start < end
                or type(overlay.component_id) is not str or not overlay.component_id
                or type(overlay.sha256) is not str or re.fullmatch(r"[a-f0-9]{64}", overlay.sha256) is None):
            raise StoryboardOverlayError("overlay needs its approved identity and body frame window")
        safe_zone = ({"top": 240, "bottom": 220, "left": 60, "right": 60}
                     if overlay.safe_zone is None else dict(overlay.safe_zone))
        window = {"start_frame": start, "end_frame": end}
        artifacts.append(segment_render.OverlayArtwork(
            overlay.component_id, window, safe_zone, overlay.sha256, z_index=len(artifacts),
        ))
        components.append({"component_id": overlay.component_id, "kind": "code_generated",
                           "layer_role": "overlay", "render_window": window,
                           "invocation_record": {}})
        paths.append(Path(overlay.path))
    if len({artifact.component_id for artifact in artifacts}) != len(artifacts):
        raise StoryboardOverlayError("each native overlay must occur once in the body")

    input_index = command[:index].count("-i")
    previous = "storyboard_overlay_body"
    filters = [body + f"[{previous}]"]
    for number, (component, artifact, path) in enumerate(zip(components, artifacts, paths)):
        # A separate stack owns each authored lifetime, including when two
        # windows overlap. Otherwise the grouped panel would share one exit.
        recipe = {"composition": {"family": "aroll_with_overlay", "presenter_mode": "full_frame"},
                  "components": [component]}
        try:
            layouts, panels = segment_render._automatic_overlay_layouts(recipe, (artifact,), (path,))
            graph = segment_render.build_filter_graph(
                recipe, (artifact,), frames=artifact.render_window["end_frame"],
                overlay_layouts=layouts, overlay_panels=panels,
            )
        except segment_render.SegmentRenderError as error:
            raise StoryboardOverlayError(f"{artifact.component_id}: {error}") from error
        # Keep the complete cut body in place of the segment renderer's
        # A-roll normalization, padding and segment-local trim.
        _, separator, graph = graph.partition(";")
        if not separator:
            raise StoryboardOverlayError("native compositor lacks its body input branch")
        graph = "[body]null[canvas_0];" + graph

        def label(match: re.Match[str]) -> str:
            value = match.group(1)
            if re.fullmatch(r"\d+:v", value):
                return f"[{input_index + number + int(value.split(':')[0]) - 1}:v]"
            if value == "body":
                return f"[{previous}]"
            return f"[storyboard_overlay_{number}_{value}]"

        filters.append(re.sub(r"\[([A-Za-z_][A-Za-z_0-9]*|\d+:v)\]", label, graph))
        previous = f"storyboard_overlay_{number}_out"
    filters.extend((f"[{previous}]null[v]", rest))
    inputs = [argument for path in paths for argument in ("-threads", "1", "-i", str(path))]
    command[index + 1] = ";".join(filters)
    command[index:index] = inputs
