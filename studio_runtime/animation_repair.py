"""Non-destructive animation repairs. A new job owns a snapshot and revised clip."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import time
import uuid

from PIL import Image

from studio_runtime import atlas_packer, sprite_keys


def selection(n, start, end, loop, single):
    if type(start) is not int or type(end) is not int or not 0 <= start <= end < n:
        raise ValueError("Choose a valid inclusive zero-based frame range.")
    if single:
        if start != end:
            raise ValueError("Reroll selects one frame.")
    elif (not loop and (start == 0 or end == n-1)) or end-start+1 > n-2:
        raise ValueError("Span repair needs an intact frame on both sides. Loops can wrap.")
    return (start-1) % n, (end+1) % n


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def snapshot(src, out, request, project):
    name = str(request.get("animation") or "").removeprefix("anim:")
    if not re.fullmatch(r"[A-Za-z0-9_-]+",name):
        raise ValueError("Choose a named animation.")
    manifest = read(src/"manifest.json")
    if (manifest.get("projectId") or manifest.get("project_id") or "") != project:
        raise ValueError("Choose the source job's project.")
    meta = read(src/(name+"_animation.json"))
    n = len(meta["frames"])
    if not 2 <= n <= 48 or not 32 <= meta["cellWidth"] == meta["cellHeight"] <= 1024:
        raise ValueError("Repair requires 2–48 square game frames.")
    original = next((i for i in manifest.get("animations",[]) if i.get("name")==name),{})
    single = request.get("operation") == "reroll"
    if not single and request.get("operation") != "span":
        raise ValueError("Choose reroll or span.")
    if single and original.get("animMode") != "keyframe_sprites":
        raise ValueError("Single-frame reroll requires Keyframe Sprite Mode. For video choose Span Repair.")
    start = request.get("start_frame")
    end = request.get("end_frame",start)
    selection(n,start,end,meta.get("loop"),single)
    folder = out/"source"
    folder.mkdir()
    for suffix in ("_sheet.png","_animation.json","_timeline.json","_anim_meta.json"):
        p = src/(name+suffix)
        if p.is_file() and p.resolve().parent == src:
            shutil.copyfile(p,folder/p.name)
    if (src/"batch_summary.json").is_file():
        ledger = read(src/"batch_summary.json").get("model_ledger",{})
        (folder/"parent_ledger.json").write_text(json.dumps(ledger),encoding="utf8")
    prompt = str(request.get("prompt") or "").strip()
    item = dict(name=name, animMode=original.get("animMode","i2v"), targetFrames=n,
                seed=int(request["seed"]) if request.get("seed") is not None else uuid.uuid4().int % 2**32,
                action=original.get("action") or meta.get("action","idle"),
                bodyType=original.get("bodyType") or meta.get("bodyType","auto"),
                accessorySide=request.get("accessory_side", original.get("accessorySide","auto")),
                equipmentFree=request.get("equipment_free", original.get("equipmentFree",False)),
                keyBrief=prompt or original.get("keyBrief",""), facing=original.get("facing","e"),
                overhead=bool(original.get("overhead")),
                pixelArt=int(original.get("pixelArt") or 0), cellSize=meta["cellWidth"],
                fps=meta["fps"], loop=meta.get("loop",False), out=str(out),
                repair=dict(operation=request["operation"],parent=src.name,start=start,end=end),
                prompt=prompt or original.get("prompt") or "One subject, smooth transition, fixed camera and flat background.")
    if original.get("poseBeats"):
        item["poseBeats"] = original["poseBeats"]
    sprite_keys.costume_hint(item)
    if single:
        inherited = {**manifest.get("animDefaults",{}), **original}
        settings = sprite_keys.quality(inherited)
        if any(k in request for k in ("qualityTier","quality_tier","tier","noLightning","no_lightning")):
            settings = sprite_keys.quality(request)
        item.update(settings)
        anchor = Path(original["start"]).resolve()
        if not anchor.is_relative_to(src.parent) or not anchor.is_file() or anchor.suffix.lower() != ".png":
            raise ValueError("The original anchor is unavailable.")
        shutil.copyfile(anchor,folder/"anchor.png")
    item["start"] = str(folder/("anchor.png" if single else name+"_sheet.png"))
    return item


def unpack(folder, name):
    meta = read(folder/(name+"_animation.json"))
    with Image.open(folder/(name+"_sheet.png")) as source:
        sheet = source.convert("RGBA")
    cells = [atlas_packer.reconstruct_trimmed_frame(sheet,f) for f in meta["frames"]]
    if any(cell.size!=(meta["cellWidth"],meta["cellHeight"]) for cell in cells):
        raise ValueError("Sheet and cell metadata disagree.")
    return meta,cells


def digest(im):
    return hashlib.sha256(im.tobytes()).hexdigest()


def splice(meta,cells,start,end,replacements):
    if len(replacements)!=end-start+1 or any(c.size!=cells[0].size for c in replacements):
        raise ValueError("Repair does not match the requested range.")
    before = [digest(c) for c in cells]
    result = cells[:start]+replacements+cells[end+1:]
    after = [digest(c) for c in result]
    changed = [i for i,(x,y) in enumerate(zip(before,after)) if x!=y]
    if not changed or any(i<start or i>end for i in changed):
        raise ValueError("No valid local change. Keep the original.")
    cols = meta["columns"]
    size = meta["cellWidth"]
    for key in ("trimmedAtlas","atlasPacking","uncleanedSpriteSheet"):
        meta.pop(key,None)
    for i,fr in enumerate(meta["frames"]):
        for key in ("trimmed","trimX","trimY","trimW","trimH","marginLeft","marginTop","marginRight","marginBottom","godotMargin"):
            fr.pop(key,None)
        fr.update(x=i%cols*size,y=i//cols*size,w=size,h=size)
    return result,dict(before=before,after=after,changed=changed)


def register_span(cell, left, right, fraction, *, pixel=False):
    """Undo the conditioning canvas fit. Preserve aspect ratio and the neighbours' stage scale."""
    def bounds(im):
        box = im.getchannel("A").point(lambda n: 255 if n>=128 else 0).getbbox()
        if not box:
            raise ValueError("Empty frame in span repair")
        x,y,r,b = box
        return (x+r)/2, b-y, b, r-x
    _,h,_,w = bounds(cell)
    cx,height,floor,target_w = (round(a+(z-a)*fraction) for a,z in zip(bounds(left),bounds(right)))
    # A horizontal walker is width-limited. Use the dominant extent as the scale
    # reference in that case to avoid enlarging a crouch into a full-height pose.
    factor = target_w/w if target_w>height else height/h
    box = cell.getchannel("A").getbbox()
    factor = min(factor, cell.width/(box[2]-box[0]), cell.height/(box[3]-box[1]))
    crop = cell.crop(box)
    thumb = crop.resize(tuple(max(1,round(v*factor)) for v in crop.size),
                        Image.Resampling.NEAREST if pixel else Image.Resampling.LANCZOS)
    x,_,b,_ = bounds(thumb)
    ox = max(0,min(cell.width-thumb.width,round(cx-x)))
    oy = floor-b
    if oy<0 or oy+thumb.height>cell.height:
        raise ValueError("Span cannot fit at the original ground line")
    out=Image.new("RGBA",cell.size)
    out.paste(thumb,(ox,oy))
    return out


