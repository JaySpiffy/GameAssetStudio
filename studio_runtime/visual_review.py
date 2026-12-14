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
        if (re.search(r"horizontal (?:long |front )?(?:edges?|planks?)|screen[- ]parallel|square to front", prompt)
                and re.search(r"counter|desk|table|cabinet|shelf|crate|bookcase|chest|bench", prompt)):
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


def motion(frames, name, reference=None, body_type=""):
    subjects = [(i, "extra_figure_suspected", "Extra silhouette or new foreground colour mass. Check for a bystander before tracking faces.")
                for i in extra_subjects(frames)]
    checks = ["foreground subject count"]
    from studio_runtime import mechanical
    if reference is not None and (isinstance(reference, Image.Image) or Path(reference).is_file()):
        ref = reference if isinstance(reference, Image.Image) else Image.open(reference).convert("RGBA")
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
