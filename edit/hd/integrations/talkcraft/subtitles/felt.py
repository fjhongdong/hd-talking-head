"""Shared measurements and transparent layers for the accepted stitched subtitles."""
from functools import lru_cache
import json
import math
from pathlib import Path
import random
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_SIZE = 80
FONT_FILE = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
INSET = 4
AVATAR_LEFT = 32
AVATAR_WIDTH = 714
PEAK_SLOT = 1.12


@lru_cache(maxsize=100)
def font(size):
    return ImageFont.truetype(str(FONT_FILE), size, index=2)


@lru_cache(maxsize=8192)
def text_width(text, size=FONT_SIZE):
    return sum(font(size).getlength(ch) + 1 for ch in text)


@lru_cache(maxsize=1024)
def tag_dimensions(label, slot):
    size = {1: 139, 2: 118, 3: 94, 4: 84}.get(len(label), 77)
    height = {1: 184, 2: 170}.get(len(label), 155)
    # Long product names need a full legible label even at the peak of the bounce.
    while size > 60 and (text_width(label, size) + 46) * PEAK_SLOT > 920 - INSET:
        size -= 1
    # Spend extra horizontal fabric before moving a complete phrase to the next line.
    ink = text_width(label, size)
    width = max(208, math.ceil(ink + 46))
    minimum = FONT_SIZE if len(label) < 5 else 72
    if size > minimum and slot < width and math.floor(slot) >= text_width(label, minimum) + 20:
        width, height = math.floor(slot), min(height, 158)
        # Leave the stitch line visible even when the fabric fills a tight slot.
        while size > 60 and text_width(label, size) + 42 > width:
            size -= 1
    return width, height, size


def line_width(before, label="", after="", available=916):
    if not label:
        return text_width(before.strip())
    gaps = 10 * (bool(before.strip()) + bool(after.strip()))
    plain = text_width(before.strip()) + text_width(after.strip()) + gaps
    return plain + tag_dimensions(label, (available - plain) / PEAK_SLOT)[0] * PEAK_SLOT


def words(draw,x,y,text,size,ink,outline,stroke):
    for char in text:
        draw.text((x,y),char,font=font(size),anchor='ls',fill=ink,
                  stroke_width=stroke,stroke_fill=outline)
        x+=font(size).getlength(char)+1
    return x

def outline(w,h):
    points=[
        (15,21),(.25*w,14),(.52*w,16),(.76*w,12),(w-25,16),(w-13,29),
        (w-14,.43*h),(w-10,.70*h),(w-19,h-22),(.77*w,h-14),(.49*w,h-16),
        (.20*w,h-12),(23,h-20),(12,h-32),(13,.55*h),(10,.33*h)
    ]
    curve=[]
    for i,p1 in enumerate(points):
        p0=points[i-1];p2=points[(i+1)%len(points)];p3=points[(i+2)%len(points)]
        for step in range(9):
            t=step/9
            curve.append(tuple(round(.5*(2*p1[k]+(-p0[k]+p2[k])*t+
                (2*p0[k]-5*p1[k]+4*p2[k]-p3[k])*t*t+
                (-p0[k]+3*p1[k]-3*p2[k]+p3[k])*t*t*t)) for k in (0,1)))
    return curve

def stitched_line(draw,points,fill):
    length=0
    for i in range(len(points)):
        x,y=points[i]; nx,ny=points[(i+1)%len(points)]
        distance=math.hypot(nx-x,ny-y)
        if not distance:
            continue
        samples=max(1,round(distance*1.5))
        for sample in range(samples):
            a=sample/samples
            b=(sample+1)/samples
            if (length+a*distance)%15 < 9:
                draw.line((x+a*(nx-x),y+a*(ny-y),x+b*(nx-x),y+b*(ny-y)),
                          fill=fill,width=2)
        length+=distance

