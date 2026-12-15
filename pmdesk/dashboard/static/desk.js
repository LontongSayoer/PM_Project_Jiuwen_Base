"use strict";
const $=s=>document.querySelector(s), main=$("#main");
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const link=(u,t)=>/^https?:\/\//i.test(u||"")?`<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(t)}</a>`:esc(t);
const num=(v,d=2)=>v==null?"–":Number(v).toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d});
const pct=(v,d=1)=>v==null?"–":num(v*100,d)+"%";
const usd=v=>v==null?"–":(v<0?"-$":"$")+num(Math.abs(v),0);
const sgn=v=>v>0?"up":v<0?"down":"";
const plus=(v,d)=>v==null?"–":(v>0?"+":"")+num(v,d);
const day=s=>(s||"").slice(0,10).replaceAll("-","\u2011");
const TONE={PASS:"good",EXECUTABLE:"good",LIVE:"good",APPROVED:"good",OK:"good",HOLDING:"good",pass:"good",ACCEPTED:"good",
  FAIL:"bad",NOT_EXECUTABLE:"bad",REJECTED:"bad",RETIRED:"bad",ACT:"bad",BROKEN:"bad",fail:"bad",refused:"bad",
  PASS_WITH_CAVEATS:"mid",CONDITIONAL:"mid",WATCH:"mid",warn:"mid",PENDING:"mid",borderline:"mid",UNKNOWN:"mid"};
