"""CPU-only evidence against whole-sprite motion; never certifies anatomy or gait."""
from __future__ import annotations
import numpy as np
import re


NON_STRIDING = frozenset(("floating", "flying", "swimming", "serpentine", "amorphous"))


def motion_review_policy(metadata, fallback_name=""):
    """Apply limb evidence only to locomotion, with explicit non-locomotion intent."""
    contract = str(metadata.get('motionContract') or metadata.get('motion_contract') or '').lower()
    if contract in {'subtle_idle', 'rigid_mechanical', 'intentional_effect', 'articulated_aerial'}:
        return {'required': False, 'reason': 'explicit_' + contract, 'contract': contract}
    if not contract and metadata.get("bodyType") in NON_STRIDING:
        return {'required': False, 'reason': 'no_ground_stride', 'contract': contract}
    name = str(metadata.get('action') or metadata.get('name') or metadata.get('clip_name') or fallback_name).lower()
    locomotion = bool(re.search(r'(?<![a-z])(walk|walking|run|running|crawl|crawling|trot|gallop)(?![a-z])', name))
    required = contract == 'articulated_locomotion' or locomotion
    return {'required': required, 'reason': 'articulated_locomotion' if required else 'not_locomotion', 'contract': contract}


def review_articulation(frames, *, required=False):
    result={'status':'not_assessed','human_review_required':True,
            'scope':'Affine-compensated lower-silhouette change only; not leg tracking, foot-contact or identity verification',
            'pairs':[]}
    if not required:
        return result
    if len(frames)<2:
        return {**result,'status':'insufficient_frames','flags':['insufficient_animation_frames']}
    try:
        import cv2
    except ImportError:
        return {**result,'status':'unavailable','flags':['articulation_review_unavailable'],
                'dependency':'opencv-python-headless',
                'action':'Install the declared CPU QA dependency or rebuild the Studio image; no articulation conclusion was made.'}
    # Fixed common canvas; never change authored pixels or write repaired frames.
    masks=[(np.asarray(f.convert('RGBA'))[:,:,3]>128).astype(np.float32) for f in frames]
    if len({m.shape for m in masks})!=1 or any(m.sum()<16 for m in masks):
        return {**result,'status':'insufficient_foreground','flags':['articulation_review_unavailable']}
    reference=masks[0];ys,xs=np.where(reference>0)
    cut=int(ys.min()+0.55*(ys.max()-ys.min()+1));lower=np.zeros_like(reference);lower[cut:]=1
    pairs=[]
    for i,current in enumerate(masks[1:],start=1):
        warp=np.eye(2,3,dtype=np.float32)
        try:
            correlation,warp=cv2.findTransformECC(reference,current,warp,cv2.MOTION_AFFINE,
                (cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,80,1e-5),None,3)
            aligned=cv2.warpAffine(current,warp,(reference.shape[1],reference.shape[0]),
                flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_CONSTANT)
            aligned_mask=(aligned>0.5).astype(np.uint8)
            ref_mask=reference.astype(np.uint8)
            union=np.maximum(ref_mask,aligned_mask)*lower
            # Ignore a 1.5px resampling edge, not meaningful limb displacement.
            to_aligned=cv2.distanceTransform(1-aligned_mask,cv2.DIST_L2,3)
            to_reference=cv2.distanceTransform(1-ref_mask,cv2.DIST_L2,3)
            unmatched=((ref_mask>0)&(to_aligned>1.5))|((aligned_mask>0)&(to_reference>1.5))
            residual=float((unmatched*lower).sum()/max(1.,union.sum()))
            raw_union=np.maximum(reference,current)*lower
            raw=float((np.abs(reference-current)*lower).sum()/max(1.,raw_union.sum()))
            pairs.append({'frame':i,'registered_lower_change':round(residual,5),'raw_lower_change':round(raw,5),
                          'affine_correlation':round(float(correlation),5),'affine':warp.round(5).tolist()})
        except cv2.error:
            pairs.append({'frame':i,'registration_failed':True})
    valid=[p for p in pairs if not p.get('registration_failed')]
    # Strong negative evidence only. Positive residual can be deformation/occlusion;
    # it must never be labelled a verified walk or independently moving legs.
    if len(valid)!=len(pairs):status='registration_uncertain';flags=['articulation_review_unavailable']
    elif max(p['registered_lower_change'] for p in valid)<0.06:
        status='no_independent_lower_motion';flags=['rigid_sprite_motion']
    else:status='nonrigid_change_requires_review';flags=[]
    return {**result,'status':status,'flags':flags,'pairs':pairs}
