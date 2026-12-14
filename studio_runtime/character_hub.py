"""Read-only project index. Asset links come from registered sources, never name matching."""
import json
from pathlib import Path

from studio_runtime import directional_character as dc, model_ledger


def verified(ledger):
    rows = ledger.get("models") or []
    return bool(rows and not ledger.get("missing_receipts") and not ledger.get("history_incomplete")
                and all(r.get("verification") == "matched" and r.get("declared_license")
                        and len(str(r.get("sha256",""))) == 64 and r.get("sha256")==r.get("catalog_sha256")
                        and r.get("matches_installation") is not False
                        and all(h==r["sha256"] for h in r.get("executed_sha256",[])) for r in rows))


def collect(project, cid, jobs, kits, identity, scan):
    characters = []
    for key in project.get("linked_characters",[]):
        try:
            rec = identity(key)
        except FileNotFoundError:
            continue
        characters.append({k:rec.get(k) for k in ("character_id","display_name","hero_job_id","hero_file")})
    person = next((c for c in characters if c["character_id"]==cid),None)
    if cid and not person:
        raise ValueError("Select a character linked to this project")
    result = dict(characters=characters, anchors=[], anchor=None, variants=[], portraits=[], clips=[], kits=[])
    source = (person["hero_job_id"],person["hero_file"]) if person else None
    manifests = {}
    for jid in project.get("linked_jobs",[]):
        if (jobs/jid).resolve().parent != jobs.resolve() or Path(jid).name != jid:
            continue
        try:
            m = json.loads((jobs/jid/"manifest.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if m.get("projectId") and m["projectId"] != project["id"]:
            continue
        manifests[jid] = m

    # Resolve file-level ancestry before iterating newest first. A strip can
    # reference a bust that in turn references an earlier outfit.
    scans = {jid: scan(jid) for jid in manifests}
    linked = {source} if source else set()
    if source:
        for previous in identity(cid).get("hero_history", []):
            linked.add((previous["job"], previous["file"]))
        unresolved = {jid for jid, m in manifests.items() if m.get("characterId") in (None, "", cid)}
        while unresolved:
            before = len(unresolved)
            for jid in list(unresolved):
                m = manifests[jid]
                ref = (m.get("sourceJobId"), m.get("sourceHeroFile"))
                if ref not in linked and m.get("characterId") != cid:
                    continue
                linked.update((jid, item["file"]) for item in scans[jid]["assets"]
                              if item.get("file") and item["kind"] != "animation" and item["status"] == "ready")
                unresolved.remove(jid)
            if len(unresolved) == before:
                break

    # Track animation by job and clip so other characters in the same batch stay separate.
    included = set()
    repairs = {}
    for jid,m in manifests.items():
        for a in m.get("animations",[]):
            start = Path(str(a.get("start","")).replace("\\","/"))
            key = (jid,a["name"])
            if source and ((start.parent.name,start.name) in linked or
                           (m.get("characterId")==cid and not m.get("directionalKitId"))):
                included.add(key)
            elif a.get("repair"):
                repairs[key] = (a["repair"].get("parent"),a["name"])
    while True:
        children = {child for child,parent in repairs.items() if parent in included} - included
        if not children:
            break
        included.update(children)
    for jid,m in reversed(list(manifests.items())):
        data = scans[jid]
        ledger = (data.get("summary") or {}).get("model_ledger") or {}
        for item in data["assets"]:
            if item["status"] != "ready":
                continue
            row = {k:item.get(k) for k in ("id","name","file","seed","preview_url","sheet_url","cols",
                                          "frames","rows","fps","anim_mode","loop","review_state","qa_flags","approval_source")}
            row.update(job=jid,verified=verified(ledger))
            if item["kind"]=="animation":
                if (jid,row["name"]) in included:
                    try:
                        qa = json.loads((jobs/jid/"qa_report.json").read_text(encoding="utf8"))
                        findings = qa.get("assets",{}).get(item["id"],{}).get("visual_review",{}).get("findings",[])
                    except (ValueError,OSError,AttributeError):
                        findings = []
                    row["findings"] = findings
                    result["clips"].append(row)
            elif (jid,row["file"]) == source:
                result["anchor"] = row
                result["anchors"].append(row)
            elif m.get("portraitStrip") or any(s.get("portraitReference") for s in m.get("stills",[])):
                if (jid, row["file"]) in linked:
                    row["strip"] = row["name"]=="portrait_expressions"
                    result["portraits"].append(row)
            else:
                result["anchors"].append(row)
                if (jid, row["file"]) in linked:
                    result["variants"].append(row)

    if not source:
        return result
    for kid in reversed(project.get("linked_directional_kits",[])):
        kit = dc.get_directional_kit(kits,kid)
        if not kit or kit.get("project_id") != project["id"]:
            continue
        if (kit.get("source_job_id"),kit.get("source_file")) not in linked and kit.get("character_id")!=cid:
            continue
        dc.check_matrix(kits/kid,kit)
        entry = {k:kit.get(k) for k in ("id","name","direction_mode","directions","turnaround_review",
                                        "status","matrix","review_state","approval_source","actions","anim_mode","cloned_from")}
        entry["verified"] = verified(model_ledger.directional(kit,jobs,kits/kid))
        entry["flags"] = (kit.get("qa_summary") or {}).get("flags",[])
        entry["clips"] = kit.get("clips",[])
        result["kits"].append(entry)
    return result
