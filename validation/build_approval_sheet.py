import json
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))
CANON = os.path.join(ROOT, "personas.canonical.jsonl")
EVID_BASES = ["/Users/robotjang/Hillink/hillink/handover/data",
              "/Users/robotjang/Hillink/hillink/handover"]
RATERS = ["이글조", "희지박", "로봇장"]


def find_evidence(rel):
    for b in EVID_BASES:
        p = os.path.join(b, rel)
        if os.path.exists(p):
            return p
    return None


def excerpt(text, n=900):
    if "[원문 전체]" in text:
        text = text.split("[원문 전체]", 1)[1]
    text = re.sub(r"\s+", " ", text).strip()
    return text[:n] + ("…" if len(text) > n else "")


def collect():
    rows = [json.loads(l) for l in open(CANON, encoding="utf-8") if l.strip()]
    out = []
    for r in rows:
        p = find_evidence(r["provenance"]["evidence_file"])
        if not p:
            continue
        d = json.load(open(p, encoding="utf-8"))
        posts = d.get("posts") or []
        url = None
        src = None
        for post in posts:
            m = re.search(r"https?://\S+", post.get("text", ""))
            if m:
                url = m.group(0).rstrip(".,)]")
                src = post
                break
        if not url:
            continue
        title = None
        for line in src["text"].split("\n"):
            if line.startswith("[제목:"):
                title = line.replace("[제목:", "").strip().rstrip("]")
                break
        out.append({
            "persona_id": r["persona_id"],
            "display_number": r["display_number"],
            "tier": r["provenance"]["tier"],
            "signature": r["provenance"]["signature"],
            "list_line": r["provenance"]["list_line"],
            "reason": r["provenance"]["reason"],
            "user_char": r["oasis"]["user_char"],
            "url": url,
            "title": title or "",
            "excerpt": excerpt(src["text"]),
            "domain": re.sub(r"^https?://([^/]+).*", r"\1", url),
            "official": "walkerhill.com" in url,
            "n_posts": len(posts),
            "n_posts_with_url": sum(1 for x in posts if "http" in x.get("text", "")),
        })
    return out


data = collect()
PAYLOAD = json.dumps(data, ensure_ascii=False)
RATER_JSON = json.dumps(RATERS, ensure_ascii=False)

