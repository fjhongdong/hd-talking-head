"""Warm needle-felt shading for a pre-shaped keyword mask."""
import math
import random

import cv2
import numpy as np
from PIL import Image, ImageDraw


def render(mask: Image.Image, seed: int) -> Image.Image:
    """Return same-size RGBA; keep 8px clear padding around ink for the loose edge hairs."""
    raw = np.asarray(mask.convert('L'), dtype=np.uint8)
    h, w = raw.shape
    alpha = cv2.GaussianBlur(raw, (0, 0), .70)
    solid = np.uint8(raw > 100) * 255
    distance = cv2.distanceTransform(cv2.copyMakeBorder(solid, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0),
                                     cv2.DIST_L2, 5)[1:-1, 1:-1]
    # The surface rounds into the edges of each stroke.
    radius = 13.0
    bend = np.minimum(distance / radius, 1.0)
    dome = 16.0 * np.sqrt(np.maximum(0, 1 - (1 - bend) ** 2))
    dome = cv2.GaussianBlur(dome, (0, 0), 1.35)
    dx = cv2.Sobel(dome, cv2.CV_32F, 1, 0, ksize=3) / 8
    dy = cv2.Sobel(dome, cv2.CV_32F, 0, 1, ksize=3) / 8
    norm = np.sqrt(1 + dx*dx + dy*dy)
    lighting = (.78 + .45*dx + .60*dy) / norm
    # A high ambient contribution keeps the underside cream and the counters legible.
    shade = np.clip((lighting - .78)*43, -24, 19)
    rr = np.random.default_rng(seed)
    rng = random.Random(seed)
    cloud = cv2.resize(rr.normal(size=(max(2, h//19), max(2, w//19))).astype(np.float32),
                       (w, h), interpolation=cv2.INTER_CUBIC)
    orient = cv2.resize(rr.uniform(-math.pi, math.pi, size=(max(2, h//42), max(2, w//42))).astype(np.float32),
                        (w, h), interpolation=cv2.INTER_CUBIC)
    # Fine underfleece, with enough physical scale to survive 1080 -> phone downsampling.
    S = 2
    fine = Image.new('L', (w*S, h*S), 128)
    fd = ImageDraw.Draw(fine)
    inside_y, inside_x = np.where(solid > 0)
    if not len(inside_x):
        return Image.new('RGBA', (w, h))
    area = len(inside_x)
    for _ in range(max(1, area//11)):
        k = rng.randrange(area); x=float(inside_x[k]); y=float(inside_y[k])
        angle = float(orient[int(y), int(x)]) + rng.uniform(-1.4, 1.4)
        length = rng.uniform(4, 12); bend_angle = rng.uniform(-.7, .7)
        pts = [(S*(x+length*t*math.cos(angle+bend_angle*t)),
                S*(y+length*t*math.sin(angle+bend_angle*t))) for t in (0,.25,.5,.75,1)]
        fd.line(pts, fill=rng.choice([71,86,107,157,177,195]), width=rng.choice([1,2,2,3]))
    fine_a = np.asarray(fine.resize((w,h), Image.Resampling.LANCZOS), dtype=np.float32)-128
    # Larger wandering filaments occur in irregular bundles.
    bundles = Image.new('L', (w*S, h*S), 128)
    bd = ImageDraw.Draw(bundles)
    for _ in range(max(1, area//68)):
        k=rng.randrange(area); cx=float(inside_x[k]); cy=float(inside_y[k])
        angle=float(orient[int(cy),int(cx)]) + rng.uniform(-.6,.6)
        length=rng.uniform(12,29); curve=rng.uniform(-1.1,1.1)
        for _ in range(rng.randint(3,8)):
            x=cx+rng.uniform(-4,4); y=cy+rng.uniform(-4,4)
            phase=rng.uniform(-.4,.4); local_angle=angle+rng.uniform(-.17,.17)
            points=[]
            for t in (0,.125,.25,.375,.5,.625,.75,.875,1):
                theta=local_angle+curve*math.sin(t*math.pi+phase)
                points.append((S*(x+length*t*math.cos(theta)),S*(y+length*t*math.sin(theta))))
            # A tiny shade beside the filament gives it a rounded strand cross section.
            bd.line([(px+1.1,py+1.5) for px,py in points],fill=rng.randint(79,105),width=rng.choice([2,3,4]))
            bd.line(points,fill=rng.randint(173,214),width=rng.choice([1,2,2,3]))
    bundle_a=np.asarray(bundles.resize((w,h),Image.Resampling.LANCZOS),dtype=np.float32)-128
    texture=cloud*2.0+fine_a*.19+bundle_a*.24
    rgb=np.clip(np.float32([243,233,212])[None,None,:]+(shade+texture)[:,:,None],0,255)
    # A same-colour fleece halo and explicit flyaway fibers soften only the outer 1-5px.
    halo=np.uint8(cv2.GaussianBlur(alpha,(0,0),1.2)*.22)
    out=Image.fromarray(np.dstack([np.full((h,w,3),[240,231,213],np.uint8),halo]),'RGBA')
    out.alpha_composite(Image.fromarray(np.dstack([np.uint8(rgb),alpha]),'RGBA'))
    rim=(solid>0)&(distance<2.5)
    rim_y,rim_x=np.where(rim)
    hairs=Image.new('RGBA',(w*S,h*S)); hd=ImageDraw.Draw(hairs)
    for _ in range(max(1,len(rim_x)//2)):
        k=rng.randrange(len(rim_x)); x=float(rim_x[k]); y=float(rim_y[k])
        # Outward direction from the distance field keeps the fuzz around the silhouette.
        ix,iy=int(x),int(y)
        gx=float(distance[iy,min(w-1,ix+1)]-distance[iy,max(0,ix-1)])
        gy=float(distance[min(h-1,iy+1),ix]-distance[max(0,iy-1),ix])
        angle=math.atan2(-gy,-gx)+rng.uniform(-.9,.9)
        length=rng.uniform(1.8,5.5); turn=rng.uniform(-.45,.45)
        pts=[(S*x,S*y),(S*(x+length*.55*math.cos(angle+turn)),S*(y+length*.55*math.sin(angle+turn))),
             (S*(x+length*math.cos(angle)),S*(y+length*math.sin(angle)))]
        hd.line(pts,fill=rng.choice([(248,240,222,158),(238,228,205,139),(253,246,230,180)]),width=rng.choice([1,1,2]))
    out.alpha_composite(hairs.resize((w,h),Image.Resampling.LANCZOS))
    return out
