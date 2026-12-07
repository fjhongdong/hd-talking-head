#!/usr/bin/env python3
"""Typeset a screen-space dialogue bubble for the existing B-roll compositor."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from package_paths import PACKAGE_ROOT
from edit.hd.tools.visual_strategy import PHONE_TOP_SAFE_Y

FONT = PACKAGE_ROOT / "vendor/adu-motion-video/assets/fonts/NotoSansSC.ttf"
SCALE = 2
BUBBLE_PADDING = 40
TAIL_HEIGHT = 25
MARGIN = 12


def render_bubble(text: str, available_width: int) -> Image.Image:
    """Size the bubble from the visible ink and center the text on one baseline."""
    font = ImageFont.truetype(str(FONT), 66 * SCALE)
    font.set_variation_by_name("Bold")
    left, top, right, bottom = font.getbbox(text)
    if right - left > (available_width - 2 * (BUBBLE_PADDING + MARGIN)) * SCALE:
        raise ValueError("气泡在此处放不下。请移动位置或缩短文案。")
    mask = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(mask).text((-left, -top), text, font=font, fill=255)
    ink = mask.getbbox()
    if ink is None:
        raise ValueError("气泡需要可见的文字。")
    mask = mask.crop(ink)

    width = mask.width + 2 * BUBBLE_PADDING * SCALE
    body_height = max(106 * SCALE, mask.height + 40 * SCALE)
    margin = MARGIN * SCALE
    size = (width + 2 * margin, body_height + (TAIL_HEIGHT + 2 * MARGIN) * SCALE)
    shape = Image.new("L", size)
    brush = ImageDraw.Draw(shape)
    brush.rounded_rectangle(
        (margin, margin, margin + width - 1, margin + body_height - 1),
        radius=33 * SCALE,
        fill=255,
    )
    center = margin + width // 2
    bottom = margin + body_height
    brush.polygon(
        ((center - 21 * SCALE, bottom - 3 * SCALE), (center + 21 * SCALE, bottom - 3 * SCALE),
         (center, bottom + TAIL_HEIGHT * SCALE)),
        fill=255,
    )

    shadow_alpha = Image.new("L", size)
    shadow_alpha.paste(shape.point(lambda value: value * 90 // 255), (0, 4 * SCALE))
    bubble = Image.new("RGBA", size, (47, 39, 31, 0))
    bubble.putalpha(shadow_alpha.filter(ImageFilter.GaussianBlur(4 * SCALE)))
    paper = Image.new("RGBA", size, (250, 243, 226, 255))
    paper.putalpha(shape)
    bubble.alpha_composite(paper)
    bubble.paste((43, 58, 50, 255), (center - mask.width // 2, margin + (body_height - mask.height) // 2), mask)
    return bubble.resize(((size[0] + 1) // SCALE, (size[1] + 1) // SCALE), Image.Resampling.LANCZOS)


def prepare_cue(job_dir: Path, segment_id: str, text: str, first: int, last: int, x: int, y: int) -> dict:
    text = text.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", segment_id):
        raise ValueError("镜头 ID 无效。")
    if not text or not text.isprintable():
        raise ValueError("请提供一行气泡文字。")
    if first < 0 or last - first < 24 or x < 0 or y < 0:
        raise ValueError("请给出镜头局部帧区间及画布内位置。气泡区间至少 24 帧。")
    y = max(y, PHONE_TOP_SAFE_Y)
    artwork = render_bubble(text, 1080 - x)
    if x + artwork.width > 1080 or y + artwork.height + 10 > 1920:
        raise ValueError("气泡含入场位移时须完整留在 1080×1920 画面内。")
    out = BytesIO()
    artwork.save(out, format="PNG")
    payload = out.getvalue()
    digest = hashlib.sha256(payload).hexdigest()
    relative = Path("working/broll-bubbles") / f"{segment_id}-{digest[:16]}.png"
    path = job_dir / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as output:
            output.write(payload)
    except FileExistsError:
        if path.read_bytes() != payload:
            raise ValueError(f"已有不同内容的气泡资产：{relative}") from None
    return {
        "segment_id": segment_id, "start_frame": first, "end_frame": last, "x": x, "y": y,
        "image": {"path": relative.as_posix(), "sha256": digest, "bytes": len(payload)},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-dir", type=Path, required=True)
    parser.add_argument("--segment-id", required=True)
    parser.add_argument("--text", required=True)
    for option in ("start-frame", "end-frame", "x", "y"):
        parser.add_argument(f"--{option}", type=int, required=True)
    args = parser.parse_args()
    if not args.job_dir.is_dir():
        parser.error("Job 目录不存在。")
    try:
        cue = prepare_cue(args.job_dir, args.segment_id, args.text,
                          args.start_frame, args.end_frame, args.x, args.y)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(cue, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