TPL = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>14명 의미승인 — 원문 대조</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--line:#2a2f3a;--tx:#e6e9ef;--dim:#9aa3b2;--acc:#c8a24a;--ok:#3f9b6d;--bad:#b4553f}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--tx);font-family:Pretendard,"Apple SD Gothic Neo","Noto Sans KR",system-ui,sans-serif;font-size:15px;line-height:1.55}
.wrap{max-width:980px;margin:0 auto;padding:24px 20px 90px}
h1{font-size:19px;margin:0 0 4px;font-weight:700}
.sub{color:var(--dim);font-size:13px;margin-bottom:18px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:16px}
.panel ul{margin:6px 0 0;padding-left:18px;color:var(--dim);font-size:13px}
.raters{display:flex;gap:8px;flex-wrap:wrap}
.raters button{flex:1;min-width:110px;padding:11px;background:#1d2129;border:1px solid var(--line);color:var(--tx);border-radius:10px;font-size:15px;cursor:pointer}
.raters button.on{border-color:var(--acc);background:#241f12;color:var(--acc);font-weight:700}
.bar{height:6px;background:#1d2129;border-radius:4px;overflow:hidden;margin:14px 0 6px}
.bar i{display:block;height:100%;background:var(--acc);width:0;transition:width .2s}
.meta{display:flex;justify-content:space-between;color:var(--dim);font-size:12.5px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px 22px}
.head{display:flex;justify-content:space-between;align-items:baseline;gap:12px}
.no{color:var(--dim);font-size:12.5px;letter-spacing:.06em}
.tier{font-size:11.5px;color:var(--acc);border:1px solid #3a3320;border-radius:999px;padding:2px 9px}
h3{font-size:12px;letter-spacing:.08em;color:var(--dim);margin:18px 0 8px;font-weight:600}
.sig{font-size:20px;font-weight:700;line-height:1.4;margin:0 0 4px}
.sig:before{content:"\201C";color:var(--acc)}
.sig:after{content:"\201D";color:var(--acc)}
.line{font-size:13.5px;color:var(--dim);margin:2px 0 0}
.why{font-size:12.5px;color:#7d8593;border-left:2px solid var(--line);padding-left:10px;margin:10px 0 0}
.src{background:#12151b;border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.src a{color:#7fb0d8;font-size:12.5px;word-break:break-all;text-decoration:none}
.src .t{font-size:13px;color:var(--tx);margin:2px 0 8px;font-weight:600}
.src .x{font-size:12.5px;color:#9aa3b2;max-height:190px;overflow:auto;white-space:pre-wrap}
.q{margin:18px 0 0}
.qt{font-size:13.5px;margin:0 0 8px;color:var(--tx)}
.qt b{color:var(--acc)}
.opts{display:flex;gap:8px}
.opts button{flex:1;padding:11px 0;background:#1d2129;border:1px solid var(--line);color:var(--dim);border-radius:9px;cursor:pointer;font-size:13.5px}
.opts button:hover{border-color:#3a4150}
.opts button.on{background:var(--acc);border-color:var(--acc);color:#141414;font-weight:700}
.opts button.on[data-v="no"]{background:var(--bad);border-color:var(--bad);color:#fff}
.opts button.on[data-v="na"]{background:#3a4150;border-color:#3a4150;color:#fff}
textarea{width:100%;margin-top:10px;background:#12151b;border:1px solid var(--line);border-radius:8px;color:var(--tx);padding:9px 11px;font-size:13px;font-family:inherit;resize:vertical;min-height:44px}
.nav{display:flex;gap:10px;margin-top:20px}
.nav button{flex:1;padding:13px;border-radius:10px;border:1px solid var(--line);background:#1d2129;color:var(--tx);font-size:14px;cursor:pointer}
.nav button.pri{background:var(--acc);border-color:var(--acc);color:#141414;font-weight:700}
.nav button:disabled{opacity:.35;cursor:default}
.foot{color:#6b7280;font-size:12px;margin-top:22px;text-align:center}
kbd{background:#242a34;border:1px solid var(--line);border-radius:4px;padding:1px 5px;font-size:11px}
.done{text-align:center;padding:36px 10px}
.done h2{color:var(--ok)}
</style></head><body><div class="wrap">
<h1>14명 의미승인 — 원문 대조</h1>
<div class="sub">우리가 쓴 설명이 원문에 근거하는지, 그리고 이 고객이 557,000원 다이닝 크레딧 패키지를 살 성향으로 읽히는지 판정합니다.</div>
<div class="panel">
  <ul>
    <li><b>Q1 원문 정합성</b> — 우리 설명이 원문과 어긋나지 않는가</li>
    <li><b>Q2 분석 적합성</b> — 557,000원 크레딧 패키지 구매 성향으로 읽히는가</li>
    <li>판단불가(na)는 통과가 아닙니다. 불확실하면 na를 쓰십시오.</li>
    <li>키: <kbd>1</kbd><kbd>2</kbd><kbd>3</kbd> = Q1, <kbd>4</kbd><kbd>5</kbd><kbd>6</kbd> = Q2, <kbd>←</kbd><kbd>→</kbd> 이동</li>
  </ul>
</div>
<div class="panel"><div class="raters" id="raters"></div></div>
<div class="bar"><i id="prog"></i></div>
<div class="meta"><span id="mleft"></span><span id="mright"></span></div>
<div class="card" id="card"></div>
<div class="nav">
  <button id="prev">← 이전</button>
  <button id="next" class="pri">다음 →</button>
</div>
<div class="foot">응답은 이 브라우저에만 저장됩니다. 완료 후 CSV를 내려받아 제출하십시오.</div>
<div class="done" id="done" style="display:none">
  <h2>완료</h2>
  <p id="sum"></p>
  <button id="csv" class="pri" style="padding:13px 26px;border-radius:10px;border:0;background:var(--acc);color:#141414;font-weight:700;font-size:15px;cursor:pointer">CSV 내려받기</button>
</div>
</div>
<script>
const DATA=__PAYLOAD__, RATERS=__RATERS__, KEY="approval14.v1";
let state=JSON.parse(localStorage.getItem(KEY)||'{"rater":null,"ans":{}}');
const save=()=>localStorage.setItem(KEY,JSON.stringify(state));
let idx=0;
const Q1=[["yes","일치"],["no","불일치"],["na","판단불가"]];
const Q2=[["yes","적합"],["no","부적합"],["na","판단불가"]];
function rec(){return state.ans[state.rater]=state.ans[state.rater]||{};}
function ans(id){return rec()[id]=rec()[id]||{q1:null,q2:null,memo:""};}
function renderRaters(){
  const w=document.getElementById('raters'); w.innerHTML='';
  RATERS.forEach(n=>{const b=document.createElement('button');b.textContent=n;
    if(state.rater===n)b.className='on';
    b.onclick=()=>{state.rater=n;save();idx=0;render();};w.appendChild(b);});
}
function render(){
  renderRaters();
  if(!state.rater){document.getElementById('card').innerHTML='<div style="text-align:center;color:var(--dim);padding:30px">평가자를 먼저 선택하십시오.</div>';return;}
  const d=DATA[idx], a=ans(d.persona_id);
  const total=DATA.length*2, done=DATA.reduce((s,x)=>{const q=rec()[x.persona_id]||{};return s+(q.q1?1:0)+(q.q2?1:0);},0);
  document.getElementById('prog').style.width=(done/total*100)+'%';
  document.getElementById('mleft').textContent=`${idx+1} / ${DATA.length}`;
  document.getElementById('mright').textContent=`${done} / ${total} 문항`;
  const opts=(list,cur,attr)=>list.map(([v,l])=>`<button data-v="${v}" class="${cur===v?'on':''}" onclick="setA('${attr}','${v}')">${l}</button>`).join('');
  document.getElementById('card').innerHTML=`
    <div class="head"><span class="no">${d.display_number} · ${d.persona_id}</span><span class="tier">${d.tier}</span></div>
    <h3>우리가 쓴 설명</h3>
    <p class="sig">${esc(d.signature)}</p>
    <p class="line">${esc(d.list_line)}</p>
    <p class="why">${esc(d.reason)}</p>
    <h3>원문 (${d.n_posts_with_url}/${d.n_posts}건 링크 보유)${d.official?' <span style="color:#b4553f">— 자사 공식 페이지, 고객 원문 아님</span>':''}</h3>
    <div class="src">
      <div class="t">${esc(d.title)}</div>
      <a href="${d.url}" target="_blank" rel="noopener">${esc(d.url)}</a>
      <div class="x">${esc(d.excerpt)}</div>
    </div>
    <div class="q"><p class="qt"><b>Q1.</b> 우리 설명이 원문과 어긋나지 않는가?</p><div class="opts">${opts(Q1,a.q1,'q1')}</div></div>
    <div class="q"><p class="qt"><b>Q2.</b> 이 고객이 557,000원 다이닝 크레딧 패키지를 살 성향으로 읽히는가?</p><div class="opts">${opts(Q2,a.q2,'q2')}</div></div>
    <textarea placeholder="메모 (선택)" oninput="setMemo(this.value)">${esc(a.memo||'')}</textarea>`;
  document.getElementById('prev').disabled=idx===0;
  document.getElementById('next').textContent=idx===DATA.length-1?'완료 →':'다음 →';
}
function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function setA(attr,v){if(!state.rater)return;const d=DATA[idx];ans(d.persona_id)[attr]=v;save();render();
  if(attr==='q1'&&ans(d.persona_id).q2)setTimeout(()=>{if(idx<DATA.length-1){idx++;render();}},160);}
function setMemo(v){if(!state.rater)return;ans(DATA[idx].persona_id).memo=v;save();}
document.getElementById('prev').onclick=()=>{if(idx>0){idx--;render();}};
document.getElementById('next').onclick=()=>{
  if(idx<DATA.length-1){idx++;render();return;}
  const r=rec();let ok=0,no=0,na=0;
  DATA.forEach(d=>{const q=r[d.persona_id]||{};if(q.q1==='yes'&&q.q2==='yes')ok++;else if(q.q1==='no'||q.q2==='no')no++;else na++;});
  document.getElementById('card').style.display='none';
  document.querySelector('.nav').style.display='none';
  document.getElementById('done').style.display='block';
  document.getElementById('sum').textContent=`승인 ${ok}명 · 부적격 ${no}명 · 불확실 ${na}명 (${state.rater})`;
};
document.getElementById('csv').onclick=()=>{
  const r=rec();let s='rater,persona_id,q1_original_fidelity,q2_analytic_suitability,memo\n';
  DATA.forEach(d=>{const q=r[d.persona_id]||{};s+=`${state.rater},${d.persona_id},${q.q1||''},${q.q2||''},"${(q.memo||'').replace(/"/g,'""')}"\n`;});
  const b=new Blob(["\ufeff"+s],{type:'text/csv;charset=utf-8'});
  const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=`approval14_${state.rater}.csv`;a.click();
};
document.addEventListener('keydown',e=>{
  if(!state.rater)return;
  const m={'1':'q1:yes','2':'q1:no','3':'q1:na','4':'q2:yes','5':'q2:no','6':'q2:na'};
  if(m[e.key]){const [a,v]=m[e.key].split(':');setA(a,v);e.preventDefault();}
  if(e.key==='ArrowLeft'&&idx>0){idx--;render();}
  if(e.key==='ArrowRight'&&idx<DATA.length-1){idx++;render();}
});
render();
</script></body></html>"""

html = TPL.replace("__PAYLOAD__", PAYLOAD).replace("__RATERS__", RATER_JSON)
out = os.path.join(ROOT, "approval-sheet.html")
open(out, "w", encoding="utf-8").write(html)
print(f"personas: {len(data)}")
print(f"wrote {out} ({len(html):,} bytes)")
for d in data:
    print(f"  {d['persona_id']:<12} {d['tier']:<12} {d['n_posts_with_url']}/{d['n_posts']} links  {d['url'][:60]}")
