"""Shared still and directional camera contracts and anchored expression layout."""

ANGLES = {
    "side": "0 degree flat side elevation, level horizontal ground line, no visible top",
    "rpg_35": "35 degree downward RPG view, visible top and front, horizontal screen-parallel front edge",
    "rpg_40": "40 degree downward RPG view, visible top and front, horizontal screen-parallel front edge",
    "rpg_45": "45 degree downward RPG view, visible top and front, horizontal screen-parallel front edge",
    "rpg_55": "55 degree high RPG view, full top surface and narrow front visible",
    "isometric": "orthographic isometric projection on a 2:1 ground diamond footprint",
    "overhead": "90 degree straight-down view, clear top silhouette, no horizon",
    "portrait": "eye-level head and shoulders portrait, stable eye line, full hair and headwear in frame",
}
ORIENTATIONS = ("north", "east", "south", "west", "north-east", "north-west", "south-east", "south-west")


FLAT_FRONT = ("front-on 0-degree yaw, screen-parallel alignment, visible top from above, "
              "preserve the natural shape, keep straight front edges perfectly horizontal in frame")
FLAT_NEGATIVE = ("isometric, rotated furniture, angled side walls, visible side panels, 45-degree corner, "
                 "3 visible faces, diamond sidewalk plinth, ground platform, vanishing point")


STRAIGHT_FRONT = ("front-on 0-degree yaw, strictly two visible planes only, perfectly horizontal roof or top "
                  "and flat horizontal front face parallel to the bottom frame edge")


def front_alignment(subject):
    """Reserve two-plane framing for a rectilinear subject, never an incidental backdrop."""
    import re
    noun = re.search(r"\b(shophouse|shopfront|storefront|house|building|facade|cottage|warehouse|"
                     r"cabinet|shelf|shelves|bookcase|table|counter|desk|chest|crate|wardrobe|"
                     r"barrel|lamp|streetlamp|lamppost|well|tree|post|pole|pot|vase)s?\b", subject or "", re.I)
    if not noun or noun[1].lower() in {"barrel","lamp","streetlamp","lamppost","well","tree","post","pole","pot","vase"}:
        return FLAT_FRONT
    if re.search(r"\b(round|rounded|cylindrical|circular|curved|oval|conical|domed)\b", subject[:noun.start()], re.I):
        return FLAT_FRONT
    return STRAIGHT_FRONT


def clean_facade(text):
    import re
    cleaned = re.sub(r"(?i)\b(?:no|zero|without|avoid|not)\s+(?=[^,.;:]*?(?:angle|diagonal|side wall|side panel|isometric|diamond|plinth|yaw|corner))[^,.;:]*", "",text)
    return re.sub(r"(?i),?\s*left and right side walls completely invisible", "", cleaned).strip(" ,")


def flat_camera(lock):
    return ("rpg" in lock.lower() and "isometric projection" not in lock.lower()) or "0-degree yaw" in lock


def resolve(profile, request):
    angle = request.get("camera_angle") or request.get("cameraAngle") or "auto"
    facing = request.get("camera_orientation") or request.get("cameraOrientation")
    if angle not in ("auto", *ANGLES) or (facing and facing not in ORIENTATIONS):
        raise ValueError("Unknown camera angle or orientation")
    category = profile.get("assetCategory")
    if category in ("portrait", "ui_icon") and angle not in ("auto", "portrait"):
        raise ValueError("Use an isolated portrait or icon camera")
    lock = ANGLES.get(angle, profile.get("cameraLock", ""))
    if angle == profile.get("defaultCameraAngle") and profile.get("cameraLock"):
        lock = profile["cameraLock"]
    if facing:
        lock = (lock + ", facing " + facing).lstrip(", ")
    return lock


def negatives(profile, lock):
    """Drop incompatible projection bans when a user overrides the lens."""
    prompt = profile.get("negativePrompt") or ""
    if flat_camera(lock) and profile.get("assetCategory") in ("world_prop","item"):
        prompt += ", " + FLAT_NEGATIVE
    default = profile.get("cameraLock")
    if default and lock and not lock.startswith(default):
        omit = profile.get("cameraNegatives", ())
        return ", ".join(word for word in prompt.split(", ") if word not in omit)
    return prompt


