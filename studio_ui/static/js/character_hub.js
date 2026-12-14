(function characterHub(){
  "use strict";
  const $ = id => document.getElementById(id);
  const hub=$("characterHub"), page=$("chPage"), select=$("chSelect");
  let pid, cid, kitId, clipId, data, tick, poll, seq=0, frame=0, playing=true, overlay=false, busy=false;
  const h = v => String(v??"").replace(/[&<>"']/g,x=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[x]));
  const enc=encodeURIComponent;
  const button=(key,label,primary=false)=>`<button type="button" data-hub="${h(key)}" class="${primary?"ch-primary":""}">${h(label)}</button>`;
  const option=(id,name,current)=>`<option value="${h(id)}" ${id===current?"selected":""}>${h(name)}</option>`;
  const image=(row,title)=>`<img src="${h(row.preview_url)}" alt="${h(title)}">`;
  const label=(text,ok)=>`<span class="${ok?"ch-good":"ch-warn"}">${h(text)}</span>`;
  const seed=()=>crypto.getRandomValues(new Uint32Array(1))[0]>>>1;
  const activeKit=()=>data.kits.find(k=>k.id===kitId)||data.kits[0];
  const activeClip=()=>data.clips.find(c=>c.job+"/"+c.id===clipId)||data.clips[0];
  let portraitId=null, redraw=()=>{}, pickedAction="idle", customBeats="";
  const portraitKey=p=>p.job+"/"+p.id;
  const available=()=>data.portraits.filter(p=>p.strip||!data.portraits.some(s=>s.strip&&s.job===p.job));
  const chosen=()=>available().filter(p=>p.review_state!=="rejected"&&portraitKey(p)===portraitId);
  function preview(index){
    const v=[data.anchor,...data.variants][index];
    $("chPreview").innerHTML=`<div class="ch-stage ch-anchor">${image(v,v.name)}</div>
      <p>${index?"Variant preview":"Anchor"} · ${h(v.name)}<br>Seed ${h(v.seed??"unrecorded")} · ${h(v.review_state)}</p>
      <div class="ch-row">${index?button("use:"+index,"Set as anchor",true):""}
      ${button(index?"paint:"+index:"paint",index?"Open in Workbench":"Recolour in Workbench")}</div>`;
    hub.querySelectorAll('[data-hub^="seed:"]').forEach((el,i)=>el.setAttribute("aria-pressed",i===index));
  }
  const dirPath=k=>"/api/directional_characters/"+enc(k.id);
  const dirImage=(k,file)=>dirPath(k)+"/assets/"+file.split("/").map(enc).join("/")+"?v="+enc(k.turnaround_review?.digest||seq);
  function note(text,error=false){
    $("chNotice").className=error?"error":"";
    $("chNotice").textContent=text;
  }
  async function request(url,body,method="POST"){
    const r=await fetch(url,body?{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{});
    if(!r.ok)throw Error((await r.text()).slice(0,250));
    return r.json();
  }
  async function load(id=cid){
    const token=++seq;
    const obj=await request(`/api/projects/${enc(pid)}/character_hub?character_id=${enc(id||"")}`);
    if(!hub.open||token!==seq)return;
    if(!id&&obj.characters.length)return load(obj.characters[0].character_id);
    if(cid!==id){portraitId=null;kitId=clipId="";frame=0;customBeats="";pickedAction="idle";}
    data=obj; cid=id;
    select.innerHTML=obj.characters.map(c=>option(c.character_id,c.display_name,cid)).join("")||option("","Create a character");
    render();
  }
  function create(){
    clearInterval(tick);
    page.innerHTML=`<section class="ch-create"><h3>Choose an anchor</h3>
    <p>Create an identity from a finished sprite in this project. Its source stays in the library.</p>
    ${data.anchors.length?`<div class="ch-row"><input id="chName" maxlength="60" placeholder="Character name" aria-label="Character name">
      <select id="chSource" aria-label="Anchor sprite">${data.anchors.map((a,i)=>option(i,a.name+" · "+(a.seed??"import"))).join("")}</select>
      ${button("save","Create character",true)} ${cid?button("back","Back"):""}</div>
      <div id="chPick" class="ch-stage ch-anchor">${image(data.anchors[0],"Anchor")}</div>`:
      "<p>Generate or import a sprite in Hero Sprites first.</p>"+button("hero","Open Hero Sprites")}</section>`;
  }
  function render(){
    clearInterval(tick);
    if(!data.anchor){create();if(cid)note("The anchor file is missing. Choose another character or create a new one.",true);return;}
    const a=data.anchor,k=activeKit(),c=activeClip(),review=k?.turnaround_review;
    const person=data.characters.find(r=>r.character_id===cid);
    const portraits=available();
    if(portraitId===null){
      const approved=portraits.find(p=>p.review_state==="approved"&&p.approval_source==="human");
      portraitId=approved?portraitKey(approved):"";
    }
    const states=[a,...chosen(),...(c?[c]:[]),...(k?[k]:[])];
    const pending=states.filter(r=>r.review_state!=="approved"||r.approval_source!=="human").length;
    const complete=k?.matrix?.complete && !review?.hold;
    const flags=Object.entries(review?.flags||{}).map(([d,issues])=>`${d.toUpperCase()} · ${issues.join(", ")}`);
    const verified=states.every(r=>r.verified);
    page.innerHTML=`<div class="ch-main">
    <aside>
      <div class="ch-row"><h3>${h(person.display_name)}</h3>${button("refresh","Refresh")}</div>
      <label>Stage <select id="chBackdrop">${["Checker","Dark","Light"].map(v=>option(v,v,hub.dataset.backdrop||"Dark")).join("")}</select></label>
      <div id="chPreview"></div>
      <details><summary>Outfits & seed history (${data.variants.length+1})</summary>
      <div class="ch-seeds">${[a,...data.variants].map((v,i)=>`<button data-hub="seed:${i}" title="${h(v.name)}">${image(v,v.name)}${h(v.seed??"import")}</button>`).join("")}</div>
      ${data.kits.filter(t=>t.cloned_from).map(t=>button("kit:"+t.id,t.name)).join("")}
      ${k?button("outfit","New outfit variant"):""}
      <div id="chOutfit" hidden><div class="ch-row">
        <label>Outfit name <input id="chOutfitName" required maxlength="60"></label>
        <label>Hue shift (−180° to 180°) <input id="chHue" type="number" required min="-180" max="180" value="35"></label>
        ${button("clone","Create",true)}</div></div></details>
    </aside>
    <div class="ch-art">
      <section><div class="ch-row"><h3>Directional views</h3>
        ${k?`<select id="chKit" aria-label="Directional kit">${data.kits.map(t=>option(t.id,t.name+" · "+t.direction_mode,k.id)).join("")}</select>`:""}
        ${button("setup",k?"New views":"Create views",!k)}</div>
        <div id="chSetup" hidden><div class="ch-row">
        <select id="chCount" aria-label="Directions"><option value="2dir">2 directions</option><option selected value="4dir">4 directions</option><option value="8dir">8 directions</option></select>
        <select id="chFace" aria-label="Anchor facing">${["E","S","W","N","NE","SE","SW","NW"].map(d=>option(d.toLowerCase(),"Facing "+d)).join("")}</select>
        <select id="chPitch" aria-label="View"><option value="">Auto camera</option><option value="side">Side profile</option><option value="overhead">90° overhead</option></select>
        <label><input type="checkbox" id="chMirror"> Symmetric</label>
        ${button("generate","Generate & review",true)}</div><p>Review the views before generating the walk cycle.</p></div>
        ${k?`<div class="ch-strip">${k.directions.map(r=>`<figure><div class="ch-stage">${r.status==="ready"?`<img src="${h(dirImage(k,r.file))}" alt="${h(r.direction)} view">`:"Pending"}</div>
        ${button("regen:"+r.direction,"Regenerate "+r.direction.toUpperCase())}</figure>`).join("")}</div>
        <div class="ch-row">${label(k.status.replaceAll("_"," "),complete)}
        ${flags.map(f=>label(f.replaceAll("_"," "),false)).join("")}
        ${review?.rejected_candidates?label("Head identity drift detected",false):""}
        ${review?.hold&&k.status==="turnaround_review"?button("resume","Approve views & animate",true):""}
        ${k.flags?.length?`<small>${h(k.flags.map(f=>f.code||f).join(", ").replaceAll("_"," "))}</small>`:""}</div>`:
        "<p>Build two, four or eight views from the anchor. Each view can be regenerated separately.</p>"}
      </section>
      <section><div class="ch-row"><h3>Dialogue portraits</h3>${button("bust","Neutral bust")}${button("strip","4 expressions")}</div>
      ${portraits.length?`<label>Portrait for review and export
        <select id="chPortrait">${option("","None",portraitId)}${portraits.filter(p=>p.review_state!=="rejected").map(p=>option(portraitKey(p),(p.strip?"Strip":"Bust")+" · "+(p.seed??p.job)+" · "+p.review_state,portraitId)).join("")}</select></label>
        <div class="ch-portraits">${portraits.map(p=>`<figure>${image(p,p.name)}<figcaption>${p.strip?"Expression strip":"Bust"} · ${h(p.review_state)}</figcaption></figure>`).join("")}</div>`:
      "<p>No portraits yet. The four expressions share an eye line with the neutral bust.</p>"}</section>
      <section><div class="ch-row"><h3>Animations & frame repair</h3>
      <select id="chAction" aria-label="Action">${Array.from($("animPresetSel").options).filter(o=>o.hasAttribute("data-key")||["idle","death"].includes(o.value)).map(o=>option(o.value,o.value,pickedAction)).join("")}</select>
      ${button("keys","Keyframe Sprites")}${button("fluid","Fluid Video")}</div>
      <details><summary>Custom pose beats (optional)</summary>
        <label for="chBeats">Keyframes only · 4–6 poses, one per line</label>
        <textarea id="chBeats" rows="5">${h(customBeats)}</textarea></details>
      ${c?`<div class="ch-pair"><div class="ch-stage"><canvas width="512" height="512" id="chCanvas" aria-label="Animation preview"></canvas></div>
      <div class="ch-sequence"><select id="chClip" aria-label="Clip">${data.clips.map(v=>option(v.job+"/"+v.id,v.name+" · "+v.seed,c.job+"/"+c.id)).join("")}</select>
      <div class="ch-row">${button("play",playing?"Pause":"Play")}<label><input id="chOnion" type="checkbox" ${overlay?"checked":""}> Onion skin</label><span id="chFrame"></span></div>
      <div class="ch-row">${Array.from({length:c.frames},(_,i)=>button("frame:"+i,i+1)).join("")}</div>
      <small>${h(c.anim_mode)} · ${h(c.review_state)} · ${h(c.fps)} fps</small>
      ${(c.findings||[]).map(f=>label("Frame "+(1+f.frame)+" · "+f.reason,false)).join("")}
      ${c.anim_mode==="keyframe_sprites"?"":`<div class="ch-row">
        <label>Start frame <input id="chStart" type="number" min="1" max="${c.frames}" value="${Math.min(2,c.frames)}" required></label>
        <label>End frame <input id="chEnd" type="number" min="1" max="${c.frames}" value="${Math.max(1,c.frames-1)}" required></label></div>`}
      <label>Pose / motion correction (optional)<input id="chCorrection" placeholder="Keep the rear foot planted"></label>
      ${button("reroll",c.anim_mode==="keyframe_sprites"?"Reroll single frame":"Repair video span",true)}</div></div>`:
      "<p>Generate a clip to play it here and repair individual frames.</p>"}
      ${k?.clips?.length?`<div class="ch-seeds">${k.clips.filter(t=>t.gif_file).map(t=>`<figure><img src="${h(dirImage(k,t.gif_file))}" alt="${h(t.clip_name)}"><figcaption>${h(t.clip_name)}</figcaption></figure>`).join("")}</div>`:""}</section>
    </div>
    <aside class="ch-review"><h3>Readiness & export</h3>
      <p>Directional files · ${label(k?(complete?"Complete":review?.hold?"Review required":"Incomplete"):"No kit",complete)}</p>
      <p>Model receipts · ${label(verified?"Verified":"Needs review",verified)}</p>
      <p>Human review · ${label(pending?pending+" pending":"Complete",!pending)}</p>
      <details><summary>Review assets</summary>${states.map((v,i)=>`<div><p>${h(v.name)} · ${h(v.review_state)}</p>${(v.review_state!=="approved"||v.approval_source!=="human")&&(!v.direction_mode||complete)?button("approve:"+i,"Approve "+v.name):""}</div>`).join("")}</details>
      <p id="chValidation">Engine validation runs on export.</p>
      <div class="ch-row">${button("export:godot4","Godot 4",true)}${button("export:unity","Unity 6",true)}</div>
      <label><input type="checkbox" id="chCombined" checked> Combine character assets</label>
      <small>Review copies include the anchor, selected portrait and clip. Directional kits export separately.</small>
      <div id="chDownloads"></div>
    </aside></div>`;
    preview(0);
    if(c)player(c);
  }

  function player(c){
    const canvas=$("chCanvas"),ctx=canvas.getContext("2d"),sheet=new Image();
    frame%=c.frames||1;
    function draw(){
      if(!sheet.naturalWidth || !canvas.isConnected)return;
      const w=sheet.naturalWidth/c.cols,h=sheet.naturalHeight/c.rows;
      const cell=i=>ctx.drawImage(sheet,i%c.cols*w,Math.floor(i/c.cols)*h,w,h,0,0,512,512);
      ctx.clearRect(0,0,512,512);
      if(overlay){ctx.globalAlpha=.3;cell((frame+c.frames-1)%c.frames);ctx.globalAlpha=1;}
      cell(frame);
      $("chFrame").textContent=`${frame+1} / ${c.frames}`;
      hub.querySelectorAll('[data-hub^="frame:"]').forEach((b,i)=>b.setAttribute("aria-pressed",i===frame));
    }
    redraw=draw;
    sheet.onload=draw;
    sheet.src=c.sheet_url;
    setPlaying(playing);
  }
  function setPlaying(on){
    playing=on;
    clearInterval(tick);tick=null;
    const c=activeClip();
    hub.querySelector('[data-hub="play"]').textContent=on?"Pause":"Play";
    if(on&&c.loop===false&&frame===c.frames-1)frame=0;
    if(on)tick=setInterval(()=>{
      if(c.loop===false&&frame===c.frames-1){setPlaying(false);return;}
      frame=(frame+1)%c.frames;
      redraw();
    },1000/(c.fps||8));
    redraw();
  }
  async function queue(path,body){
    const r=await request(path,body);
    if(r.directional_kit)kitId=r.directional_kit.id;
    note("Queued in "+$("chProject").textContent+". Waiting for the worker…");
    if(!r.job_id)return load();
    watching.add(r.job_id);
    if(!poll)poll=setInterval(check,4000);
  }
  const watching=new Set();
  async function check(){
    try{
      for(const id of [...watching]){
        const r=await request(`/api/job_state?job_id=${enc(id)}&project_id=${enc(pid)}`);
        const q=r.queried_item;
        if(!q)continue;
        if(["complete","failed","cancelled"].includes(q.status)){
          watching.delete(id); clipId="";
          note(q.status==="complete"?"Finished. Review the new result.":q.error||q.status,q.status!=="complete");
          await load();
        }else note(`${watching.size} active or waiting · ${q.status}${q.queue_position?" · Position "+q.queue_position:""}`);
      }
      if(!watching.size){clearInterval(poll);poll=null;}
    }catch(e){note(e.message,true);}
  }
  async function exportAll(engine){
    const k=activeKit(),c=activeClip();
    const rows=[data.anchor,...chosen(),...(c?[c]:[])];
    const requests=[];
    const groups=new Map();
    for(const a of rows){
      if(!groups.has(a.job))groups.set(a.job,[]);
      groups.get(a.job).push(a.id);
    }
    const sources=Array.from(groups,([jobId,assetIds])=>({jobId,assetIds}));
    if($("chCombined").checked&&sources.length>1){
      requests.push(["/api/export_character_pack",{characterId:cid,sources}]);
    }else for(const source of sources)requests.push(["/api/export_pack",source]);
    if(k)requests.push([dirPath(k)+"/export",{}]);
    const links=$("chDownloads");
    links.replaceChildren();
    $("chValidation").textContent="Checking packs…";
    let valid=0;
    for(const [url,params] of requests){
      try{
        const r=await request(url,{...params,targetEngine:engine,packName:engine+"_"+(params.jobId||params.characterId||k.id),approvedOnly:false});
        const report=await request("/api/packs/validate",{packId:r.pack_id});
        if(report.engine_valid)valid++;
        const a=document.createElement("a");
        a.href=r.download_url;a.textContent=r.pack_id;a.download="";
        const details=document.createElement("p");
        details.textContent=[report.engine_valid?"Engine valid":"Check engine",...(report.blockers||[])].join(" · ").replaceAll("_"," ");
        links.append(a,details);
      }catch(e){
        const error=document.createElement("p");error.textContent=e.message;links.append(error);
      }
    }
    $("chValidation").textContent=`${engine==="godot4"?"Godot 4":"Unity 6"} · ${valid}/${requests.length} packs engine valid`;
    links.scrollIntoView({block:"nearest"});
  }
  async function handle(key){
    const [act,arg]=key.split(":");
    const k=activeKit(),a=data.anchor,c=activeClip();
    const base={projectId:pid,seed:seed(),qualityTier:"high20",pixelArtGrid:0,cellSize:512};
    const who=data.characters.find(p=>p.character_id===cid);
    switch(act){
      case "new":return create();
      case "hero":hub.close();$("railHeroStudioBtn").click();return;
      case "back":return render();
      case "refresh":return load();
      case "save":{
        const anchor=data.anchors[$("chSource").value],name=$("chName").value.trim();
        if(!name)throw Error("Enter a character name.");
        const r=await request("/api/characters",{characterId:"char_"+crypto.randomUUID().replaceAll("-",""),displayName:name,
          projectId:pid,heroJobId:anchor.job,heroFile:anchor.file});
        await renderCharactersDropdowns();
        return load(r.character.character_id);
      }
      case "seed":return preview(+arg);
      case "use":{
        const v=data.variants[+arg-1];
        await request("/api/characters/"+enc(cid),{projectId:pid,heroJobId:v.job,heroFile:v.file},"PUT");
        await renderCharactersDropdowns();
        portraitId="";
        note("Anchor updated. Existing clips and views keep their original sources.");
        return load();
      }
      case "paint":{
        const v=[a,...data.variants][Number(arg||0)];
        hub.close();
        await openWorkbenchTarget({target_type:"job_still",source_id:v.job,item_id:v.id});
        const el=$("wbPaletteSwapFrom");
        if(el){const d=el.closest("details");if(d)d.open=true;el.scrollIntoView({block:"center"});}
        return;
      }
      case "outfit":$("chOutfit").hidden=!$("chOutfit").hidden;return;
      case "clone":{
        const name=$("chOutfitName").value.trim(),shift=$("chHue").value;
        if(!name)throw Error("Enter an outfit name.");
        if(!$("chHue").reportValidity())return;
        const r=await request(dirPath(k)+"/clone",{projectId:pid,name,hueShiftDeg:+shift});
        kitId=r.directional_kit?.id;
        return load();
      }
      case "kit":kitId=arg;return render();
      case "setup":$("chSetup").hidden=!$("chSetup").hidden;return;
      case "generate":return queue("/api/directional_characters/generate",{...base,name:who.display_name+" views",
        characterId:cid,sourceJobId:a.job,sourceFile:a.file,directionMode:$("chCount").value,
        heroFacing:$("chFace").value, camera_angle:$("chPitch").value, symmetric:$("chMirror").checked,
        autoMirror:$("chMirror").checked,generateGpu:true,animMode:"keyframe_sprites",actions:["walk"],
        review_before_motion:true,targetFrames:4,tier:"pbr20"});
      case "resume":
      case "regen":return queue(dirPath(k)+"/regenerate_direction",{...base,tier:"pbr20",
        direction:arg||k.directions[0].direction,...(act==="resume"?{resumeDigest:k.turnaround_review.digest}:{})});
      case "bust":
      case "strip":{
        const selected=chosen()[0];
        const bust=act==="strip"&&selected&&!selected.strip?selected:null;
        const ref=bust||a;
        return queue("/api/run/stills",{...base,profile:"character_portrait.json",portrait_mode:act,
          refJobId:ref.job,refFile:ref.file,portrait_reference:bust?"bust":"auto",tier:"pbr20",steps:20,width:768,height:768,noLightning:true,
          autoReroll:0,export_size:512,promptsText:"portrait: Tight head and shoulders portrait. Match the anchor's face, hair, headwear, skin and collar."});
      }
      case "keys":
      case "fluid":{
        const action=$("chAction").value,keys=act==="keys";
        if(!keys&&customBeats.trim())throw Error("Custom beats require Keyframe Sprites.");
        const fluidPreset=action==="walk"||action==="run"?"walk_cycle":action==="death"?"death":
          ["punch","kick","slash","thrust"].includes(action)?"attack":"idle";
        return queue("/api/run/animate",{...base,characterId:cid,sourceJobId:a.job,sourceFile:a.file,
          preset:keys?"idle":fluidPreset,keyAction:action,animationMode:keys?"keyframe_sprites":"fluid_video",
          targetFrames:keys?4:12,...(keys?readPoseBeats($("chBeats")):{}),
          ...(action==="death"?{loop:false,returnToStart:false}:{}),
          prompt:action+" in place. Preserve the original camera, silhouette, colours and outfit."});
      }
      case "play":return setPlaying(!playing);
      case "frame":frame=+arg;return setPlaying(false);
      case "reroll":{
        setPlaying(false);
        const single=c.anim_mode==="keyframe_sprites";
        if(!single&&(!$("chStart").reportValidity()||!$("chEnd").reportValidity()))return;
        const start=single?frame:+$("chStart").value-1,end=single?frame:+$("chEnd").value-1;
        if(end<start)throw Error("End frame must be at or after the start frame.");
        return queue("/api/run/animate/repair",{source_job_id:c.job,animation:c.name,project_id:pid,quality_tier:"high20",
          operation:single?"reroll":"span",start_frame:start,end_frame:end,prompt:$("chCorrection").value.trim(),seed:seed()});
      }
      case "approve":{
        const r=[a,...chosen(),...(c?[c]:[]),...(k?[k]:[])][+arg];
        if(!confirm(`Approve ${r.name} after visual inspection?`))return;
        await request(r.direction_mode?dirPath(r)+"/review":"/api/jobs/"+enc(r.job)+"/review",{state:"approved",assetId:r.id});
        return load();
      }
      case "export":return exportAll(arg);
    }
  }
  hub.addEventListener("click",async e=>{
    const b=e.target.closest("[data-hub]");
    if(!b)return;
    if(b.dataset.hub==="close"){hub.close();return;}
    if(busy||!data)return;
    b.disabled=true;busy=true;
    try{await handle(b.dataset.hub);}
    catch(e){note(e.message,true);}
    finally{busy=false;b.disabled=false;}
  });
  hub.addEventListener("input",e=>{if(e.target.id==="chBeats")customBeats=e.target.value;});
  hub.addEventListener("change",e=>{
    const el=e.target;
    if(el===select){kitId=clipId="";load(select.value).catch(err=>note(err.message,true));}
    if(el.id==="chSource")$("chPick").innerHTML=image(data.anchors[el.value],"Anchor");
    if(el.id==="chKit"){kitId=el.value;render();}
    if(el.id==="chClip"){clipId=el.value;frame=0;render();}
    if(el.id==="chOnion"){overlay=el.checked;redraw();}
    if(el.id==="chBackdrop")hub.dataset.backdrop=el.value;
    if(el.id==="chPortrait"){portraitId=el.value;render();}
    if(el.id==="chAction")pickedAction=el.value;
  });
  hub.addEventListener("close",()=>{++seq;clearInterval(tick);clearInterval(poll);poll=null;});
  async function open(){
    const project=state.projects.find(p=>p.id===state.activeProjectId);
    hub.showModal();
    if(pid!==project?.id){watching.clear();cid=kitId=clipId="";portraitId=null;customBeats="";pickedAction="idle";}
    pid=project?.id;
    data=null;select.innerHTML="";
    $("chProject").textContent=project?.name||"";
    page.innerHTML="";
    if(!pid){note("Choose a project in Studio first.");return;}
    note("");
    try{await load(cid);if(watching.size)poll=setInterval(check,4000);}
    catch(e){note(e.message,true);}
  }
  $("openCharacterHub").onclick=open;
  $("railCharacterHub").onclick=open;
})();
