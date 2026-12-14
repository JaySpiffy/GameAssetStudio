"""Community 1.3.2 GPU routing and prompt contracts. No real inference required."""
import asyncio
import json
import os
from pathlib import Path
import subprocess

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
GPUS = """0, GPU-11111111-1111-1111-1111-111111111111, NVIDIA GeForce RTX 3060, 12288, 610.88, 8.6
1, GPU-22222222-2222-2222-2222-222222222222, NVIDIA GeForce RTX 3090, 24576, 610.88, 8.6"""
MIXED = GPUS + "\n2, GPU-33333333-3333-3333-3333-333333333333, RTX 5090, 24576, 610.88, 12.0"


def test_auto_and_manual():
    from studio_runtime import gpu_select as g
    rows = g.parse_inventory(GPUS)
    assert g.choose(rows)["index"] == 1
    assert g.choose(rows, "0") == rows[0]
    assert g.choose(rows, rows[1]["uuid"]) == rows[1]
    assert g.choose(g.parse_inventory(MIXED))["index"] == 2
    assert g.choose(g.parse_inventory(MIXED.replace("24576, 610.88, 12.0","16384, 610.88, 12.0")))["index"] == 1
    assert g.choose(list(reversed(g.parse_inventory(GPUS.replace("12288","24576")))))["index"] == 0
    assert g.choose(g.parse_inventory(MIXED.replace("12.0","5.1")))["index"] == 1
    for selector in ("-1", "3", "GPU-unknown", "0,1", "not a GPU"):
        with pytest.raises(ValueError):
            g.choose(rows,selector)


def test_launcher_before_import(monkeypatch):
    from studio_runtime import gpu_select as g
    monkeypatch.setattr(g,"inventory",lambda: g.parse_inventory(GPUS))
    monkeypatch.setenv("STUDIO_CUDA_DEVICE","1")
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES",raising=False)
    seen=[]
    monkeypatch.setattr(os,"execvpe",lambda exe,argv,env: seen.append((exe,argv,env)))
    g.main(["--exec","python3","main.py","--listen","0.0.0.0"])
    exe,argv,env=seen.pop()
    assert exe=="python3" and argv==["python3","main.py","--listen","0.0.0.0"]
    assert env["CUDA_VISIBLE_DEVICES"]==g.parse_inventory(GPUS)[1]["uuid"]
    assert env["CUDA_DEVICE_ORDER"]=="PCI_BUS_ID"
    monkeypatch.setattr(g,"inventory",lambda: [])
    g.main(["--exec","python3","-u"])
    assert "CUDA_VISIBLE_DEVICES" not in seen.pop()[2]
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES","2")
    g.main(["--exec","python3","-u"])
    assert seen.pop()[2]["CUDA_VISIBLE_DEVICES"]=="2"


def test_selected_telemetry_caps_and_memory(monkeypatch):
    from studio_runtime import gpu_select as g, gpu_caps, execution_policy
    from studio_ui import server
    targets=[]
    def smi(argv,**kw):
        if "-i" in argv:
            targets.append(argv[argv.index("-i")+1])
            if "--query-gpu=memory.total,memory.free" in argv:
                text="24576, 23576"
            elif "--query-gpu=uuid,memory.total,memory.used,memory.free" in argv:
                text=targets[-1]+", 24576, 1000, 23576"
            else:
                text=targets[-1]+", 1000, 20, 56, 36.4"
        else:
            text=MIXED
        return subprocess.CompletedProcess(argv,0,text)
    monkeypatch.setattr(subprocess,"run",smi)
    monkeypatch.delenv("STUDIO_CUDA_COMPUTE_CAP",raising=False)
    monkeypatch.setenv("STUDIO_CUDA_DEVICE","auto")
    rows=g.parse_inventory(MIXED)
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES",rows[1]["uuid"])
    gpu_caps.clear_gpu_caps_cache()
    try:
        t=asyncio.run(server._query_nvidia_smi())
        assert t["selected_gpu"]==rows[1] and t["gpus"]==rows
        assert "3090" in t["gpu_name"] and t["vram_used_mb"]==1000
        assert "STUDIO_CUDA_DEVICE" in t["gpu_switch_hint"]
        assert gpu_caps.detect_gpu_compute_capability()==(8,6)
        execution_policy.board_sample()
        assert execution_policy.arena_board_sample()["uuid"]==rows[1]["uuid"]
        assert targets and set(targets)=={rows[1]["uuid"]}
        monkeypatch.setenv("CUDA_VISIBLE_DEVICES","2")
        assert gpu_caps.detect_gpu_compute_capability()==(12,0)
    finally:
        gpu_caps.clear_gpu_caps_cache()


def test_compose_bootstrap():
    text=(ROOT/"docker-compose.yml").read_text(encoding="utf8")
    assert text.count("count: all")==3
    assert text.count("STUDIO_CUDA_DEVICE=${STUDIO_CUDA_DEVICE:-auto}")==3
    assert text.count("studio_runtime.gpu_select")==3
    assert "CUDA_VISIBLE_DEVICES=" not in text and "docker.sock" not in text


