"""Batch 4 planted actions and camera contracts."""
import asyncio
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps
import pytest
from studio_runtime import sprite_keys as sk, visual_review, camera, style_guide


def sprite(reach=0,shift=0):
    f=Image.new("RGBA",(512,512))
    d=ImageDraw.Draw(f)
    x=220-shift
    d.rectangle((x,71,x+72,480),fill="teal")
    d.rectangle((x+60,165,x+72+reach,199),fill="brown")
    return f


@pytest.mark.parametrize("side",["e","w"])
def test_plant(side):
    a,b=sprite(),sprite(160,80)
    if side=="w":
        a,b=map(ImageOps.mirror,(a,b))
    assert abs(sk.rear_foot(a,side)-sk.rear_foot(b,side))==80
    out=sk.register_cell(b,a,"punch",side,481)
    assert out.tobytes()==(ImageOps.mirror(sprite(160)) if side=="w" else sprite(160)).tobytes()
    assert sk.register_cell(b,a,"walk",side,481).tobytes()==b.tobytes()


def test_height_and_clamp():
    ref=sprite()
    f=Image.new("RGBA",(512,512))
    f.paste(sprite(160,80).resize((384,384)),(70,80))
    pinned=sk.register_cell(f,ref,"cast","e",481)
    assert abs(sk.rear_foot(pinned,"e")-220)<=1
    assert abs(sk.solid_box(pinned)[1]-71)<=1
    assert sk.solid_box(sk.register_cell(f,ref,"crouch","e",481))[1]>145
    wide=sk.register_cell(sprite(360,170),ref,"thrust","e",481)
    assert wide.getbbox()[2]<512 and wide.getbbox()[1]>=21
    assert sk.register_cell(ref,ref,"jump","e",380).getbbox()[1]>=21


def test_poses():
    assert len(sk.ACTIONS)==15
    assert len({tuple(sk.beats(a,4)) for a in sk.ACTIONS})==15
    for a in sk.ACTIONS:
        for walker in (True,False):
            for phase in (0,.33,.67,1):
                guide=sk.depth(sprite(),a,phase,walker)
                assert guide.size==(512,512) and guide.getbbox()
    assert sk.beats("ko",4)==sk.beats("death",4)
    assert sk.beats("attack",4)==sk.beats("punch",4)!=sk.beats("kick",4)
    poses=["wait","bow","nod","wave","relax"]
    assert sk.beats("idle",5,poses)==poses
    for bad in ([],poses[:3],["go",1,"tap","stop"],["go"," ","tap","stop"],"abcd",poses*2):
        with pytest.raises(ValueError):
            sk.beats("idle",4,bad)


def test_headroom():
    f=sprite()
    out=visual_review.motion([f]*4,"punch",f,"humanoid","e",headroom=[0,0,55,0])
    assert [i["frame"] for i in out["findings"] if i["code"]=="helmet_clipped"]==[2]


def test_round_camera():
    proj=dict(id="yard",perspective="top_down",style_guide={"art_direction":"painted","camera_notes":"broad circular shade"})
    for angle in ("rpg_55","side",""):
        d=style_guide.compile_style_directives(proj,asset_category="world_prop",camera_override=camera.ANGLES.get(angle))
        pos,neg=style_guide.inject_style_into_prompt("round streetlamp","",d)
        assert "rectangular footprint" not in pos and "front facade" not in pos
        if angle=="side":
            assert "low camera angle" not in neg
        else:
            assert "low camera angle" in neg and "worm's-eye view" in neg and "0-degree yaw" in pos