const tag=v=>v?`<span class="tag ${TONE[v]||""}">${esc(String(v).replaceAll("_"," "))}</span>`:"–";
const panel=(title,body,cls="",note="")=>`<section class="${cls}"><h2><span>${esc(title)}</span><small>${esc(note)}</small></h2>${body}</section>`;
const table=(head,rows,none="Nothing here yet.")=>rows.length?`<div class="scroll"><table><thead><tr>${head.map(h=>`<th class="${h.startsWith(">")?"r":""}">${esc(h.replace(/^>/,""))}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`:`<div class="empty">${esc(none)}</div>`;
const list=a=>a&&a.length?`<ul>${a.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>`:"";

// Small, safe Markdown: text is escaped first, then a few patterns are restored.
function md(src){
  const inline=t=>esc(t).replace(/`([^`]+)`/g,"<code>$1</code>").replace(/\*\*([^*]+)\*\*/g,"<b class=white>$1</b>").replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,'<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  const out=[];let ls=(src||"").split("\n"),i=0;
  while(i<ls.length){const l=ls[i];
    if(/^\s*\|/.test(l)){const rows=[];while(i<ls.length&&/^\s*\|/.test(ls[i]))rows.push(ls[i++]);
      const cells=r=>r.trim().replace(/^\||\|$/g,"").split("|").map(c=>inline(c.trim()));
      const body=rows.filter((r,k)=>k&&!/^[\s|:-]+$/.test(r));
      out.push(`<div style="overflow-x:auto"><table><tr>${cells(rows[0]).map(c=>`<th>${c}</th>`).join("")}</tr>${body.map(r=>`<tr>${cells(r).map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</table></div>`);continue}
    const item=/^\s*([-*]|\d+\.)\s/,special=x=>!x.trim()||item.test(x)||/^#+\s/.test(x)||/^\s*\|/.test(x);
    if(item.test(l)){const it=[];while(i<ls.length&&item.test(ls[i])){let s=ls[i++].replace(item,"");
        while(i<ls.length&&!special(ls[i]))s+=" "+ls[i++].trim();  // a wrapped bullet continues on the next lines
        it.push(`<li>${inline(s)}</li>`)}
      out.push(`<ul>${it.join("")}</ul>`);continue}
    if(/^#+\s/.test(l)){out.push(`<h3>${inline(l.replace(/^#+\s/,""))}</h3>`);i++;continue}
    if(l.trim()){let s=l.trim();i++;while(i<ls.length&&!special(ls[i]))s+=" "+ls[i++].trim();out.push(`<p>${inline(s)}</p>`);continue}
    i++}
  return `<div class="md">${out.join("")}</div>`}

const SCREENS=[["DESK","F1"],["IDEAS","F2"],["QR","F3"],["EXEC","F4"],["PORT","F5"],["MACRO","F6"],["MEM","F7"]];
const ON={IDEAS:["PROPOSED","RESEARCH_QUEUED"],QR:["RESEARCHED"],EXEC:["EXECUTION_REVIEWED","EXECUTION_QUEUED"]};
let S=null,book=null,screen="DESK",pick={},charts=[],filter="";

async function api(path,body){
  const r=await fetch(path,body?{method:"POST",headers:{"Content-Type":"application/json","X-PM-Desk":"1"},body:JSON.stringify(body)}:{});
  const j=await r.json().catch(()=>({error:r.status===404?"The dashboard server is older than this page. Restart it with ./desk dashboard.":"The desk did not respond properly."}));
  if(!r.ok)throw new Error(j.error||"Request failed");return j}
let hide;
function say(t,bad){const m=$("#msg");m.textContent=t;m.className=bad?"err":"";m.hidden=false;clearTimeout(hide);hide=setTimeout(()=>m.hidden=true,bad?9000:5000)}

async function refresh(draw=true){
  try{S=await api("/api/state")}catch(e){say(e.message,true);return}
  if(draw)await render();else chrome();
  api("/api/book").then(b=>{const first=!book;book=b;chrome();if(draw&&(first||screen==="PORT"||screen==="DESK")&&!busy())render()}).catch(e=>say("Holdings could not be priced: "+e.message,true))}
const busy=()=>[...main.querySelectorAll("input")].some(i=>i.value);

function waiting(){const n=k=>S.strategies.filter(s=>k.includes(s.status)).length;
  return{IDEAS:n(["PROPOSED"]),QR:n(["RESEARCHED"]),EXEC:n(["EXECUTION_REVIEWED"]),PORT:S.portfolio?.status==="PENDING"?1:0}}
function chrome(){
  const w=waiting();
  $("#keys").innerHTML=SCREENS.map(([n,k])=>`<button data-go="${n}" class="${n===screen?"on":""}" ${n===screen?'aria-current="page"':""}><b>${k}</b>${n}${w[n]?`<span class="n" title="waiting for you">${w[n]}</span>`:""}</button>`).join("");
  const r=Object.fromEntries((S.macro?.result.readings||[]).map(x=>[x.id,x]));
  $("#strip").innerHTML=`<span>RISK ${tag(S.macro?.status||"UNKNOWN")}</span><span>NAV<b>${book?usd(book.nav):"…"}</b><i class="${sgn(book?.total_return)}">${book?plus(book.total_return*100,2)+"%":""}</i></span>`+
    ["SPX","NDX","VIX","DGS10","T10Y2Y","DXY","EURUSD","USDJPY","WTI","GOLD","COPPER","HSI"].filter(k=>r[k]?.value!=null).map(k=>`<span>${k}<b>${num(r[k].value)}</b><i class="${sgn(r[k].chg_1d)}">${plus(r[k].chg_1d,2)}${r[k].unit==="price"?"%":""}</i></span>`).join("")}

function actions(id,buttons,verb="reject"){return `<form class="act" data-id="${id}"><input name="reason" aria-label="Reason" placeholder="Reason (required to ${verb})">${buttons.map(([a,t,c])=>`<button type="button" data-act="${a}" class="${c}">${t}</button>`).join("")}</form>`}
const rowOf=(s,cells)=>`<tr class="pick ${pick[screen]===s.id?"sel":""}" data-pick="${s.id}" tabindex="0"><td class="cy">${s.id}</td>${cells}</tr>`;

function proposal(d){const p=d.proposal,f=p.fingerprint,n=d.nearest;
  return `<div class="in"><p>${tag(d.status)} ${tag(f.asset_class)} ${tag(f.signal_family)} ${tag(f.horizon)} ${tag(f.direction)}</p>
  ${n?`<p class="${n.score>=.4?"warn":"dim"}">Nearest past idea: ${n.id}. ${esc(n.title)} (${num(n.score*100,0)}% similar)${n.rejection_reason?`, rejected because: ${esc(n.rejection_reason)}`:""}</p>`:""}
  <h3>Why it should work</h3><p>${esc(p.thesis)}</p><h3>Why now</h3><p>${esc(p.why_now)}</p><h3>Rules</h3><p>${esc(p.signal_rules)}</p>
  <h3>Instruments</h3><p class="white">${esc(f.instruments.join(", "))}</p><h3>Risks</h3>${list(p.risks)}<h3>What would prove it wrong</h3><p>${esc(p.falsifier)}</p>
  <h3>How it differs</h3><p>${esc(p.difference_from_nearest)}</p>
  <h3>Assumptions</h3>${assume(d.assumptions)}<h3>Sources</h3><ul>${p.sources.map(s=>`<li>${link(s.url,s.title)} <span class="dim">${esc(s.available_at)}</span></li>`).join("")}</ul></div>`}
const rule=t=>t?`${t.series} ${t.measure==="level"?"":t.measure+" "}${t.op} ${t.value}`:"judgement";
const assume=a=>table(["State","Assumption","Holds while",">Now","By"],a.map(x=>`<tr><td>${tag(x.checked_at||!x.trigger?x.status:"not checked")}</td><td>${esc(x.text)}</td><td>${esc(rule(x.trigger))}</td><td class="r">${num(x.last_value)}</td><td class="dim">${esc(x.author)}</td></tr>`));
const GROWTH=`<div class="in"><div class="pbtn" id="pw"></div><div class="chart"><canvas id="eq" role="img" aria-label="Growth of $1 against the benchmark"></canvas></div><div class="chart s"><canvas id="dd" role="img" aria-label="Drawdown"></canvas></div><div id="cmp"></div><p class="dim" id="eqnote">Loading…</p></div>`;
const kpi=o=>`<div class="kpis">${o.map(([k,v,c])=>`<div><span>${esc(k)}</span><b class="${c||""}">${v}</b></div>`).join("")}</div>`;

const VIEWS={
 DESK(){const w=waiting(),todo=S.strategies.filter(s=>["PROPOSED","RESEARCHED","EXECUTION_REVIEWED"].includes(s.status)),
   q=S.strategies.filter(s=>["RESEARCH_QUEUED","EXECUTION_QUEUED","APPROVED"].includes(s.status)),m=S.macro?.result,rep=S.reports.find(r=>r.kind==="morning");
   const where={PROPOSED:"IDEAS",RESEARCHED:"QR",EXECUTION_REVIEWED:"EXEC"};
   return panel("WAITING FOR YOUR DECISION",table(["ID","Strategy","Stage","Result"],[...(w.PORT?[`<tr class="pick" data-go="PORT" tabindex="0"><td class="cy">P${S.portfolio.id}</td><td>Proposed portfolio</td><td>${tag("PENDING")}</td><td></td></tr>`]:[]),
     ...todo.map(s=>`<tr class="pick" data-go="${where[s.status]}" data-pick="${s.id}" tabindex="0"><td class="cy">${s.id}</td><td class="white">${esc(s.title)}</td><td>${tag(s.status)}</td><td>${s.status==="PROPOSED"?"–":tag(s.status==="RESEARCHED"?s.backtest?.verdict:s.execution?.verdict)}</td></tr>`)],"Nothing waiting. Type /morning-meeting in Claude Code for new ideas."),"c8")
   +panel("QUEUED FOR AGENTS",table(["ID","Strategy","Next"],q.map(s=>`<tr><td class="cy">${s.id}</td><td>${esc(s.title)}</td><td>${{RESEARCH_QUEUED:"QR",EXECUTION_QUEUED:"Execution",APPROVED:"PM assistant"}[s.status]}</td></tr>`),"Nothing queued.")+(q.length?`<p class="in warn">Type /work-queue in Claude Code to run these.</p>`:""),"c4")
   +panel("MORNING REPORT",`<div class="in scroll">${rep?md(rep.body):'<span class="dim">No report yet.</span>'}</div>`,"c8",rep?day(rep.created_at):"")
   +panel("RISK STATUS",`<div class="in">${m?`<p>${tag(m.status)}</p>${list(m.reasons)||"<p>No alerts.</p>"}`:'<span class="dim">Not run yet.</span>'}</div>`,"c4",S.macro?day(S.macro.created_at):"")
   +panel("HOLDINGS",holdings(),"c8")+panel("RECENT DECISIONS",table(["Date","ID","Decision","Reason"],S.decisions.slice(0,10).map(d=>`<tr><td class="dim">${day(d.created_at)}</td><td class="cy">${d.strategy_id??"P"+d.portfolio_id}</td><td>${esc(d.action.replaceAll("_"," "))}</td><td>${esc(d.reason)}</td></tr>`)),"c4")},

 async IDEAS(){const rows=S.strategies.filter(s=>ON.IDEAS.includes(s.status));const d=await chosen(rows);
   return panel("PROPOSALS",table(["ID","Idea","Analyst","Date",">Similar","Status"],rows.map(s=>rowOf(s,`<td class="white">${esc(s.title)}</td><td>${esc(s.analyst.replace("analyst-",""))}</td><td class="dim">${day(s.created_at)}</td><td class="r ${s.nearest?.score>=.4?"warn":""}">${s.nearest?num(s.nearest.score*100,0)+"%":"–"}</td><td>${tag(s.status)}</td>`)),"No open proposals. Type /morning-meeting in Claude Code."),"c5")
   +(d?panel(`${d.id}. ${d.title}`,proposal(d)+actions(d.id,d.status==="PROPOSED"?[["research","SEND TO QR","go"],["reject","REJECT","no"]]:[["reject","REJECT","no"]]),"c7",d.analyst):"")
   +panel("REFUSED AS REPEATS",table(["Date","Analyst","Idea",">Like ID",">Score"],S.attempts.map(a=>`<tr><td class="dim">${day(a.created_at)}</td><td>${esc(a.analyst)}</td><td>${esc(a.title)}</td><td class="r cy">${a.match_id??""}</td><td class="r">${num(a.score*100,0)}%</td></tr>`),"No repeated ideas so far."),"c5")},

 async QR(){const rows=S.strategies.filter(s=>s.backtest);const d=await chosen(rows),b=d?.backtests[0],r=b?.result;
   const rep=d?.reports.find(x=>x.kind==="qr");let body="";
   if(d){const acts=d.status==="RESEARCHED"?[...(b.kind==="holdout"?[["execution","SEND TO EXECUTION","go"],["reopen_holdout","REOPEN HOLDOUT",""]]:[]),["reject","REJECT","no"]]:[];
     if(r.stopped_early)body=panel(`${d.id}. ${d.title}`,`<div class="in"><p>${tag(b.verdict)} Stopped before the holdout was opened, after ${r.trials} trials.</p><p>${esc(r.stopped_early)}</p></div>`+GROWTH+(acts.length?actions(d.id,acts):""),"c8");
     else body=panel(`${d.id}. ${d.title}`,kpi([["Verdict",tag(b.verdict)],["Holdout Sharpe",num(r.holdout.sharpe),sgn(r.holdout.sharpe)],["In-sample Sharpe",num(r.in_sample.sharpe)],["Return a year",pct(r.whole.annual_return),sgn(r.whole.annual_return)],["Worst drawdown",pct(r.whole.max_drawdown),"down"],["Cost a year",pct(r.annual_cost_drag,2)],["Trials",r.trials],["Walk-forward",num(r.walk_forward_sharpe)]])
       +GROWTH+(acts.length?actions(d.id,acts):""),"c8",`${r.whole.start} to ${r.whole.end}`);
     body+=panel("TRADES",`<div class="in"><div class="trk"><span><label class="dim">Instrument <select id="tk"></select></label> <label class="dim">Period <select id="tp"></select></label></span><span id="tcount"></span></div><div class="chart"><canvas id="tr" role="img" aria-label="Price with buy and sell points"></canvas></div><p class="dim" id="trnote">Loading trades…</p></div>`,"c12","price and trades")
     const side=(r.gates.length?panel("GUARDRAILS",table(["","Check",">Result","Needed"],r.gates.map(g=>`<tr title="${esc(g.note)}"><td>${tag(g.status)}</td><td>${esc(g.gate)}${g.note?`<br><span class="dim">${esc(g.note)}</span>`:""}</td><td class="r white">${esc(g.value??"–")}</td><td class="dim">${esc(g.needed)}</td></tr>`))):"")
       +(r.by_year?panel("BY YEAR",table(["Year",">Return"],Object.entries(r.by_year).reverse().map(([y,v])=>`<tr><td>${y}</td><td class="r ${sgn(v)}">${pct(v)}</td></tr>`))):"");
     body+=panel("QR REPORT",`<div class="in scroll">${rep?md(rep.body):'<span class="dim">No written report.</span>'}</div>`,side?"c8":"c12")+(side?`<div class="c4 stack">${side}</div>`:"")}
   if(d&&b)later(()=>trades(d.id,r));
   return panel("BACKTESTS",table(["ID","Strategy","Verdict","Status"],rows.map(s=>rowOf(s,`<td class="white">${esc(s.title)}</td><td>${tag(s.backtest.verdict)}</td><td>${tag(s.status)}</td>`)),"No backtests yet. Send an idea to the QR first."),"c4")+body},

 async EXEC(){const rows=S.strategies.filter(s=>s.execution||s.status==="EXECUTION_QUEUED");const d=await chosen(rows),r=d?.reviews[0]?.result,rep=d?.reports.find(x=>x.kind==="execution");
   return panel("EXECUTION REVIEWS",table(["ID","Strategy","Verdict","Status"],rows.map(s=>rowOf(s,`<td class="white">${esc(s.title)}</td><td>${tag(s.execution?.verdict)}</td><td>${tag(s.status)}</td>`)),"No reviews yet. Send a researched strategy to Execution first."),"c4")
   +(d?panel(`${d.id}. ${d.title}`,r?kpi([["Verdict",tag(r.verdict)],["Capital",usd(r.sleeve_capital)],["Turnover a year",num(r.annual_turnover,1)+"x"],["Cost a year",pct(r.annual_cost_drag,2)],["Margin estimate",usd(r.estimated_margin)],["Capacity",usd(r.capacity_usd)]])
     +table(["Instrument","Trade as",">Units",">Size",">Rounding",">Share of volume"],r.legs.map(l=>`<tr><td class="white">${esc(l.ticker)}</td><td>${esc(l.contract)}</td><td class="r">${num(l.units,0)}</td><td class="r">${usd(l.actual_usd)}</td><td class="r">${pct(l.rounding_error)}</td><td class="r">${pct(l.share_of_volume,3)}</td></tr>`))
     +`<div class="in">${r.failures.length?`<h3 class="down">Blocking problems</h3>${list(r.failures)}`:""}${r.conditions.length?`<h3>Conditions</h3>${list(r.conditions)}`:""}<p class="dim">${esc(r.timing)}</p></div>`
     +(d.status==="EXECUTION_REVIEWED"?actions(d.id,[["approve","APPROVE","go"],["reject","REJECT","no"]]):""):'<div class="empty">Queued. Type /work-queue in Claude Code.</div>',"c8"):"")
   +(rep?panel("EXECUTION REPORT",`<div class="in scroll">${md(rep.body)}</div>`):"")},

 PORT(){const p=S.portfolio,r=p?.result,rep=S.reports.find(x=>x.kind==="portfolio"&&x.ref_id===p?.id),live=S.strategies.filter(s=>s.status==="LIVE");
   let out=panel("HOLDINGS",(book?kpi([["Value",usd(book.nav)],["Total return",plus(book.total_return*100,2)+"%",sgn(book.total_return)],["Gross exposure",pct(book.gross,0)],["Limit",pct(S.mandate.max_gross,0)]]):"")+holdings(),"c7")
    +panel("LIVE STRATEGIES",live.length?live.map(s=>`<div class="in"><span class="cy">${s.id}</span> ${esc(s.title)}</div>${actions(s.id,[["retire","RETIRE","no"]],"retire")}`).join(""):'<div class="empty">None yet.</div>',"c5");
   if(!p)return out+panel("PROPOSED PORTFOLIO",'<div class="empty">No proposal yet. Approve a strategy, then type /portfolio in Claude Code.</div>');
   const sb=Object.fromEntries(r.before.stress.map(x=>[x.name,x.impact]));
   return out+panel(`PROPOSED PORTFOLIO P${p.id}`,kpi([["Status",tag(p.status)],["Modelled volatility",pct(r.after.modelled_vol)],["Gross before",pct(r.before.gross,0)],["Gross after",pct(r.after.gross,0)],["Gross at peak",pct(r.after.peak_gross,0)],["Trading cost",usd(r.trading_cost_usd)],["Expected over cash",pct(r.after.expected_excess)]])
     +table(["Instrument",">Now",">New",">Trade",">Cost"],r.changes.map(c=>`<tr><td class="white">${esc(c.ticker)}</td><td class="r">${usd(c.now_usd)}</td><td class="r">${usd(c.new_usd)}</td><td class="r ${sgn(c.trade_usd)}">${usd(c.trade_usd)}</td><td class="r">${usd(c.cost_usd)}</td></tr>`),"No trades needed.")
     +(p.status==="PENDING"?`<form class="act" data-port="${p.id}"><input name="reason" aria-label="Reason" placeholder="Reason (required to reject)"><button type="button" data-port-act="1" class="go">ACCEPT</button><button type="button" data-port-act="0" class="no">REJECT</button></form>`:""),"c7",day(p.created_at))
    +panel("STRATEGY WEIGHTS",table(["ID","Strategy",">Capital",">Volatility"],r.strategies.map(s=>`<tr><td class="cy">${s.id}</td><td>${esc(s.title)}</td><td class="r white">${pct(s.allocation)}</td><td class="r">${pct(s.standalone_vol)}</td></tr>`)),"c5")
    +panel("SCENARIOS",table(["Shock",">Before",">After"],r.after.stress.map(x=>`<tr><td>${esc(x.name)}</td><td class="r ${sgn(sb[x.name])}">${pct(sb[x.name])}</td><td class="r ${sgn(x.impact)}">${pct(x.impact)}</td></tr>`)),"c5")
    +panel("PM ASSISTANT",`<div class="in scroll">${rep?md(rep.body):'<span class="dim">No written advice for this proposal.</span>'}</div>`,"c7")},

 MACRO(){const m=S.macro?.result;if(!m)return panel("MACRO BOARD",'<div class="empty">Not run yet. Type /morning-meeting in Claude Code.</div>');
   const groups=[...new Set(m.readings.map(r=>r.group))],sel=m.readings.find(r=>r.id===pick.MACRO)||m.readings.find(r=>r.id==="DGS10");
   const cell=(r,k)=>`<td class="r ${sgn(r[k])}">${plus(r[k],2)}${r[k]!=null&&r.unit==="price"?"%":""}</td>`;
   const rows=groups.flatMap(g=>[`<tr><td colspan="8" style="background:#1a1204;color:var(--amber)">${esc(g.toUpperCase().replace("-"," "))}</td></tr>`,...m.readings.filter(r=>r.group===g).map(r=>`<tr class="pick ${r.id===sel.id?"sel":""}" data-pick="${r.id}" tabindex="0"><td class="white">${esc(r.name)}</td><td class="r white">${num(r.value)}</td>${cell(r,"chg_1d")}${cell(r,"chg_1w")}${cell(r,"chg_1m")}<td class="r ${Math.abs(r.z)>=2?"warn":"dim"}">${plus(r.z,1)}</td><td class="${r.state==="ok"?"dim":"warn"}">${r.date?day(r.date):"missing"}${r.state==="stale"?" old":""}</td><td>${spark(r.spark)}</td></tr>`)]);
   later(()=>tv(sel));
   const k=m.risk;
   return panel("MACRO BOARD",table(["Indicator",">Last",">Day",">Week",">Month",">Unusual","As of","60 readings"],rows).replace('class="scroll"','class="scroll" style="max-height:none"'),"c7","monthly series show change since last release")
   +`<div class="c5" style="display:grid;gap:6px;align-content:start;min-width:0">`
   +panel("RISK STATUS",`<div class="in"><p>${tag(m.status)}</p>${list(m.reasons)||"<p>No alerts.</p>"}</div>`,"",day(S.macro.created_at))
   +panel(sel.name,`<div class="in"><p>${esc(sel.why)}</p><p><span class="dim">Watch:</span> ${esc(sel.watch)}</p>${sel.source?`<p>${link(sel.source,"Source of this reading")}</p>`:""}</div><div id="tv" class="tv"></div>`,"",sel.tv)
   +panel("EFFECT ON HOLDINGS",Object.keys(k.by_factor).length?kpi([["Latest day, estimated",plus(k.latest_impact*100,2)+"%",sgn(k.latest_impact)]])+table(["Driver",">Effect"],Object.entries(k.by_factor).map(([f,v])=>`<tr><td>${esc(f.replaceAll("_"," "))}</td><td class="r ${sgn(v)}">${plus(v*100,3)}%</td></tr>`))+table(["Scenario",">Effect"],k.stress.map(x=>`<tr><td>${esc(x.name)}</td><td class="r ${sgn(x.impact)}">${pct(x.impact)}</td></tr>`)):'<div class="empty">No holdings yet, so no effect to estimate.</div>')
   +panel("ASSUMPTIONS TO WATCH",table(["ID","Rule",">Now","State"],m.assumptions.map(a=>`<tr title="${esc(a.assumption)}"><td class="cy">${a.strategy_id}</td><td>${esc(a.rule)}</td><td class="r">${num(a.value)}</td><td>${tag(a.state)}</td></tr>`),"All checked assumptions hold."))+`</div>`},

 MEM(){const f=filter.toLowerCase(),hit=s=>!f||JSON.stringify([s.title,s.analyst,s.status,s.rejection_reason,s.proposal]).toLowerCase().includes(f);
   return panel("STRATEGY HISTORY",`<div class="act"><input id="filter" aria-label="Search history" placeholder="Search ideas, instruments, reasons" value="${esc(filter)}"></div>`+table(["ID","Date","Idea","Family","Instruments","Status","Why rejected"],S.strategies.filter(hit).map(s=>`<tr><td class="cy">${s.id}</td><td class="dim">${day(s.created_at)}</td><td class="white">${esc(s.title)}</td><td>${esc(s.proposal.fingerprint.signal_family.replaceAll("_"," "))}</td><td>${esc(s.proposal.fingerprint.instruments.join(", "))}</td><td>${tag(s.status)}</td><td>${esc(s.rejection_reason)}</td></tr>`),"No matching ideas."))
   +panel("ASSUMPTIONS",table(["ID","State","Assumption","Evidence","Holds while",">Now","By"],S.assumptions.filter(a=>!f||JSON.stringify(a).toLowerCase().includes(f)).map(a=>`<tr><td class="cy">${a.strategy_id}</td><td>${tag(a.checked_at||!a.trigger?a.status:"not checked")}</td><td>${esc(a.text)}</td><td class="dim">${esc(a.evidence)}</td><td>${esc(rule(a.trigger))}</td><td class="r">${num(a.last_value)}</td><td class="dim">${esc(a.author)}</td></tr>`)))},

 HELP(){return panel("COMMANDS",`<div class="in">${table(["Type","What it does"],[["DESK, IDEAS, QR, EXEC, PORT, MACRO, MEM","Open a screen (or press F1 to F7)"],["12","Open strategy 12 wherever it is in the process"],["RESEARCH 12","Send idea 12 to the QR"],["EXECUTE 12","Send strategy 12 to Execution"],["APPROVE 12","Approve strategy 12"],["REJECT 12 too crowded","Reject with a reason"],["FIND gold","Search the history"]].map(([a,b])=>`<tr><td class="white">${esc(a)}</td><td>${esc(b)}</td></tr>`))}
   <h3>In Claude Code</h3><p>/morning-meeting starts the day. /work-queue runs what you queued here. /portfolio asks for portfolio advice.</p></div>`)}
};

function holdings(){return book?table(["Instrument","Held as",">Units",">Value",">Weight",">Profit"],book.positions.map(p=>`<tr><td class="white">${esc(p.ticker)}</td><td>${esc(p.contract)}</td><td class="r">${num(p.units,0)}</td><td class="r">${usd(p.usd)}</td><td class="r">${pct(p.usd/book.nav)}</td><td class="r ${sgn(p.pnl)}">${usd(p.pnl)}</td></tr>`),"All cash. Positions appear once you accept a portfolio."):'<div class="empty">Pricing…</div>'}
function spark(a){if(!a||a.length<2)return"";const lo=Math.min(...a),hi=Math.max(...a),k=hi-lo||1;
  return `<svg class="sp" viewBox="0 0 90 20" aria-hidden="true"><polyline fill="none" stroke="#ffa028" points="${a.map((v,i)=>`${(i/(a.length-1)*90).toFixed(1)},${(18-(v-lo)/k*16).toFixed(1)}`).join(" ")}"/></svg>`}
async function chosen(rows){if(!rows.length)return null;if(!rows.some(s=>s.id===pick[screen]))pick[screen]=rows[0].id;return api("/api/strategy/"+pick[screen])}

let after=[];const later=f=>after.push(f);
function curves(r){const c=r.curve,cut=c.dates.findIndex(d=>d>=r.holdout_starts),grid={color:"#1d1608"},tick={color:"#b07a35",font:{family:"Menlo, monospace"}};
  const mark={id:"cut",afterDraw(ch){const x=ch.scales.x.getPixelForValue(cut),g=ch.ctx,a=ch.chartArea;g.save();g.strokeStyle="#5ad1ff";g.setLineDash([5,4]);g.beginPath();g.moveTo(x,a.top);g.lineTo(x,a.bottom);g.stroke();g.restore()}};
  const opt=(y,show)=>({animation:false,maintainAspectRatio:false,interaction:{mode:"index",intersect:false},elements:{point:{radius:0},line:{borderWidth:1.5}},plugins:{legend:{display:show,labels:{color:"#f1e3cc",boxHeight:1,font:{family:"Menlo, monospace"}}}},scales:{x:{ticks:{...tick,maxTicksLimit:9,maxRotation:0,callback(v){return this.getLabelForValue(v).slice(0,4)}},grid},y:{ticks:{...tick,callback:y},grid}}});
  charts.push(new Chart($("#eq"),{type:"line",data:{labels:c.dates,datasets:[{label:"Strategy, after costs",data:c.strategy,borderColor:"#ffa028"},{label:r.benchmark.ticker,data:c.benchmark,borderColor:"#7d8a99"}]},options:opt(v=>"$"+v,true),plugins:[mark]}),
   new Chart($("#dd"),{type:"line",data:{labels:c.dates,datasets:[{label:"Drawdown",data:c.drawdown,borderColor:"#ff5a52",backgroundColor:"#ff5a5233",fill:true}]},options:opt(v=>Math.round(v*100)+"%",false),plugins:[mark]}))}
let tchart=null,gcharts=[];const tpick={},gpick={};
function growth(id,T){const box=$("#pw");if(!box)return;const names=["All","10Y","5Y","1Y"].filter(k=>T.windows[k]),bn=T.benchmark==="SPY"?"S&P 500 (SPY)":T.benchmark;
  const grid={color:"#1d1608"},tick={color:"#b07a35",font:{family:"Menlo, monospace"}};
  box.innerHTML=names.map(k=>`<button type="button" data-win="${k}">${k.toUpperCase()}</button>`).join("");
  const diff=(a,b,f)=>{const v=a-b;return `<td class="r ${v>0?"up":v<0?"down":""}">${v>0?"+":""}${f(v)}</td>`};
  const draw=k=>{gpick[id]=k;const w=T.windows[k],c=w.curve,s=w.strategy,m=w.benchmark,daily=k==="1Y";
    box.querySelectorAll("button").forEach(x=>x.classList.toggle("on",x.dataset.win===k));
    const cut=T.holdout_starts&&c.dates[0]<T.holdout_starts&&c.dates.at(-1)>=T.holdout_starts?c.dates.findIndex(d=>d>=T.holdout_starts):-1;
    const mark={id:"cut",afterDraw(ch){if(cut<0)return;const x=ch.scales.x.getPixelForValue(cut),g=ch.ctx,a=ch.chartArea;g.save();g.strokeStyle="#5ad1ff";g.setLineDash([5,4]);g.beginPath();g.moveTo(x,a.top);g.lineTo(x,a.bottom);g.stroke();g.restore()}};
    const opt=(y,show)=>({animation:false,maintainAspectRatio:false,interaction:{mode:"index",intersect:false},elements:{point:{radius:0},line:{borderWidth:1.5}},plugins:{legend:{display:show,labels:{color:"#f1e3cc",boxHeight:1,font:{family:"Menlo, monospace"}}}},scales:{x:{ticks:{...tick,maxTicksLimit:9,maxRotation:0,callback(v){return this.getLabelForValue(v).slice(0,daily?7:4)}},grid},y:{ticks:{...tick,callback:y},grid}}});
    gcharts.forEach(g=>g.destroy());charts=charts.filter(g=>!gcharts.includes(g));
    gcharts=[new Chart($("#eq"),{type:"line",data:{labels:c.dates,datasets:[{label:"Strategy, after costs",data:c.strategy,borderColor:"#ffa028"},{label:bn,data:c.benchmark,borderColor:"#7d8a99"}]},options:opt(v=>"$"+num(v,2),true),plugins:[mark]}),
      new Chart($("#dd"),{type:"line",data:{labels:c.dates,datasets:[{label:"Drawdown",data:c.drawdown,borderColor:"#ff5a52",backgroundColor:"#ff5a5233",fill:true}]},options:opt(v=>Math.round(v*100)+"%",false),plugins:[mark]})];
    charts.push(...gcharts);
    const row=(name,key,f,lowGood)=>`<tr><td>${name}</td><td class="r white">${f(s[key])}</td><td class="r">${f(m[key])}</td>${lowGood?diff(m[key],s[key],f):diff(s[key],m[key],f)}</tr>`;
    const p=v=>pct(v,1),n=v=>num(v,2);
    $("#cmp").innerHTML=`<div class="cmp">`+table([`${k==="All"?"Whole test":"Last "+k.replace("Y"," years").replace("1 years","year")}, ${w.start} to ${w.end}`,">Strategy",">"+bn,">Strategy ahead by"],
      [row("Total return","total_return",p),row("Return a year","annual_return",p),row("Volatility a year","annual_vol",p,true),row("Sharpe","sharpe",n),row("Worst drawdown","max_drawdown",p,true)])
      +table(["Period",">Strategy Sharpe",">"+T.benchmark+" Sharpe",">Strategy a year",">"+T.benchmark+" a year"],names.map(j=>{const x=T.windows[j];
        return `<tr class="${j===k?"sel":""}"><td>${j}</td><td class="r ${sgn(x.strategy.sharpe)}">${n(x.strategy.sharpe)}</td><td class="r">${n(x.benchmark.sharpe)}</td><td class="r ${sgn(x.strategy.annual_return)}">${p(x.strategy.annual_return)}</td><td class="r">${p(x.benchmark.annual_return)}</td></tr>`}))+`</div>`;
    const inside=T.holdout_starts&&w.start>=T.holdout_starts;
    $("#eqnote").textContent=(T.source==="full test"?(inside?"This whole window is inside the hidden period. ":cut>=0?`Hidden period starts ${T.holdout_starts} (dashed line). `:"")
      :`Periods count back from ${T.end}, the end of the in-sample period; the hidden period was never opened, so later years are not shown. `)
      +"Both lines start at $1. Sharpe is return above cash per unit of risk. Ahead-by for volatility and drawdown is how much lower the strategy's is."};
  box.onclick=e=>{const k=e.target.closest("[data-win]")?.dataset.win;if(k)draw(k)};
  draw(names.includes(gpick[id])?gpick[id]:"All")}
async function trades(id,r){const sel=$("#tk"),per=$("#tp"),note=$("#trnote"),canvas=$("#tr");if(!sel)return;let T;
  try{T=await api(`/api/strategy/${id}/trades`)}catch(e){note.textContent=e.message;$("#eqnote").textContent=e.message;if(r?.curve&&canvas.isConnected)curves(r);return}
  if(!canvas.isConnected)return;  // the screen was redrawn while this loaded; the newer call draws
  growth(id,T);
  const names=Object.keys(T.tickers),traded=names.filter(n=>T.tickers[n].buys.length+T.tickers[n].sells.length),list=traded.length?traded:names;
  sel.innerHTML=list.map(n=>`<option>${esc(n)}</option>`).join("");
  note.textContent=(T.source==="full test"?`Full test, ${T.start} to ${T.end}. Hidden period starts ${T.holdout_starts} (dashed line).`
    :`In-sample replay, ${T.start} to ${T.end}. The hidden period was never opened, so it is not shown.`)
    +" Prices are adjusted closes. Dots mark trades at that day's close; bigger dots are bigger trades."+(T.warning?" "+T.warning:"");
  if(T.warning)note.className="warn";
  const years=[...new Set(Object.values(T.tickers)[0].dates.map(d=>d.slice(0,4)))];
  per.innerHTML=`<option value="">All</option>`+years.map(y=>`<option>${y}</option>`).join("");
  const draw=(n,yr)=>{tpick[id]={n,yr};const all=T.tickers[n],keep=p=>!yr||p.date.startsWith(yr),first=yr?all.dates.findIndex(d=>d.startsWith(yr)):0,last=yr?all.dates.findLastIndex(d=>d.startsWith(yr))+1:all.dates.length;
    const x={dates:all.dates.slice(first,last),close:all.close.slice(first,last),buys:all.buys.filter(keep),sells:all.sells.filter(keep)};
    $("#tcount").innerHTML=`<span class="up">●</span> ${x.buys.length} buys &nbsp;<span class="down">●</span> ${x.sells.length} sells`;
    const cut=T.holdout_starts&&x.dates[0]<T.holdout_starts?x.dates.findIndex(d=>d>=T.holdout_starts):-1,grid={color:"#1d1608"},tick={color:"#b07a35",font:{family:"Menlo, monospace"}};
    const dots=(pts,col,label)=>({label,data:pts.map(p=>({x:p.date,y:p.price,p})),showLine:false,borderColor:col,backgroundColor:col,
      pointRadius:pts.map(p=>Math.min(5,2+Math.sqrt(Math.abs(p.size))*12)),pointHoverRadius:6});
    const mark={id:"cut",afterDraw(ch){if(cut<0)return;const px=ch.scales.x.getPixelForValue(cut),g=ch.ctx,a=ch.chartArea;g.save();g.strokeStyle="#5ad1ff";g.setLineDash([5,4]);g.beginPath();g.moveTo(px,a.top);g.lineTo(px,a.bottom);g.stroke();g.restore()}};
    const side=p=>`${p.size>0?"Buy":"Sell"} ${pct(Math.abs(p.size),1)} of capital at $${num(p.price,2)}; now ${p.after>0.0005?"long "+pct(p.after,1):p.after<-0.0005?"short "+pct(-p.after,1):"flat"}`;
    if(tchart){tchart.destroy();charts=charts.filter(c=>c!==tchart)}
    tchart=new Chart(canvas,{type:"line",data:{labels:x.dates,datasets:[{label:n,data:x.close,borderColor:"#ffa028",borderWidth:1.2,pointRadius:0,pointHoverRadius:0,order:3},
      dots(x.buys,"#3ddc6f","Buy"),dots(x.sells,"#ff5a52","Sell")]},
      options:{animation:false,maintainAspectRatio:false,interaction:{mode:"nearest",intersect:true},
        plugins:{legend:{display:false},tooltip:{filter:i=>i.datasetIndex>0,callbacks:{title:i=>i[0]?.raw?.p?.date??"",label:i=>side(i.raw.p)}}},
        scales:{x:{ticks:{...tick,maxTicksLimit:9,maxRotation:0,callback(v){return this.getLabelForValue(v).slice(0,yr?7:4)}},grid},y:{ticks:{...tick,callback:v=>"$"+v},grid}}},plugins:[mark]});
    charts.push(tchart)};
  const was=tpick[id],n=list.includes(was?.n)?was.n:list[0],yr=years.includes(was?.yr)?was.yr:"";
  sel.value=n;per.value=yr;sel.onchange=per.onchange=()=>draw(sel.value,per.value);draw(n,yr)}
function tv(r){const el=$("#tv");if(!el)return;
  if(!r.embed){el.style.height="auto";el.innerHTML=`<p class="in">${link("https://www.tradingview.com/chart/?symbol="+encodeURIComponent(r.tv),"Open this chart on TradingView")}</p>`;return}
  const box=document.createElement("div");box.className="tradingview-widget-container";box.style.height="100%";
  const inner=document.createElement("div");inner.className="tradingview-widget-container__widget";inner.style.height="100%";
  const s=document.createElement("script");s.async=true;s.src="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
  s.textContent=JSON.stringify({autosize:true,symbol:r.tv,interval:"D",range:"12M",timezone:"Asia/Hong_Kong",theme:"dark",style:"2",locale:"en",hide_side_toolbar:true,hide_volume:true,save_image:false,support_host:"https://www.tradingview.com"});
  s.onerror=()=>{el.innerHTML='<p class="in dim">The TradingView chart could not load.</p>'};
  box.append(inner,s);el.append(box)}

let turn=0;
async function render(){const mine=++turn;after=[];chrome();
  let html;try{html=await VIEWS[screen]()}catch(e){if(mine===turn)say(e.message,true);return}
  if(mine!==turn)return;
  charts.forEach(c=>c.destroy());charts=[];main.innerHTML=html;after.forEach(f=>f())}
function go(n,id){screen=n;if(id!=null)pick[n]=id;location.hash=n;window.scrollTo(0,0);render()}
function open_(id){const s=S.strategies.find(x=>x.id===id);if(!s)return say(`There is no strategy ${id}.`,true);
  if(ON.IDEAS.includes(s.status))go("IDEAS",id);else if(ON.EXEC.includes(s.status)||s.execution)go("EXEC",id);else if(s.backtest)go("QR",id);else{filter=s.title;go("MEM")}}
const DONE={research:"sent to the QR. Type /work-queue in Claude Code to run it.",execution:"sent to Execution. Type /work-queue in Claude Code to run it.",approve:"approved. Type /portfolio in Claude Code for weights.",reject:"rejected and remembered.",retire:"retired. Type /portfolio in Claude Code to rebalance.",reopen_holdout:"holdout reopened. Type /work-queue in Claude Code."};
async function act(id,action,reason=""){try{await api("/api/decide",{id,action,reason});say(`Strategy ${id} ${DONE[action]}`);main.querySelectorAll("input").forEach(i=>i.value="");await refresh()}catch(e){say(e.message,true)}}

document.addEventListener("click",async e=>{const t=e.target.closest("[data-act],[data-port-act],[data-go],[data-pick]");if(!t)return;
  if(t.dataset.act){const f=t.closest("form");t.disabled=true;await act(+f.dataset.id,t.dataset.act,f.reason.value);t.disabled=false}
  else if(t.dataset.portAct!==undefined){const f=t.closest("form"),ok=t.dataset.portAct==="1";t.disabled=true;
    try{await api("/api/portfolio",{id:+f.dataset.port,accept:ok,reason:f.reason.value});say(ok?"Portfolio accepted. Holdings updated.":"Portfolio rejected and remembered.");f.reason.value="";book=null;await refresh()}catch(x){say(x.message,true)}t.disabled=false}
  else if(t.dataset.go)go(t.dataset.go,t.dataset.pick?+t.dataset.pick:null);
  else{pick[screen]=screen==="MACRO"?t.dataset.pick:+t.dataset.pick;render()}});
document.addEventListener("submit",e=>e.preventDefault());
document.addEventListener("input",e=>{if(e.target.id==="filter"){filter=e.target.value;const at=e.target.selectionStart;render().then(()=>{const i=$("#filter");i.focus();i.setSelectionRange(at,at)})}});
document.addEventListener("keydown",e=>{const k=SCREENS.find(x=>x[1]===e.key);if(k&&!e.metaKey&&!e.ctrlKey){e.preventDefault();go(k[0])}
  else if(e.key==="Enter"&&e.target.matches("tr.pick"))e.target.click()});
$("#cmd").addEventListener("submit",()=>{const i=$("#cmdline"),[w,n,...rest]=i.value.trim().split(/\s+/),W=(w||"").toUpperCase();if(!W||!S)return;i.value="";
  const verb={RESEARCH:"research",EXECUTE:"execution",APPROVE:"approve",REJECT:"reject"}[W];
  if(verb)return /^\d+$/.test(n||"")?act(+n,verb,rest.join(" ")):say(`Add a strategy number, for example ${W} 12`,true);
  if(/^\d+$/.test(W))return open_(+W);
  if(W==="FIND"){filter=[n,...rest].join(" ");return go("MEM")}
  if(VIEWS[W])return go(W);say(`Unknown command ${W}. Type HELP.`,true)});
setInterval(()=>$("#clock").textContent=new Date().toLocaleString("en-GB",{weekday:"short",day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit",second:"2-digit"}).toUpperCase(),1000);
setInterval(()=>{if(!document.hidden)refresh(!busy()&&screen!=="MACRO")},60000);
const start=location.hash.slice(1);if(VIEWS[start])screen=start;refresh();
