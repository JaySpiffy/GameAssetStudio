"""Cheap, conservative checks of the requested use. Never an artistic sign-off."""
from pathlib import Path
import re

import numpy as np
from PIL import Image
from scipy import ndimage


def _crop(image):
    rgba = image.convert("RGBA")
    bounds = rgba.getchannel("A").point(lambda p: 255 if p > 80 else 0).getbbox()
    return rgba.crop(bounds) if bounds else rgba


def _feature(image):
    rgb = np.asarray(_crop(image).resize((64, 96)), dtype=float)
    rgb[:, :, :3] *= rgb[:, :, 3:] / 255
    return rgb


def _colors(image):
    hsv = np.asarray(image.convert("HSV"))
    mask = (np.asarray(image.getchannel("A")) > 160) & (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 85)
    hist = np.bincount((hsv[:, :, 0][mask].astype(int) * 12) // 256, minlength=12)
    return hist / max(1, (np.asarray(image.getchannel("A")) > 160).sum())


def still(image, prompt, reference=None, full_bleed=False):
    issues, checks, unknown = [], [], []
    prompt = prompt.lower()
    subject = _crop(image)
    if not full_bleed:
        if (re.search(r"horizontal (?:long |front )?(?:edges?|planks?|facade|bottom wall)|screen[- ]parallel|square to front|0-degree yaw|side[ -]?(?:view|elevation|scroll)", prompt)
                and re.search(r"counter|desk|table|cabinet|shelf|crate|bookcase|chest|bench|floor|girder|platform|building|facade", prompt)):
            checks.append("screen alignment")
            if horizontal_skew(subject):
                issues.append(("prop_skew", "Long outline edges slope despite a screen-parallel brief. Check the placement grid."))
        checks.append("cutout")
        data = np.asarray(subject)
        fg = data[:, :, 3] > 80
        edge = fg & ~ndimage.binary_erosion(fg, iterations=max(1, max(subject.size)//150))
        pale = data[:, :, :3].min(axis=2) > 219
        ratio = float(pale[edge].mean()) if edge.any() else 0
        if fg.mean() > .88 and ratio > .17:
            issues.append(("background_rectangle", "An opaque pale rectangle surrounds the cutout."))
        elif ratio > .035 and pale[fg].mean() < .4:
            issues.append(("white_outline", f"Pale keyline on {ratio:.0%} of the cutout rim. Inspect on dark ground."))
    portrait = re.search(r"\b(portrait|close[- ]up bust|headshot)\b", prompt)
    if portrait:
        checks.append("portrait framing")
        a = np.asarray(subject.getchannel("A")) > 80
        bottom = a[int(.82*len(a)):]
        if subject.width / subject.height < .62 or bottom.mean() < .42:
            issues.append(("portrait_framing", "Narrow or divided lower silhouette suggests a full figure instead of a bust."))
        else:
            unknown.append("Confirm bust crop and face scale")
    side = re.search(r"\b(left|right)[- ](?:facing|profile|view)|(?:facing|pointing to|toward) (?:the )?(left|right)\b", prompt)
    if reference is not None and not full_bleed:
        ref = _crop(reference)
        if not re.search(r"recolou?r|change (?:only )?(?:the )?colou?r|repaint|retint", prompt):
            checks.append("reference colour")
            old, new = _colors(ref), _colors(subject)
            loss = old - new - .45 * (np.roll(new, 1) + np.roll(new, -1))
            gain = new - old - .45 * (np.roll(old, 1) + np.roll(old, -1))
            # A rear view can reveal more of a colour already dominant on the side.
            gain[old > .08] = 0
            if gain.max() > .19 and loss.max() <= .095:
                issues.append(("colour_drift", f"New saturated colour covers {gain.max():.0%} more foreground than the reference."))
            elif loss.max() > .095 or np.maximum(loss, 0).sum() > .18:
                issues.append(("colour_drift", f"Lost {max(0, loss.max()):.0%} foreground coverage in a reference colour family."))
        if side:
            target = (side.group(1) or side.group(2))
            x, y = _feature(subject), _feature(ref)
            direct, mirror = np.mean(abs(x-y)), np.mean(abs(x-y[:, ::-1]))
            checks.append("profile comparison")
            # The angle of a previously saved anchor is not always known.
            anchor = re.search(r"(?:^|[_-])(r|l|right|left)(?:[_-]|$)", Path(str(reference.info.get("source", ""))).stem.lower())
            if anchor and ((target[0] != anchor.group(1)[0] and direct < mirror * .92)
                           or (target[0] == anchor.group(1)[0] and mirror < direct * .92)):
                issues.append(("facing_mismatch", f"Requested {target}, profile comparison suggests the opposite direction."))
            else:
                unknown.append(f"Verify {target} facing and asymmetric details")
    elif side:
        unknown.append("Facing could not be verified without a labelled reference")
    return review(checks, [(0, *issue) for issue in issues], unknown)


def review(checks, issues, unknown=()):
    return {"status": "flagged" if issues else "pending", "checks": checks,
            "unverified": list(unknown) + ["Artist sign-off"],
            "findings": [{"frame": i, "code": code, "reason": why} for i, code, why in issues]}


def extra_subjects(frames):
    """Find separate sizeable silhouettes before selecting any face region."""
    flagged = []
    coverage_history = []
    for i, image in enumerate(frames):
        mask = np.asarray(image.convert("RGBA"))[:,:,3] >= 128
        # Two actors may touch. Look for a new, coherent colour region beside
        # the original figure as well as fully detached silhouettes.
        hsv = np.asarray(image.convert("HSV"))
        hue = hsv[:,:,0] // 8
        bright = mask & (hsv[:,:,1] >= 105) & (hsv[:,:,2] >= 95)
        coverage = np.bincount(hue[bright], minlength=32) / max(1, mask.sum())
        coverage_history.append(coverage)
        if i == 0:
            baseline = coverage
        elif mask.any():
            ys,xs = np.where(mask)
            gained = (coverage > 4 * baseline) & (coverage - baseline > .04)
            if not gained.any():
                gained = (coverage - baseline > .025) & (baseline < .005)
            colour = gained | np.roll(gained,1) | np.roll(gained,-1)
            novel, n = ndimage.label(bright & colour[hue], structure=np.ones((3,3)))
            if n:
                sizes = np.bincount(novel.ravel())
                idx = 1 + sizes[1:].argmax()
                if sizes[idx] >= max(50, mask.sum()*.045):
                    yy,xx = np.where(novel == idx)
                    if (np.ptp(yy) >= .24*np.ptp(ys) and
                            abs(xx.mean()-xs.mean()) > .20*np.ptp(xs)):
                        # A partially hidden figure can precede the first clear silhouette.
                        # Trace a short uninterrupted rise in that same colour family.
                        for j in range(i-1, max(0, i-4), -1):
                            if (coverage_history[j] - baseline)[colour].sum() < .015:
                                break
                            flagged.append(j)
                        flagged.append(i)
                        continue
        labels, count = ndimage.label(mask, structure=np.ones((3,3)))
        if count < 2:
            continue
        sizes = np.bincount(labels.ravel())[1:]
        boxes = ndimage.find_objects(labels)
        heights = np.array([y.stop-y.start for y,x in boxes])
        primary = sizes.argmax()
        large = (sizes >= max(35,sizes[primary]*.07)) & (heights >= heights[primary]*.38)
        if large.sum() >= 2:
            flagged.append(i)
    return sorted(set(flagged))


def lost_head_identity(anchor, view):
    """Compare headwear mass and colour independently of facing, scale and background."""
    from studio_runtime.pixel_editor import srgb_to_oklab
    def profile(im):
        a = np.asarray(im.convert("RGBA"))
        y = np.where(a[:,:,3] >= 128)[0]
        if not len(y):
            return None
        band = a[y.min():y.min()+max(1,round(.28*(np.ptp(y)+1)))]
        lab = srgb_to_oklab(band[band[:,:,3]>=128,:3])
        return lab.mean(axis=0), np.mean(lab[:,0]>.79), np.quantile(lab[:,0],.85)
    first, other = profile(anchor), profile(view)
    if first is None or other is None:
        return True
    a, bright, q = first
    b, retained, r = other
    return bool(np.linalg.norm(a-b)>.155 or
                (bright>.16 and retained<bright*.45 and (q-r>.075 or np.linalg.norm(a[1:]-b[1:])>.023)))


def reversed_strike(frame, facing):
    """Flag a strong wrong-side reach relative to the helmet, not the canvas centre."""
    if facing not in ("e","east","w","west"):
        return False
    alpha = np.asarray(_crop(frame))[:,:,3]>=128
    if facing in ("w","west"):
        alpha = alpha[:,::-1]
    height = len(alpha)
    crown = np.where(alpha[:round(.22*height)])[1]
    reach = np.where(alpha[round(.22*height):round(.58*height)])[1]
    if not crown.size or not reach.size:
        return False
    middle = np.median(crown)
    return bool(middle-reach.min()>.30*height and 2*middle-reach.min()-reach.max()>.12*height)


def strike_extension(anchor, frame):
    """Inspect both ends of an extended forearm. Ignore the coat, legs and matching gear."""
    from scipy.ndimage import label
    def unusual(im):
        mask = np.asarray(_crop(im.convert("RGBA")))[:,:,3]>=128
        h,w = mask.shape
        if h < 20:
            return False
        labels,n = label(mask,np.ones((3,3)))
        areas = np.bincount(labels.ravel())[1:]
        if not n:
            return False
        main = areas.argmax()+1
        ys,xs = np.where(labels==main)
        if not len(xs):
            return False
        for i in np.where(areas>h*h*.002)[0]+1:
            y,x = np.where(labels==i)
            if .12*h<y.mean()<.65*h and (x.mean()<xs.min() or x.mean()>xs.max()):
                return True
        # A round terminal mass appreciably wider than the connecting wrist.
        band = (labels==main)[int(.12*h):int(.68*h)]
        for side in (band,band[:,::-1]):
            widths = side.sum(axis=0)
            nz = np.flatnonzero(widths)
            if not len(nz):
                continue
            widths = widths[nz[0]:]
            tip = widths[:max(2,round(.12*h))]
            wrist = widths[round(.12*h):round(.21*h)]
            if len(wrist) and .155*h<tip.max()<.39*h and 0<np.median(wrist)<.68*tip.max():
                return True
        return False
    return unusual(frame) and not unusual(anchor)


def turnaround(images, *, overhead=False, hero="n"):
    """Conservative review signals, not identity certification. Bind review to exact poses."""
    import hashlib
    digest = hashlib.sha256()
    flags = {}
    def metrics(im):
        im = _crop(im)
        a = np.asarray(im.resize((64, 64)), dtype=float)
        head = a[:32]
        fg = head[:,:,3] > 128
        warm = fg & (head[:,:,0] > 110) & (head[:,:,0] > 1.35 * head[:,:,2])
        profile = warm.reshape(4, -1).mean(axis=1)
        return im.width/im.height, fg[:16].mean(), profile, head
    for d, im in sorted(images.items()):
        digest.update(f"{d}:{im.size}".encode())
        digest.update(im.convert("RGBA").tobytes())
    if overhead and images:
        from studio_runtime.directional_character import COMPASS, overhead_view
        def surface(im):
            crop = _crop(im.convert("RGBA"))
            arr = np.asarray(crop.resize((60,60)),dtype=float)
            return np.dstack((arr[:,:,:3]*arr[:,:,3:]/255,arr[:,:,3])),crop.width/crop.height
        ref = images.get(hero)
        if ref is None:
            return dict(hold=True,flags={hero:["missing_compass_anchor"]},digest=digest.hexdigest())
        targets = {d:surface(overhead_view(ref,hero,d)) for d in COMPASS[::2] if d in images}
        for d,im in images.items():
            actual,ratio = surface(im)
            reference,expected = surface(overhead_view(ref,hero,d))
            error = np.abs(actual-reference).mean()
            closest = min([np.abs(actual-other).mean() for key,(other,_) in targets.items() if key!=d] or [255])
            problems = []
            if not .71 < ratio/expected < 1.41 or ratio < .52:
                problems.append("pitch_drift")
            if d!=hero and (closest < error+1 or error>52):
                problems.append("compass_drift")
            if problems:
                flags[d]=problems
    elif "s" in images and "n" in images:
        front = images["s"]
        aspect, crown, cues, head = metrics(front)
        for d, view in images.items():
            if d == "s":
                continue
            ratio, cap, face, top = metrics(view)
            issues = []
            if d == "n" and (np.abs(top-head).mean() < 6 or
                             (cues.max() > .12 and np.abs(cues-face).max() < .055)):
                issues.append("rear_facing_risk")
            if not .74 <= ratio/aspect <= 1.45:
                issues.append("proportion_drift")
            if crown > .45 and cap < crown*.7:
                issues.append("headwear_loss")
            if costume_change(front, view):
                issues.append("wardrobe_drift")
            if issues:
                flags[d] = issues
    if not overhead and hero in ("e","w"):
        opposite = "w" if hero=="e" else "e"
        if hero in images and opposite in images and lost_head_identity(images[hero],images[opposite]):
            flags.setdefault(opposite,[]).append("head_identity_drift")
    return dict(hold=bool(flags), flags=flags, digest=digest.hexdigest())


def costume_change(hero, view):
    """A large colour exchange across the torso needs review, including on a plausible back view."""
    def torso(im):
        crop = _crop(im)
        return _colors(crop.crop((0, round(crop.height*.24), crop.width, max(1, round(crop.height*.71)))))
    delta = torso(view) - torso(hero)
    # Group adjacent hues to tolerate small lighting shifts.
    pairs = delta + np.roll(delta, 1)
    return bool(pairs.max() > .17 and pairs.min() < -.22)


def wardrobe(frame):
    """Compare occupied area within body bands, independent of sheet scale and padding."""
    r, g, b, alpha = np.asarray(_crop(frame).resize((100, 100)), dtype=float).transpose(2, 0, 1)
    solid = alpha > 120
    warm = solid & (r > 1.36*g) & (r > 1.24*b) & (r > 75)
    pale = solid & (g > 109) & (b > 97) & (abs(r-b) < 66)
    return (warm[5:24].mean(), pale[39:55].mean(), solid[68:78,30:70].mean())


def continuity(frames, reference, rear):
    # Compare the head in its own box so leg spread or a changing cloak
    # cannot move the sampling window horizontally. Flag isolated deviations
    # from the anchor and the rest of the cycle, not uniform style changes.
    def head(image):
        body = _crop(image)
        return _feature(body.crop((0, 0, body.width, max(1, round(body.height*.26)))))

    anchor = head(reference)
    distances = [np.abs(head(frame) - anchor).mean() for frame in frames]
    usual = np.median(distances) if distances else 0
    face, sleeves, hem = wardrobe(reference)
    for i, frame in enumerate(frames):
        if len(frames) >= 3 and distances[i] > max(24, usual * 2):
            yield i, "head_pose_outlier", "Head differs from the anchor and most other poses. Check facing, hair and headwear."
        skin, pale, filled = wardrobe(frame)
        if rear and skin > max(face * 1.8, face + .065):
            yield i, "rear_facing_risk", "New warm face-sized patch in rear head silhouette. Check for a turn towards camera."
        if hem > .95 and filled < .65:
            yield i, "hem_split", "The solid lower garment opens between the legs. Check for skirt-to-trousers drift."
        if pale > max(sleeves * 1.85, sleeves + .09):
            yield i, "sleeve_ghost", "Extra pale material crosses the torso. Check for doubled sleeves or ghost arms."


def horizontal_skew(image):
    """Use long silhouette edges. Ignore the diagonal braces inside a crate."""
    alpha = np.asarray(_crop(image).resize((160, 160)))[:, :, 3] > 100
    x = np.flatnonzero(alpha.any(axis=0))
    if len(x) < 120:
        return False
    for mask in (alpha, alpha[::-1]):
        y = mask.argmax(axis=0)
        for start in range(4, 85, 8):
            xs = x[start:start+68]
            if len(xs) < 60:
                continue
            slope, intercept = np.polyfit(xs, y[xs], 1)
            if .22 < abs(slope) < 1.8 and np.median(abs(y[xs]-xs*slope-intercept)) < 3:
                return True
    return False


def cell_findings(frames, quadruped):
    """Screen for incursions at cuts and sustained surplus paw-width runs."""
    for i, im in enumerate(frames):
        fg = np.asarray(im.convert("RGBA").getchannel("A")) >= 128
        h, w = fg.shape
        crossing = not fg.all() and any(edge.mean() > .045 for edge in (fg[:,0], fg[:,-1], fg[0], fg[-1]))
        orphan = False
        if quadruped and not crossing:
            # A clipped neighbouring paw may be moved inwards by cutout padding.
            labels, count = ndimage.label(fg, structure=np.ones((3,3)))
            if count > 1:
                areas = np.bincount(labels.ravel())[1:]
                main = int(areas.argmax())
                for j, (ys, xs) in enumerate(ndimage.find_objects(labels)):
                    if j == main or areas[j] < .012*areas[main]:
                        continue
                    if ys.start > .6*h and (xs.stop < .18*w or xs.start > .82*w):
                        orphan = True
                        break
        if crossing or orphan:
            yield i, "neighbor_bleed", "Paint crosses the cell boundary or a detached paw sits in the margin."
        if not quadruped or not fg.any():
            continue
        box = Image.fromarray(fg).getbbox()
        x, y, r, b = box
        legs = fg[y:b, x:r]
        rows = 0
        for row in legs[int(.78*len(legs)):int(.94*len(legs))]:
            runs = np.flatnonzero(np.diff(np.r_[False, row, False])).reshape(-1,2)
            if np.count_nonzero(runs[:,1]-runs[:,0] > .04*(r-x)) > 4:
                rows += 1
        if rows >= max(2, .025*len(legs)):
            yield i, "extra_limb", "More than four leg-width supports. Check for a copied paw or neighbor pose."


def mask_findings(frames):
    """Compare occupancy in registered subject space, measure defects in native pixels."""
    if len(frames) < 3:
        return
    def mask(im):
        return np.asarray(im.convert("RGBA").getchannel("A")) >= 128

    def register(arr, box):
        crop = Image.fromarray(arr).crop(box)
        return np.asarray(crop.resize((96, 96), Image.Resampling.NEAREST), bool)

    records = []
    for im in frames:
        fg = mask(im)
        box = Image.fromarray(fg).getbbox() or (0, 0, *im.size)
        holes = ndimage.binary_fill_holes(fg, structure=ndimage.generate_binary_structure(2, 1)) & ~fg
        records.append((int(fg.sum()), int(holes.sum()), register(fg, box), register(holes, box)))
    typical = np.median([r[0] for r in records])
    baseline = np.median([r[1] for r in records])
    core = ndimage.binary_erosion(np.mean([r[2] for r in records], axis=0) >= .6, iterations=2)
    for i, (area, count, fg, holes) in enumerate(records):
        if count - baseline > max(12, .03 * typical) and (holes & core).sum() > .45 * holes.sum():
            yield i, "interior_mask_hole", f"{count} enclosed transparent pixels in normally painted area."
        elif area < .895 * typical and (core & ~fg).sum() > .08 * core.sum():
            yield i, "coverage_loss", f"Lost {1-area/max(1,typical):.1%} of typical coverage after registration."


def motion(frames, name, reference=None, body_type="", facing="", headroom=None):
    subjects = [(i, "extra_figure_suspected", "Extra silhouette or new foreground colour mass. Check for a bystander before tracking faces.")
                for i in extra_subjects(frames)]
    subjects.extend(cell_findings(frames, body_type == "quadruped"))
    subjects.extend(mask_findings(frames))
    checks = ["foreground subject count", "registered mask coverage"]
    if headroom is not None:
        checks.append("raw top edge and packed headroom")
        for i,im in enumerate(frames):
            count = headroom[i] if i<len(headroom) else None
            if count:
                subjects.append((i,"helmet_clipped",f"{count} foreground pixels touch the raw top edge before cutout padding."))
            elif np.any(np.asarray(im.convert("RGBA"))[:int(np.ceil(.04*im.height)),:,3]>=128):
                subjects.append((i,"headroom","Less than 4% clear space above the packed subject."))
    from studio_runtime import mechanical
    if reference is not None and (isinstance(reference, Image.Image) or Path(reference).is_file()):
        ref = reference if isinstance(reference, Image.Image) else Image.open(reference).convert("RGBA")
        if re.search(r"attack|strike|punch|tap",name,re.I) and body_type not in ("quadruped","multi_legged"):
            if facing in ("e","w","east","west"):
                checks.append("lateral strike direction")
                subjects.extend((i,"reversed_strike","The extended arm points opposite the requested facing.")
                                for i,f in enumerate(frames) if reversed_strike(f,facing))
            checks.append("strike silhouette extension")
            subjects.extend((i,"strike_extension","Check for an extra object beyond the fist.")
                            for i,f in enumerate(frames) if strike_extension(ref,f))
        if mechanical.machine_hint(name,body_type) or mechanical.pads(ref):
            subjects.extend(mechanical.findings(ref, frames, name.split()[-1] if name.strip() else ""))
            checks.append("mechanical contours and supports")
        elif (body_type or "").lower() in ("human", "humanoid", "biped") and re.search(r"walk|run", name, re.I):
            rear = bool(re.search(r"(?:^|[ _-])(n|north|rear|back)(?:$|[ _-])", name, re.I))
            subjects.extend(continuity(frames, ref, rear))
            checks.append("head, hem and sleeve continuity")
    if not re.search(r"\b(land(?:ing)?|hurt|attack|jump|tap|press|lift|strike|recoil)\b",
                     re.sub(r"[_-]", " ", name.lower())):
        return review(checks, subjects, ["Motion intent"])
    masks = [np.asarray(_crop(f).resize((48, 80)))[:, :, 3] > 100 for f in frames]
    change = [float((x ^ y).sum() / max(1, (x | y).sum())) for x, y in zip(masks, masks[1:])]
    issues = subjects
    if not change or (np.median(change) < .052 and max(change) < .105):
        i = int(np.argmin(change)) + 1 if change else 0
        issues.append((i, "weak_action", f"Frames 0–{len(frames)-1} show little pose change after removing scale and translation. Median silhouette change {np.median(change) if change else 0:.1%}."))
    if frames and re.search(r"\bland(?:ing)?\b", re.sub(r"[_-]", " ", name.lower())):
        boxes = [f.convert("RGBA").getchannel("A").point(lambda v: 255 if v > 100 else 0).getbbox()
                 for f in frames]
        if all(boxes):
            heights = [b[3] - b[1] for b in boxes]
            peak = int(np.argmin(heights))
            if min(heights) > heights[0] * .95:
                issues.append((peak, "landing_compression",
                               "No clear compression below the starting height. Check the knee bend at contact."))
            if boxes[0][3] < frames[0].height - 2:
                for index, (box, frame) in enumerate(zip(boxes, frames)):
                    if box[3] == frame.height:
                        issues.append((index, "landing_floor_edge",
                                       "Silhouette reaches the bottom of the cell. Check for cropped feet."))
                        break
    for i in range(1, len(change)):
        if change[i] > .38 and change[i] > 2.4 * max(.04, float(np.median(change))):
            issues.append((i+1, "pose_pop", f"Abrupt silhouette change from frame {i} to {i+1}."))
    return review(checks + ["action silhouette"], issues, ["Contact, foot placement and facial continuity"])


def approved(result):
    return bool(result and result.get("status") == "approved" and not result.get("findings"))


def attach(qa, result):
    """Keep the measured technical score separate from the human decision."""
    qa["visual_review"] = result
    qa["technical_checks"] = {"score": qa["qa_score"], "grade": qa["qa_grade"], "flags": list(qa["qa_flags"])}
    for finding in result["findings"]:
        if finding["code"] not in qa["qa_flags"]:
            qa["qa_flags"].append(finding["code"])
    if result["findings"]:
        qa["qa_grade"] = "warn" if qa["qa_grade"] == "pass" else qa["qa_grade"]
        qa["qa_advisory"] = " ".join(f"Frame {f['frame']}: {f['reason']}" for f in result["findings"])
    # A technical measurement cannot stand in for a visual decision.
    if not approved(result):
        qa["qa_score"] = None
    return qa
