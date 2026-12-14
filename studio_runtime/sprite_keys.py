"""Anchor-fitted motion guides and discrete Qwen sprite edits. No model downloads."""
from pathlib import Path
import json
import math
import time
import uuid

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from studio_runtime import animation_rig, pack_spritesheet, mechanical

ACTIONS = {
    "idle": ("relaxed stance", "inhale", "chest raised", "exhale"),
    "walk": ("left foot forward, right foot back", "pass, right knee up", "right foot forward, left foot back", "pass, left knee up"),
    "run": ("long left stride", "drive right knee high", "long right stride", "drive left knee high"),
    "jump": ("ready", "deep crouch", "airborne at apex, legs tucked", "descend, feet extended"),
    "land": ("feet down above floor", "touchdown", "deep impact crouch", "rise back to stance"),
    "crouch": ("upright", "knees bend", "low squat, heels grounded", "hold the low crouch"),
    "dash": ("low ready", "lean in", "burst forward with trailing leg stretched back", "brake low"),
    "punch": ("ready", "draw glove back", "extend closed fist horizontally into clear air", "retract and recover"),
    "kick": ("ready", "raise front knee", "extend front boot forward, rear foot planted", "lower foot and recover"),
    "slash": ("ready", "wind up overhead", "broad descending arc", "finish low across the body"),
    "thrust": ("ready", "draw back at shoulder level", "straight forward lunge along one line", "withdraw to ready"),
    "cast": ("calm focus", "gather energy between palms", "release forward with open hand", "relax fingers"),
    "block": ("ready", "raise guard", "brace and absorb", "hold guard"),
    "interact": ("ready", "reach forward", "close grip and pull back", "release and relax"),
    "death": ("flinch upright", "knees buckle, body sinks", "collapse sideways to floor", "fully prone and motionless, flat on floor"),
}
# Accepted legacy requests keep their original clip names and distinct motion intent.
LEGACY = {
    "hurt": ("ready", "flinch at impact", "recoil backwards", "regain balance"),
    "ram": ("brace all supports", "draw chassis back", "drive chassis forward", "settle on supports"),
    "tap": ("rest", "lift briefly", "short gentle touch", "release"),
}
ALIASES = {"walk_cycle":"walk", "attack":"punch", "strike":"punch", "ko":"death"}
PLANTED = {"idle","punch","kick","slash","thrust","cast","block","crouch","hurt","interact","tap","ram"}
LATERAL = {"e","east","right","w","west","left"}
WALKERS = {"quadruped", "multi_legged", "mechanical", "walker", "mechanical_walker"}


def beats(action, count, pose_beats=None):
    action = ALIASES.get(action, action)
    if count not in (4,5,6) or action not in ACTIONS and action not in LEGACY:
        raise ValueError("Choose a supported keyframe action with 4–6 poses.")
    if pose_beats is not None:
        if not isinstance(pose_beats,list) or len(pose_beats)!=count or any(
                not isinstance(b,str) or not 1<=len(b.strip())<=240 for b in pose_beats):
            raise ValueError("pose_beats requires 4–6 nonempty strings matching the frame count, up to 240 characters each.")
        return [b.strip() for b in pose_beats]
    names = list(ACTIONS.get(action) or LEGACY[action])
    if action=="death":
        if count>=5:
            names.insert(2,"drop to the knees")
        if count==6:
            names.insert(4,"settle against the ground")
        return names
    if action in ("walk", "run"):
        if count == 5:
            raise ValueError("A balanced stride needs 4 or 6 frames.")
        if count == 6:
            names.insert(1, "weight over left foot")
            names.insert(4, "weight over right foot")
    else:
        if count >= 5:
            names.insert(3, "follow through")
        if count == 6:
            names.insert(2, "commit to movement")
    return names