def test_api_custom_and_terminal(tmp_path,monkeypatch):
    import inspect
    from studio_mcp import server as mcp
    from studio_ui import server
    monkeypatch.setattr(server,"JOBS_ROOT",tmp_path)
    (tmp_path/"job").mkdir()
    sprite().save(tmp_path/"job/hero.png")
    routes={r.resource.canonical:r.handler for r in server.build_app(object()).router.routes()}
    build=inspect.getclosurevars(routes["/api/run/animate"]).nonlocals["_build_single_animate_payload"]
    monkeypatch.setattr(mcp,"_http_json",lambda url,method,body:body)
    def run(action,**kw):
        body=mcp._handle_tool_call("animate_sprite",dict(source_job_id="job",source_file="hero.png",
            key_action=action,animation_mode="keyframe_sprites",quality_tier="high20",facing="w",**kw))
        return asyncio.run(build(body,tmp_path))[0]
    for action in ["death","ko"]:
        clip=run(action)
        assert not clip["loop"] and not clip["returnToStart"] and clip["facing"]=="w"
    poses=["ready","turn","bend","lift","rest"]
    move=run("interact",pose_beats=poses)
    assert move["poseBeats"]==poses and move["targetFrames"]==5 and move["keyStrategy"]=="sequential"

def test_hub_lineage_and_anchor_swap(tmp_path):
    from studio_runtime import character_identity as ci, character_hub as hub
    rec=dict(characterId="ash", heroJobId="hero", heroFile="a.png", equipment=["bag"])
    manifests={"strip":("bust",True),"hero":("",False),"variant":("hero",False),
               "bust":("variant",True),"direct":("",True),"foreign":("hero",True),"orphan":("orphan",True)}
    for jid,(src,portrait) in manifests.items():
        folder=tmp_path/jid
        folder.mkdir()
        sprite().save(folder/"a.png")
        payload=dict(projectId="p",sourceJobId=src,sourceHeroFile="a.png",
                     stills=[dict(portraitReference="bust")] if portrait else [])
        if jid=="strip": payload["portraitStrip"]=True
        if jid=="direct": payload["characterId"]="ash"
        if jid=="foreign": payload["characterId"]="other"
        (folder/"manifest.json").write_text(json.dumps(payload))
    def scan(jid):
        return dict(assets=[dict(kind="still",status="ready",id=jid,file="a.png",
                                name="portrait_expressions" if jid=="strip" else jid)])
    for hero,other in (("hero","variant"),("variant","hero")):
        rec = ci.save_character_identity(tmp_path,dict(rec, hero_job_id=hero),tmp_path/hero/"a.png")
        out=hub.collect(dict(id="p",linked_characters=["ash"],linked_jobs=list(manifests)),"ash",
                        tmp_path,tmp_path,lambda _:rec,scan)
        assert {r["job"] for r in out["portraits"]}=={"strip","bust","direct"}
        assert [r["job"] for r in out["variants"]]==[other]
        assert out["anchor"]["job"]==hero and rec["equipment"]==["bag"]

def test_shared_picker_matches_runtime():
    import re
    root=Path(__file__).resolve().parents[1]/"studio_ui"
    page=(root/"index.html").read_text(encoding="utf8")
    sel=page.split('id="animPresetSel">',1)[1].split('</select>',1)[0]
    keys=re.findall(r'<option value="([^"]+)" data-key',sel)+["idle","death"]
    assert len(keys)==15 and set(keys)==set(sk.ACTIONS)
    hub=(root/"static/js/character_hub.js").read_text(encoding="utf8")
    assert '$("animPresetSel").options' in hub and 'prompt(' not in hub
    assert "start_frame:start,end_frame:end" in hub
    assert 'readPoseBeats($("chBeats"))' in hub

