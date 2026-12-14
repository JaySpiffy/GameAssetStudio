"""Unity 6 integration probes for disposable test projects.

Copy the returned source to Assets/Editor/Probe.cs in a fresh fixture. Run
Unity -batchmode -quit -force-d3d12 -projectPath ... -executeMethod Probe.Run
-logFile ... and require the matching B4 completion marker and a clean log.
Cold fixture uses no uGUI and includes a character, VFX and 256x128 diamonds.
Render fixture uses URP Renderer2D with Assets/Settings/UniversalRP.asset,
one or more material exports, a VFX kit and a world. Use disposable copies
only. This probe reimports secondary bindings and writes reference textures
in Assets and PNG captures to the parent of the test project.
"""
import re
import json

COLD = r'''using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEditor;
using UnityEditor.Animations;
public class Probe {
 static void Need(bool b,string m){if(!b)throw new Exception(m);}
 public static void Run(){
 Need(!UnityEditor.PackageManager.PackageInfo.GetAllRegisteredPackages().Any(p=>p.name=="com.unity.ugui"),"ugui present");
 var paths=AssetDatabase.GetAllAssetPaths().Where(p=>p.StartsWith("Assets/GameAssetStudio/")).ToArray();
 int keys=0,clips=0,controllers=0,iso=0,pivots=0;
 foreach(string p in paths.Where(p=>p.EndsWith(".controller"))){
 var c=AssetDatabase.LoadAssetAtPath<AnimatorController>(p);
 var expected=paths.Where(x=>x.EndsWith(".anim")&&Path.GetDirectoryName(x)==Path.GetDirectoryName(p)).ToArray();
 Need(c&&c.layers.Length==1&&expected.Length>0&&c.animationClips.Length==expected.Length,p);
 Need(c.layers[0].stateMachine.defaultState!=null,p);
 foreach(var cl in c.animationClips){
 Need(expected.Contains(AssetDatabase.GetAssetPath(cl)),p);
 var bind=AnimationUtility.GetObjectReferenceCurveBindings(cl).Single();
 foreach(var k in AnimationUtility.GetObjectReferenceCurve(cl,bind)){Need(k.value is Sprite,cl.name);keys++;}
 clips++;
 }
 controllers++;
 }
 Need(clips==paths.Count(p=>p.EndsWith(".anim")) && clips>0,"clips "+clips);
 foreach(string p in paths.Where(p=>p.EndsWith(".png"))){
 var ss=AssetDatabase.LoadAllAssetsAtPath(p).OfType<Sprite>().ToArray();
 if(p.EndsWith("/atlas_iso.png")){
 Need(ss.Length==16&&ss.All(s=>s.rect.width==256&&s.rect.height==128),p+" "+ss.Length);iso++;}
 if(!p.Contains("/Packs/")||ss.Length==0)continue;
 var t=new Texture2D(2,2);t.LoadImage(File.ReadAllBytes(p));var pix=t.GetPixels32();float min=999;
 foreach(var s in ss){
 var r=s.rect;int y=(int)r.y;
 for(;y<r.yMax;y++){
 bool hit=false;for(int x=(int)r.x;x<r.xMax;x++)if(pix[y*t.width+x].a>=128){hit=true;break;}
 if(hit)break;}
 min=Mathf.Min(min,y-r.y-s.pivot.y);
 }
 Need(Mathf.Abs(min)<0.1f,p+" gap "+min);
 pivots++;
 }
 Need(iso>0&&pivots>0,"missing atlases");
 Debug.Log($"B4_COLD_OK unity={Application.unityVersion} controllers={controllers} clips={clips} keys={keys} iso={iso} pivots={pivots}");
 }
}'''


def render_probe(material_slugs, vfx_slug):
    if not material_slugs or any(not re.fullmatch("[A-Za-z0-9_]+", name)
                                 for name in [*material_slugs,vfx_slug]):
        raise ValueError("Use exported alphanumeric fixture slugs")
    return _RENDER.replace("MATERIAL_NAMES",json.dumps(material_slugs)[1:-1]).replace("VFX_NAME",vfx_slug)


