"use strict";
const $ = id => document.getElementById(id);
const archived = JSON.parse($("data").textContent);
const land = new Path2D();
for (const polygon of JSON.parse($("land").textContent)) {
  for (const ring of polygon) {
    ring.forEach(([x,y],i) => i ? land.lineTo(x,-y) : land.moveTo(x,-y));
    land.closePath();
  }
}

const rad = Math.PI/180, tau = 2*Math.PI, mint="#68ecd2", blue="#9fbfff";
const clamp = (x,a,b) => Math.min(b,Math.max(a,x));
const wrap = angle => ((angle+180)%360+360)%360-180;
const compass = az => "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split(" ")[Math.floor((az+11.25)/22.5)%16];
const coord = (lat,lon) => Math.abs(lat).toFixed(2)+"°"+(lat>=0?"N":"S")+"  "+Math.abs(lon).toFixed(2)+"°"+(lon>=0?"E":"W");
const clock = t => fmt.clock.format(t*1000);
const hm = t => fmt.short.format(t*1000);
const date = t => fmt.date.format(t*1000);
const zone = t => fmt.zone.formatToParts(t*1000).find(v=>v.type==="timeZoneName").value;
const day = 86400;
let data,fmt,selected,instant,playing=false,filter="all",lastFrame=0,lastTable=0;
let zoom=1,centre=[0,0],follow=false,drag=null,hover=null,skyPoints=[];
const now = () => data.replay ? data.now : Date.now()/1000;
const visible = (p,t) => p.windows.some(([a,b])=>a<=t&&t<b);
const active = t => data.passes.find(p=>p.rise<=t && t<p.end);
const next = t => data.passes.find(p=>p.end>t);
const rangeText = p => p.windows.map(([a,b])=>hm(a)+"–"+hm(b)).join(", ");