def protect(prompt, profile, lock):
    prefix = profile.get("stylePrefix", "").strip()
    default = profile.get("cameraLock")
    if default:
        prefix = prefix.removeprefix(default).lstrip(" ,:")
    if lock:
        prompt = prompt.replace(lock, "").strip(" ,.")
    parts = [lock] if lock else []
    if prefix and prefix not in prompt:
        parts.append(prefix)
    positive = " ".join(parts + [prompt])
    if flat_camera(lock) and profile.get("assetCategory") in ("world_prop","item"):
        positive = clean_facade(positive)
        if "0-degree yaw" not in lock and STRAIGHT_FRONT in positive:
            # Give the yaw lock priority over generic RPG / isolated object tokens.
            positive = STRAIGHT_FRONT + ". " + positive.replace(STRAIGHT_FRONT, "").strip(" ,.")
        elif "0-degree yaw" not in positive:
            positive = front_alignment(prompt) + ". " + positive
    return positive


def expressions(items):
    if len(items) != 1:
        raise ValueError("Select one anchored portrait per expression strip")
    name, text = items[0]
    import re
    text = re.sub(r"(?i)\bcrown fully in frame","entire hairstyle inside frame",text)
    return [(f"{name}_{i}", f"{text}. Same character and camera, {eyes}, {mouth}.")
            for i,(eyes,mouth) in enumerate([
                ("eyes open","mouth closed"), ("eyes closed","mouth closed"),
                ("eyes open","speaking mouth open"), ("eyes closed","speaking mouth open")])]


PORTRAIT_REFERENCE_MODES = ("auto", "full_body", "bust")


