"""Bind one physical GPU before importing any ML framework. Standard library only."""
import csv
import os
import re
import subprocess
import sys

FIELDS = "index,uuid,name,memory.total,driver_version,compute_cap"
HINT = "Switch GPUs in Setup Wizard or set STUDIO_CUDA_DEVICE in .env and run docker compose up -d."


def query(fields, device=None):
    args = ["nvidia-smi"]
    if device is not None:
        args.extend(["-i", str(device)])
    result = subprocess.run(args + ["--query-gpu=" + fields, "--format=csv,noheader,nounits"],
                            capture_output=True, text=True, timeout=3, check=True)
    return result.stdout


def parse_inventory(text):
    cards = []
    for fields in csv.reader(text.splitlines(), skipinitialspace=True):
        if len(fields) != 6:
            continue
        index, uuid, name, total, driver, cap = (f.strip() for f in fields)
        if not index.isdecimal() or not total.isdecimal() or not re.fullmatch(r"\d+\.\d+", cap):
            continue
        capability = tuple(map(int, cap.split(".")))
        compatible = (int(total) >= 11776 and capability >= (7, 5)
                      and driver.split(".")[0].isdigit() and int(driver.split(".")[0]) >= 580)
        cards.append(dict(index=int(index), uuid=uuid if uuid.startswith("GPU-") else "",
                          name=name, memory_total_mb=int(total), driver_version=driver,
                          compute_cap=cap, compatible=compatible))
    return cards


def inventory():
    try:
        return parse_inventory(query(FIELDS))
    except (OSError, subprocess.SubprocessError):
        return []


def choose(cards, selector="auto"):
    selector = str(selector).strip()
    if selector.lower() == "auto":
        eligible = [c for c in cards if c["compatible"]]
        if not eligible:
            raise ValueError("No supported NVIDIA device. Check the driver and available GPU models.")
        return max(eligible, key=lambda c: (c["memory_total_mb"],
                                          tuple(map(int, c["compute_cap"].split("."))), -c["index"]))
    for card in cards:
        if selector == str(card["index"]) or (card["uuid"] and selector.lower() == card["uuid"].lower()):
            return card
    raise ValueError(f"GPU {selector!r} not found. Choose auto, a listed index or a full GPU UUID.")


def device_id(card):
    return card["uuid"] or str(card["index"])


def active_selector():
    # Inside the wrapper CUDA ordinal zero represents this physical UUID.
    visible = os.environ.get("CUDA_VISIBLE_DEVICES", "").partition(",")[0].strip()
    return visible or os.environ.get("STUDIO_CUDA_DEVICE", "auto") or "auto"


def smi_command():
    selector = active_selector()
    if selector == "auto":
        cards = inventory()
        if not cards:
            return ["nvidia-smi"]
        selector = device_id(choose(cards))
    return ["nvidia-smi", "-i", selector]


def telemetry():
    cards = inventory()
    status = dict(available=False, gpus=cards, selected_gpu=None, gpu_switch_hint=HINT)
    if not cards:
        return status
    try:
        selected = choose(cards, active_selector())
        status.update(selected_gpu=selected, gpu_name=selected["name"],
                      vram_total_mb=selected["memory_total_mb"])
        raw = query("uuid,memory.used,utilization.gpu,temperature.gpu,power.draw", device_id(selected))
        # Some drivers return more than the requested row. Never borrow another board's stats.
        rows = list(csv.reader(raw.splitlines(), skipinitialspace=True))
        for row in rows:
            if len(row) != 5:
                continue
            if selected["uuid"] and selected["uuid"] != row[0].strip():
                continue
            if not selected["uuid"] and len(rows) != 1:
                continue
            status["vram_used_mb"] = int(float(row[1]))
            for field, value in zip(("gpu_util_pct","temp_c","power_w"), row[2:]):
                try:
                    status[field] = round(float(value), 1)
                except ValueError:
                    status[field] = None
            status["available"] = True
            break
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        status["error"] = str(exc)
    return status


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2 or args[0] != "--exec":
        raise SystemExit("Usage: python3 -m studio_runtime.gpu_select --exec COMMAND [ARG ...]")
    env = dict(os.environ, CUDA_DEVICE_ORDER="PCI_BUS_ID")
    cards = inventory()
    if cards:
        try:
            selected = choose(cards, env.get("STUDIO_CUDA_DEVICE") or "auto")
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        env["CUDA_VISIBLE_DEVICES"] = device_id(selected)
        print(f"[Studio] GPU {selected['index']} · {selected['name']} · {device_id(selected)}", flush=True)
    else:
        print("[Studio] GPU inventory unavailable. Keeping inherited CUDA visibility.", file=sys.stderr, flush=True)
    os.execvpe(args[1], args[1:], env)


if __name__ == "__main__":
    main()