def fit(source, size, anchor="bottom-center", factor=1., pixel=False):
    """Match prepare_anim_frame's crop, fit, and foot row before compositing."""
    rgba = source.convert("RGBA")
    box = rgba.getchannel("A").getbbox()
    if not box:
        raise ValueError("Empty character anchor")
    cut = rgba.crop(box)
    w, h = size
    scale = factor * min(int(.8*w)/cut.width, int(.8*h)/cut.height)
    cut = cut.resize((round(scale*cut.width), round(scale*cut.height)),
                     Image.Resampling.NEAREST if pixel else Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", size)
    y = h-int(.1*h)-cut.height if anchor == "bottom-center" else (h-cut.height)//2
    canvas.paste(cut, ((w-cut.width)//2, max(y, 0)))
    return canvas


def planted_walker_guide(anchor, bounds, dx, dy, phase):
    """Preserve load-bearing contours for a braced action, including rigid overhangs.

    This is conditioning only. No pixels from this projection go into an output cell.
    """
    from scipy.ndimage import distance_transform_edt, gaussian_filter, label
    l,t,r,b = bounds
    h,w = b-t,r-l
    mask = np.asarray(anchor.getchannel("A")) >= 128
    # A plain distance field erases bands and joints on a wide torso. Retain
    # shallow surface relief in the guide; avoid a second, competing silhouette.
    tone = gaussian_filter(np.asarray(anchor.convert("L"), dtype=float), 1.15)
    depth = np.minimum(distance_transform_edt(mask)*3,85)+80+tone*.38
    depth = np.clip(depth,1,255).astype(np.uint8)*mask
    cut = round(.68*h)
    part,n = label(mask[t+cut:b,l:r], structure=np.ones((3,3)))
    # Find the feet from the lower connected components. Detached projections
    # ending above the ground stay rigidly attached to the body.
    if n > 32 or n == 0 or cut>=h-3:
        return None
    clusters = np.arange(1,n+1)
    ends = np.zeros(n+1,dtype=int)
    yy,xx = np.nonzero(part)
    np.maximum.at(ends,part[yy,xx],yy+1)
    right = np.zeros(n+1,dtype=int)
    np.maximum.at(right,part[yy,xx],xx+1)
    overhang = (right[1:]>.95*w) & (ends[1:] < .88*(h-cut))
    feet = clusters[(ends[1:]>=.68*(h-cut)) & ~overhang]
    if len(feet)<2:
        return None
    result = np.zeros_like(depth)
    dx = int(np.clip(dx, -l, anchor.width-r))
    dy = int(np.clip(dy,-t,h-cut-2))
    plate = depth[t:b,l:r].copy()
    moving = np.isin(part,feet)
    plate[cut:][moving] = 0
    rows,cols = np.nonzero(plate)
    dy = min(dy,b-t-1-int(rows.max()))
    result[t+rows+dy,l+cols+dx] = plate[rows,cols]
    # Inverse sample each leg group about its own painted toe line. The knee
    # bends out under load; the skid and boiler share one rigid translation.
    for idx in feet:
        _,xs = np.where(part==idx)
        height = ends[idx]
        side = -1 if xs.mean()<.46*w else 1
        for dest in range(dy,height):
            u=(dest-dy)/max(1,height-dy-1)
            src = round(u*(height-1))
            shift = round(dx*(1-u) + side*.035*w*math.sin(math.pi*u)*math.sin(math.pi*phase))
            loc = np.flatnonzero(part[src]==idx)+l
            to = np.clip(loc+shift,0,anchor.width-1)
            row = result[t+cut+dest]
            row[to] = np.maximum(row[to],depth[t+cut+src,loc])
    return Image.fromarray(result).convert("RGB")


def depth(anchor, action, phase, walker, facing="e", neutral=False):
    """Project the rig into the visible rectangle. Depth values encode near/far limbs."""
    from scipy.ndimage import distance_transform_edt
    a = anchor.getchannel("A").point(lambda n: 255 if n >= 128 else 0)
    if not a.getbbox():
        raise ValueError("The animation anchor has no solid subject")
    flip = facing in ("w", "west", "left", "nw", "sw")
    if flip:
        a = ImageOps.mirror(a)
    l, t, r, b = a.getbbox()
    w, h = r-l, b-t
    mid = (l+r)/2
    action = ALIASES.get(action, action)
    move = action
    if move=="death" and phase>0:
        # Use the real silhouette as a depth proxy, rotating into a horizontal rest.
        from PIL import ImageOps as ops
        cropped = a.crop((l,t,r,b))
        collapse = float(np.interp(phase,[0,.33,.67,1],[0,.24,.76,1]))
        drop = float(np.interp(phase,[0,.33,.67,1],[1,.65,.83,1]))
        if walker:
            pose = cropped.resize((w,max(1,round(h*(1-.63*phase)))))
        else:
            pose = cropped.resize((w,max(1,round(h*drop)))).rotate(-90*collapse,expand=True)
        pose.thumbnail((a.width-8,b))
        floor = Image.new("L",a.size)
        floor.paste(pose,((a.width-pose.width)//2,b-pose.height))
        g = np.minimum(distance_transform_edt(np.asarray(floor)>0)*4+105,245)*(np.asarray(floor)>0)
        guide = Image.fromarray(g.astype(np.uint8)).convert("RGB")
        return ops.mirror(guide) if flip else guide
    if move in ("punch","kick","slash","thrust","cast","block","interact","tap","ram","dash"):
        action = "attack"
    walking = action in ("walk", "run")
    theta = phase * math.tau
    stride = math.cos(theta) if walking else 0.
    pulse = math.sin(math.pi*phase)
    if action == "attack":
        drive = np.interp(phase, [0,.32,.65,1], [0,-.4,1,.06])
    elif action == "hurt":
        drive = -pulse
    else:
        drive = 0.
    lift = {"jump":np.interp(phase,[0,.32,.67,1],[0,0,.19,.07]),
            "land":max(0,.13-.45*phase)}.get(action,0.)
    bend = {"jump":.24 if phase <= .4 else .08, "land":.27, "hurt":.16,
            "idle":.025, "attack":.10}.get(action,.055)
    drop = bend*(abs(math.sin(theta)) if walking else pulse)
    if action == "jump" and phase<=.4:
        drop = .24*phase/.4
    if move=="crouch":
        drop = .36*min(1,phase*1.6)
    if move=="dash":
        drive *= 1.3
    dx = int(drive*min(.14*h, .085*anchor.width)) if walker else int(drive*h*.11)
    dy = round((drop-lift)*h)
    feet = mechanical.pads(anchor)
    if feet and action in ("walk","run","attack"):
        return mechanical.relief(mechanical.pose(anchor, feet, action, phase, facing))
    walker = walker or bool(feet)
    if walker and action=="attack":
        source = ImageOps.mirror(anchor) if flip else anchor
        guide = planted_walker_guide(source, (l,t,r,b), 0 if neutral else dx,
                                     0 if neutral else dy, 0 if neutral else phase)
        if guide is not None:
            return ImageOps.mirror(guide) if flip else guide
    mask = a.copy()
    if neutral:
        pass
    elif walker:
        rig = animation_rig.BUILTIN_RIGS["quadruped_standard"]
        pose = animation_rig.evaluate_rig_pose(rig, action if walking else "idle", phase)
        mask = Image.new("L", a.size)
        # Keep the actual tank, head and appendage outline above the leg hinges.
        hinge = round(.68*h)
        mask.paste(a.crop((l,t,r,t+hinge)), (l+dx,t+dy))
        draw = ImageDraw.Draw(mask)
        for leg in ("hind_far_leg","front_far_leg","hind_near_leg","front_near_leg"):
            bone = pose[leg]
            x = l+w*min(.83,max(.15,(bone["rest_x"]-.5)*1.54+.45))
            ang = math.radians(bone["local_angle_deg"]) if walking else 0.
            up = max(0,math.sin(theta)*(1 if leg in ("front_near_leg","hind_far_leg") else -1)) if walking else 0
            toe = x+math.sin(ang)*h*.45+(.4*dx if walking else 0)
            z = 215 if "far" in leg else 255
            y = b-1-int((lift+.11*up)*h)
            knee = (round((x+dx+toe)/2+(.058 if "front" in leg else -.058)*w), round((t+hinge+dy+y)/2))
            draw.line([(round(x)+dx,t+hinge+dy-3),knee,(round(toe),y)], fill=z, width=max(3,round(.077*h)), joint="curve")
            draw.line([(toe-.05*w,y-2),(toe+.055*w,y-2)],fill=z,width=4)
    else:
        mask = Image.new("L", a.size)
        draw = ImageDraw.Draw(mask)
        floor = b-1-round(lift*h)
        axial = walking and facing in ("n", "s", "north", "south")
        hip_y = t+int(.59*h)+dy
        for side in (-1,1):
            spread = (.27 if action=="run" else .205)*stride*side if walking else side*.055
            up = max(0,math.sin(theta)*side)*.14 if walking else 0.
            if axial:
                spread = .068 * side
                up = .09 * max(0, side * math.cos(theta))
            foot = mid+spread*h
            knee_x = mid+(.5*spread+up+.38*drop)*h+dx*.5
            if axial:
                knee_x = mid + spread*h + dx*.5
            if move=="kick" and side==1:
                reach = max(0,drive)
                toe = min(a.width-6,mid+h*(.07+.51*reach))
                knee = (mid+h*(.08+.24*max(pulse,0)),hip_y-h*.14*pulse)
                draw.line([(mid+dx,hip_y),knee,(toe,floor-.49*h*reach)],fill=255,width=round(.10*h),joint="curve")
                continue
            draw.line([(mid+dx+side*.036*h,hip_y),(knee_x,(hip_y+floor)/2-up*h*.5),
                       (foot,floor-up*h)],fill=210 if side<0 else 255,width=max(2,round(.088*h)),joint="curve")
            if axial:
                draw.ellipse((foot-.05*h, floor-up*h-.05*h, foot+.05*h, floor-up*h), fill=255)
                continue
            draw.line([(foot-.04*h,floor-up*h-.022*h),(foot+.086*h,floor-up*h-.022*h)],fill=255,width=max(2,round(.045*h)))
        upper = a.crop((l,t,r,t+round((.77 if axial else .66)*h)))
        mask.paste(upper,(l+dx,t+dy),upper)
        arm = .315*max(0,drive) if action=="attack" else -.24*stride
        if (walking and not axial) or action=="attack":
            for side in (-1,1):
                reach = arm*side if walking else (arm if side==1 else -.10*drive)
                x0, y0 = mid+dx+side*.064*h,t+dy+.265*h
                x1,y1 = x0+reach*h,y0+(.31-.64*abs(reach))*h
                if side==1 and action=="attack":
                    extension = max(0,drive)
                    if move=="kick":
                        x1,y1 = mid+.10*h,y0+.16*h
                    elif move=="slash":
                        angle = math.pi*(phase-.55)
                        x1,y1 = x0+.31*h*math.cos(angle),y0+.27*h*math.sin(angle)
                    elif move=="block":
                        x1,y1 = x0+.12*h,y0-.065*h*pulse
                    elif move in ("tap","interact","cast"):
                        x1,y1 = x0+h*(.10+.15*pulse),y0+h*(.18-.14*extension)
                    elif move in ("punch","thrust"):
                        y1 = y0+h*(.24-.24*extension)
                    x1,y1 = min(a.width-.05*h,x1),max(.06*h,y1)
                draw.line([(x0,y0),((x0+x1)/2,(y0+y1)/2+.06*h),(x1,y1)],
                          fill=225 if side<0 else 255,width=max(3,round(.083*h)),joint="curve")
    arr = np.array(mask)
    dist = distance_transform_edt(arr>0)
    gray = np.where(arr,arr*.43+np.minimum(dist*3,125),0).astype(np.uint8)
    result = Image.fromarray(gray).convert("RGB")
    return ImageOps.mirror(result) if flip else result


def matte(im):
    bg = Image.new("RGB",im.size,(239,239,239))
    bg.paste(im,mask=im.getchannel("A"))
    return bg


def quality(item):
    tier = item.get("tier") or ""
    mode = item.get("qualityTier") or item.get("quality_tier") or ""
    flag = item.get("noLightning", item.get("no_lightning"))
    if tier not in ("", "fast8", "pbr20", "lightning8") or mode not in ("","high20","pixel_high","fast480","lightning4"):
        raise ValueError("Unsupported keyframe quality. Choose high20 or fast480.")
    if flag is not None and type(flag) is not bool:
        raise ValueError("noLightning must be a boolean")
    hd = tier == "pbr20" or mode in ("high20","pixel_high") or flag is True
    if hd and flag is False:
        raise ValueError("Production keyframes require noLightning=true")
    return dict(steps=20 if hd else 8, noLightning=hd, cfg=3.5 if hd else 1.0)


def directional_tier(request, kit=None):
    options = dict(request)
    if (kit or {}).get("quality_tier")=="high20" or (kit or {}).get("turnaround_tier")=="pbr20":
        options["qualityTier"]="high20"
    return "pbr20" if quality(options)["noLightning"] else "fast8"


STRIKE_NEGATIVE = ("target disc, punching bag, floating shield, impact plate, detached object, "
                   "facing camera, 3/4 chest turn")


def edit(worker, url, folder, refs, guide, text, seed, label, *, settings=None):
    patch = worker._discover_qwen_controlnet_patch(url)
    if not patch or "depth" not in patch.lower():
        raise RuntimeError("Keyframe sprites require the Qwen DiffSynth depth patch.")
    token = uuid.uuid4().hex[:12]
    def send(im, tag):
        path = folder/f"{label}_{tag}.png"
        im.save(path)
        return worker.upload_image(url, path, token+"_"+path.name)
    uploaded = [send(im, f"ref{i}") for i,im in enumerate(refs)]
    from studio_runtime import model_ledger
    settings = settings or quality({})
    graph = worker.build_edit_2511_prompt(
        uploaded, text, "scenery, shadows, labels, borders, text, props, extra figures, cropped feet"
        + (", "+STRIKE_NEGATIVE if "into empty open air" in text else ""),
        seed, "nvfp4", settings["steps"], False, *guide.size, "sprites/"+token,
        cfg=settings["cfg"], no_lightning=settings["noLightning"],
        controlnet_patch=patch, control_image_name=send(guide,"depth"),
        control_strength=.82, control_end_percent=.84)
    expected = model_ledger.sampler(graph)
    if expected["steps"] != settings["steps"] or (settings["noLightning"] and expected["adapters"]):
        raise ValueError("Incompatible keyframe sampler or LoRA")
    result = worker.http_json(url+"/prompt", data={"prompt":graph,"client_id":token},timeout=300)
    entry = worker.wait_for_prompt(url,result["prompt_id"],timeout_s=1200)
    actual = model_ledger.sampler(entry["prompt"][2])
    if actual != expected:
        raise RuntimeError("Executed sampler differs from submitted workflow")
    (folder/f"{label}_sampling.json").write_text(json.dumps(dict(actual,execution=dict(prompt=entry["prompt"][:3], outputs={"42":{}}))), encoding="utf8")
    dst = folder/f"{label}_raw.png"
    worker.download_output_image(url,entry["outputs"]["42"]["images"][0],dst)
    with Image.open(dst) as raw:
        if raw.size != guide.size:
            raise ValueError("Unexpected sprite canvas size")
        return raw.convert("RGB")


def costume_hint(item):
    side = item.get("accessorySide", "auto")
    if side not in ("auto", "left", "right") or not isinstance(item.get("equipmentFree", False), bool):
        raise ValueError("Choose accessory side auto, left or right and a boolean equipment-free setting.")
    if item.get("equipmentFree"):
        return "Body and clothing only, no equipment, satchel, accessories or held items. "
    if side != "auto":
        return f"Keep the existing satchel or accessory on screen {side}. Never mirror it or add a copy. "
    return "Keep accessories on their original side. "


def render(worker,url,item,source,out,indices=None,previous=None):
    settings = quality(item)
    options = {"settings": settings} if settings["noLightning"] else {}
    count = int(item["targetFrames"])
    action = ALIASES.get(item["action"],item["action"])
    names = beats(action,count,item.get("poseBeats"))
    overhead = bool(item.get("overhead"))
    with Image.open(source) as src:
        anchor = src.convert("RGBA").resize((512,512),Image.Resampling.LANCZOS) if overhead else fit(src,(512,512))
    feet = [] if overhead else mechanical.pads(anchor)
    walker = bool(feet) or item.get("bodyType") in WALKERS or mechanical.machine_hint(
        item.get("keyBrief"), item.get("prompt"), item.get("brief"), item.get("name"), item.get("bodyType"))
    if walker:
        if item.get("bodyType") not in WALKERS:
            item["bodyType"] = "multi_legged"
        if not item.get("poseBeats"):
            names = [f"alternating diagonal pad cycle {i+1}" for i in range(count)] if action in ("walk","run") else names
    facing = item.get("facing","e")
    folder = out/"generation"/item["name"]
    folder.mkdir(parents=True,exist_ok=True)
    isolated = indices is not None and len(indices) == 1
    grid = indices is None and count==4 and item.get("keyStrategy","grid")=="grid"
    indices = list(range(count)) if indices is None else list(indices)
    plates = []
    guides = []
    for i in indices:
        phase = i/(count if action in ("walk","run") else count-1)
        if overhead:
            # Project the actual rotated master. A standing skeleton would impose a second camera.
            plates.append(anchor)
            guides.append(mechanical.relief(anchor))
        elif feet and action in ("walk","run","punch","ram","block","thrust"):
            plate = mechanical.pose(anchor, feet, action if action in ("walk","run") else "attack", phase, facing)
            plates.append(plate)
            guides.append(mechanical.relief(plate))
        else:
            plates.append(anchor)
            guides.append(depth(anchor,action,phase,walker,facing,neutral=i==0 and action not in ("walk","run","land")))
    brief = ("Preserve the precise outline details, palette, proportions, facing and drawing style of image 1. "
             "Full body, flat light grey background. No floor, props, text, scenery or other subjects. "
             + ("Only this four-legged subject. Keep rigid body details. " if walker else "")
             + item.get("keyBrief", "")[:420])
    if overhead:
        from studio_runtime.directional_character import overhead_prompt
        brief = overhead_prompt(facing) + " Keep crown centre and heading fixed. Only the shoulders and arms move. "
    elif feet:
        brief = ("Trace each reference pose precisely. Locked isometric camera. Preserve the identical rigid "
                 "chassis, glowing indicator, all three visible load-bearing struts and pads, rear strut hidden. "
                 "No new appendages, no arms, no hands. " + brief)
    if not item.get("overhead") and not walker and facing in ("n", "north", "s", "south"):
        view = ("Strict rear view. Show only the back of the head, facing away from the viewer. "
                if facing in ("n", "north") else "Strict front view facing the viewer. ")
        brief = view + "Lock the exact hairstyle, garment cut, sleeve and hem length. No added equipment. " + brief
    brief = costume_hint(item) + brief
    if isolated:
        brief = "Draw a single isolated pose only, clear margins, no neighboring figures or partial limbs. " + brief
    if action in ("punch","kick","slash","thrust") and not walker and not overhead and facing in LATERAL:
        side = "right" if facing in ("e","east","right") else "left"
        gesture = "punching into empty open air" if action=="punch" else f"{action} into empty open air"
        brief = (f"strict 90-degree side profile facing {side}, {gesture}. "
                 f"Chest, collar and visor in strict 90-degree side profile facing {side}, "
                 "front shoulder driving strike forward, back not turned to viewer. "
                 "Entire figure inside middle 75 percent of cell. Empty margin above crown and below boots. " + brief)
    heading = ""
    if facing in LATERAL:
        side, opposite = ("right", "left") if facing in ("e", "east", "right") else ("left", "right")
        heading = f" (strictly facing {side}, extending {side}, never turn {opposite})"
        if action == "death":
            brief = f"Body falling toward screen {side}, head toward {side}, boots on {opposite}. " + brief
    if action=="death":
        brief = "One-way fall. Last pose lies horizontal on the ground. No recovery or standing up. " + brief
    seed = int(item["seed"])
    if grid:
        layout = Image.new("RGB",(1024,1024))
        guide = layout.copy()
        for i,g in enumerate(guides):
            xy = (512*(i%2),512*(i//2))
            layout.paste(matte(plates[i]),xy)
            guide.paste(g,xy)
        text = ("Edit this 2 by 2 sprite sheet. Keep exactly four separate equal cells and a single copy "
                "in each cell. Change ONLY the pose for a "+action+" animation. "
                + ". ".join(a+heading+": "+b for a,b in zip(("Top left","Top right","Bottom left","Bottom right"),names))
                + ". "+brief)
        raw = edit(worker,url,folder,[layout,matte(anchor)],guide,text,seed,"grid",**options)
        for i in indices:
            x,y = i%2*512,i//2*512
            yield i,raw.crop((x,y,x+512,y+512))
    else:
        prev = None if isolated else previous
        for i,g,plate in zip(indices,guides,plates):
            refs = [matte(anchor)] + ([matte(plate)] if feet and prev is None and not isolated else [])
            if prev is not None:
                refs.append(matte(prev) if prev.mode=="RGBA" else prev)
            text = ("Edit image 1 into one "+action+" sprite. New pose: "+names[i]+". "
                    "Use the depth guide for the pose. "+("Image 2 is the previous pose for continuity. " if prev is not None else "")+brief)
            prev = edit(worker,url,folder,refs,g,text,seed+i,f"pose{i}",**options)
            yield i,prev


def solid_box(im):
    box = im.getchannel("A").point(lambda n:255 if n>=128 else 0).getbbox()
    if not box:
        raise ValueError("Empty keyframe after cutout")
    return box


def rear_foot(im, facing):
    """Outer planted boot edge in the lowest 13% of the visible figure."""
    _,t,_,b = solid_box(im)
    band = np.asarray(im.getchannel("A"))[b-max(1,round((b-t)*.13)):b]>=128
    # Isolated speckles should not drag the character across the cell.
    cols = np.flatnonzero(band.sum(axis=0)>=max(1,round(len(band)*.06)))
    if not cols.size:
        cols = np.where(band)[1]
    return int(cols.max() if facing in ("w","west","left") else cols.min())


def register_cell(im, reference, action, facing, floor, *, pixel=False, phase=0, report=None):
    """Resize before placing. Leave the full antialiased contour inside the cell."""
    action = ALIASES.get(action,action)
    w,h = im.size
    margin = math.ceil(h*.04)
    guard = max(1,round(w*.016))
    bbox = im.getchannel("A").getbbox()
    l,t,r,b = solid_box(im)
    height = b-t
    _,top,_,base = solid_box(reference)
    ref_height = base-top
    target = height
    if action in PLANTED and action!="crouch":
        target = ref_height
    elif action=="death" and phase>0:
        # A tight crop of a kneeling or fallen pose expands it back to upright size.
        target = min(height, round(ref_height*np.interp(phase,[0,.33,.67,1],[1,.72,.53,.34])))
    elif action=="crouch" and phase>0:
        target = min(height,round(ref_height*(1-.30*min(1,phase*1.6))))
    width = bbox[2]-bbox[0]
    scale = min(target/height,(floor-margin)/(b-bbox[1]),(w-2*guard)/width)
    if scale<=0:
        raise ValueError("Invalid ground line for keyframe headroom")
    crop = im.crop(bbox)
    if scale!=1:
        dims = tuple(max(1,round(n*scale)) for n in crop.size)
        crop = crop.resize(dims,Image.Resampling.NEAREST if pixel else Image.Resampling.LANCZOS)
    # A resize may change the half-alpha boundary by one pixel.
    y = floor-bottom(crop)
    if y<margin:
        crop = crop.resize((max(1,crop.width-1),max(1,crop.height-(margin-y))),
                           Image.Resampling.NEAREST if pixel else Image.Resampling.LANCZOS)
        y = floor-bottom(crop)
    pin = action in PLANTED and facing in LATERAL
    desired = rear_foot(reference,facing)-rear_foot(crop,facing) if pin else round((bbox[0]+bbox[2]-crop.width)/2)
    x = min(max(guard,desired),w-guard-crop.width)
    if y<margin or y+crop.height>h:
        raise ValueError("Ground line would crop this pose")
    out = Image.new("RGBA",im.size)
    out.paste(crop,(x,y))
    if report is not None:
        report.update(height=solid_box(out)[3]-solid_box(out)[1],headroom=y,
                      planted=pin,clamped=x!=desired,sole_y=floor,
                      rear_x=rear_foot(out,facing) if pin else None)
    return out


def bottom(im):
    box = im.getchannel("A").point(lambda n: 255 if n>=128 else 0).getbbox()
    if not box:
        raise ValueError("Empty keyframe after cutout")
    return box[3]


def ground(im, floor):
    y = bottom(im)
    shift = floor-y
    box = im.getchannel("A").getbbox()
    if box[1]+shift < 0 or box[3]+shift > im.height:
        raise ValueError("Frame would clip at the requested ground line")
    result = Image.new("RGBA",im.size)
    result.paste(im,(0,shift))
    return result


def write_clip(out, meta, cells):
    """Lossless cell packing. Never alpha-composite approved pixels onto a new matte."""
    n = len(cells)
    size, cols = cells[0].width, meta["columns"]
    rows = math.ceil(n/cols)
    sheet = Image.new("RGBA",(cols*size,rows*size))
    board = Image.new("RGB",sheet.size)
    previews = []
    delays = []
    for i,cell in enumerate(cells):
        xy = (i%cols*size,i//cols*size)
        sheet.paste(cell,xy)
        tile = pack_spritesheet.make_checkerboard(size,size,step=16).convert("RGBA")
        tile.alpha_composite(cell)
        board.paste(tile,xy)
        previews.append(tile.convert("RGB"))
        frame = meta["frames"][i]
        delays.append(frame.get("durationMs",frame.get("duration_ms",1000*frame.get("duration",1)/meta["fps"])))
    sheet.save(out/meta["spriteSheet"])
    board.save(out/meta["framesBoard"])
    previews[0].save(out/meta["previewGif"],save_all=True,append_images=previews[1:],
                     duration=pack_spritesheet.gif_delays(delays),loop=0 if meta["loop"] else 1,disposal=2)
    (out/(meta["name"]+"_animation.json")).write_text(json.dumps(meta,indent=2),encoding="utf8")


def outputs(out,name):
    return {suffix:str(out/(name+"_"+suffix)) for suffix in
            ("sheet.png","preview.gif","animation.json","frames_board.png")}


def cutout_session(worker, url):
    """Allow one delayed release after a large edit. Never lower the CPU admission floor."""
    worker.free_comfy_memory(url, unload_models=True)
    try:
        return worker.create_persistent_birefnet_session()
    except RuntimeError as error:
        if "BiRefNet CPU cutout needs" not in str(error):
            raise
    import gc
    print("[Keyframes] Cutout memory admission delayed. Releasing prior stage and checking again.", flush=True)
    worker.release_persistent_birefnet_session()
    gc.collect()
    worker.free_comfy_memory(url, unload_models=True)
    return worker.create_persistent_birefnet_session()


def sampling(folder):
    runs = [json.loads(p.read_text(encoding="utf8")) for p in folder.glob("*_sampling.json")]
    return dict(steps=runs[0]["steps"] if runs else None,
                adapters=sorted({a for run in runs for a in run["adapters"]}))


def cached_render(worker,url,item,source,out,indices=None):
    """Persist diffusion before CPU admission. Reuse only identical local inputs."""
    import hashlib
    from studio_runtime import model_ledger
    folder = out/"generation"/item["name"]
    folder.mkdir(parents=True,exist_ok=True)
    data = json.dumps([item, indices],sort_keys=True,default=str).encode()
    key = hashlib.sha256(data+source.read_bytes()).hexdigest()
    receipt = folder/"diffusion.json"
    if receipt.is_file():
        record = json.loads(receipt.read_text(encoding="utf8"))
        if record["key"] == key and all((folder/file).is_file() and
                hashlib.sha256((folder/file).read_bytes()).hexdigest()==sha
                for file,sha in record["frames"].items()):
            for history in record["graphs"]:
                model_ledger.capture(history,history["prompt"][1])
            return [(int(Path(file).stem), Image.open(folder/file).convert("RGB"))
                    for file in record["frames"]]
    from studio_runtime import birefnet_cutout
    if birefnet_cutout.cpu_cutout_expected():
        birefnet_cutout.preflight_cpu_cutout()
    for p in folder.glob("*_sampling.json"):
        p.unlink()
    frames = {}
    history = []
    raws = list(render(worker,url,item,source,out,indices))
    for i,raw in raws:
        path = folder/f"{i}.png"
        raw.save(path)
        frames[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    for p in folder.glob("*_sampling.json"):
        history.append(json.loads(p.read_text(encoding="utf8"))["execution"])
    import uuid
    temp = receipt.with_name(f"{receipt.name}.{uuid.uuid4().hex}.tmp")
    temp.write_text(json.dumps(dict(key=key,frames=frames,graphs=history)),encoding="utf8")
    temp.replace(receipt)
    return raws


def generate(worker,url,item,source,out):
    start = time.monotonic()
    name = item["name"]
    size = int(item["cellSize"])
    n = int(item["targetFrames"])
    names = beats(item["action"], n,item.get("poseBeats"))
    cols = 2 if n==4 else 3
    root = out/"generation"/name
    cells = []
    print(f"[Keyframes] {name}: drawing {n} poses",flush=True)
    raws = cached_render(worker,url,item,source,out)
    gen = time.monotonic()-start
    session = cutout_session(worker, url)
    if session is None:
        raise RuntimeError("Keyframe sprites require BiRefNet")
    floor = int(item.get("fixedFootY") or size-round(size*.06))
    anchor = fit(Image.open(source), (size,size))
    feet = mechanical.pads(anchor)
    action = ALIASES.get(item["action"], item["action"])
    registered = []
    corrections = []
    placement = [{} for _ in range(n)]
    headroom = [None]*n
    for i,raw in raws:
        src = root/f"{i}.png"
        dst = root/f"{i}_cut.png"
        raw.save(src)
        stats = {}
        worker.run_birefnet_cutout(src,dst,size,round(size*.08),int(item.get("pixelArt") or 0),
                                   base_url=url,session=session,anchor="bottom-center",meta_out=stats)
        headroom[i] = stats.get("top_edge_alpha_pixels")
        im = Image.open(dst).convert("RGBA")
        offset = 0
        if item["action"]=="jump" and i>=n//2:
            offset = round(size*(.1 if i < n-1 else .05))
        if item["action"]=="land" and not i:
            offset = round(size*.06)
        locked = None
        if feet and action in ("walk","run","punch","ram","block","thrust"):
            phase = i/(n if action in ("walk","run") else n-1)
            plate = mechanical.pose(anchor,feet,action if action in ("walk","run") else "attack",phase,item.get("facing","e"))
            adjustment = {}
            locked = mechanical.register(im,plate,adjustment)
            if adjustment:
                corrections.append(dict(frame=i, **adjustment))
        if locked is not None:
            registered.append(i)
            cells.append(locked)
        else:
            if item.get("overhead") or feet or item.get("bodyType") in WALKERS:
                cells.append(ground(im,floor-offset))
            else:
                cells.append(register_cell(im,cells[0] if cells else im,action,item.get("facing","e"),
                                           floor-offset,pixel=bool(item.get("pixelArt")),phase=i/(n-1),
                                           report=placement[i]))
    recovery = False
    if feet and action in ("punch","ram") and 0 in registered and n-1 not in registered:
        # Both endpoint guides prescribe the same rest pose. If the model grew
        # or lost a strut at recovery, return to the actual first contact.
        cells[-1] = cells[0].copy()
        recovery = True
    if registered:
        floor = max(bottom(cell) for cell in cells)
    if action=="death":
        item.update(loop=False,returnToStart=False,pingpong=False)
    meta = dict(formatVersion=1,name=name,placement=placement,topEdgeAlphaPixels=headroom,
                returnToStart=False,spriteSheet=name+"_sheet.png",previewGif=name+"_preview.gif",
                framesBoard=name+"_frames_board.png",cellWidth=size,cellHeight=size,columns=cols,rows=2,
                frameCount=n,fps=item["fps"],loop=item["loop"],pingpong=False,anchor="bottom-center",
                action=item["action"],bodyType=item.get("bodyType","humanoid"),canonicalFootY=floor,registeredPadFrames=registered,
                reusedReadyForRecovery=recovery, contourCorrections=corrections,
                frames=[dict(index=i,x=i%cols*size,y=i//cols*size,w=size,h=size,beat=beat)
                        for i,beat in enumerate(names)])
    write_clip(out,meta,cells)
    rec = dict(name=name,engine="qwen_image_edit_2511",anim_mode="keyframe_sprites",seed=item["seed"],
               strategy=item.get("keyStrategy","grid") if n==4 else "sequential",
               reused_ready_for_recovery=recovery, registered_pad_frames=registered, contour_corrections=corrections,
               frames_generated=n,target_frames=n,**sampling(root),loop=meta["loop"],gen_s=round(gen,2),
               pack_s=round(time.monotonic()-start-gen,2),total_s=round(time.monotonic()-start,2),
               outputs=outputs(out,name))
    (out/(name+"_anim_meta.json")).write_text(json.dumps(rec,indent=2),encoding="utf8")
    return dict(rec,status="generated"),worker._session_provider_name(session)


def control_sequence(anchor, action, folder, count, walker, facing, close):
    files = []
    for i in range(count):
        path = folder/f"guide_{i:03}.png"
        neutral = i == 0 or (close and i == count-1)
        im = depth(anchor, action, i/max(1,count-1), walker, facing, neutral=neutral)
        im.save(path)
        files.append(path)
    return files


def fit_custom_sequence(paths, anchor, close):
    """Transform all custom joint maps with the same initial registration."""
    l,t,r,b = anchor.getchannel("A").point(lambda n: 255 if n>=128 else 0).getbbox()
    with Image.open(paths[0]) as first:
        x,y,right,bottom_y = first.convert("RGB").getbbox()
    sx,sy = (r-l)/(right-x),(b-t)/(bottom_y-y)
    for path in paths:
        with Image.open(path) as im:
            fitted = im.convert("RGB").transform(anchor.size, Image.Transform.AFFINE,
                (1/sx,0,x-l/sx,0,1/sy,y-t/sy), Image.Resampling.BILINEAR)
        fitted.save(path)
    if close:
        paths[-1].write_bytes(paths[0].read_bytes())