// Interpolate angles on their short arc at north and the antimeridian.
function sample(series,t){
  const f=clamp((t-series.start)/series.step,0,series.rows.length-1);
  const i=Math.floor(f), a=series.rows[i], b=series.rows[Math.min(i+1,series.rows.length-1)];
  return a.map((n,j)=>{
    if(j===7)return f-i<.5?n:b[j];
    const delta=j===1||j===6?wrap(b[j]-n):b[j]-n;
    const value=n+(f-i)*delta;
    return j===1?wrap(value):j===6?(value+360)%360:value;
  });
}
function canvas(id){
  const el=$(id),ctx=el.getContext("2d"),w=el.clientWidth,h=el.clientHeight;
  const dpr=Math.min(2,devicePixelRatio || 1);
  if(el.width!==Math.round(w*dpr)||el.height!==Math.round(h*dpr)){
    el.width=Math.round(w*dpr);el.height=Math.round(h*dpr);
  }
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
  return {ctx,w,h};
}
function circle(c,x,y,r,fill,stroke){
  c.beginPath();c.arc(x,y,r,0,tau);
  if(fill){c.fillStyle=fill;c.fill();}
  if(stroke){c.strokeStyle=stroke;c.stroke();}
}
function line(c,points,col,width,dash=[]){
  c.beginPath();
  points.forEach(([x,y],i)=>i?c.lineTo(x,y):c.moveTo(x,y));
  c.lineWidth=width;c.strokeStyle=col;c.setLineDash(dash);c.stroke();c.setLineDash([]);
}
function world(t,row,track){
  const {ctx:c,w,h}=canvas("map");
  const [lat,lon,alt]=row;
  const k=w/360*zoom;
  if(follow)centre=[lon,lat];
  const y0=h/2+centre[1]*k;
  const x0=w/2-centre[0]*k;
  c.fillStyle="#091522";c.fillRect(0,0,w,h);
  c.save();c.translate(x0,y0);c.scale(k,k);
  for(const dx of [-360,0,360]){
    c.save();c.translate(dx,0);
    c.fillStyle="#21394b";c.fill(land,"evenodd");
    c.lineWidth=.65/k;c.strokeStyle="#3c596b";c.stroke(land);
    c.restore();
  }
  c.restore();
  c.font="10px monospace";c.fillStyle="#72899e";c.textAlign="left";
  for(let a=-75;a<90;a+=15){
    const y=y0-a*k;
    line(c,[[0,y],[w,y]],a===0?"#7392aa66":"#607e9633",.8,a===0?[5,4]:[]);
    if(a%30===0)c.fillText(Math.abs(a)+"°"+(a?a>0?"N":"S":""),7,y-5);
  }
  for(let a=-540;a<=540;a+=30){
    const x=x0+a*k;
    line(c,[[x,0],[x,h]],"#607e9633",.8);
  }
  const project=(la,lo)=>[w/2+wrap(lo-centre[0])*k,y0-la*k];
  // Draw adjacent world copies. Do not draw a chord across the date line.
  function poly(points,colour,width,dash,fill){
    let previous=centre[0];
    const path=points.map(([la,lo])=>{
      previous+=wrap(lo-previous);
      return [w/2+(previous-centre[0])*k,y0-la*k];
    });
    for(const dx of [-360,0,360]){
      c.save();c.translate(k*dx,0);line(c,path,colour,width,dash);
      if(fill){c.fillStyle=fill;c.fill();}
      c.restore();
    }
  }
  if($("foot").checked){
    // Spherical Earth, geometric horizon, no atmospheric refraction.
    const rho=Math.acos(6371/(6371+alt)),phi=lat*rad,ring=[];
    for(let bearing=0;bearing<=360;bearing+=2){
      const a=bearing*rad;
      const b=Math.asin(Math.sin(phi)*Math.cos(rho)+Math.cos(phi)*Math.sin(rho)*Math.cos(a));
      const d=Math.atan2(Math.sin(a)*Math.sin(rho)*Math.cos(phi),Math.cos(rho)-Math.sin(phi)*Math.sin(b));
      ring.push([b/rad,lon+d/rad]);
    }
    poly(ring,"#68ecd298",1.2,[],"#60ecd21b");
  }
  const previous=[],future=[];
  for(let j=-135;j<=135;j++){
    const p=sample(track,t+j*20);
    if(j<=0)previous.push(p);
    if(j>=0)future.push(p);
  }
  poly(previous,mint,2,[]);poly(future,blue,2,[6,5]);
  const [sx,sy]=project(lat,lon);
  const [x,y]=project(...data.location);
  c.lineWidth=1.5;
  circle(c,x,y,8,"#ffb44926","#ffc56b99");circle(c,x,y,3.5,"#ffbe63","#40240d");
  c.save();c.translate(sx,sy);c.rotate(-.52);
  c.shadowColor="#000";c.shadowBlur=7;c.fillStyle="#ecffff";
  c.fillRect(-16,-5,10,10);c.fillRect(6,-5,10,10);c.fillRect(-3,-8,6,16);
  c.fillRect(-7,-1,14,2);c.shadowBlur=0;
  for(const edge of [-16,6]){
    line(c,[[edge,0],[edge+10,0]],"#45718b",1);
    line(c,[[edge+5,-5],[edge+5,5]],"#45718b",1);
  }
  c.restore();
  const labelX=sx>w-48?sx-48:sx+18;
  c.fillStyle="#07131e";c.fillRect(labelX,sy-12,31,20);
  c.font="bold 12px monospace";c.fillStyle="white";c.fillText("ISS",labelX+5,sy+2);
}
function sky(p,t){
  const {ctx:c,w,h}=canvas("sky"),r=Math.min(w,h)/2-21;
  if(r<=0)return;
  c.translate(w/2,h/2);c.lineWidth=1;c.textAlign="center";c.textBaseline="middle";
  circle(c,0,0,r,"#0d1723","#455b6f");
  for(let a=0;a<360;a+=45)line(c,[[0,0],[r*Math.sin(a*rad),r*Math.cos(a*rad)]],"#36495e",1,[3,4]);
  for(let i=1;i<3;i++)circle(c,0,0,i*r/3,null,"#32465b");
  c.font="600 12px sans-serif";c.fillStyle="#ccdeed";
  ["N","W","S","E"].forEach((v,i)=>c.fillText(v,(r+13)*Math.sin(i*Math.PI/2),-(r+13)*Math.cos(i*Math.PI/2)));
  c.font="11px sans-serif";c.fillStyle="#93a7bb";
  c.fillText("30°",13,-2*r/3-7);c.fillText("60°",13,-r/3-7);
  skyPoints=[];
  if(!p)return;
  // Looking up places east to the left of north.
  skyPoints=p.sky.rows.slice(0,-1).map(row=>{
    const radius=r*(1-clamp(row[5],0,90)/90);
    return [-radius*Math.sin(row[6]*rad),-radius*Math.cos(row[6]*rad)];
  });
  line(c,skyPoints,blue,1.8,[4,4]);
  for(const [a,b] of p.windows)line(c,skyPoints.slice(a-p.rise,b-p.rise),mint,3);
  circle(c,...skyPoints[0],3.5,blue);circle(c,...skyPoints.at(-1),3.5,"#101a22",blue);
  if(t>=p.rise&&t<p.end){
    const pt=skyPoints[Math.floor(t-p.rise)];
    circle(c,...pt,10,"#73ffe53d");c.lineWidth=1.5;circle(c,...pt,4.5,mint,"white");
  }
  if(hover!==null&&skyPoints[hover]){
    const [x,y]=skyPoints[hover];circle(c,x,y,4,"#ffcc82");
    const mid=clamp(x,44-w/2,w/2-44);
    c.fillStyle="#050e19";c.fillRect(mid-37,y-24,74,18);
    c.fillStyle="#fff";c.font="12px monospace";c.fillText(clock(p.rise+hover),mid,y-15);
  }
}

