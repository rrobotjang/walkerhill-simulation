import json
import canonical
_recs=canonical.load("personas.canonical.jsonl")
data=[{"customer_id":r["persona_id"],
       "display_number":r["display_number"],
       "list_line":r["provenance"]["list_line"],
       "signature":r["provenance"]["signature"],
       "reason":r["provenance"]["reason"],
       "tier":r["provenance"]["tier"]} for r in _recs]
PAYLOAD=json.dumps(data,ensure_ascii=False)

TPL = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>워커힐 SNV 스페셜 티어 — 인간 기준값 평가</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--line:#2a2f3a;--tx:#e6e9ef;--dim:#9aa3b2;--acc:#c8a24a;--ok:#3f9b6d}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--tx);font-family:Pretendard,"Apple SD Gothic Neo","Noto Sans KR",system-ui,sans-serif;font-size:15px;line-height:1.55}
.wrap{max-width:920px;margin:0 auto;padding:24px 20px 80px}
h1{font-size:19px;margin:0 0 4px;font-weight:700}
.sub{color:var(--dim);font-size:13px;margin-bottom:18px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:16px}
.stim b{color:var(--acc)}
.stim ul{margin:8px 0 0;padding-left:18px;color:var(--dim);font-size:13.5px}
.stim li{margin:2px 0}
.raters{display:flex;gap:8px;flex-wrap:wrap}
.raters button{flex:1;min-width:120px;padding:12px;background:#1d2129;border:1px solid var(--line);color:var(--tx);border-radius:10px;font-size:15px;cursor:pointer}
.raters button.on{border-color:var(--acc);background:#241f12;color:var(--acc);font-weight:700}
.bar{height:6px;background:#1d2129;border-radius:4px;overflow:hidden;margin:14px 0 6px}
.bar i{display:block;height:100%;background:var(--acc);width:0;transition:width .2s}
.meta{display:flex;justify-content:space-between;color:var(--dim);font-size:12.5px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px}
.no{color:var(--dim);font-size:12.5px;letter-spacing:.06em}
.line{font-size:14px;color:var(--dim);margin:6px 0 12px}
.sig{font-size:22px;font-weight:700;line-height:1.4;margin:0 0 6px}
.sig:before{content:"\201C";color:var(--acc)}
.sig:after{content:"\201D";color:var(--acc)}
.why{font-size:12.5px;color:#7d8593;border-left:2px solid var(--line);padding-left:10px;margin:12px 0 4px}
.q{font-size:13px;color:var(--dim);margin:20px 0 8px}
.row{display:flex;align-items:center;gap:10px;padding:9px 0;border-top:1px solid #1f232b}
.row.cur{background:#1b1f27;border-radius:8px;padding:9px 8px;margin:0 -8px}
.px{width:150px;flex:none;font-variant-numeric:tabular-nums}
.px b{font-size:15px}
.px span{display:block;font-size:11.5px;color:var(--dim)}
.opts{display:flex;gap:6px;flex:1}
.opts button{flex:1;padding:10px 0;background:#1d2129;border:1px solid var(--line);color:var(--dim);border-radius:8px;cursor:pointer;font-size:13px;font-variant-numeric:tabular-nums}
.opts button:hover{border-color:#3a4150}
.opts button.on{background:var(--acc);border-color:var(--acc);color:#141414;font-weight:700}
.scale{display:flex;justify-content:space-between;color:#6b7280;font-size:11.5px;margin:4px 0 0 160px}
.nav{display:flex;gap:10px;margin-top:20px}
.nav button{flex:1;padding:13px;border-radius:10px;border:1px solid var(--line);background:#1d2129;color:var(--tx);font-size:14px;cursor:pointer}
.nav button.pri{background:var(--acc);border-color:var(--acc);color:#141414;font-weight:700}
.nav button:disabled{opacity:.35;cursor:default}
.foot{color:#6b7280;font-size:12px;margin-top:22px;text-align:center}
kbd{background:#242a34;border:1px solid var(--line);border-radius:4px;padding:1px 5px;font-size:11px}
.done{text-align:center;padding:40px 10px}
.done h2{color:var(--ok)}
</style></head><body><div class="wrap">
<h1>피크일 성인 스페셜 티어 — 인간 기준값 평가</h1>
<div class="sub">28명 코호트 · 3개 가격대 · 5점 전환 의향 · 평가자 1인당 84칸</div>

<div class="panel stim">
  <div><b>자극(신상품)</b> — 2026 산타 패키지 <b>휘바 욜루아</b> 기준가 549,000원 대비, 아래 혜택을 추가한 <b>성인 2인 전용 티어</b></div>
  <ul>
    <li>추가 혜택: <b>체류 시간 30분 연장 + 스파클링 와인 1병</b></li>
    <li>적용일: 피크일 12/24~12/25 (성인 2인 기준, 1박)</li>
    <li>가격대: <b>599,000원(+5만) · 649,000원(+10만) · 699,000원(+15만)</b></li>
  </ul>
</div>

<div class="panel">
  <div class="raters" id="raters">
    <button data-r="이글조">이글조</button>
    <button data-r="희지박">희지박</button>
    <button data-r="로봇장">로봇장</button>
  </div>
</div>

<div id="stage" style="display:none">
  <div class="bar"><i id="pbar"></i></div>
  <div class="meta"><span id="pnum"></span><span id="pfill"></span></div>

  <div class="card" style="margin-top:14px">
    <div class="no" id="cno"></div>
    <div class="line" id="cline"></div>
    <p class="sig" id="csig"></p>
    <div class="why" id="cwhy"></div>
    <div class="q">이 고객이 아래 가격으로 이 상품을 구매할 의향은? (1 = 절대 안 산다 · 5 = 반드시 산다)</div>
    <div id="rows"></div>
    <div class="scale"><span>1 절대 안 산다</span><span>3 반반</span><span>5 반드시 산다</span></div>
    <div class="nav">
      <button id="prev">← 이전</button>
      <button id="next" class="pri">다음 →</button>
    </div>
    <div class="foot"><kbd>1</kbd>~<kbd>5</kbd> 입력 · <kbd>↓</kbd><kbd>↑</kbd> 가격 이동 · <kbd>Enter</kbd> 다음 · 자동 저장됨</div>
  </div>
</div>

<div id="finish" class="done" style="display:none">
  <h2>평가 완료</h2>
  <p id="fmsg"></p>
  <button id="dl" class="pri" style="padding:14px 28px;border-radius:10px;border:none;background:var(--acc);color:#141414;font-weight:700;font-size:15px;cursor:pointer">CSV 내려받기</button>
</div>
</div>

<script>
const DATA = __DATA__;
const PRICES = [
  {p:599000, d:"+5만 (P=5)"},
  {p:649000, d:"+10만 (P=10)"},
  {p:699000, d:"+15만 (P=15)"}
];
const RATERS = ["이글조","희지박","로봇장"];
let rater=null, order=[], idx=0, row=0, ans={};

function seed(s){let h=2166136261;for(const c of s){h^=c.charCodeAt(0);h=Math.imul(h,16777619)}return h>>>0}
function shuffle(a,s){let x=seed(s),o=a.slice();for(let i=o.length-1;i>0;i--){x=(x*1664525+1013904223)>>>0;const j=x%(i+1);[o[i],o[j]]=[o[j],o[i]]}return o}
function key(cid,p){return cid+"|"+p}
function save(){localStorage.setItem("wh_rating_"+rater,JSON.stringify(ans))}
function load(){try{return JSON.parse(localStorage.getItem("wh_rating_"+rater)||"{}")}catch(e){return {}}}

function start(r){
  rater=r; ans=load(); order=shuffle(DATA,r);
  document.querySelectorAll("#raters button").forEach(b=>b.classList.toggle("on",b.dataset.r===r));
  document.getElementById("stage").style.display="block";
  idx=0;row=0;render();
}
function doneCount(){
  let n=0; for(const c of DATA){for(const p of PRICES){if(ans[key(c.customer_id,p.p)])n++}}
  return n;
}
function render(){
  const c=order[idx];
  document.getElementById("cno").textContent=c.display_number;
  document.getElementById("cline").textContent=c.list_line;
  document.getElementById("csig").textContent=c.signature;
  document.getElementById("cwhy").textContent=c.reason;
  const rows=document.getElementById("rows"); rows.innerHTML="";
  PRICES.forEach((pr,i)=>{
    const div=document.createElement("div");
    div.className="row"+(i===row?" cur":"");
    const px=document.createElement("div");
    px.className="px";
    px.innerHTML="<b>"+pr.p.toLocaleString()+"원</b><span>"+pr.d+"</span>";
    const opts=document.createElement("div");
    opts.className="opts";
    for(let v=1;v<=5;v++){
      const b=document.createElement("button");
      b.textContent=v;
      if(ans[key(c.customer_id,pr.p)]===v)b.classList.add("on");
      b.onclick=()=>set(c.customer_id,pr.p,v,i);
      opts.appendChild(b);
    }
    div.appendChild(px);div.appendChild(opts);
    div.onclick=(e)=>{if(e.target.tagName!=="BUTTON"){row=i;render()}};
    rows.appendChild(div);
  });
  const d=doneCount(),t=DATA.length*PRICES.length;
  document.getElementById("pbar").style.width=(100*d/t)+"%";
  document.getElementById("pnum").textContent="고객 "+(idx+1)+" / "+DATA.length;
  document.getElementById("pfill").textContent="입력 "+d+" / "+t;
  document.getElementById("prev").disabled=idx===0;
  document.getElementById("next").textContent=idx===DATA.length-1?"마치기":"다음 →";
}
function set(cid,p,v,i){
  ans[key(cid,p)]=v; save();
  if(i===row&&row<PRICES.length-1){row++} 
  render();
}
function next(){
  if(idx<DATA.length-1){idx++;row=0;render()}
  else{finish()}
}
function finish(){
  const d=doneCount(),t=DATA.length*PRICES.length;
  if(d<t){ if(!confirm("아직 "+(t-d)+"칸이 비어 있습니다. 그래도 마치시겠습니까?"))return; }
  document.getElementById("stage").style.display="none";
  document.getElementById("finish").style.display="block";
  document.getElementById("fmsg").textContent=rater+" · "+d+" / "+t+"칸 입력 완료";
}
function csv(){
  let s="rater,customer_id,display_number,price_krw,intention\n";
  for(const c of DATA){for(const pr of PRICES){
    const v=ans[key(c.customer_id,pr.p)];
    s+=[rater,c.customer_id,c.display_number,pr.p,v||""].join(",")+"\n";
  }}
  const blob=new Blob(["\ufeff"+s],{type:"text/csv;charset=utf-8"});
  const a=document.createElement("a");
  a.href=URL.createObjectURL(blob);
  a.download="rating_"+rater+".csv";
  a.click();
}
document.querySelectorAll("#raters button").forEach(b=>b.onclick=()=>start(b.dataset.r));
document.getElementById("prev").onclick=()=>{if(idx>0){idx--;row=0;render()}};
document.getElementById("next").onclick=next;
document.getElementById("dl").onclick=csv;
document.addEventListener("keydown",e=>{
  if(!rater||document.getElementById("stage").style.display==="none")return;
  if(e.key>="1"&&e.key<="5"){set(order[idx].customer_id,PRICES[row].p,+e.key,row);e.preventDefault()}
  else if(e.key==="ArrowDown"){row=Math.min(row+1,2);render();e.preventDefault()}
  else if(e.key==="ArrowUp"){row=Math.max(row-1,0);render();e.preventDefault()}
  else if(e.key==="Enter"||e.key==="ArrowRight"){next();e.preventDefault()}
  else if(e.key==="ArrowLeft"){if(idx>0){idx--;row=0;render()}e.preventDefault()}
});
</script></body></html>"""

open("rating-sheet.html","w",encoding="utf-8").write(TPL.replace("__DATA__",PAYLOAD))
print("written")