@lru_cache(maxsize=64)
def felt(label,w,h,size):
    points=outline(w,h)
    image=Image.new('RGBA',(w,h))
    shadow=Image.new('RGBA',image.size)
    d=ImageDraw.Draw(shadow)
    d.polygon([(x+1,y+8) for x,y in points],fill='#632a29')
    image.alpha_composite(shadow)
    d=ImageDraw.Draw(image)
    d.polygon(points,fill='#b3493c')
    surface=Image.new('RGBA',image.size)
    fibers=ImageDraw.Draw(surface)
    rng=random.Random(40262+w)
    shades=((255,187,143,49),(132,52,48,94),(242,150,122,90),(255,216,184,49),(231,108,82,76))
    for _ in range(round(w*h/11)):
        x=rng.randrange(w);y=rng.randrange(h)
        fibers.line((x,y,x+rng.choice((-2,-1,0,1,2,3)),y+rng.choice((-1,0,1,2))),
                   fill=rng.choice(shades),width=1)
    shape=Image.new('L',image.size)
    ImageDraw.Draw(shape).polygon(points,fill=255)
    surface.putalpha(Image.composite(surface.getchannel('A'),Image.new('L',image.size,0),shape))
    image.alpha_composite(surface)
    d=ImageDraw.Draw(image)
    d.line(points[:48],fill='#d57863',width=2)
    inset=[(round(w/2+(x-w/2)*.88),round(h/2+(y-h/2)*.80)) for x,y in points]
    stitched_line(d,inset,'#f0b48e')
    for x,y in points[::3]:
        dx=(x-w/2)/float(w);dy=(y-h/2)/float(h)
        if rng.random() < .78:
            d.line((x,y,x+round(dx*rng.uniform(2,8)),y+round(dy*rng.uniform(2,7))),
                   fill=rng.choice(('#db8d71','#ba5c4d','#da946f')),width=1)

    lettering=Image.new('RGBA',image.size)
    d=ImageDraw.Draw(lettering)
    d.text((w/2+1,h/2+3),label,font=font(size),anchor='mm',fill='#744235',stroke_width=2,stroke_fill='#814134')
    d.text((w/2,h/2-3),label,font=font(size),anchor='mm',fill='#fff4dd',stroke_width=1,stroke_fill='#ffe5c1')
    return image,lettering

def _rows(cue):
    # TalkCraft offsets count UTF-16 code units, while Pillow uses Unicode characters.
    encoded = cue["text"].encode("utf-16-le")

    def part(start, end):
        return encoded[2 * start:2 * end].decode("utf-16-le").strip()

    mark = cue["emphasis"]
    edges = [0]
    if "line_break" in cue:
        edges.append(cue["line_break"])
    edges.append(len(encoded) // 2)
    for first, last in zip(edges, edges[1:]):
        if mark and first <= mark["text_start"] < mark["text_end"] <= last:
            yield (part(first, mark["text_start"]), part(mark["text_start"], mark["text_end"]),
                   part(mark["text_end"], last))
        else:
            yield part(first, last), "", ""


def paint_layers(cue, index, directory):
    """Keep the printed line fixed and move the stitched patch and lettering separately."""
    rows = list(_rows(cue))
    width = cue.get("width", 920)
    left = AVATAR_LEFT if cue["placement"] == "beside_avatar" else 80
    center_x = left + width / 2
    center_y = cue.get("center_y", 1920 - cue.get("bottom", 350) - 52)
    if cue["placement"] == "reserved":
        center_y = 1920 - cue["bottom"] - cue["height"] / 2
    base = Image.new("RGBA", (1080, 416))
    layers = {"top": round(center_y) - 208, "base": f"{index}-type.png"}
    for row, (prefix, label, suffix) in enumerate(rows):
        length = line_width(prefix, label, suffix, width - INSET)
        if length > width - INSET:
            raise ValueError(f"{cue['cue_id']}: complete word does not fit subtitle content width")
        offset = 0
        if len(rows) == 2:
            offset = (38 if label else 80) if cue["emphasis"] else 50
        y = 208 + (-offset if row == 0 else offset)
        x = center_x - length / 2
        baseline = round(y + FONT_SIZE * .38)
        veil = Image.new("RGBA", base.size)
        # Keep the two soft shadows from stacking at the edge of a full-width line.
        spread = min(24, (width - length) / 2)
        ImageDraw.Draw(veil).rounded_rectangle(
            (x - spread, baseline - FONT_SIZE - 5, x + length + spread, baseline + 15),
            28, fill=(31, 24, 22, 138))
        base.alpha_composite(veil.filter(ImageFilter.GaussianBlur(19)))
        draw = ImageDraw.Draw(base)
        words(draw, x, baseline, prefix, FONT_SIZE, "#fff2d9", "#332822", 3)
        if not label:
            continue
        plain = text_width(prefix) + text_width(suffix) + 10 * (bool(prefix) + bool(suffix))
        w, h, size = tag_dimensions(label, (width - INSET - plain) / PEAK_SLOT)
        patch, lettering = felt(label, w, h, size)
        slot = w * PEAK_SLOT
        tag_left = x + text_width(prefix) + (10 if prefix else 0)
        words(draw, tag_left + slot + (10 if suffix else 0), baseline, suffix, FONT_SIZE,
              "#fff2d9", "#332822", 3)
        tag = {"x": tag_left + slot / 2, "y": y, "width": w, "height": h,
               "patch": f"{index}-patch.png", "letters": f"{index}-letters.png"}
        patch.save(directory / tag["patch"])
        lettering.save(directory / tag["letters"])
        layers["tag"] = tag
    base.save(directory / layers["base"])
    return layers


if __name__ == "__main__":
    output = Path(sys.argv[1])
    cues = json.load(sys.stdin)
    print(json.dumps([None if "native_caption" in cue else paint_layers(cue, i, output)
                      for i, cue in enumerate(cues)]))