@pytest.mark.parametrize("side,toward,away",[("e","right","left"),("w","left","right")])
def test_cell_facing(monkeypatch,tmp_path,side,toward,away):
    from studio_runtime import sprite_keys as sk
    im=Image.new("RGBA",(256,256))
    ImageDraw.Draw(im).rectangle((96,16,159,236),fill="green")
    im.save(tmp_path/"hero.png")
    capture=[]
    def edit(worker,url,folder,refs,guide,text,*args,**kw):
        capture.append(text)
        return guide
    monkeypatch.setattr(sk,"edit",edit)
    for action in ("punch","death"):
        item=dict(name="hero",action=action,targetFrames=4,seed=1,bodyType="humanoid",facing=side)
        list(sk.render(None,"",item,tmp_path/"hero.png",tmp_path))
        for label in ("Top left","Top right","Bottom left","Bottom right"):
            assert f"{label} (strictly facing {toward}" in capture[-1]
    assert f"head toward {toward}, boots on {away}" in capture[-1]
    assert sk.depth(im,"death",.33,False,side).getbbox()[2]-sk.depth(im,"death",.33,False,side).getbbox()[0]>99


def test_front_compatibility():
    from studio_runtime import camera, style_guide as sg
    p=json.loads((ROOT/"profiles/topdown_prop_sprite.json").read_text(encoding="utf8"))
    for s,round_object in [("brick shophouse",False),("round lamp",True)]:
        d=sg.compile_style_directives(dict(perspective="top_down"),asset_category="world_prop",subject_prompt=s)
        pos,neg=sg.inject_style_into_prompt(s,p["negativePrompt"],d)
        assert "foreshortened sides" not in pos
        assert ("front-only elevation" in neg)==round_object
        assert "eye-level view" in neg and "low camera angle" in neg


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell and WPF")
def test_windows_device_choice_and_config(tmp_path):
    script = r"""
$ErrorActionPreference = 'Stop'
. ./scripts/setup_studio.ps1 -Action Library
$StateFile = Join-Path $env:PROOF_DIR '.env.studio'
$cards = @(ConvertFrom-StudioGpuList $env:GPU_FIXTURE)
$dual = $cards[0..1]
$facts = [pscustomobject]@{ Saved=$null; VramMB=0; SystemGiB=64; Mode=''; Pack=''; SelectedGpu=$null }
Set-StudioGpuChoice $facts (Select-StudioGpu $dual auto)
if ($facts.SelectedGpu.Index -ne 1 -or $facts.Mode -ne 'standard' -or $facts.Pack -ne 'starter') { throw 'Ampere auto' }
Set-StudioGpuChoice $facts (Select-StudioGpu $dual '0')
if ($facts.Mode -ne 'lite' -or $facts.VramMB -ne 12288) { throw 'manual index' }
Set-StudioGpuChoice $facts (Select-StudioGpu $cards auto)
if ($facts.SelectedGpu.Index -ne 2 -or $facts.Pack -ne 'blackwell') { throw 'capability tie break' }
if ((Select-StudioGpu $cards $dual[1].Device).Index -ne 1) { throw 'UUID' }
Save-StudioState standard auto
Save-StudioState standard $dual[1].Device
$StudioCudaDevice = (Get-StudioState).STUDIO_CUDA_DEVICE
if ($StudioCudaDevice -ne $dual[1].Device) { throw 'GPU persistence' }
$window = New-SetupWindow
if (!$window.FindName('GpuChoice')) { throw 'missing selector' }
$window.Close()
if ($DockerExe) {
    $EngineCpus = 4
    foreach ($variant in @('lite','standard')) {
        Confirm-StudioConfig @(Get-ComposeOptions $variant) $variant
    }
}
"""
    result = subprocess.run(["powershell.exe","-NoProfile","-STA","-ExecutionPolicy","Bypass","-Command",
                             "& {\n"+script+"\n}"], env=dict(os.environ,GPU_FIXTURE=MIXED,PROOF_DIR=str(tmp_path)),
                            cwd=ROOT, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_wsl_telemetry_rejects_other_rows(monkeypatch):
    from studio_runtime import gpu_select as g
    a,b = g.parse_inventory(GPUS)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES",raising=False)
    monkeypatch.setenv("STUDIO_CUDA_DEVICE","auto")
    monkeypatch.setattr(g,"inventory",lambda:[a,b])
    wrong = a["uuid"]+", 10, 30, 35, 10.0"
    monkeypatch.setattr(g,"query",lambda *_:wrong)
    assert not g.telemetry()["available"]
    monkeypatch.setattr(g,"query",lambda *_:wrong+"\n"+b["uuid"]+", 1234, 42, 51, [N/A]")
    current = g.telemetry()
    assert current["vram_used_mb"]==1234 and current["power_w"] is None
    assert current["selected_gpu"]==b