def generate(worker,url,item,source,out):
    t0 = time.monotonic()
    folder = out/"source"
    name = item["name"]
    meta,cells = unpack(folder,name)
    repair = item["repair"]
    start,end = repair["start"],repair["end"]
    single = repair["operation"]=="reroll"
    left,right = selection(len(cells),start,end,meta.get("loop"),single)
    work = out/"generation"/name
    work.mkdir(parents=True,exist_ok=True)
    if single:
        raws = sprite_keys.cached_render(worker,url,item,source,out,[start])
        engine = "qwen_image_edit_2511"
    else:
        def upload(index):
            path = work/f"endpoint_{index}.png"
            cells[index].save(path)
            path2 = work/f"reference_{index}.png"
            worker.prepare_anim_frame(path,512,512,(27,30,36)).save(path2)
            return worker.upload_image(url,path2,uuid.uuid4().hex+".png")
        count = end-start+1
        frames = max(13,4*((count+4)//4)+1)
        outputs,_ = worker.run_wan22_two_phase_clip(
            url,upload(left),upload(right),item["prompt"],"other figures, props, background details, extra limbs",
            item["seed"],512,512,frames,16,3.5,8.,True,"repair_"+uuid.uuid4().hex[:10])
        if len(outputs)<count+2:
            raise ValueError("Incomplete interpolation.")
        raws = []
        for i in range(count):
            index = round((i+1)*(len(outputs)-1)/(count+1))
            path = work/f"inbetween_{i}.png"
            worker.download_output_image(url,outputs[index],path)
            raws.append((start+i,Image.open(path).convert("RGB")))
        engine = "wan2.2_flf2v"
    gen = time.monotonic()-t0
    worker.free_comfy_memory(url,unload_models=True)
    session = sprite_keys.cutout_session(worker,url)
    if session is None:
        raise RuntimeError("Repair requires BiRefNet.")
    size = meta["cellWidth"]
    edits = []
    for i,raw in raws:
        src,dst = work/f"{i}.png",work/f"{i}_cut.png"
        raw.save(src)
        stats = {}
        worker.run_birefnet_cutout(src,dst,size,round(size*.08),item["pixelArt"],base_url=url,session=session,
                                   anchor="bottom-center",meta_out=stats)
        meta.setdefault("topEdgeAlphaPixels",[None]*len(cells))[i] = stats.get("top_edge_alpha_pixels")
        with Image.open(dst) as cut:
            cell = cut.convert("RGBA")
        if not single:
            edits.append(register_span(cell,cells[left],cells[right],(i-start+1)/(end-start+2),
                                       pixel=bool(item["pixelArt"])))
            continue
        floor = sprite_keys.bottom(cells[i])
        if meta.get("action") not in ("jump","land") and meta.get("anchor") in ("bottom-center","rear-foot"):
            floor = max(sprite_keys.bottom(cells[j]) for j in (left,right))
        if item.get("overhead") or item.get("bodyType") in sprite_keys.WALKERS:
            edits.append(sprite_keys.ground(cell,floor))
        else:
            row = {}
            edits.append(sprite_keys.register_cell(cell,cells[0],item["action"],item["facing"],floor,
                         pixel=bool(item["pixelArt"]),phase=i/(len(cells)-1),report=row))
            meta.setdefault("placement",[{} for _ in cells])[i] = row
    cells,receipt = splice(meta,cells,start,end,edits)
    meta.update(name=name,spriteSheet=name+"_sheet.png",framesBoard=name+"_frames_board.png",previewGif=name+"_preview.gif")
    sprite_keys.write_clip(out,meta,cells)
    if [digest(c) for c in unpack(out,name)[1]] != receipt["after"]:
        raise ValueError("Exported cells failed lossless verification.")
    tl=folder/(name+"_timeline.json")
    if tl.exists():
        shutil.copyfile(tl,out/tl.name)
        receipt["timeline_sha256"]=hashlib.sha256(tl.read_bytes()).hexdigest()
    receipt.update(repair,endpoints=[left,right] if not single else [])
    (out/"repair.json").write_text(json.dumps(receipt,indent=2),encoding="utf8")
    rec=dict(name=name,engine=engine,seed=item["seed"],**(sprite_keys.sampling(work) if single else dict(steps=16)),anim_mode=item["animMode"],repair=repair,
             frames_generated=len(edits),target_frames=len(cells),loop=meta["loop"],
             gen_s=gen,pack_s=time.monotonic()-t0-gen,total_s=time.monotonic()-t0,
             outputs=sprite_keys.outputs(out,name))
    (out/(name+"_anim_meta.json")).write_text(json.dumps(rec,indent=2),encoding="utf8")
    return dict(rec,status="generated"),worker._session_provider_name(session)