function schedule(){
  const current=now();
  const rows=data.passes.filter(p=>filter==="past"?p.end<=current&&p.end>current-day:p.end>current&&(filter!=="visible"||p.windows.length));
  const table=document.querySelector("tbody");table.replaceChildren();
  $("cloudHead").hidden=!data.clouds;
  for(const p of rows){
    const tr=table.insertRow();
    if(p===selected||(!selected&&p===next(current)))tr.className="selected";
    const cell=v=>{const td=tr.insertCell();td.textContent=v;return td;};
    cell(date(p.rise));cell(clock(p.rise));cell(clock(p.peak));cell(clock(p.end));
    const level=document.createElement("i");
    level.style.setProperty("--level",100*p.max/90+"%");cell(p.max.toFixed(1)+"°").prepend(level);
    cell(compass(p.az[0])+" → "+compass(p.az[1]));
    if(p.windows.length){
      const v=document.createElement("b");v.textContent=rangeText(p);cell("").append(v);
    }else cell("—");
    if(data.clouds)cell(p.cloud===null?"—":p.cloud+"%");
    const button=document.createElement("button");button.textContent="Explore ↗";
    button.setAttribute("aria-label","Explore "+date(p.rise)+" "+clock(p.rise));
    cell("").append(button);
    tr.onclick=()=>{select(p,p.peak);$("board").scrollIntoView({block:"nearest"});window.scrollTo(0,0);};
  }
  $("count").textContent=rows.length+(rows.length===1?" pass":" passes")+" · Minimum peak "+data.minPeak+"°";
  $("empty").hidden=rows.length>0;$("empty").textContent="No matching passes in this interval.";
  $("explain").textContent=filter==="past"?"Reconstructed from orbital elements.":"Local times · "+data.zone+" · Later predictions may shift";
  lastTable=current;
}
function select(p,t){
  selected=p;playing=false;instant=t;hover=null;
  $("controls").hidden=!p;$("liveSummary").hidden=!!p;$("back").hidden=data.replay||!p;
  if(p){
    $("seek").max=p.end-p.rise;
    $("rise").textContent=clock(p.rise);$("end").textContent=clock(p.end);
    $("play").textContent="▶";$("play").setAttribute("aria-label","Play pass");
  }
  schedule();paint();
}
function paint(){
  const t=selected?instant:now();
  const p=selected||next(t),up=p&&t>=p.rise&&t<p.end;
  const series=selected||up?p.sky:data.track;
  const row=sample(series,t);
  const [lat,lon,height,speed,distance,el,az,sun]=row;
  $("source").textContent=data.replay?"Historical replay":selected?"Pass preview":"Live prediction";
  $("source").classList.toggle("live",!data.replay&&!selected);
  $("clock").textContent=clock(t);$("date").textContent=date(t);$("zone").textContent=zone(t);
  $("coords").textContent=coord(lat,lon);
  $("height").innerHTML=height.toFixed(1)+" <small>km</small>";
  $("speed").innerHTML=speed.toFixed(2)+" <small>km/s</small>";
  $("distance").innerHTML=Math.round(distance).toLocaleString("en-GB")+" <small>km</small>";
  $("sunlit").textContent=sun?"Sunlit":"In shadow";
  $("sunlit").style.color=sun?"#ffce81":"#b3c7e7";
  $("az").textContent=az.toFixed(1)+"°";$("el").textContent=el.toFixed(1)+"°";
  $("bearing").textContent=compass(az);
  $("status").textContent=up?(visible(p,t)?"Viewing window":"Above horizon"):selected?"Pass ended":p?"Next track":"No pass";
  $("status").classList.toggle("visible",up&&visible(p,t));
  $("window").textContent=p?(p.windows.length?"Viewing "+rangeText(p):"No viewing window this pass"):"No qualifying pass this week";
  $("liveSummary").textContent=p?(up?"Pass ends at "+clock(p.end):"Next rise · "+date(p.rise)+" · "+clock(p.rise)):"No upcoming pass";
  if(selected){
    $("seek").value=t-p.rise;
    $("seek").setAttribute("aria-valuetext",clock(t));
  }
  world(t,row,selected?p.track:data.track);sky(p,t);
}

