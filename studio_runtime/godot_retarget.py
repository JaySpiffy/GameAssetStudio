"""Pack Studio PNGs against an existing Godot layout. Never load engine code."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import re
import tempfile

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont, ImageOps

NEAREST = Image.Resampling.NEAREST
LIMIT = 16_777_216


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _name(raw, extensions=(".png",)):
    _check(isinstance(raw, str), "Expected a relative file name")
    name = raw.removeprefix("res://")
    _check(name.lower().endswith(extensions) and not any(c in name for c in "\\:\0\r\n")
           and all(x and not x.endswith((".", " ")) and not re.fullmatch(r"(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:[.].*)?", x)
                   for x in name.split("/")), f"Unsafe resource path {name!r}")
    return name


def _path(root, raw, extensions=(".png",)):
    name = _name(raw, extensions)
    p = (root / name).resolve()
    _check(p.is_relative_to(root) and p.is_file(), f"Missing or external resource {name}")
    return p


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _ints(values, n, low=0, high=8192):
    _check(isinstance(values, (tuple, list)) and len(values) == n and
           all(type(v) is int and low <= v <= high for v in values), f"Expected {n} integers in {low}..{high}")
    return tuple(values)


def _size(wh):
    w, h = _ints(wh, 2, 1)
    _check(w*h <= LIMIT, "Raster exceeds the pixel budget")
    return w, h


def _rect(values, size):
    x, y, w, h = _ints(values, 4)
    _check(w*h and x+w <= size[0] and y+h <= size[1], f"Region {values} outside {size}")
    return x, y, x+w, y+h


def _vector(value):
    body = value.partition("(")[2].partition(")")[0]
    return [int(float(x)) for x in body.split(",")] if body else []


def _ref(value):
    return value.partition('("')[2].partition('")')[0]


def metadata(root, name):
    """Read declarative Godot 4 text only. Ignore scripts, expressions and binary formats."""
    path = _path(root, name, (".tscn", ".tres"))
    _check(path.stat().st_size <= 16*1024**2, "Resource metadata too large")
    raw = path.read_bytes()
    blocks, ext, source_ids = [], {}, {}
    for line in raw.decode("utf-8-sig").splitlines():
        if line.startswith("["):
            attrs = dict(re.findall(r'(\w+)="([^"]*)"', line))
            kind = line[1:].split(" ", 1)[0].rstrip("]")
            if kind == "ext_resource":
                ext[attrs.get("id")] = attrs.get("path", "").removeprefix("res://")
            props = {}
            blocks.append((attrs, props))
        elif blocks and " = " in line:
            key, value = line.split(" = ", 1)
            props[key] = value
            if key.startswith("tracks/") and key.endswith("/keys"):
                props["track_index"] = key[:-5]
            if key.startswith("sources/"):
                source_ids[_ref(value)] = int(key.split("/")[1])
        elif blocks and line.startswith('"times": PackedFloat32Array(') and 'track_index' in props:
            times = line.partition("(")[2].partition(")")[0]
            if times.strip():
                props[props["track_index"]+"/times"] = [float(t) for t in times.split(",")]
        elif blocks and line.startswith('"values": [') and 'track_index' in props:
            values = line.partition("[")[2].partition("]")[0].split(",")
            if all(v.strip().isdigit() for v in values):
                props[props["track_index"]+"/frames"] = [int(v) for v in values]
    result = dict(path=name, sha256=_digest(raw), tiles=[], patches=[], sprites=[], canvas=[], atlases=[], frame_tracks=[])
    for a, props in blocks:
        typ = a.get("type")
        tex = ext.get(_ref(props.get("texture", "")))
        if typ == "Animation":
            for key,value in props.items():
                if key.endswith("/path") and _ref(value).endswith(":frame"):
                    track = dict(animation=props.get("resource_name","").strip('"'),
                                 node=_ref(value)[:-6], values=props.get(key[:-5]+"/frames",[]))
                    times = props.get(key[:-5]+"/times")
                    if times:
                        length = float(props.get("length",1))
                        _check(math.isfinite(length) and all(map(math.isfinite,times)), "Invalid track time")
                        track.update(times=times, length=length, loop=props.get("loop_mode","0")!="0")
                    result["frame_tracks"].append(track)
        elif typ == "TileSetAtlasSource":
            coords = sorted({(int(m[1]), int(m[2])) for key in props
                             if (m := re.match(r"^(\d+):(\d+)/\d+$", key))})
            result["tiles"].append(dict(texture=tex, source_id=source_ids.get(a.get("id")),
                cell=_vector(props.get("texture_region_size","")) or [16,16], coordinates=coords,
                spacing=_vector(props.get("separation","")) or [0,0], margin=_vector(props.get("margins","")) or [0,0],
                polygon_properties=sum("/polygon_" in key for key in props),
                terrain_properties=sum("/terrain" in key for key in props)))
        elif typ in ("StyleBoxTexture","NinePatchRect"):
            prefix = "texture_margin_" if typ=="StyleBoxTexture" else "patch_margin_"
            result["patches"].append(dict(texture=tex, name=a.get("name",a.get("id")),
                margins=[int(float(props.get(prefix+k,0))) for k in ("left","top","right","bottom")],
                draw_center=props.get("draw_center","true")!="false", region=_vector(props.get("region_rect",""))))
        elif typ == "Sprite2D":
            result["sprites"].append(dict(texture=tex, name=a.get("name"),
                grid=[int(props.get(k,1)) for k in ("hframes","vframes")], flip_h=props.get("flip_h")=="true"))
        elif typ == "AtlasTexture":
            result["atlases"].append(dict(texture=ext.get(_ref(props.get("atlas",""))),
                                          region=_vector(props.get("region",""))))
        elif typ == "CanvasTexture":
            result["canvas"].append({k:ext.get(_ref(props.get(k+"_texture",""))) for k in ("diffuse","normal")})
    return result


def _box(im, grid, index):
    cols, rows = _ints(grid, 2, 1, 4096)
    _check(cols*rows <= 4096 and type(index) is int and 0 <= index < cols*rows, "Invalid frame index or grid")
    _check(im.width % cols == im.height % rows == 0, "Sheet dimensions do not divide into the grid")
    w, h = im.width//cols, im.height//rows
    return _rect((index%cols*w, index//cols*h, w, h), im.size)


def _marker(size, label):
    tile = Image.new("RGBA", size, "#606060")
    text = "MISSING\n"+label[:24]
    font = ImageFont.load_default()
    bounds = ImageDraw.Draw(tile).multiline_textbbox((0,0), text, font=font)
    mask = Image.new("L", (bounds[2]+2, bounds[3]+2))
    ImageDraw.Draw(mask).multiline_text((1,1), text, fill=255, font=font)
    mask.thumbnail(size)
    tile.paste("white", ((size[0]-mask.width)//2,(size[1]-mask.height)//2), mask)
    return tile


def _fit(source, size, mode="contain"):
    _size(size)
    if mode == "fill":
        return source.resize(size, NEAREST)
    result = Image.new("RGBA", size)
    if mode == "tile":
        _check((1+size[0]//source.width)*(1+size[1]//source.height) <= 65536, "Excessive tile count")
        for y in range(0,size[1],source.height):
            for x in range(0,size[0],source.width):
                result.paste(source,(x,y))
    else:
        _check(mode=="contain", "Use fill, contain or tile")
        part = ImageOps.contain(source, size, NEAREST)
        result.paste(part,((size[0]-part.width)//2,(size[1]-part.height)//2))
    return result


def _nine(image, size, margins, center):
    """Preview a stretched patch, including legacy zero-width stretch strips."""
    out = Image.new("RGBA", _size(size))
    l, t, r, b = _ints(margins, 4)
    _check(l+r <= min(size[0],image.width) and t+b <= min(size[1],image.height), "Patch margins exceed bounds")
    def bands(src, dst, a, z):
        return [(0,a,0,a),(min(a,src-1),max(src-z,min(a,src-1)+1),a,dst-z),(src-z,src,dst-z,dst)]
    for i,(x,u,X,U) in enumerate(bands(image.width,size[0],l,r)):
        for j,(y,v,Y,V) in enumerate(bands(image.height,size[1],t,b)):
            if U>X and V>Y and (center or (i,j)!=(1,1)):
                out.paste(image.crop((x,y,u,v)).resize((U-X,V-Y),NEAREST),(X,Y))
    return out


def _lum(rgb):
    def linear(n):
        n /= 255
        return n/12.92 if n <= .04045 else ((n+.055)/1.055)**2.4
    return sum(w*linear(v) for w,v in zip((.2126,.7152,.0722),rgb))


class Mapper:
    def __init__(self, project, sources, layout, folder, dry):
        self.project, self.sources, self.folder, self.dry = project,sources,folder,dry
        self.names, self.sheets, self.poses = set(), {}, {}
        self.inputs, self.resources = {}, []
        self.budget = 128*1024**2
        resources = layout.get("resources",[])
        _check(isinstance(resources,list) and len(resources)<=128, "Expected up to 128 text resources")
        self.resources = [metadata(project, name) for name in resources]
        self.report = dict(dry_run=dry, resources=self.resources, inputs=self.inputs, targets=[],
                           missing=[], warnings=[], source_job=layout.get("source_job"))

        for resource in self.resources:
            for track in resource["frame_tracks"]:
                if track.get("loop") and max(track["times"]) >= track["length"]:
                    self.report["warnings"].append(
                        f"{resource['path']} {track['animation']} {track['node']} frame key at "
                        f"{max(track['times'])} s may be skipped by the {track['length']} s loop")

    def load(self, name, target=False):
        root = self.project if target else self.sources
        p = _path(root,name)
        _check(p.stat().st_size <= 64*1024**2, "Oversized PNG")
        key = ("target/" if target else "source/")+_name(name)
        if key not in self.inputs:
            self.inputs[key] = _digest(p.read_bytes())
        with Image.open(p, formats=["PNG"]) as im:
            w,h = _size(im.size)
            self.budget -= w*h
            _check(self.budget >= 0,"Input pixel budget exceeded. Split this mapping.")
            return im.convert("RGBA")

    def save(self, name, image, preview=False):
        rel = ("previews/" if preview else "textures/")+_name(name)
        _check(rel.casefold() not in self.names, f"Duplicate destination {rel}")
        self.names.add(rel.casefold())
        if not self.dry:
            path = self.folder/rel
            path.parent.mkdir(exist_ok=True,parents=True)
            image.save(path)
        return dict(path=rel, size=image.size, rgba_sha256=_digest(image.tobytes()))

    def sheet(self, cfg, original, rec):
        cell = _size(cfg["cell"])
        w,h = cell
        grid = _ints(cfg["grid"],2,1)
        _check((grid[0]*w,grid[1]*h)==original.size and grid[0]*grid[1]<=4096, "Target grid mismatch")
        total = grid[0]*grid[1]
        sole = cfg.get("sole_y",h)
        _check(type(sole) is int and 0<sole<=h, "Invalid contact datum")
        result = Image.new("RGBA",original.size)
        occupied = {i for i in range(total) if original.crop(_box(original,grid,i)).getbbox()}
        claimed, seen = set(), {}
        if cfg.get("body"):
            _check(rec["path"]!=_name(cfg["body"]), "Outfit cannot reference itself")
        self.sheets[rec["path"]] = (cell,grid,sole)
        poses = self.poses[rec["path"]] = {}
        rec.update(grid=grid, cell=cell, sole_y=sole, occupied=len(occupied))
        if cfg.get("body"):
            _check(self.sheets.get(_name(cfg["body"]))==(cell,grid,sole), "Outfit must match body grid and sole")
        _check(isinstance(cfg["entries"],list), "Expected an entries array")
        for entry in cfg["entries"]:
            dest = entry["targets"]
            _check(isinstance(dest,list) and dest and len(dest)<=total, "Invalid target list")
            state = entry["state"]
            _check(isinstance(state,str) and state.isprintable() and state.strip(), "State name needed")
            frames = entry.get("frames",list(range(len(dest))))
            _check(len(frames)==len(dest), f"Expected one source frame per {state} destination")
            src = self.load(entry["source"]) if entry.get("source") else None
            # Fix the source datum once per clip. A jump must retain its lift.
            datum = None
            if src:
                first = src.crop(_box(src,entry.get("source_grid",[1,1]),0))
                datum = (first.getbbox() or (0,0,0,first.height))[3]
            for n,idx in enumerate(dest):
                bounds = _box(original,grid,idx)
                _check(idx not in claimed, f"Duplicate target frame {idx}")
                claimed.add(idx)
                poses[idx] = (state, frames[n], entry.get("mirror",False))
                if src is None:
                    self.missing(result,bounds,idx,state,rec)
                    continue
                crop = src.crop(_box(src,entry.get("source_grid",[1,1]),frames[n]))
                mirror = entry.get("mirror",False)
                _check(type(mirror) is bool,"mirror must be boolean")
                if mirror:
                    crop = ImageOps.mirror(crop)
                if not crop.getbbox():
                    self.missing(result,bounds,idx,state,rec)
                    continue
                scale = float(entry.get("scale", min(w/crop.width,h/crop.height)))
                _check(0 < scale <= 64,"Invalid frame scale")
                size = _size([max(1,round(k*scale)) for k in crop.size])
                ref = entry.get("source_sole_y",datum)
                _check(type(ref) is int and 0<ref<=crop.height,"Invalid source sole")
                dx,dy = _ints(entry.get("offset",[0,0]),2,-8192)
                x,y = (w-size[0])//2+dx,sole-round(ref*scale)+dy
                part = crop.resize(size, NEAREST)
                a,b,c,d = part.getbbox() or (0,0,0,0)
                _check(c and 0<=a+x<c+x<=w and 0<=b+y<d+y<=h, f"{state} frame {idx} empty or clipped")
                tile = Image.new("RGBA",cell)
                tile.paste(part,(x,y))
                digest = _digest(tile.tobytes())
                hold = entry.get("hold",False)
                if digest in seen and not hold:
                    self.report["warnings"].append(f"{rec['path']} frame {idx} repeats {seen[digest]}")
                seen.setdefault(digest,idx)
                rec["cells"].append(dict(index=idx,state=state,source=entry["source"],frame=frames[n],
                    mirror=mirror, scale=scale, offset=[x,y], source_sole_y=ref, contact_y=d+y,
                    hold=hold, rgba_sha256=digest))
                result.paste(tile,bounds)
        for i in sorted((occupied | set(cfg.get("required",[]))) - claimed):
            self.missing(result,_box(original,grid,i),i,f"slot {i}",rec)
        if cfg.get("body"):
            base = self.poses[_name(cfg["body"])]
            for idx,pose in poses.items():
                _check(base.get(idx)==pose, f"Outfit timing or direction differs at frame {idx}")
            for idx in sorted(base.keys()-poses.keys()-occupied-set(cfg.get("required",[]))):
                self.missing(result,_box(original,grid,idx),idx,base[idx][0],rec)
        return result

    def missing(self, result, bounds, index, state, rec):
        result.paste(_marker(rec["cell"],state),bounds)
        self.report["missing"].append(dict(path=rec["path"],index=index,state=state))
        rec["cells"].append(dict(index=index, state=state, placeholder=True))

    def overlay(self,cfg,original,rec):
        body = _name(cfg["body"])
        _check(body in self.sheets,"Map the body sheet before its overlays")
        cell, grid, sole = self.sheets[body]
        layers = _ints([cfg["layers"]],1,1,32)[0]
        cols, rows = grid
        _check(original.size==(cell[0]*cols,cell[1]*rows*layers),"Equipment layer grid mismatch")
        result = Image.new("RGBA", original.size)
        src = self.load(cfg["source"])
        _check(src.getbbox(),"Empty equipment")
        art = src.crop(src.getbbox())
        rec.update(body=body, layers=layers, cell=cell, grid=[cols,rows*layers], sole_y=sole)
        for i in range(cols*rows*layers):
            bounds = _box(original,rec["grid"],i)
            frame = i%(cols*rows)
            socket = original.crop(bounds).getbbox()
            if not socket:
                continue  # Empty slots represent a hidden layer, not a missing pose.
            x,y,u,v = socket
            w,h = u-x,v-y
            part = art
            if cfg.get("auto_rotate") and ((w>1.8*h and art.height>art.width) or (h>1.8*w and art.width>art.height)):
                part = part.transpose(Image.Transpose.ROTATE_270)
            if frame in cfg.get("invert",[]):
                part = part.transpose(Image.Transpose.ROTATE_180)
            if frame in cfg.get("mirror",[]):
                part = ImageOps.mirror(part)
            result.paste(part.resize((w,h),NEAREST),(bounds[0]+x,bounds[1]+y))
            rec["cells"].append(dict(index=i, body_frame=frame, layer=i//(cols*rows), socket=socket,
                                     offset_from_sole=[x-cell[0]//2,y-sole]))
        return result

    def regions(self,cfg,result,rec,atlas=False):
        layout = None
        if atlas and "source_id" in cfg:
            found = [a for r in self.resources for a in r["tiles"] if a["source_id"]==cfg["source_id"]
                     and a["texture"]==rec["path"]]
            _check(len(found)==1,"Need exactly one matching TileSet source ID and texture")
            layout = found[0]
            rec["source_id"] = layout["source_id"]
        used = []
        for op in cfg.get("regions",[]):
            if "coord" in op:
                coord = _ints(op["coord"],2)
                _check(layout and coord in layout["coordinates"],"Unknown atlas coordinate")
                w,h = layout["cell"]
                rect = [layout["margin"][i]+v*(layout["cell"][i]+layout["spacing"][i])
                        for i,v in enumerate(coord)]+[w,h]
            else:
                rect = op["rect"]
            x,y,u,v = box = _rect(rect,result.size)
            _check(all(x>=r or y>=b or u<=l or v<=t for l,t,r,b in used),"Overlapping destination regions")
            used.append(box)
            source = self.load(op["source"])
            if "crop" in op:
                source = source.crop(_rect(op["crop"],source.size))
            paint = _fit(source,(u-x,v-y),op.get("mode","fill"))
            if op.get("preserve_alpha",atlas):
                paint.putalpha(result.crop(box).getchannel("A"))
            result.paste(paint,box)
            rec["cells"].append(dict(rect=rect,source=op["source"],coord=op.get("coord")))
        return result

    def patch(self,cfg,original,rec):
        matches = [item for r in self.resources for item in r["patches"]
                   if item["texture"]==rec["path"] and (not cfg.get("node") or item["name"]==cfg["node"])]
        _check(len(matches)<=1,"Specify the patch node to resolve multiple bindings")
        binding = matches[0] if matches else {}
        rect = cfg.get("region") or binding.get("region") or [0,0,*original.size]
        bounds = _rect(rect,original.size)
        margins = cfg.get("margins",binding.get("margins"))
        center = cfg.get("draw_center",binding.get("draw_center",True))
        _check(type(center) is bool and margins is not None,"Expected draw_center and four margins")
        if binding:
            _check(margins==binding["margins"] and (not binding["region"] or rect==binding["region"]),
                   "NinePatchRect target margins or region disagree with metadata")
            if center!=binding["draw_center"]:
                self.report["warnings"].append("draw_center differs from the scene. Only the preview uses the override.")
        art = self.load(cfg["source"]).resize(rect[2:],NEAREST)
        canvas = original.copy()
        canvas.paste(art,bounds)
        for op in cfg.get("regions",[]):
            a,b,c,d = _rect(op["rect"],original.size)
            _check(a>=bounds[2] or b>=bounds[3] or c<=bounds[0] or d<=bounds[1],"Patch region collision")
        self.regions(cfg,canvas,rec)
        size = _size(cfg.get("preview",rect[2:]))
        panel = _nine(art,size,margins,center)
        text = ImageColor.getrgb(cfg.get("text_color","#FFFFFF"))
        base = Image.new("RGBA",size,cfg.get("background","#222222"))
        backing = Image.alpha_composite(base,panel)
        l,t,r,b = margins
        default_box = [l,t,size[0]-l-r,size[1]-t-b]
        if not all(default_box[2:]):
            self.report["warnings"].append(f"{rec['path']} preview has no stretchable interior")
            default_box = [0,0,*size]
        inner = _rect(cfg.get("bar_rect",default_box),size)
        area = backing.crop(inner)
        fg = _lum(text)
        sample = area.resize((32,16)).convert("RGB")
        ratios = sorted((max(fg,lum)+.05)/(min(fg,lum)+.05)
                        for lum in (_lum(sample.getpixel((i%32,i//32))) for i in range(512)))
        rec.update(region=rect, margins=margins, draw_center=center, preview=size, contrast=round(ratios[25],2),
                   occluded_px=[], previews=[])
        if rec["contrast"] < 4.5:
            self.report["warnings"].append(f"{rec['path']} low text contrast")
        x,y,u,v = inner
        if not cfg.get("progress",True):
            rec["previews"].append(self.save(f"{len(self.report['targets'])}_panel.png",backing,True))
            return canvas
        for pct in (0,50,100):
            view = base.copy()
            end = x+round((u-x)*pct/100)
            if end>x:
                if "fill_region" in cfg:
                    bar = canvas.crop(_rect(cfg["fill_region"],canvas.size))
                    view.alpha_composite(bar.resize((end-x,v-y),NEAREST),(x,y))
                else:
                    view.paste(cfg.get("fill_color","#52C49C"),(x,y,end,v))
            covered = panel.crop((x,y,end,v)).getchannel("A").histogram() if end>x else []
            rec["occluded_px"].append(sum(covered[128:]))
            view.alpha_composite(panel)
            rec["previews"].append(self.save(f"{len(self.report['targets'])}_{pct}.png",view,True))
        if rec["occluded_px"][-1]:
            self.report["warnings"].append(f"{rec['path']} frame covers progress fill")
        return canvas

    def light(self,cfg,original,rec):
        for resource in self.resources:
            for canvas in resource["canvas"]:
                if canvas["diffuse"]==rec["path"]:
                    _check(canvas["normal"]==_name(cfg["normal_path"]), "CanvasTexture normal binding mismatch")
        keys = ("source","normal","emissive")
        names = [cfg["path"],cfg["normal_path"],cfg["emissive_path"]]
        _check(all(self.load(n,True).size==original.size for n in names[1:]),"Target light dimensions differ")
        cols,rows = _ints(cfg["grid"],2,1)
        w,h = _size(cfg["cell"])
        _check(len(cfg["frames"])==cols*rows and original.size==(w*cols,h*rows),"Light frame count mismatch")
        maps = [self.load(cfg[k]) for k in keys]
        _check(len({im.size for im in maps})==1,"Light sources must share dimensions")
        strips = [Image.new("RGBA",original.size) for _ in keys]
        fx = cfg.get("effect")
        if fx:
            effect = self.load(fx["source"])
            _check(len(fx["frames"])==cols*rows,"Effect frame count mismatch")
        rec.update(cell=(w,h),grid=(cols,rows))
        for i,frame in enumerate(cfg["frames"]):
            box = _box(maps[0],cfg.get("source_grid",[1,1]),frame)
            dest = _box(original,cfg["grid"],i)
            cells = [im.crop(box) for im in maps]
            rect = _rect(cfg.get("rect",[0,0,w,h]),(w,h))
            crop = cells[0].getbbox() if cfg.get("trim") else (0,0,*cells[0].size)
            _check(crop, "Empty light diffuse frame")
            dims = (rect[2]-rect[0],rect[3]-rect[1])
            for j,(strip,cell) in enumerate(zip(strips,cells)):
                tile = Image.new("RGBA",(w,h))
                tile.paste(_fit(cell.crop(crop),dims,cfg.get("mode","fill")),rect)
                if fx and j!=1:
                    left,top,right,bottom = _rect(fx["rect"],tile.size)
                    piece = effect.crop(_box(effect,fx["source_grid"],fx["frames"][i]))
                    tile.alpha_composite(_fit(piece,(right-left,bottom-top)),(left,top))
                strip.paste(tile,dest)
            rec["cells"].append(dict(index=i,frame=frame,effect_frame=fx["frames"][i] if fx else None))
        rec["outputs"] = [self.save(n,s) for n,s in zip(names,strips)]

    def map_target(self,cfg):
        kind, path = cfg["kind"], _name(cfg["path"])
        original = self.load(path,True)
        if kind in ("sheet","light"):
            for resource in self.resources:
                for sprite in resource["sprites"]:
                    if sprite["texture"]==path:
                        _check(list(cfg["grid"])==sprite["grid"], f"Sprite2D grid mismatch for {path}")
        rec = dict(kind=kind,path=path,size=original.size,cells=[],mapping=cfg)
        if kind=="light":
            self.light(cfg,original,rec)
        else:
            if kind=="atlas":
                _check(cfg.get("regions"),"Specify atlas replacement regions")
                result = self.regions(cfg,original.copy(),rec,True)
            else:
                _check(kind in {"sheet","overlay","patch"},"Unknown target kind")
                result = getattr(self,kind)(cfg,original,rec)
            rec["outputs"] = [self.save(path,result)]
        self.report["targets"].append(rec)

    def finish(self):
        result = self.report
        result["complete"] = not bool(result["missing"])
        summary = ["# Godot texture mapping", "", "Dry run" if self.dry else "Texture export", "",
                   "| Type | Target | Size | Mapped entries |","|---|---|---|---|"]
        for r in result["targets"]:
            summary.append(f"| {r['kind']} | {r['path']} | {r['size'][0]} × {r['size'][1]} | {len(r['cells'])} |")
        summary.extend(["","## Missing states",""])
        summary.extend(f"- {m['path']} slot {m['index']} — {m['state']}" for m in result["missing"])
        summary.extend(["","## Review",""]+["- "+x for x in result["warnings"]])
        (self.folder/"mapping.json").write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf8")
        (self.folder/"mapping.md").write_text("\n".join(summary)+"\n",encoding="utf8")
        return result


def run(project, sources, layout, output, *, dry_run=False):
    """Read a scoped snapshot and write a new texture overlay or report only."""
    project, sources, output = (Path(p).resolve() for p in (project,sources,output))
    _check(project.is_dir() and sources.is_dir(),"Missing project or source directory")
    _check(not any(output.is_relative_to(p) for p in (project,sources)), "Output must be outside both inputs")
    if output.exists():
        raise FileExistsError(output)
    _check(isinstance(layout,dict) and isinstance(layout.get("targets",[]),list)
           and len(layout.get("targets",[]))<=256,"Expected a layout with up to 256 targets")
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)/"result"
        stage.mkdir()
        try:
            engine = Mapper(project,sources,layout,stage,dry_run)
            for cfg in layout.get("targets",[]):
                engine.map_target(cfg)
            report = engine.finish()
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
            raise ValueError(f"Invalid layout field {exc}") from exc
        stage.rename(output)
    return report


def run_staged(output, jobs, packs, body):
    """API boundary. Never accept host directories, output paths or executable inputs."""
    from uuid import uuid4
    spec = body.get("layout")
    _check(isinstance(spec,dict), "Expected layout object")
    target_id, source_id = spec.get("target_id"), body.get("job_id")
    kind = spec.get("source_kind","job")
    dry = body.get("dry_run",spec.get("dry_run",True))
    _check(kind in ("job","pack") and type(dry) is bool,"Invalid source kind or dry_run")
    for value in (target_id,source_id):
        _check(isinstance(value,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,160}",value),"Invalid folder ID")
    source = (jobs if kind=="job" else packs)/source_id
    snapshot = output/"retarget_inputs"/target_id
    dest = output/"retargeted"/uuid4().hex
    for p in (snapshot,source,dest):
        _check(p.resolve()==p.absolute(), "Staged paths cannot traverse links")
    report = run(snapshot,source,dict(spec,source_job=source_id),dest,dry_run=dry)
    return dict(ok=True,folder=dest.relative_to(output.parent).as_posix(),report=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("project","source","layout","out"):
        parser.add_argument("--"+flag,type=Path,required=True)
    parser.add_argument("--dry-run",action="store_true")
    args=parser.parse_args()
    try:
        result = run(args.project,args.source,json.loads(args.layout.read_text(encoding="utf-8-sig")),
                     args.out,dry_run=args.dry_run)
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
    print(json.dumps({"report":str(args.out/"mapping.json"),"missing":len(result["missing"]),
                      "warnings":len(result["warnings"]),"dry_run":args.dry_run}))


if __name__=="__main__":
    main()
