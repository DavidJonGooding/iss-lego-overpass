"use strict";
const $ = id => document.getElementById(id);
const data = JSON.parse($("data").textContent);
const svgNS = "http://www.w3.org/2000/svg";
const fmt = opts => new Intl.DateTimeFormat("en-GB", {timeZone:data.zone,...opts});
const dateFmt = fmt({day:"numeric",month:"short",year:"numeric"});
const timeFmt = fmt({hour:"2-digit",minute:"2-digit",second:"2-digit"});
const zoneFmt = fmt({timeZoneName:"short"});
const stamp = (s,t) => new Date(1000 * Math.floor(s.start + t));
const clock = (s,t) => timeFmt.format(stamp(s,t));
const clamp = (x,a,b) => Math.max(a,Math.min(x,b));
let scene, mode=data.mode, pos, playing=false, origin=0, wall=0, anchors;
let audio, cueUntil=0, lastTick;
function svg(parent,tag,attrs){
  const el=document.createElementNS(svgNS,tag);
  for(const [name,value] of Object.entries(attrs)) el.setAttribute(name,value);
  $(parent).append(el);
  return el;
}
function stars(){
  const canvas=$("stars"), ctx=canvas.getContext("2d");
  canvas.width=1500; canvas.height=700;
  let seed=25544;
  const random=()=> (seed=seed*16807%2147483647)/2147483647;
  for(let i=0;i<540;i++){
    ctx.globalAlpha=random()*.75+.12;
    ctx.fillStyle=i%2?"#b4d9ff":"#fff";
    ctx.beginPath();ctx.arc(random()*1500,random()*700,random()**4*1.7+.5,0,2*Math.PI);ctx.fill();
  }
}
function buildPanel(){
  stars();
  const banks=[["Idle","#fa534e","#692928"],["Upcoming","#ffc558","#765122"],["Overhead","#51ff97","#0f5c42"]];
  banks.forEach(([name,colour,dim],i)=>{
    const bank=document.createElement("div"), row=document.createElement("div");
    bank.className="bank";bank.textContent=name;
    bank.style.setProperty("--colour",colour);bank.style.setProperty("--dim",dim);
    for(let k=i*3;k<i*3+3;k++){
      const lamp=document.createElement("div");
      lamp.className="bulb";lamp.title="GPIO "+data.pins[k];lamp.id="led"+k;
      row.append(lamp);
    }
    bank.append(row);$("leds").append(bank);
  });
  for(let a=0;a<360;a+=5) svg("ticks","line",{x1:0,y1:-110,x2:0,y2:a%15?-107:-104,stroke:"#697988",transform:"rotate("+a+")"});
  data.scenes.forEach((s,i)=>{
    const d=dateFmt.format(stamp(s,s.rise)).split(" ").slice(0,2).join(" ");
    $("scene").add(new Option(d+"  ·  "+clock(s,s.rise).slice(0,5)+"  ·  "+s.max+"°  ·  "+(s.windows.length?"Viewing":"No view"),i));
  });
}
// Optical sky chart: looking upward puts east on the left.
function point(row){
  const r=110*(1-clamp(row[0],0,90)/90), a=row[1]*Math.PI/180;
  return [-r*Math.sin(a),-r*Math.cos(a)];
}
function drawSky(){
  $("path").replaceChildren();
  const path=(a,b,colour,width,dash)=>{
    const pts=scene.track.slice(a-scene.rise,b-scene.rise);
    svg("path","polyline",{points:pts.map(row=>point(row).join(",")).join(" "),fill:"none",stroke:colour,"stroke-width":width,"stroke-dasharray":dash,"stroke-linecap":"round"});
  };
  path(scene.rise,scene.end,"#b5c4d6",2,"4 5");
  for(const [a,b] of scene.windows) path(a,b,"#74efcf",3,"none");
  for(const t of [scene.rise,scene.end]){
    const [cx,cy]=point(scene.track[Math.min(t,scene.end-1)-scene.rise]);
    svg("path","circle",{cx,cy,r:3.5,stroke:"#a8bacc",fill:t===scene.rise?"#a8bacc":"#101921"});
  }
}
// The same piecewise clock drives the scrubber and demo. Normal speeds use SI seconds.
function map(value,axis){
  const j=1-axis;
  const i=anchors.findIndex(a=>a[axis]>=value);
  if(i<0) return anchors.at(-1)[j];
  if(i===0) return anchors[0][j];
  const a=anchors[i-1], b=anchors[i];
  return a[j]+(value-a[axis])/(b[axis]-a[axis])*(b[j]-a[j]);
}
const progress=t=>map(t,0), seconds=f=>map(f,1);
function resetAnchor(){origin=pos;wall=performance.now();}
function seek(t){
  pos=clamp(t,0,scene.length);
  resetAnchor();lastTick=null;cueUntil=0;$("cue").textContent="";render();
}
function setPlaying(on){
  playing=on;
  resetAnchor();lastTick=null;render();
  $("toggle").setAttribute("aria-label",on?"Pause":"Play");
  $("toggle").querySelector("use").setAttribute("href",on?"#pause":"#play");
}
function span(el,a,b){
  el.style.left=progress(a)*100+"%";
  el.style.width=(progress(b)-progress(a))*100+"%";
}
function choose(i){
  scene=data.scenes[i];$("scene").value=i;
  const r=scene.rise;
  anchors=[[0,0],[r-3600,.025],[r-1800,.10],[r-600,.18],[r-60,.26],[r,.32],[scene.end,.95],[scene.length,1]];
  drawSky();
  span($("flight"),r,scene.end);
  $("good").replaceChildren();
  for(const [a,b] of scene.windows){
    const interval=document.createElement("i");span(interval,a,b);$("good").append(interval);
  }
  $("jumps").replaceChildren();
  for(const [label,t] of [["Start",0],["10 min",r-600],["Rise",r],["Peak",scene.peak],["Set",scene.end]]){
    const button=document.createElement("button"), value=document.createElement("b");
    button.textContent=label;value.textContent=clock(scene,t);button.append(value);
    button.title="Jump to "+label.toLowerCase();
    button.onclick=()=>seek(t);
    $("jumps").append(button);
  }
  seek(scene.peak);setPlaying(false);
}
function frameAt(frames,t){
  let lo=0,hi=frames.length;
  while(hi-lo>1){
    const mid=(lo+hi)>>1;
    if(frames[mid][0]<=t)lo=mid;else hi=mid;
  }
  return frames[lo];
}
function render(){
  const pct=progress(pos);
  $("seek").value=Math.round(pct*10000);
  $("elapsed").style.width=$("knob").style.left=pct*100+"%";
  const tick=Math.floor(pos*2);
  if(lastTick===tick)return;
  lastTick=tick;
  const date=stamp(scene,pos);
  $("clock").textContent=timeFmt.format(date);
  $("date").textContent=dateFmt.format(date);
  $("zone").textContent=zoneFmt.formatToParts(date).find(v=>v.type==="timeZoneName").value;
  $("seek").setAttribute("aria-valuetext",clock(scene,pos));
  let [,state,pins,first,second]=frameAt(scene.modes[mode].frames,pos);
  // At high speed, flashing at simulated time would strobe. Slow only
  // the indicator light to the Pi's one real flash per second.
  if(playing && $("speed").value!=="1" && state==="UPCOMING" && / in [0-9]+s$/.test(first)){
    pins=Math.floor(performance.now()/500)%2?0:56;
  }
  $("first").textContent=first;$("second").textContent=second;
  $("state").querySelector("span").textContent=state;
  $("state").style.color=({IDLE:"#ff9796",UPCOMING:"#ffcb72",OVERHEAD:"#62f7a9"})[state];
  for(let i=0;i<9;i++)$("led"+i).classList.toggle("on",!!(pins&(1<<i)));
  const up=pos>=scene.rise && pos<scene.end;
  const seeing=scene.windows.some(([a,b])=>a<=pos&&pos<b);
  $("view").textContent=seeing?"In view":!scene.windows.length?"No viewing window":up?"Outside window":"Peak "+scene.max+"°";
  $("view").style.color=seeing?"var(--mint)":"var(--muted)";
  $("marker").style.display=up?"":"none";
  if(up){
    const row=scene.track[Math.floor(pos)-scene.rise];
    $("marker").setAttribute("transform","translate("+point(row).join(" ")+")");
    $("az").textContent=row[1].toFixed(1)+"°";
    $("el").textContent=Math.max(0,row[0]).toFixed(1)+"°";
    $("km").innerHTML=row[2].toLocaleString("en-GB")+" <small>km</small>";
  }else{
    for(const id of ["az","el","km"])$(id).textContent="—";
  }
  $("note").textContent="Historical replay  ·  "+data.zone+"  ·  "+
    ({hybrid:"Full passes, viewing alerts",visual:"Viewing windows only",orbital:"All geometric passes"})[mode];
}
function tone(hz,delay,duration){
  if(!audio)return;
  const wave=audio.createOscillator(),gain=audio.createGain(),at=audio.currentTime+delay;
  wave.frequency.value=hz;
  gain.gain.setValueAtTime(0,at);gain.gain.linearRampToValueAtTime(.065,at+.01);
  gain.gain.setValueAtTime(.065,at+duration-.01);gain.gain.linearRampToValueAtTime(0,at+duration);
  wave.connect(gain).connect(audio.destination);wave.start(at);wave.stop(at+duration);
}
function alertBetween(a,b){
  for(const [t,cue,allowed] of scene.modes[mode].cues){
    if(t<=a||t>b)continue;
    const heard=$("audio").value==="preview" || ($("audio").value==="respect" && allowed);
    if(heard){
      if(cue===0)tone(1500,0,.3);
      else{tone(1000,0,.15);tone(1200,.25,.15);}
    }
    $("cue").textContent=(cue===0?"Acquisition":cue+" min warning")+(heard?"":" · muted");
    cueUntil=performance.now()+1300;
  }
}
function tick(now){
  if(playing){
    const dt=Math.max(0,now-wall)/1000;
    const next=$("speed").value==="demo"?seconds(progress(origin)+dt/30):origin+dt*Number($("speed").value);
    const previous=pos;
    pos=Math.min(scene.length,next);
    alertBetween(previous,pos);render();
    if(pos>=scene.length)setPlaying(false);
  }
  if(cueUntil && now>=cueUntil){$("cue").textContent="";cueUntil=0;}
  requestAnimationFrame(tick);
}
function selectMode(value){
  mode=value;
  document.querySelectorAll("[data-mode]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.mode===mode));
  seek(pos);
}
function soundStatus(){
  const setting=$("audio").value;
  $("speaker").setAttribute("href",setting==="off"?"#mute":"#sound");
  $("status").textContent=setting==="preview"?"Tone preview · ignores quiet hours":!data.sound?"Pi buzzer disabled":data.quiet.slice(0,5)===data.quiet.slice(-5)?"Quiet hours off":"Quiet hours "+data.quiet;
}
$("audio").onchange=async()=>{
  soundStatus();
  if($("audio").value==="off")return;
  try{
    audio??=new AudioContext();await audio.resume();
    if($("audio").value==="preview")tone(1200,0,.12);
  }catch{$("audio").value="off";soundStatus();$("status").textContent="Audio unavailable in this browser";}
};
$("scene").onchange=e=>choose(+e.target.value);
$("speed").onchange=resetAnchor;
$("toggle").onclick=()=>{if(pos===scene.length)seek(0);setPlaying(!playing);};
$("restart").onclick=()=>seek(0);
$("demo").onclick=()=>{$("speed").value="demo";seek(0);setPlaying(true);};
$("seek").oninput=e=>seek(seconds(+e.target.value/10000));
document.querySelectorAll("[data-mode]").forEach(b=>b.onclick=()=>selectMode(b.dataset.mode));
document.addEventListener("keydown",e=>{
  if(e.target.matches("input,select,button")||e.altKey||e.metaKey||e.ctrlKey)return;
  if(e.code==="Space"){e.preventDefault();$("toggle").click();}
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();seek(pos+(e.key==="ArrowLeft"?-10:10));}
});
buildPanel();soundStatus();
const peak=Math.max(...data.scenes.map(s=>s.max));
choose(data.scenes.findIndex(s=>s.max===peak));selectMode(mode);
$("speed").value=data.demo?"demo":String(data.speed||10);
if(data.demo||data.speed){seek(0);setPlaying(true);}
requestAnimationFrame(tick);