_RENDER = r'''using System;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEditor;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
[Unity.Scripting.LifecycleManagement.NoAutoStaticsCleanup]
public class Probe {
 static Camera cam; static RenderTexture rt; static Light2D sun;
 static void Need(bool b,string m){if(!b)throw new Exception(m);}
 static void Capture(string id){
  cam.Render();RenderTexture.active=rt;
  var t=new Texture2D(rt.width,rt.height,TextureFormat.RGBA32,false);
  t.ReadPixels(new Rect(0,0,rt.width,rt.height),0,0);t.Apply();
  File.WriteAllBytes("../"+id+".png",t.EncodeToPNG());
  var pink=t.GetPixels32().Count(p=>p.r>240&&p.g<16&&p.b>240);
  Debug.Log("B4_IMAGE "+id+" pink="+pink);
  if(!id.StartsWith("diamond"))Need(pink==0,id);
  RenderTexture.active=null;
 }
 public static void Run(){
 var pipe=AssetDatabase.LoadAssetAtPath<UniversalRenderPipelineAsset>("Assets/Settings/UniversalRP.asset");
 GraphicsSettings.defaultRenderPipeline=pipe;QualitySettings.renderPipeline=pipe;
 Need(pipe!=null,"pipeline");
 Debug.Log("B4_GPU "+SystemInfo.graphicsDeviceType+" "+UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(Light2D).Assembly).version+" "+pipe.scriptableRenderer.GetType());
 cam=new GameObject("Camera").AddComponent<Camera>();
 cam.transform.position=new Vector3(0,0,-10);cam.clearFlags=CameraClearFlags.SolidColor;cam.backgroundColor=Color.black;cam.orthographic=true;
 cam.targetTexture=rt=new RenderTexture(512,512,24,RenderTextureFormat.ARGB32);
 sun=new GameObject("Global").AddComponent<Light2D>();sun.lightType=Light2D.LightType.Global;
 var light=new GameObject("Side").AddComponent<Light2D>();light.lightType=Light2D.LightType.Point;
 light.transform.position=new Vector3(2,1,0);light.pointLightOuterRadius=6;light.intensity=1;light.enabled=false;
 var sr=new GameObject("Sprite").AddComponent<SpriteRenderer>();
 var basic=new Material(Shader.Find("Sprites/Default"));
 foreach(string slug in new[]{MATERIAL_NAMES}){
  var root="Assets/GameAssetStudio/Materials/"+slug+"/"+slug;
  var mat=new Material(AssetDatabase.LoadAssetAtPath<Material>(root+"_URP2D.mat"));
  foreach(string suffix in new[]{"Mask","Height","Roughness","Normal"})
   Need(!((TextureImporter)AssetImporter.GetAtPath(root+"_"+suffix+".png")).sRGBTexture,root+" srgb "+suffix);
  var second=((TextureImporter)AssetImporter.GetAtPath(root+".png")).secondarySpriteTextures;
  Debug.Log("B4_SECONDARY "+slug+" "+string.Join(",",second.Select(t=>t.name)));
  Need(second.Length>=2&&second.All(t=>t.texture!=null),"missing secondary");
  sr.sprite=AssetDatabase.LoadAssetAtPath<Sprite>(root+".png");cam.orthographicSize=sr.sprite.rect.height/180f;
  sun.intensity=1;sr.sharedMaterial=basic;Capture(slug+"_unlit");
  sr.sharedMaterial=mat;Capture(slug+"_lit");sun.intensity=.05f;Capture(slug+"_dark");
  mat.SetFloat("_EmissiveStrength",0);Capture(slug+"_off");
  light.enabled=true;light.SendMessage("LateUpdate");
  var so=new SerializedObject(light);so.FindProperty("m_NormalMapQuality").intValue=(int)Light2D.NormalMapQuality.Accurate;so.FindProperty("m_NormalMapDistance").floatValue=.5f;so.ApplyModifiedPropertiesWithoutUndo();Debug.Log("B4_NORMAL "+light.normalMapQuality+" "+mat.GetTexture("_NormalMap"));light.SendMessage("LateUpdate");Capture(slug+"_normal");
  sun.intensity=.35f;
  var original=mat.GetTexture("_NormalMap");
  var path=root+".png";
  var imp=(TextureImporter)AssetImporter.GetAtPath(path);
  var secondary=imp.secondarySpriteTextures;
  foreach(var kind in new[]{"flat","tilt","mapped"}){
    Texture2D nm=(Texture2D)original;
    if(kind!="mapped"){
      var temp=new Texture2D(64,64,TextureFormat.RGBA32,false,true);
      temp.SetPixels(Enumerable.Repeat(new Color(kind=="flat"?.5f:.89f,.5f,kind=="flat"?1f:.81f,1f),4096).ToArray());
      temp.Apply();
      var name="Assets/"+kind+"Reference.png";
      File.WriteAllBytes(name,temp.EncodeToPNG());
      AssetDatabase.ImportAsset(name,ImportAssetOptions.ForceSynchronousImport);
      var i=(TextureImporter)AssetImporter.GetAtPath(name);
      i.textureType=TextureImporterType.NormalMap;i.sRGBTexture=false;i.SaveAndReimport();
      nm=AssetDatabase.LoadAssetAtPath<Texture2D>(name);
    }
    sr.sprite=null;
    for (int j=0;j<secondary.Length;j++)if(secondary[j].name=="_NormalMap")secondary[j].texture=nm;
    imp=(TextureImporter)AssetImporter.GetAtPath(path);imp.secondarySpriteTextures=secondary;imp.SaveAndReimport();
    sr.sprite=AssetDatabase.LoadAssetAtPath<Sprite>(path);
    var m=new Material(mat);m.SetTexture("_NormalMap",nm);sr.sharedMaterial=m;
    Capture(slug+"_ref_"+kind);
  }
  light.enabled=false;
  Need(!ShaderUtil.ShaderHasError(mat.shader),slug+" shader");
 }
 var v="Assets/GameAssetStudio/VFX/VFX_NAME/";
 ImportVFX_VFX_NAME.ImportAndBuildParticles();
 var fx=AssetDatabase.LoadAssetAtPath<Material>(v+"Materials/VFX_NAME_VFX.mat");
 sr.sprite=AssetDatabase.LoadAllAssetsAtPath(v+"Textures/sheet_vfx.png").OfType<Sprite>().OrderBy(s=>s.name).First();
 cam.orthographicSize=sr.sprite.rect.height/180f;sr.sharedMaterial=basic;Capture("spark_reference");
 sr.sharedMaterial=fx;Capture("spark");Debug.Log("B4_FX "+fx.shader.name+" "+fx.GetFloat("_Surface")+" "+fx.GetFloat("_DstBlend"));
 Need(fx.GetFloat("_ZWrite")==0&&fx.GetFloat("_Surface")==1,"VFX properties");
 cam.backgroundColor=new Color(.25f,.15f,.10f,1);Capture("spark_on_colour");sr.enabled=false;Capture("background");cam.backgroundColor=Color.magenta;cam.orthographicSize=1;
 foreach(string path in AssetDatabase.GetAllAssetPaths().Where(p=>p.StartsWith("Assets/")&&p.EndsWith("/atlas_iso.png"))){
  var ss=AssetDatabase.LoadAllAssetsAtPath(path).OfType<Sprite>().OrderBy(s=>s.name).ToArray();
  Need(ss.Length==16,"slices");var root=new GameObject("tiles");
  for(int y=0;y<4;y++)for(int x=0;x<4;x++){
   var t=new GameObject().AddComponent<SpriteRenderer>();t.transform.parent=root.transform;t.sprite=ss[4*y+x];t.sharedMaterial=basic;
   t.transform.position=new Vector3((x-y)*.5f,(x+y-3)*.25f,0);
  }
  Capture("diamond_"+path.Split('/')[3]);root.SetActive(false);
 }
 Debug.Log("B4_RENDER_COMPLETE");
 }
}'''