# Optional browser contract. Set STUDIO_BROWSER_SCRATCH to a writable workspace folder.
import os
if os.environ.get("STUDIO_BROWSER_SCRATCH"):
    @pytest.mark.parametrize("width", [390,1440])
    def test_hub_browser(width, monkeypatch):
        import tempfile
        from playwright.sync_api import sync_playwright
        root=Path(__file__).resolve().parents[1]/"studio_ui"
        scratch=Path(os.environ["STUDIO_BROWSER_SCRATCH"]).resolve()
        scratch.mkdir(parents=True,exist_ok=True)
        for name in ("TMP","TEMP","TMPDIR"):
            monkeypatch.setenv(name,str(scratch))
        monkeypatch.setattr(tempfile,"tempdir",str(scratch))
        page_html=(root/"index.html").read_text(encoding="utf8")
        select=page_html.split('id="animPresetSel">')[1].split('</select>')[0]
        dialog=page_html.split('<dialog id="characterHub"')[1].split('</dialog>')[0]
        code=(root/"static/js/app_core.js").read_text(encoding="utf8")
        helper=code[code.index("function readPoseBeats"):].split("\n}",1)[0]+"\n}"
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel=os.environ.get("STUDIO_BROWSER","msedge"),args=["--disable-gpu"])
            tab=browser.new_page(viewport={"width":width,"height":850})
            errors=[]
            tab.on("pageerror",lambda ex: errors.append(str(ex)))
            tab.on("console",lambda msg: errors.append(msg.text) if msg.type=="error" else None)
            tab.set_content(f'<button id="openCharacterHub">Hub</button><button id="railCharacterHub"></button>'
                            f'<select hidden id="animPresetSel">{select}</select><dialog id="characterHub"{dialog}</dialog>')
            tab.add_style_tag(path=str(root/"static/css/character_hub.css"))
            tab.add_script_tag(content=helper)
            tab.evaluate("""()=>{
              window.state={projects:[{id:'p',name:'Example'}],activeProjectId:'p'};
              const img=document.createElement('canvas').toDataURL();
              const anchor={id:'a',name:'A',job:'job',preview_url:img};
              const clip={...anchor,frames:4,rows:2,cols:2,sheet_url:img};
              const data={anchor,characters:[{character_id:'a',display_name:'A'}],kits:[],
                variants:[{...anchor,id:'b'}],portraits:[],
                clips:[{...clip,anim_mode:'keyframe_sprites'},{...clip,id:'v',anim_mode:'fluid_video'}]};
              window.fetch=async (url,opt)=>{if(opt.body)window.sent=JSON.parse(opt.body);
                return {ok:true,json:async()=>data}};
            }""")
            tab.add_script_tag(path=str(root/"static/js/character_hub.js"))
            tab.click("#openCharacterHub")
            tab.wait_for_selector("#chCanvas")
            assert set(tab.locator("#chAction option").all_text_contents())==set(sk.ACTIONS)
            tab.select_option("#chAction","death")
            tab.click('[data-hub="keys"]')
            assert tab.evaluate("sent.loop===false && sent.returnToStart===false")
            tab.click('[data-hub="frame:2"]')
            tab.fill("#chCorrection","Plant heel")
            tab.click('[data-hub="reroll"]')
            assert tab.evaluate("sent.start_frame===2 && sent.end_frame===2 && sent.prompt==='Plant heel'")
            tab.select_option("#chClip","job/v")
            tab.fill("#chStart","2")
            tab.fill("#chEnd","3")
            tab.click('[data-hub="reroll"]')
            assert tab.evaluate("sent.operation==='span' && sent.start_frame===1 && sent.end_frame===2")
            assert not errors
            browser.close()

@pytest.mark.parametrize("subject,flat", [
    ("cyberpunk shophouse with a skylight and neon canopy", True),
    ("oak shop counter with brass trim", True),
    ("round shop counter", False),
    ("a tall cylindrical brass streetlamp with a circular foot", False),
    ("stone well beside the shop", False),
    ("oak barrel", False),
    ("tree", False),
])
def test_front_lock_follows_subject(subject, flat):
    proj=dict(id="yard", perspective="top_down", style_guide={"camera_notes":"visible top"})
    lens=camera.ANGLES["rpg_55"]
    d=style_guide.compile_style_directives(proj,asset_category="world_prop",subject_prompt=subject,camera_override=lens)
    text=camera.protect(d["positive_prefix"]+" "+subject,{"assetCategory":"world_prop"},lens)
    assert ("strictly two visible planes" in text)==flat
    assert "rectangular footprint" not in text
    if flat:
        assert text.startswith("front-on 0-degree yaw") and "55 degree" in text
    else:
        assert "natural shape" in text
