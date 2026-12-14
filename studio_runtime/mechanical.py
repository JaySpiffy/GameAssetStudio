"""Isometric support planes for depth conditioning and silhouette review."""
import math
import re

import numpy as np
from PIL import Image
from scipy import ndimage


def machine_hint(*parts):
    text = " ".join(str(p or "") for p in parts).lower().replace("_", " ")
    return bool(re.search(r"\b(?:spiders?|arachnids?|mechs?|mechanical|mecha|walkers?|"
                          r"quadrupeds?|chassis|drones?|boilers?|multi[- ]?legged|hexapods?)\b", text))


def _runs(row):
    return np.flatnonzero(np.diff(np.r_[False, row, False])).reshape(-1, 2)


def pads(im):
    """Find three visible terminal pads. Do not invent a visible far pad behind the hull."""
    mask = im.convert("RGBA").getchannel("A").point(lambda n: 255 if n >= 128 else 0)
    if not mask.getbbox():
        return []
    l, t, r, b = mask.getbbox()
    w, h = r-l, b-t
    if w < .84*h or min(w, h) < 24:
        return []
    m = np.asarray(mask)[t:b, l:r] > 0
    for split in range(int(.44*h), int(.66*h)):
        spans = [(x, y) for x, y in _runs(m[split]) if y-x >= .033*w]
        if len(spans) != 3:
            continue
        labels, _ = ndimage.label(m[split:], np.ones((3, 3)))
        ids = [labels[0, (x+y)//2] for x,y in spans]
        if len(set(ids)) != 3:
            continue
        found = []
        for label in ids:
            yy, xx = np.nonzero(labels == label)
            bottom = yy.max()
            toe = xx[yy >= bottom - int(.09*h)]
            if np.ptp(toe) < .09*w or bottom < .08*h:
                break
            found.append((int(l+np.median(toe)), int(t+split+bottom)))
        if len(found) == 3:
            left, front, right = found
            if (front[1]-max(left[1], right[1]) > .12*h and
                    abs(left[1]-right[1]) < .2*h and right[0]-left[0] > .5*w):
                return found
    return []


def pose(anchor, feet, action, phase, facing):
    """Condition on a rigid hull and three independently planted terminal links.

    The occluded fourth support shares the near support's diagonal phase.
    Interpolate along the struts only. Each pad translates as one rigid part.
    """
    l,t,r,b = anchor.getchannel("A").point(lambda n: 255 if n >= 128 else 0).getbbox()
    w,h = r-l,b-t
    y,x = np.indices((anchor.height, anchor.width), dtype=np.float32)
    west = -1 if facing in ("w","nw","sw","left") else 1
    north = -1 if facing in ("n","nw","ne") else 1
    angle = phase*math.tau
    walk = action in ("walk","run")
    drive = np.interp(phase, [0,.33,.67,1], [0,-.055,.075,0]) if not walk else 0
    dx = west*w*drive
    dy = h*(.03*math.sin(2*angle) if walk else .55*drive)
    # Delimit limbs in the clear spaces between them, below the shoulder joints.
    # The shoulder seam travels with the chassis. A fixed x split would cut
    # across a moving hull, stepping the status light or tearing its edge.
    step = np.clip(((y-t-dy)/h-.42)/.20, 0, 1)
    side = abs(x-((l+r)*.5 + dx*(1-step))) > w*(.265-.091*step)
    weights = np.zeros_like(x)
    for i, (px,py) in enumerate(feet):
        region = ~side if i==1 else side & ((x < feet[1][0]) if i==0 else (x >= feet[1][0]))
        hinge = t+dy+h*(.56 if i==1 else .32)
        weights[region] = np.clip((y[region]-hinge)/max(1,py-h*.17-hinge),0,1)
    pair = np.where(side, 1., -1.)
    stride = (.071 if action=="run" else .053)*w*math.cos(angle)*pair if walk else 0
    lift = h*.083*np.maximum(0, pair*math.sin(angle)) if walk else 0
    sx = x - dx*(1-weights) - weights*west*stride
    sy = y - dy*(1-weights) - weights*(north*stride*.5-lift)
    # Premultiplied sampling preserves hard metal edges in the reference plate.
    src = np.asarray(anchor.convert("RGBa"))
    data = np.stack([ndimage.map_coordinates(channel,[sy,sx],order=1)
                     for channel in np.moveaxis(src,2,0)], axis=2)
    # Moving an outboard strut must not sample the underside of the hull
    # a second time. Reject cross-layer samples below its shoulder.
    crossed = side & (sy>t+.42*h) & (abs(sx-(l+r)*.5)<.25*w)
    data[crossed] = 0
    return Image.fromarray(data, "RGBa").convert("RGBA")


def relief(im):
    solid = np.asarray(im.getchannel("A")) >= 128
    tone = ndimage.gaussian_filter(np.asarray(im.convert("L"), dtype=float), 1.2)
    z = np.minimum(ndimage.distance_transform_edt(solid), 25)
    return Image.fromarray(np.where(solid, 95+.34*tone+2*z, 0).astype("uint8")).convert("RGB")


def register(cell, plate, corrections=None):
    """Undo per-cell cutout centering using measured pad locations, never individual leg warps."""
    actual, wanted = pads(cell), pads(plate)
    if not actual or not wanted:
        return None
    dx, dy = np.rint(np.median(np.subtract(wanted, actual), axis=0)).astype(int)
    if max(abs(dx), abs(dy)) > .15*cell.width:
        return None
    l,t,r,b = cell.getchannel("A").getbbox()
    if l+dx<0 or r+dx>cell.width or t+dy<0 or b+dy>cell.height:
        return None
    result = Image.new("RGBA",cell.size)
    result.paste(cell,(int(dx),int(dy)))
    # Preserve a small, saturated status light on otherwise neutral metal.
    # Restrict corrections to matching opaque regions and sparse colour accents.
    ref = np.array(plate)
    out = np.array(result)
    def accents(p):
        return (np.ptp(p[:,:,:3], axis=2)>115) & (p[:,:,3]>230)
    lights = accents(ref)
    if 8 < lights.sum() < .02*(ref[:,:,3]>128).sum():
        solid = (ref[:,:,3]>230) & (out[:,:,3]>230)
        if solid.sum() > .85*(ref[:,:,3]>230).sum():
            repair = ndimage.binary_dilation(lights | accents(out), iterations=max(2,cell.width//100)) & solid
            out[repair,:3] = ref[repair,:3]
    # Reject small model-added protrusions outside the articulated plate.
    # Keep antialiased contours and leave major discrepancies visible to QA.
    solid_ref = ref[:,:,3] >= 128
    outside = ndimage.distance_transform_edt(~solid_ref) > max(2,cell.width*.008)
    if (outside & (out[:,:,3]>=128)).sum() < .02*solid_ref.sum():
        out[outside] = 0
    elif ((solid_ref & (out[:,:,3]>=128)).sum() >= .975*solid_ref.sum()
          and (out[:,:,3]>=128).sum() < 1.18*solid_ref.sum()):
        # A nearly complete match with an extra limb. Clip only the protruding
        # component back to the approved guide edge, retaining normal edges.
        extra = outside & (out[:,:,3]>=128)
        zone = ndimage.binary_dilation(extra,iterations=max(4,cell.width//60))
        edge = zone & ~ndimage.binary_erosion(solid_ref,iterations=2)
        out[edge] = ref[edge]
        out[outside] = 0
        if corrections is not None:
            corrections["removedOutsidePixels"] = int(extra.sum())
    return Image.fromarray(out)


def findings(ref, frames, action=""):
    """Suspect geometry only. A detached foot does not count as a supporting strut."""
    def normalized(im):
        alpha = im.convert("RGBA").getchannel("A").point(lambda v: 255 if v>=128 else 0)
        return np.asarray(alpha.crop(alpha.getbbox()).resize((160, 128)))>127
    base = normalized(ref)
    tripod = pads(ref)
    for i, frame in enumerate(frames):
        fg = normalized(frame)
        visible = pads(frame) if tripod else []
        if visible and action in ("walk", "run", "walk_cycle", "attack", "ram"):
            n = max(1,len(frames) - int(action in ("attack","ram")))
            # Compare walking feet to the expected pose, not a standing silhouette.
            from studio_runtime.sprite_keys import fit
            anchor = fit(ref,(192,192))
            guide = pose(anchor, pads(anchor), "attack" if action=="ram" else action, i/n, "e")
            outside = ndimage.distance_transform_edt(~normalized(guide))>10
        else:
            outside = ndimage.distance_transform_edt(~base)>10
        blobs, _ = ndimage.label(fg & outside)
        if np.bincount(blobs.ravel())[1:].max(initial=0)>max(42,base.sum()*.012):
            yield i, "unexpected_appendage", "New silhouette beyond the mechanical contour. Inspect for an invented arm or hand."
        if tripod and not visible:
            connected, _ = ndimage.label(fg,np.ones((3,3)))
            main = np.bincount(connected.ravel())[1:].argmax()+1 if fg.any() else -1
            for name, x0,x1, y0,y1 in (("left",0,48,54,77),("middle",56,104,78,111),("right",112,160,54,77)):
                leg = connected[y0:y1,x0:x1]==main
                if not (leg.sum(1)>=3).all():
                    yield i, "missing_support", f"Check {name} support. No continuous connection to the chassis."