def portrait_reference(sprite, mode="auto"):
    """Frame an upright anchor for image1, leaving the actual asset untouched."""
    if mode not in PORTRAIT_REFERENCE_MODES:
        raise ValueError("Choose auto, full_body or bust for portrait_reference")
    if mode == "bust":
        return sprite, None

    import numpy as np
    alpha = sprite.getchannel("A")
    # Ignore specks from the cutout, then include a small antialias margin.
    bounds = alpha.point(lambda a: 255 if a >= 64 else 0).getbbox()
    if not bounds:
        return sprite, None
    x, y, r, b = bounds
    w, h = r - x, b - y
    if min(w, h) < 8:
        return sprite, None
    ratio = h / w
    if mode == "auto":
        # Opaque rectangles tell us nothing about the subject inside them.
        mask = np.asarray(alpha.crop(bounds)) >= 64
        if mask.mean() > .95:
            return sprite, None
        if ratio < 1.55:
            # Short figures with a wide hat can be almost square. Look for
            # separated feet: two substantial runs with a gap near the centre.
            legs = mask[int(.80*h):]
            split = 0
            for row in legs:
                edges = np.flatnonzero(np.diff(np.r_[False, row, False]))
                runs = [(l, u) for l, u in edges.reshape(-1, 2) if u-l >= .06*w]
                for left, right in zip(runs, runs[1:]):
                    gap = right[0] - left[1]
                    if not .22*w < left[1] < right[0] < .78*w:
                        continue
                    # Wide hats reduce the apparent gap between the boots.
                    # Accept a narrow split only on an inset pair of feet.
                    inset = left[0] > .08*w and right[1] < .92*w
                    if gap >= .035*w or (inset and gap >= .012*w):
                        split += 1
                        break
            if ratio < .85 or split < len(legs) * .4:
                return sprite, None

    # Measure the run under the head rather than the whole silhouette. Raised
    # hands and flared capes form disconnected runs at the shoulder line.
    mask = np.asarray(alpha.crop(bounds)) >= 64
    row, col = np.nonzero(mask[:max(2,round(.18*h))])
    if not col.size:
        return sprite, None
    middle = int(np.median(col))
    spans = []
    for pixels in mask[:round(.61*h)]:
        edges = np.flatnonzero(np.diff(np.r_[False,pixels,False])).reshape(-1,2)
        spans.append(next(((l,u) for l,u in edges if l<=middle<u),(middle,middle)))
    widths = np.array([u-l for l,u in spans])
    head = widths[:max(2,round(h*.28))].max()
    if head == 0:
        return sprite,None
    step = max(1,round(.035*h))
    # A pronounced neck followed by a sustained widening marks shoulders.
    cut = round(h*.31)
    for i in range(max(step,round(h*.16)),round(h*.52)):
        neck = widths[i-step:i].mean()
        if head*.28 < neck < head*.86 and widths[i:i+step].mean() >= neck*1.17:
            cut = i + step*2
            break
    left = min(l for l,u in spans[:cut])
    right = max(u for l,u in spans[:cut])
    # Retain the hat even when the crown is split or asymmetrical.
    hat = np.flatnonzero(mask[:max(2,round(.15*h))].any(axis=0))
    if hat.size:
        left,right=min(left,hat.min()),max(right,hat.max()+1)
    margin=max(2,round(.012*w))
    box=tuple(map(int,(max(0,x+left-margin), max(0,y-margin), min(sprite.width,x+right+margin), y+cut)))
    # A wide crown can admit a sliver of a raised glove along the lower
    # edge. Keep the connected bust and any separate crown/hat details.
    from scipy.ndimage import label
    from PIL import Image
    crop = sprite.crop(box)
    a = np.array(crop.getchannel("A"))
    labels, count = label(a > 0, structure=np.ones((3,3)))
    if count > 1:
        lower = set(labels[-1]) - {0, np.bincount(labels.ravel())[1:].argmax()+1}
        lower.difference_update(np.unique(labels[:max(1,crop.height//2)]))
        if lower:
            a[np.isin(labels,list(lower))] = 0
            crop.putalpha(Image.fromarray(a))
    return crop, box


def _portrait_features(neutral, candidates, eye_y=None):
    """Find paired eye highlights and register generated face edits to the neutral.
    Match stationary context around the eyes and mouth, never the moving features.
    """
    import cv2
    import numpy as np
    from PIL import Image
    from studio_runtime.pixel_editor import srgb_to_oklab, oklab_to_srgb
    a = np.asarray(neutral)
    bounds = neutral.getchannel("A").getbbox()
    if not bounds:
        return None
    l, t, r, b = bounds
    span = min(r-l, b-t)
    if span < 96:
        return None
    yy, xx = np.indices(a.shape[:2])
    def bright(img):
        lo = img[:, :, :3].min(2)
        return (lo > 125) & (img[:, :, :3].max(2)-lo < 75) & (img[:, :, 3] > 230)
    mid = (l+r)/2
    ideal = eye_y if eye_y is not None else t+.33*(b-t)
    iris = bright(a) & (abs(xx-mid)<.255*span) & (abs(yy-ideal)<.13*span)
    radius = max(2,round(span*.022))
    mask = cv2.dilate(iris.astype(np.uint8),np.ones((2*radius+1,)*2,np.uint8))
    _,labels,stats,centers = cv2.connectedComponentsWithStats(mask)
    # Large noisy textures can produce many tiny highlights. Skip the
    # detector when the candidate set would be ambiguous or unbounded.
    if len(stats)>128:
        return None
    spots = []
    for n, (x,y) in enumerate(centers[1:],1):
        if max(stats[n,2:4]) > .18*span:
            continue
        count = int(iris[labels==n].sum())
        if count>=max(3,span*span*.00012):
            spots.append((float(x),float(y),count))
    pairs = []
    for x,y,c in spots:
        for u,v,k in spots:
            d = u-x
            if .115*span < d < .275*span and abs(y-v)<.15*d and min(c,k)>.18*max(c,k):
                score = min(c,k)/(1+(abs(y-v)+abs((y+v)/2-ideal)+abs((x+u)/2-mid)*.3)/d)
                pairs.append((score,round((x+u)/2),round((y+v)/2),round(d)))
    if not pairs:
        return None
    _, x, y, d = max(pairs)
    if eye_y is not None:
        y = int(eye_y)
    radius = round(1.4*d)
    if min(x,y,a.shape[1]-x) < radius or y+2*d >= a.shape[0]:
        return None
    u, v = (xx-x)/d, (yy-y)/d
    def feather(cx,cy,rx,ry):
        return np.clip((1-((u-cx)/rx)**2-((v-cy)/ry)**2)*2.8,0,1)
    lids = np.maximum(feather(-.5,0,.43,.33),feather(.5,0,.40,.33))
    lips = feather(.03,.95,.65,.36)
    roi = np.s_[y-radius:y+2*d,x-radius:x+radius]
    context = ((abs(v)>.36)|(abs(u)>.97)) & ((abs(v-.94)>.39)|(abs(u)>.70))
    tmpl = cv2.cvtColor(a[roi],cv2.COLOR_RGBA2GRAY)
    core = context[roi].astype(np.uint8)
    if tmpl[core>0].std()<8:
        return None
    lab = srgb_to_oklab(a[:,:,:3])
    choices = []
    for i,im in enumerate(candidates,1):
        img = np.asarray(im.convert("RGBA"))
        gray = cv2.cvtColor(img,cv2.COLOR_RGBA2GRAY)
        best = (0.,)
        for scale in np.linspace(.64,1.44,33)*min(im.size)/min(neutral.size):
            wh = round(tmpl.shape[1]*scale),round(tmpl.shape[0]*scale)
            if wh[0]>=im.width or wh[1]>=im.height:
                continue
            result = cv2.matchTemplate(gray,cv2.resize(tmpl,wh),cv2.TM_CCOEFF_NORMED,
                                       mask=cv2.resize(core,wh,interpolation=cv2.INTER_NEAREST))
            result[~np.isfinite(result)]=-1
            _,match,_,(dx,dy)=cv2.minMaxLoc(result)
            if best[0]<match<=1.001:
                best=(match,float(scale),dx+radius*scale,dy+radius*scale)
        if best[0]<.57:
            continue
        match,scale,cx,cy=best
        src=np.asarray(im.transform(neutral.size,Image.Transform.AFFINE,
                       (scale,0,cx-x*scale,0,scale,cy-y*scale),Image.Resampling.BICUBIC))
        valid=(a[:,:,3]>225)&(src[:,:,3]>225)
        skin=valid & (abs(u)<.83) & (v>.35) & (v<.58)
        if not skin.any() or not valid[(lids+lips)>.5].all():
            continue
        delta=srgb_to_oklab(src[:,:,:3])-lab
        bias=np.median(delta[skin],axis=0)
        delta-=bias
        delta[:,:,1:]=np.clip(delta[:,:,1:],-.04,.04)
        blink_score=1-bright(src)[lids>.4].sum()/max(1,iris[lids>.4].sum())
        depth=np.maximum(0,-delta[:,:,0])
        talk_score=float(np.mean(depth[lips>.55]))
        choices.append((float(blink_score),talk_score,delta,dict(donor=i,alignment=match,
                       skin_delta_oklab=float(np.linalg.norm(bias)))))
    if not choices:
        raise ValueError("Portrait alignment failed. Review the expression candidates before retrying.")
    blink=max(choices,key=lambda c:c[0])
    talk=max(choices,key=lambda c:c[1])
    out=[neutral]
    checks=[dict(cell=0,eye_y=y,reference=True,eye_spacing=d)]
    for i in range(1,4):
        change=np.zeros_like(lab)
        notes=[]
        flags=[]
        for include,source,region,weak in ((i!=2,blink,lids,blink[0]<.55),(i!=1,talk,lips,talk[1]<.022)):
            if not include:
                continue
            notes.append(source[3])
            if weak:
                flags.append("weak_expression")
            if source[3]["skin_delta_oklab"]>.065:
                flags.append("colour_drift")
            change+=source[2]*region[:,:,None]
        edited=a.copy()
        area=np.any(change!=0,axis=2)&(a[:,:,3]>225)
        edited[area,:3]=np.rint(oklab_to_srgb(lab[area]+change[area])).clip(0,255)
        out.append(Image.fromarray(edited))
        checks.append(dict(cell=i,eye_y=y,donor=notes[0]["donor"],regions=notes,flags=sorted(set(flags))))
    return out, checks


def lock_expressions(cells, eyes=None, *, candidates=None):
    """Use the neutral as the canvas. Only inner eyelids and lips may change."""
    import numpy as np
    from PIL import Image
    from studio_runtime.pixel_editor import srgb_to_oklab, oklab_to_srgb
    if len(cells)!=4 or len({im.size for im in cells})!=1:
        raise ValueError("Expected four equal-size busts")
    neutral=cells[0].convert("RGBA")
    if eyes is not None and len(eyes)!=4:
        raise ValueError("Expected four eye rows")
    features = _portrait_features(neutral,candidates or cells[1:],eyes[0] if eyes else None)
    if features is not None:
        return features
    base=np.asarray(neutral)
    lab=srgb_to_oklab(base[:,:,:3])
    rows,cols=np.indices(base.shape[:2])
    def locate(im,index):
        box=im.getchannel("A").getbbox()
        if not box:
            raise ValueError("Empty portrait")
        l,t,r,b=box
        y=eyes[index] if eyes else round(t+.39*(b-t))
        if not t<y<b:
            raise ValueError("Eye rows must be within each bust")
        x=(l+r)/2
        scale=min(r-l,b-t)
        a=np.asarray(im)
        # Refine the horizontal centre and width from the cheek band.
        rgb=a[:,:,:3].astype(float)
        cheek=(abs(rows-y-.048*scale)<.044*scale)&(abs(cols-x)<.24*scale)&(a[:,:,3]>200)
        warm=cheek & (rgb[:,:,0]>rgb[:,:,2]*1.17) & (rgb[:,:,0]>74)
        if warm.sum()>.004*scale**2:
            lo,hi=np.percentile(cols[warm],[6,94])
            if hi-lo>.13*scale:
                x=(lo+hi)/2
                scale=min(scale,(hi-lo)/.31)
        return x,y,scale
    x,y,s=locate(neutral,0)
    ux,uy=(cols-x)/s,(rows-y)/s
    def oval(cx,cy,rx,ry):
        return np.clip((1-((ux-cx)/rx)**2-((uy-cy)/ry)**2)*2.7,0,1)
    blink=np.maximum(oval(-.078,0,.081,.048),oval(.078,0,.081,.048))
    talk=oval(0,.148,.103,.057)
    out=[neutral]
    checks=[dict(cell=0,eye_y=int(y),reference=True)]
    for i,im in enumerate(cells[1:],1):
        cx,cy,cs=locate(im,i)
        ratio=cs/s
        aligned=im.transform(neutral.size,Image.Transform.AFFINE,
            (ratio,0,cx-x*ratio,0,ratio,cy-y*ratio),Image.Resampling.BICUBIC)
        a=np.asarray(aligned)
        valid=(base[:,:,3]>225)&(a[:,:,3]>225)
        delta=srgb_to_oklab(a[:,:,:3])-lab
        cheeks=valid & (abs(ux)<.13) & (uy>.055) & (uy<.095)
        bias=np.median(delta[cheeks],axis=0) if cheeks.any() else np.zeros(3)
        mask=(blink if i==1 else talk if i==2 else np.maximum(blink,talk))*valid
        change=delta-bias
        change[:,:,1:]=np.clip(change[:,:,1:],-.042,.042)
        # Keep the neutral skin and all outer pixels byte-identical.
        blended=base.copy()
        area=mask>0
        blended[area,:3]=np.rint(oklab_to_srgb(lab[area]+change[area]*mask[area,None])).clip(0,255)
        out.append(Image.fromarray(blended))
        flags=[]
        if abs(cy-y)>.065*s or abs(cx-x)>.07*s or abs(ratio-1)>.15:
            flags.append("face_alignment_review")
        if np.linalg.norm(bias)>.065:
            flags.append("colour_drift")
        if not area.any() or np.abs(change[area,0]).mean()<.012:
            flags.append("weak_expression")
        checks.append(dict(cell=i,eye_y=int(y),source_eye_y=int(cy),scale=float(ratio),
                           skin_delta_oklab=float(np.linalg.norm(bias)),flags=flags))
    return out,checks


def register_strip(cells, eyes=None):
    """Keep one scale and align eye rows. Default to estimated landmarks from bust bounds."""
    if len(cells) != 4 or len({c.tobytes() for c in cells}) < 4:
        raise ValueError("Four distinct expressions required")
    boxes = [im.getchannel("A").getbbox() for im in cells]
    if not all(boxes):
        raise ValueError("Empty portrait")
    eyes = eyes or [round(t+.39*(b-t)) for _,t,_,b in boxes]
    if len(eyes) != 4 or any(not t < y < b for y,(_,t,_,b) in zip(eyes, boxes)):
        raise ValueError("Eye rows must be within each bust")
    scale = min(min(96/(r-l),56/(y-t),88/(b-y)) for y,(l,t,r,b) in zip(eyes,boxes))
    from PIL import Image
    out = Image.new("RGBA",(400,148))
    for i,(cell,box,y) in enumerate(zip(cells,boxes,eyes)):
        l,t,r,b = box
        img = cell.crop(box).resize((max(1,round((r-l)*scale)),max(1,round((b-t)*scale))),Image.Resampling.LANCZOS)
        out.alpha_composite(img,(100*i+(100-img.width)//2,58-round((y-t)*scale)))
    return out


def finish_strip(records, folder, eyes=None):
    if len(records) != 4 or not all(r.get("cutout_png") for r in records):
        raise ValueError("Portrait strip needs four complete cutouts")
    from PIL import Image
    cells = []
    # Parallel cutouts can finish out of order. The numbered brief determines the cell.
    for rec in sorted(records, key=lambda item: item["name"]):
        with Image.open(rec["cutout_png"]) as im:
            cells.append(im.convert("RGBA"))
    if min(cells[0].size)<64:
        # Tiny legacy cells have too few pixels for stable facial regions.
        locked=cells
        checks=[dict(cell=i,flags=["insufficient_face_resolution"]) for i in range(4)]
        strip=register_strip(locked,eyes)
    else:
        # Use the original edit renders when available: silhouette fitting
        # independently rescales each candidate, losing the shared camera.
        from pathlib import Path
        candidates=[]
        for rec in sorted(records,key=lambda item:item["name"])[1:]:
            raw=Path(rec.get("raw_png") or "").resolve()
            if raw.parent != Path(folder).resolve() or not raw.is_file():
                candidates=[]
                break
            with Image.open(raw) as source:
                candidates.append(source.convert("RGBA"))
        locked,checks=lock_expressions(cells,eyes,candidates=candidates)
        if any("face_alignment_review" in check.get("flags", []) for check in checks):
            raise ValueError("Expression alignment needs a new candidate or corrected portrait eye rows")
        strip = register_strip(locked, [checks[0]["eye_y"]]*4)
    for i,rec in enumerate(sorted(records,key=lambda item:item["name"])):
        rec["expression_review"]=checks[i]
        if i:
            locked[i].save(rec["cutout_png"])
    seed = int(records[0].get("seed") or 0)
    dest = folder / f"portrait_expressions_style_auto_s{seed}_rgba_400.png"
    strip.save(dest)
    records.append(dict(name="portrait_expressions", status="generated", cutout_png=str(dest),
                        raw_png=str(dest), seed=seed, cell_size=[100,148],
                        eye_line=58, registration="manual" if eyes else "estimated",
                        human_review_required=True, gen_s=0, cutout_s=0, total_s=0))