function install(payload){
  const old=selected;
  data=payload;
  const format=opts=>new Intl.DateTimeFormat("en-GB",{timeZone:data.zone,...opts});
  fmt={
    clock:format({hour:"2-digit",minute:"2-digit",second:"2-digit"}),
    short:format({hour:"2-digit",minute:"2-digit"}),
    date:format({day:"numeric",month:"short",year:"numeric"}),
    zone:format({timeZoneName:"short"})
  };
  $("site").querySelector("span").textContent=coord(...data.location);
  $("meteo").hidden=!data.clouds;
  $("epoch").textContent="Orbit epoch · "+new Date(data.epoch*1000).toISOString().slice(0,19).replace("T"," ")+" UTC";
  $("board").hidden=false;$("notice").hidden=true;
  if(data.replay){
    const p=active(data.now)||next(data.now)||data.passes[0];
    select(p,p===active(data.now)?data.now:p?.peak);
    if(!p)$("transport").hidden=true;
  }else if(old){
    const updated=data.passes.find(p=>Math.abs(p.rise-old.rise)<120);
    select(updated,updated&&clamp(instant,updated.rise,updated.end));
  }else select(null);
}
function unavailable(message){
  $("notice").textContent=message;$("notice").hidden=false;
  if(!data || Date.now()/1000>=data.expires){
    $("board").hidden=true;$("source").textContent="Unavailable";
    $("source").classList.remove("live");
    for(const id of ["date","clock","zone"])$(id).textContent="";
  }
}
async function poll(){
  try{
    const headers=data&&!$("board").hidden?{"If-None-Match":'"'+data.now+'"'}:{};
    const result=await fetch("/snapshot.json",{cache:"no-store",headers});
    if(result.status===304){
      $("notice").hidden=true;
      return;
    }
    if(!result.ok)throw new Error("offline");
    const json=await result.json();
    if(json.message)unavailable(json.message);
    else if(json.expires<=Date.now()/1000)unavailable("Prediction expired. Check the server and clock.");
    else if(json.now!==data?.now||$("board").hidden)install(json);
    else $("notice").hidden=true;
  }catch{unavailable("Server disconnected. Retrying…");}
  finally{setTimeout(poll,data?60000:4000);}
}
function setPlay(value){
  playing=value;lastFrame=performance.now();
  $("play").textContent=value?"Ⅱ":"▶";
  $("play").setAttribute("aria-label",value?"Pause pass":"Play pass");
}
function scrub(t){setPlay(false);instant=t;paint();}
$("play").onclick=()=>{
  if(instant>=selected.end)instant=selected.rise;
  setPlay(!playing);paint();
};
$("seek").oninput=e=>scrub(selected.rise+Number(e.target.value));
$("rise").onclick=()=>scrub(selected.rise);
$("end").onclick=()=>scrub(selected.end);
$("peak").onclick=()=>scrub(selected.peak);
$("back").onclick=()=>select(null);
document.querySelectorAll("[data-filter]").forEach(button=>button.onclick=()=>{
  filter=button.dataset.filter;
  document.querySelectorAll("[data-filter]").forEach(b=>b.setAttribute("aria-pressed",b===button));
  schedule();
});
$("plus").onclick=()=>{zoom=Math.min(4,zoom*1.5);paint();};
$("minus").onclick=()=>{zoom=Math.max(1,zoom/1.5);if(zoom===1&&!follow)centre=[0,0];paint();};
$("follow").onclick=()=>{
  follow=!follow;
  $("follow").setAttribute("aria-pressed",follow);
  if(!follow){centre=[0,0];zoom=1;}
  paint();
};
$("foot").onchange=paint;
$("map").onpointerdown=e=>{
  drag=[e.clientX,e.clientY,...centre];$("map").setPointerCapture(e.pointerId);
};
$("map").onpointermove=e=>{
  if(!drag)return;
  follow=false;$("follow").setAttribute("aria-pressed","false");
  const k=$("map").clientWidth/360*zoom;
  centre=[wrap(drag[2]-(e.clientX-drag[0])/k),clamp(drag[3]+(e.clientY-drag[1])/k,-80,80)];
  paint();
};
$("map").onlostpointercapture=()=>{drag=null;};
$("sky").onpointermove=e=>{
  const rect=$("sky").getBoundingClientRect();
  const x=e.clientX-rect.left-rect.width/2,y=e.clientY-rect.top-rect.height/2;
  let best=20;hover=null;
  skyPoints.forEach(([a,b],i)=>{
    const d=Math.hypot(x-a,y-b);
    if(d<best){hover=i;best=d;}
  });
  $("sky").style.cursor=hover!==null?"pointer":"default";
  paint();
};
$("sky").onpointerleave=()=>{hover=null;paint();};
$("sky").onclick=()=>{
  if(hover===null)return;
  const p=selected||next(now());
  if(p&&skyPoints[hover])select(p,p.rise+hover);
};
window.addEventListener("resize",()=>{if(data&&!$("board").hidden)paint();});
setInterval(()=>{
  if(!data||$("board").hidden)return;
  if(!data.replay&&now()>=data.expires){
    unavailable("Prediction expired. Waiting for updated orbital data.");return;
  }
  if(playing){
    const frame=performance.now();
    instant=Math.min(selected.end,instant+(frame-lastFrame)*Number($("rate").value)/1000);
    lastFrame=frame;
    if(instant>=selected.end)setPlay(false);
    paint();
  }else if(!selected&&!data.replay && Date.now()-lastFrame>=1000){
    lastFrame=Date.now();paint();
  }
  if(!data.replay&&now()-lastTable>=30)schedule();
},100);
if(archived)install(archived);else poll();
