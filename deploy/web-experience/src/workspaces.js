function i(r, n) {
  if (typeof r != "object" || r === null || Array.isArray(r))
    throw new Error(`无法读取${n}`);
  return r;
}
function s(r, n) {
  const t = i(r, n);
  if (t.ok === !1) throw new Error(String(t.error ?? `无法读取${n}`));
  return t;
}
function c(r, n, t) {
  if (!Array.isArray(r)) throw new Error(`无法读取${n}`);
  for (const e of r)
    if (!t(i(e, n))) throw new Error(`${n}字段无效`);
  return r;
}
function f(r) {
  if (!Number.isSafeInteger(r) || r < 1) throw new Error("无效的工作项编号");
  return r;
}
async function a(r, n) {
  const t = s(await r(`/api/papers/sections/${f(n)}`), "论文章节"), e = i(t.section, "论文章节");
  if (e.id !== n || !Number.isSafeInteger(e.rev) || typeof e.content != "string")
    throw new Error("论文章节修订字段无效");
  return { ...t, section: e };
}
function p(r, n, t, e, o) {
  if (!Number.isSafeInteger(t) || t < 0) throw new Error("无效的审核修订号");
  return r(`/api/papers/sections/${f(n)}/review`, {
    decision: e,
    rev: t,
    comment: typeof o == "string" ? o : ""
  });
}
async function y(r) {
  const n = s(await r("/api/orchestration"), "编排图"), t = i(n.orchestration ?? n, "编排图"), e = c(t.nodes, "编排节点", (o) => Number.isSafeInteger(o.id) && (o.kind === "agent" || o.kind === "human") && typeof o.title == "string");
  return { ...n, orchestration: { ...t, nodes: e } };
}
async function w(r) {
  const n = s(await r("/api/runners/jobs"), "Runner 作业"), t = c(n.jobs, "Runner 作业", (e) => Number.isSafeInteger(e.id) && typeof e.state == "string" && typeof e.runner_id == "string");
  return { ...n, jobs: t };
}
async function u(r) {
  const n = s(await r("/api/engine/releases"), "Forge 试用版本");
  return c(n.releases, "Forge 试用版本", (t) => typeof t.id == "string" && typeof t.version == "string" && typeof t.strategy_id == "string" && typeof t.applicability == "string");
}
const g = { paperSection: a, reviewSection: p, orchestration: y, runnerJobs: w, forgeReleases: u };
typeof window < "u" && (window.TeamAgentWorkspace = g);
export {
  u as forgeReleases,
  y as orchestration,
  a as paperSection,
  p as reviewSection,
  w as runnerJobs,
  g as workspaces
};

function mountReviewDesk(){
  const by=id=>document.getElementById(id);
  const app=by('app'),strip=by('status-strip'), ac=new AbortController();
  if(!app||!strip||by('rd-hero'))return;
  const style=document.createElement('style');
  style.textContent='[data-rd][aria-busy=true]{cursor:progress;opacity:.68}'+"#app.rd-work #getting-started,#app.rd-work .top .project-bar>b,#app.rd-work .top .project-bar>span{display:none!important}\n#app.rd-work .top{gap:8px;padding:10px 2.5%;min-height:56px}\n#app.rd-work .top .project-bar{flex:0 1 auto;min-width:0}\n#app.rd-work .top .project-bar label:not(.team-picker-label){font-size:0;gap:0}\n#app.rd-work .top select{font-size:13px}\n#app.rd-work .top #userMenu{width:auto;min-width:0}\n#app.rd-work .top #userMenu>summary{width:auto;min-width:0}\n#app.rd-work #hub-main{grid-template-columns:minmax(0,1.15fr) minmax(0,1fr)!important;grid-template-areas:\"heading heading\" \"overview overview\" \"tasks conversation\" \"coordination coordination\" \"tools tools\"!important;gap:14px;padding-top:2px}\n#app.rd-work #hub-main>.panel,#app.rd-work #status-strip{border-radius:14px;min-width:0;box-shadow:0 3px 12px #152e5406}\n#app.rd-work #status-strip{padding:0 18px 11px;gap:11px 22px;flex-wrap:wrap;overflow:hidden}\n#rd-hero{box-sizing:border-box;display:flex;flex:1 0 calc(100% + 36px);max-width:calc(100% + 36px);margin:0 -18px;padding:23px 26px;align-items:center;justify-content:space-between;gap:20px;color:#fff;background:radial-gradient(ellipse 64% 300% at 96% 130%,#106275 0%,transparent 70%),linear-gradient(114deg,#112441,#193f78);white-space:normal}\n#rd-hero .rd-label{font:600 11px/1.3 \"Segoe UI\",\"Microsoft YaHei\",sans-serif;letter-spacing:1.65px;color:#91e1e4}\n#rd-hero h1{font-size:clamp(21px,2vw,28px);line-height:1.3;color:#fff;margin:6px 0;font-weight:700;letter-spacing:.02em}\n#rd-hero p{font-size:13px;color:#d2e4fa;margin:0;line-height:1.6}\n#rd-hero .rd-actions{display:grid;grid-template-columns:repeat(4,1fr);gap:9px}\n#rd-hero button{appearance:none;display:flex;align-items:center;gap:10px;justify-content:center;text-align:left;padding:15px 12px;min-width:135px;font-size:15px;line-height:1.4;font-weight:600;letter-spacing:0;background:#ffffff0d;border:1px solid #ffffff45;color:#fff;border-radius:11px;cursor:pointer;height:auto;white-space:nowrap}\n#rd-hero button svg{color:#9aebec;flex-shrink:0}\n#rd-hero button small{display:block;font-weight:400;font-size:12px;color:#d6e8fc;margin-top:3px}\n#rd-hero button b{color:inherit;font:inherit}\n#rd-hero button:hover{background:#ffffff21;border-color:#96d6ec}\n#rd-hero button:first-child{background:#e1fcf9;color:#113c53;border-color:transparent}\n#rd-hero button:first-child:is(:focus,:hover){background:#fff}\n#rd-hero button:first-child :is(small,svg){color:#116166}\n#rd-hero button:focus-visible{outline:3px solid #ffdf83;outline-offset:2px}\n.rd-links{display:flex;align-items:center;gap:16px;margin-left:auto}\n.rd-links button{border:0;background:transparent;font-size:13px;color:#1551a9;cursor:pointer;padding:2px 0}\n.rd-links button:hover{text-decoration:underline}\n[data-theme=dark] .rd-links button{color:#acd4ff}\n#app.rd-work .task-panel .ph{gap:7px;margin-bottom:8px}\n#app.rd-work .task-panel .ph .btn{padding-inline:9px}\n#app.rd-work .task-panel .ph .confirm-gate-toggle{order:10}\n#app.rd-work .task-panel .ph .place-tabs{gap:2px}\n#app.rd-work .task-panel .ph .place-tabs button{padding-inline:6px}\n#app.rd-work #cols .task-open{line-height:1.45;white-space:normal;overflow-wrap:anywhere;text-align:left}\n#app.rd-work #cols .trow{min-height:43px}\n#app.rd-work #cols .trow.st-review{background:#edf5ff;border-radius:7px}\n[data-theme=dark] #app.rd-work #cols .trow.st-review{background:#1c3049}\n#app.rd-work #cols .trow.st-review .tacts button{background:#155ec5;color:white;border:0;border-radius:6px}\n#app.rd-work .panel .ph h2{font-weight:700}\n.rd-dialog{padding:0;border:0;border-radius:16px;width:min(760px,94vw);max-width:none;max-height:93dvh;background:#f7f9fd;color:#112a47;box-shadow:0 20px 80px #001f4455;overscroll-behavior:contain}\n.rd-dialog.rd-wide{width:min(1110px,95vw)}\n.rd-dialog::backdrop{background:#04172a88;backdrop-filter:blur(4px)}\n.rd-dialog .rd-top{display:flex;justify-content:space-between;align-items:center;position:sticky;top:0;background:white;border-bottom:1px solid #dce5ef;z-index:2;padding:10px 22px;font-size:14px;color:#345475}\n.rd-top button{color:#153551;border:1px solid #ccd9e8;background:white;padding:6px 16px;font-size:14px;border-radius:7px;cursor:pointer}\n.rd-dialog .rd-body{padding:20px 24px;font:14px/1.8 \"Microsoft YaHei\",sans-serif;white-space:pre-wrap;overflow-wrap:anywhere}\n.rd-dialog.rd-wide .rd-body{white-space:normal}\n.rd-note{padding:10px 13px;color:#13488e;background:#eaf4ff;border-radius:8px;font-size:13px}\n@media(max-width:1250px){\n #app.rd-work .top #projectKindBadge{display:none}\n #app.rd-work .top .project-bar label select{max-width:172px}\n #app.rd-work .top #userMenu #who{display:none}\n #rd-hero button{min-width:115px;padding-inline:9px;gap:6px}\n}\n@media(max-width:1060px){\n #rd-hero{padding:18px;gap:12px}#rd-hero button{min-width:100px}#rd-hero button svg{display:none}\n #app.rd-work .top .hub-logo span{display:none}\n}\n@media(max-width:930px){\n #app.rd-work #hub-main{grid-template-columns:minmax(0,1fr)!important;grid-template-areas:\"heading\" \"overview\" \"tasks\" \"conversation\" \"coordination\" \"tools\"!important}\n #app.rd-work #project-tasks{height:auto;max-height:none}\n #app.rd-work #cols{max-height:530px}\n #app.rd-work .top{gap:6px}\n #rd-hero{display:block}#rd-hero .rd-actions{margin-top:14px}#rd-hero button{min-width:0;padding:10px 6px}\n}\n@media(max-width:720px){\n #app.rd-work .top .project-bar{display:none!important}\n #app.rd-work .top{padding:7px 12px}\n #app.rd-work .top .workspace-nav{width:100%;flex-basis:100%}\n #app.rd-work .top .hub-logo span{display:inline;font-size:13px}\n #app.rd-work #hub-main{padding:0 10px 22px;gap:10px}\n #app.rd-work #status-strip{padding:0 12px 10px;gap:9px 14px}\n #rd-hero{margin:0 -12px;flex-basis:calc(100% + 24px);max-width:calc(100% + 24px);padding:16px}\n #rd-hero .rd-actions{grid-template-columns:1fr 1fr;gap:7px}\n #rd-hero button{font-size:14px;gap:8px}#rd-hero button svg{display:block;width:18px}\n #rd-hero button small{font-size:11px;margin-top:1px}\n .rd-links{margin:0;width:100%;justify-content:space-between;gap:6px}\n #app.rd-work #cols .trow .tt{flex-wrap:wrap;gap:5px}\n #app.rd-work #cols .trow .tt .task-open{flex:1 0 100%;max-width:100%;width:100%;font-size:14px}\n #app.rd-work .task-panel .ph{flex-wrap:wrap}\n #app.rd-work #delivery{padding:12px}\n #app.rd-work .codewrap{display:flex;flex-direction:column;height:auto}\n #app.rd-work #ftree{max-height:180px;width:100%;overflow:auto}\n #app.rd-work .codewrap .viewer{max-width:100%;min-width:0;height:350px;flex:none}\n .rd-dialog .rd-body{padding:12px}.rd-dialog .rd-top{padding:8px 12px}\n body:has(#app.rd-work) dialog.hx-dialog{max-width:96vw;overflow-wrap:anywhere}\n}\n@media(max-width:420px){#app.rd-work .top .hub-logo span{display:none}}\n#app.rd-work #libraryBody{display:flex;flex-direction:column}\n#app.rd-work #libraryBody>form.hx-upload{order:2;margin-top:18px}\n#app.rd-work #libraryBody>form.hx-upload+p{order:3}\n#app.rd-work #libraryBody .hx-ops [data-lib=\"preview\"]{order:-1;background:#1859b9;color:white}\n#app.rd-work #libraryBody .hx-ops [data-lib=\"delete\"]{color:#b73240}\n#app.rd-work .composer .cbtns{flex-wrap:wrap}\n#app.rd-work .composer .cbtns #askwho{min-width:0;flex-shrink:1}\n@media(max-width:1330px){#app.rd-work .top #projectKindBadge{display:none}}\n@media(max-width:800px){\n #app.rd-work .hx-lib,#app.rd-work .hx-lib tbody,body:has(#app.rd-work) dialog .hx-sub table,body:has(#app.rd-work) dialog .hx-sub tbody{display:block!important;width:100%!important;min-width:0!important}\n #app.rd-work .hx-lib thead,body:has(#app.rd-work) dialog .hx-sub thead{display:none}\n #app.rd-work .hx-lib tbody tr,body:has(#app.rd-work) dialog .hx-sub tbody tr{display:flex;flex-wrap:wrap;gap:8px 14px;padding:14px 0;border-top:1px solid #92a1b555}\n #app.rd-work .hx-lib tbody td,body:has(#app.rd-work) dialog .hx-sub tbody td{width:auto!important;max-width:100%;padding:0;border:none;display:block;white-space:normal;overflow-wrap:anywhere}\n #app.rd-work .hx-lib tbody td:is(:first-child,:last-child),body:has(#app.rd-work) dialog .hx-sub tbody td{flex:1 0 100%}\n #app.rd-work .hx-lib .hx-ops{display:flex;flex-wrap:wrap;justify-content:flex-start}\n #app.rd-work .hx-lib .hx-name{font-size:15px}\n body:has(#app.rd-work) dialog .hx-dh button{flex-shrink:0;white-space:nowrap}\n body:has(#app.rd-work) dialog .hx-dh h2{font-size:16px}\n body:has(#app.rd-work) dialog .hx-sub td:first-child{font-weight:700}\n body:has(#app.rd-work) dialog .hx-sub td:nth-child(2)::before{content:\"负责人自检　\"}\n body:has(#app.rd-work) dialog .hx-sub td:nth-child(3)::before{content:\"AI 预审（参考）　\"}\n}\n\n\n#app.rd-work :is([data-upload],[data-lib]:not([data-lib=preview]),#newTask,#deploy,#userMenuSettings,[data-team-settings],#userMenuTeams,#userMenuLogin,#userMenuMine,.user-menu-sep,#accountOpen,#issueAsk),\nbody:has(#app.rd-work) :is([data-recheck],[data-ix]:not([data-ix=list],[data-ix=detail],[data-ix=file],[data-ix=open],[data-ix=show],[data-ix=image]),.ix-comment){display:none!important}\n#app.rd-work .rd-links{flex-wrap:wrap;gap:8px 16px}\n.rd-check{font-size:14px;line-height:1.6;white-space:normal}\n.rd-check textarea{box-sizing:border-box;display:block;width:100%;padding:10px;border-radius:9px;resize:vertical;font:inherit;margin:6px 0 14px}\n.rd-check fieldset{margin:15px 0;padding:9px 14px;border:1px solid #879cc766;border-radius:10px;min-width:0}\n.rd-check fieldset label{display:inline-flex;align-items:center;gap:5px;margin-right:24px;cursor:pointer}\n.rd-check fieldset input{width:16px;height:16px;margin:0;accent-color:#2266c7}\n.rd-check details p,.rd-check [role=status]{white-space:pre-wrap;overflow-wrap:anywhere}\n.rd-check details summary{cursor:pointer}\n.rd-check .hx-actions{display:flex;gap:10px;justify-content:flex-end;flex-wrap:wrap}\n#app.rd-work .hx-filters{flex-wrap:wrap}\n#app.rd-work .rd-explain{font-size:12px;line-height:1.5;flex:1 0 100%;white-space:normal}\nbody:has(#app.rd-work) .workspace-todo-head+div::before{content:\"待办包含协作问题与人工审核。问题仅供查看，前端体验请从工作台进入「前端验收」。\";display:block;font-size:13px;padding:10px 0;line-height:1.6}\nbody:has(#app.rd-work) .hx-dialog .hx-actions{flex-wrap:wrap}\n\n#app.rd-work :is([data-delivery-tab=\"project-tools\"],[data-delivery-tab=\"engine\"]),body:has(#app.rd-work) [data-tv]:not([data-tv=\"open\"],[data-tv=\"download\"]){display:none!important}\n#app.rd-work #pane-chat .composer::before{content:\"发送后团队可见 · 向 AI 提问会消耗模型额度\";font-size:12px;color:var(--sub,#63728b);line-height:1.5}\n#app.rd-work .rd-links{justify-content:flex-end}\n@media(max-width:650px){#app.rd-work .rd-links{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));width:100%;gap:6px;justify-content:stretch}#app.rd-work .rd-links button{padding:7px 0;background:#7799bf17;border-radius:6px}}\n\n#app.rd-work :is(.msg-menu,#project-management-actions){display:none!important}\n#app.rd-work .rd-front-button{padding:2px 9px;line-height:1.5;font-size:12px;white-space:nowrap}\n#app.rd-work .rd-explain{line-height:1.55}\n";
  style.textContent+="#app.rd-work #status-strip{gap:11px 18px}\n#app.rd-work #rd-hero{isolation:isolate;position:relative;overflow:hidden;display:grid;grid-template-columns:1fr minmax(455px,48%);padding:22px 3.1%;gap:22px;background:radial-gradient(ellipse at 84% 15%,#144873 0,transparent 52%),linear-gradient(112deg,#10203f,#143566 61%,#093954);color:#fff;align-items:center}\n#rd-hero:before{content:\"\";position:absolute;inset:0;z-index:-1;background:linear-gradient(#9acafa14 1px,transparent 1px),linear-gradient(90deg,#9acafa14 1px,transparent 1px);background-size:24px 24px;mask-image:linear-gradient(90deg,transparent 17%,black)}\n#rd-hero .rd-label{display:flex;align-items:center;gap:11px;color:#8beadd;font:600 11px/1.5 system-ui;letter-spacing:.14em}\n#rd-hero .rd-label i{width:16px;height:1px;background:#92dad99e}\n#rd-version{font-size:11px;letter-spacing:.04em;border-radius:5px;color:#d8eaff;background:#bce6ff14;padding:2px 7px}\n#rd-hero h1{font-size:clamp(26px,2.35vw,34px);margin:9px 0 6px;letter-spacing:.025em}\n#rd-hero .rd-copy p{font-size:14px;line-height:1.7;color:#c9dcef}\n#rd-hero .r17-start{display:flex;gap:12px;margin:18px 0 0}\n#rd-hero .r17-start button{padding:11px 19px;min-width:0;font-size:14px;gap:8px;line-height:20px;border-radius:10px}\n#rd-hero .r17-start button:first-child{background:#93f2de;color:#073d49;box-shadow:0 5px 18px #00273630}\n#rd-hero .r17-start button:first-child:hover{background:#c1fff1}\n#rd-hero .r17-start button svg{display:block;width:19px;height:19px}\n#rd-hero .r17-start button span{font-size:18px;font-weight:400}\n.r17-map{position:relative;height:176px;padding-left:calc(100% - 186px)}\n#rd-hero .r17-map>svg{display:block;position:absolute;inset:0;width:calc(100% - 175px);height:100%;pointer-events:none}\n.r17-lanes{display:grid;grid-template-rows:repeat(4,1fr);gap:8px;height:100%}\n#rd-hero .r17-lanes button{display:grid;grid-template-columns:37px auto 1fr;gap:3px;position:relative;min-width:0;width:100%;padding:0 11px;border-radius:8px;border:1px solid #d6edff36;background:#09284fe6;color:#eaf6ff;font-size:13px;font-weight:500;white-space:nowrap}\n#rd-hero .r17-lanes button:before{content:\"\";width:6px;height:6px;position:absolute;top:calc(50% - 3px);left:-4px;background:var(--tone);box-shadow:0 0 9px var(--tone);border-radius:50%}\n#rd-hero .r17-lanes button:is(:hover,:focus-visible){background:#1c4871;border-color:var(--tone)}\n#rd-hero .r17-lanes button strong{color:var(--tone);font-size:13px}\n#rd-hero .r17-lanes button small{margin:0;color:#d6e5fa;text-align:right;font-size:12px;font-variant-numeric:tabular-nums}\n.r17-spark{stroke-dasharray:10 110;stroke-dashoffset:12}\n#app.rd-work .rd-links{gap:7px 16px}\n#app.rd-work .rd-links button{font-weight:500;white-space:nowrap;padding:5px 0}\n#app.rd-work .rd-links button:nth-child(3){margin-right:4px}\n#app.rd-work .rd-links button:is(:hover,:focus-visible){text-decoration:underline;text-underline-offset:4px}\n#app.rd-work #status-strip .ss-item{font-size:13px}\n#app.rd-work .trow{transition:background-color .18s}\n#app.rd-work .trow:hover{background-color:#7ba8ef1a}\n#app.rd-work #hub-main>.panel{border-color:#8aa7c94a}\n@media(max-width:1120px){\n #app.rd-work #rd-hero{grid-template-columns:1fr 45%;padding:18px 22px;gap:14px}\n .r17-map{padding-left:calc(100% - 161px);height:162px}\n #rd-hero .r17-map>svg{width:calc(100% - 151px)}\n #rd-hero .r17-lanes button{padding:0 9px;grid-template-columns:29px auto 1fr;font-size:12px}\n #app.rd-work #status-strip{gap:8px 12px}\n #app.rd-work .rd-links{gap:6px 10px}\n}\n@media(max-width:940px){\n #app.rd-work #rd-hero{grid-template-columns:1fr 176px}\n #rd-hero .r17-map>svg{display:none}\n .r17-map{padding:0}\n #app.rd-work .rd-links{flex-basis:100%;justify-content:space-between;flex-wrap:wrap}\n}\n@media(max-width:720px){\n #app.rd-work #rd-hero{display:block;padding:18px}\n #rd-hero h1{font-size:24px}\n #rd-hero .rd-copy p{font-size:13px}\n #rd-hero .r17-start{margin-top:14px;gap:9px}\n #rd-hero .r17-start button{flex:auto;font-size:13px;padding:10px 4px;gap:5px}\n #rd-hero .r17-map{height:auto;margin:15px 0 0}\n #rd-hero .r17-lanes{grid-template-columns:repeat(4,1fr);grid-template-rows:auto;gap:6px}\n #rd-hero .r17-lanes button{display:flex;flex-direction:column;padding:6px 1px;gap:0;line-height:1.5}\n #rd-hero .r17-lanes button span,#rd-hero .r17-lanes button:before{display:none}\n #rd-hero .r17-lanes button small{font-size:11px}\n #app.rd-work .rd-links{width:100%;display:grid;grid-template-columns:repeat(4,1fr);gap:6px}\n #app.rd-work .rd-links button{margin:0!important;font-size:12px;padding:8px 0;background:#7799bf17;border-radius:6px}\n #app.rd-work .rd-links button:nth-child(5){grid-column:span 2}\n #app.rd-work #cols .tacts{flex-wrap:wrap;gap:4px}\n}\n@media(prefers-reduced-motion:no-preference){\n @keyframes rdTrace{to{stroke-dashoffset:-108}}\n @keyframes rdLift{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}\n @keyframes rdPanel{from{opacity:.65;transform:translateY(8px) scale(.991)}to{opacity:1;transform:none}}\n @keyframes rdTint{from{opacity:0}to{opacity:1}}\n .r17-spark{animation:rdTrace 1.65s cubic-bezier(.2,.55,.42,1) calc(var(--i)*.22s) 2}\n #rd-hero .rd-copy,#rd-hero .r17-lanes button,.r17-sheet:not([hidden]){animation:rdLift .34s ease-out both}\n #rd-hero .r17-lanes button:nth-child(2){animation-delay:55ms}\n #rd-hero .r17-lanes button:nth-child(3){animation-delay:110ms}\n #rd-hero .r17-lanes button:nth-child(4){animation-delay:165ms}\n #rd-hero button,.rd-dialog button{transition:background-color .2s,border-color .2s,translate .2s}\n #rd-hero .r17-start button:hover{translate:0 -2px}\n #rd-hero .r17-lanes button:hover{translate:3px 0}\n #rd-hero button:active{translate:0 1px}\n .rd-dialog[open],body:has(#app.rd-work) .hx-dialog[open]{animation:rdPanel .21s ease-out}\n .rd-dialog[open]::backdrop{animation:rdTint .19s ease-out}\n}\n@media(prefers-reduced-motion:reduce){#app.rd-work *,body:has(#app.rd-work) dialog *{scroll-behavior:auto!important;animation:none!important;transition:none!important}}\n\n.r17-tour.rd-dialog{overflow:auto;scroll-padding:120px 0 68px;background:#f6f9fe}\n.r17-tour .rd-top{color:#102d50;background:#fff;top:0;min-height:52px}\n.r17-tour .rd-body{padding:0;display:flex;flex-direction:column}\n.r17-tour nav,.r17-tour footer,.r17-footnote,.r17-source,.r17-results{display:flex;align-items:center;gap:9px;flex-wrap:wrap}\n.r17-tour nav{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0;position:sticky;top:60px;z-index:1;background:#fff;box-shadow:0 1px 0 #e0e8f1}\n.r17-tour button{font-size:14px;line-height:1.5;color:#224776;background:white;border:1px solid #ccdaea;padding:8px 15px;border-radius:9px;cursor:pointer;font-weight:500}\n.r17-tour button:hover{background:#e9f3ff;color:#164091}\n.r17-tour button:focus-visible{outline:3px solid #1a81d9;outline-offset:-3px}\n.r17-tour nav button{display:flex;align-items:center;justify-content:center;gap:9px;color:#50627c;border:0;border-bottom:3px solid transparent;border-radius:0;padding:11px 5px;font-weight:600}\n.r17-tour nav button b{font-size:12px;font-variant-numeric:tabular-nums;font-weight:700}\n.r17-tour nav button[aria-current=step]{border-color:#158879;background:#e7f7f5;color:#096059}\n.r17-tour footer{position:sticky;bottom:-1px;z-index:1;border-top:1px solid #dce7f3;background:#fffffffa;padding:11px 21px;justify-content:flex-end}\n.r17-tour footer span{margin-right:auto;font-size:13px;color:#526881}\n.r17-tour .r17-next{background:#103e72;color:white;border-color:#103e72;min-width:135px}\n.r17-tour .r17-next:hover{color:white;background:#12629b}\n.r17-sheet{padding:18px 22px;min-height:min(350px,55vh);min-width:0;color:#142a47;line-height:1.7}\n.r17-sheet[hidden],.r17-tour [hidden]{display:none!important}\n.r17-sheet h2{font-size:21px;color:#112b4f;margin:0}\n.r17-sheet p{margin:6px 0;color:#405775;font-size:14px}\n.r17-sheet .r17-quiet{padding:36px 0;text-align:center}\n.r17-sheet .r17-sub{margin:4px 0 15px}\n.r17-grid{display:grid;grid-template-columns:1fr 1fr;gap:15px}\n.r17-grid article{background:#fff;border:1px solid #d9e4ee;border-radius:14px;padding:17px 20px;overflow-wrap:anywhere}\n.r17-grid small{font-size:12px;letter-spacing:.09em;color:#086c65;font-weight:700}\n.r17-grid h3{margin:6px 0 14px;color:#112b4f;font-size:16px}\n.r17-grid b{color:#194c8d;font-size:13px}\n.r17-grid p{margin:2px 0 12px}\n.r17-footnote,.r17-results{background:#e2f5f2;color:#0e5853;border-radius:11px;padding:12px 18px;justify-content:space-between}\n.r17-footnote{margin-top:14px}\n.r17-results strong{font-size:19px;color:#076151}\n.r17-results span{font-size:13px}\n.r17-source{margin:16px 0 6px}\n.r17-source button[aria-pressed=true]{background:#163965;border-color:#163965;color:white}\n.r17-source button[data-rd]{margin-left:auto}\n.r17-meta{display:block;color:#486485;margin:9px 0}\n.r17-sheet pre{font:13px/1.7 Consolas,\"Microsoft YaHei\",monospace;color:#cff0ff;background:#10223e;padding:17px 19px;white-space:pre;margin:0;border-radius:12px;height:clamp(178px,31vh,390px);overflow:auto;tab-size:4}\n.r17-version-alert{padding:10px 20px;background:#fff0df;color:#814800;margin:0}\n@media(max-width:720px){\n.r17-tour .rd-top{padding:8px 13px}\n.r17-tour nav{top:55px}\n.r17-tour nav button{font-size:13px;gap:4px;padding:12px 0}\n.r17-tour footer{padding:9px 10px;gap:6px}\n.r17-tour button{font-size:13px;padding:8px 10px}\n.r17-tour footer span{font-size:11px}\n.r17-tour footer:has(.r17-prev:not([hidden])) span{display:none}\n.r17-tour .r17-next{min-width:0}\n.r17-sheet{padding:12px 10px}\n.r17-sheet h2{font-size:18px}\n.r17-grid{grid-template-columns:1fr;gap:9px}\n.r17-grid article{padding:12px 15px}\n.r17-grid p{font-size:13px}\n.r17-results,.r17-footnote{padding:9px 12px}\n.r17-source{gap:6px}\n.r17-source button{padding:7px 9px}\n.r17-source button[data-rd]{margin:0}\n.r17-sheet pre{font-size:12px;padding:12px}\n}\n@media(max-width:370px){.r17-tour nav button b,.r17-tour footer span{display:none}}\n@media(max-height:570px){.r17-tour .rd-top,.r17-tour nav{position:static}}\n.r17-tour .rd-top{box-sizing:border-box;height:60px}\n@media(max-width:720px){.r17-tour .rd-top{height:55px}}\n@media(max-width:370px){.r17-tour footer span{display:block;font-size:11px}}\n";
  document.head.append(style);
  const hero=document.createElement('section');
  hero.id='rd-hero';hero.setAttribute('aria-label','评审体验');
  const paths={
    play:'M4 4h16v16H4z M10 9l5 3-5 3z',
    audit:'M9 5H5v16h14V5h-4 M9 3h6v4H9z M8 14l3 3 5-6',
    code:'M8 7l-5 5 5 5 M16 7l5 5-5 5 M14 4l-4 16',
    chat:'M3 5h18v13H9l-6 4z M8 10h8 M8 14h5'
  };
  function icon(k){return '<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="'+paths[k]+'"/></svg>'}
  const snapshot={"rev": 6, "hashes": {"README.md": "b6aebb3cb59881260879b683bef22015e8f0d383afbc9360a0d641d876619efb", "backend/app.py": "48de4fc01ede0e1cb37619e3cd64f8e90455714c0543d88ef0bf457139f6cf06", "backend/triage_engine.py": "453905789ba1205642b48ddfb486a57624e64b7b10f55faf330731f5bed799af", "frontend/app.js": "72e7fe577b36646d03e1f5b4afe306b51ba05c383914e6635532ae2e44c0a859", "frontend/index.html": "4e4baaef2c957610d795a6c6efc3eb1bdab66fdddc32d0828022b386d12cb8f3", "tests/test_triage.py": "f1e7c29493ebb21462b553e621e76d31f533748ff0f4ba8affdc079a5fbc8558"}};
  const lanes=[
    ['P1','紧急故障',15,'系统不可用','#ffae9a'],
    ['P2','性能响应',60,'查询超时','#ffd685'],
    ['P3','常规服务',240,'如何导出账单','#7cf3dc'],
    ['人工','待分流',120,'门禁申请','#c3b9ff']
  ];
  function branch(i) {
    const y=24+48*i;
    return 'M 207 96 H 244 C 288 96 281 '+y+' 332 '+y+' H 385';
  }
  hero.innerHTML=`<div class="rd-copy">
    <div class="rd-label">TEAMAGENT <i></i> 项目评审 <span id="rd-version"></span></div>
    <h1>智能工单分流看板</h1>
    <p>从一张工单出发，看分流规则、AI 预审和人工复核如何衔接。</p>
    <div class="r17-start">
      <button data-rd="tour">${icon('play')}3 分钟导览</button>
      <button data-rd="play">试用看板 <span aria-hidden="true">→</span></button>
    </div></div>
    <div class="r17-map" role="group" aria-label="按队列选择示例工单">
    <svg viewBox="0 0 390 192" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id="r17glass" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#619bcc"/><stop offset="1" stop-color="#234483"/></linearGradient>
      <radialGradient id="r17core"><stop stop-color="#7ffce5" stop-opacity=".28"/><stop offset="1" stop-color="#68e7ef" stop-opacity="0"/></radialGradient></defs>
      <g fill="none" stroke-width="1.6"><path d="M62 96 H190" stroke="#71dfec" stroke-dasharray="3 5"/>
       ${lanes.map((r,i)=>`<path d="${branch(i)}" stroke="${r[4]}" opacity=".5"/><path class="r17-spark" pathLength="100" stroke-linecap="round" stroke-width="3" d="${branch(i)}" style="--i:${i}" stroke="${r[4]}"/>`).join('')}
      </g>
      <g stroke="#a1cffd" stroke-width="1.4" stroke-linejoin="round">
       <rect x="8" y="65" width="48" height="57" rx="8" fill="#274777" transform="rotate(-13 32 94)" opacity=".7"/>
       <rect x="19" y="65" width="48" height="57" rx="8" fill="#365984" transform="rotate(-6 44 94)"/>
       <rect x="30" y="67" width="48" height="57" rx="8" fill="url(#r17glass)"/>
       <path d="M41 81 H51" stroke="#7affde" stroke-width="4" stroke-linecap="round"/>
       <path d="M41 94H66M41 101H66M41 108H56" stroke="#e6f3ff" stroke-linecap="round" stroke-width="2"/>
      </g>
      <circle cx="188" cy="96" r="78" fill="url(#r17core)"/>
      <g transform="translate(188 96) rotate(45)" stroke="#83f5e2"><rect x="-34" y="-34" width="68" height="68" rx="14" opacity=".42" fill="none"/><rect x="-27" y="-27" width="54" height="54" rx="10" fill="#115769" stroke-width="2"/></g>
      <g fill="none" stroke="#b3fff2" stroke-width="2.5" stroke-linecap="round"><path d="M176 96H182Q188 96 188 90V89Q188 84 194 84H200M182 96Q188 96 188 102V103Q188 108 194 108H200"/><circle cx="174" cy="96" r="3"/><circle cx="203" cy="84" r="3"/><circle cx="203" cy="108" r="3"/></g>
      <g fill="#c1d8ed" text-anchor="middle" font-size="13"><text x="50" y="153">工单</text><text x="188" y="166">规则分流</text></g>
    </svg><div class="r17-lanes">${lanes.map(([p,q,m,t,c],i)=>`<button data-rd="sample" data-sample="${i}" aria-label="试算${t}，${q}，${m} 分钟" title="试算「${t}」" style="--tone:${c}"><strong>${p}</strong><span>${q}</span><small>${m} 分钟</small></button>`).join('')}</div></div>`;
  strip.prepend(hero);
  const extra=document.createElement('div');extra.className='rd-links';
  extra.innerHTML='<button data-rd="audit" id="rd-caption">审核规则</button><button data-rd="code">查看源码</button><button data-rd="inspect">前端验收</button><button data-rd="chat">问云端 AI</button><button data-rd="task">查看前端任务</button><button data-rd="library">查看资料</button><button data-rd="download">下载工程</button>';
  strip.append(extra);
  let lastRev=0;
  function syncRevision(){
    if(!hero.isConnected||!O?.repo_rev)return;
    const rev=O.repo_rev;
    if(rev===lastRev)return;
    lastRev=rev;
    by('rd-version').textContent='工程 r'+rev;
    hero.classList.toggle('r17-changed',rev!==snapshot.rev);
    if(rev!==snapshot.rev)hero.querySelector('.rd-copy p').textContent='工程已更新。请以当前源码和下载包为准，试算使用 r'+snapshot.rev+' 示例。';
    for(const node of document.querySelectorAll('.r17-version-alert')){
      if(+node.dataset.rev!==rev){
        node.closest('.r17-tour')?.querySelector('.r17-results')?.remove();
        node.closest('.r17-tour')?.querySelector('.r17-sheet:last-of-type .r17-sub')?.remove();
        node.hidden=false;node.textContent='工程已更新至 r'+rev+'，请重新打开核对版本。';
      }
    }
  }
  queueMicrotask(syncRevision);
  document.addEventListener('teamagent:ready',()=>queueMicrotask(syncRevision),{signal:ac.signal});
  app.classList.add('rd-work');
  const label=strip.querySelector('.ss-mine .ss-label');
  const oldLabel=label.textContent;label.textContent='我的待办';
  const canReview=()=>HUMAN_TASKS?.find(t=>Number(t.id)===1)?.can_review;
  function update(){
    const label=canReview()?'审核规则':'验收记录';
    if(by('rd-caption')&&by('rd-caption').textContent!==label)by('rd-caption').textContent=label;
  }
  update();document.addEventListener('teamagent:ready',update,{signal:ac.signal});
  function panel(label,wide=false){
    const dlg=document.createElement('dialog');
    dlg.setAttribute('aria-label',label);
    dlg.className='rd-dialog'+(wide?' rd-wide':'');
    dlg.innerHTML='<div class="rd-top"><b></b><button autofocus type="button">关闭</button></div><div class="rd-body"></div>';
    dlg.querySelector('b').textContent=label;
    dlg.querySelector('button').onclick=()=>dlg.close();
    document.body.append(dlg);dlg.addEventListener('close',()=>dlg.remove(),{once:true});
    dlg.showModal();return dlg.lastElementChild;
  }
  function reviewJourney(start=0,example=-1){
    const host=panel('项目导览',true),dialog=host.closest('dialog');
    dialog.classList.add('r17-tour');
    const title=dialog.querySelector('.rd-top b');
    const steps=['试算工单','核对预审','验证交付'];
    host.innerHTML='<nav aria-label="体验步骤">'+steps.map((x,i)=>'<button data-step="'+i+'"><b>0'+(i+1)+'</b>'+x+'</button>').join('')+'</nav><p class="r17-version-alert" hidden></p><div class="r17-sheet"></div><div class="r17-sheet"></div><div class="r17-sheet"></div><footer><span>仅供体验，无需提交</span><button class="r17-prev">上一步</button><button class="r17-next"></button></footer>';
    const alert=host.querySelector('.r17-version-alert');
    alert.dataset.rev=O?.repo_rev||0;
    if(O?.repo_rev&&O.repo_rev!==snapshot.rev){
      alert.hidden=false;
      alert.textContent='试算为 r'+snapshot.rev+' 示例。请在「验证交付」中查看当前工程。';
    }
    const pages=[...host.querySelectorAll('.r17-sheet')],tabs=[...host.querySelectorAll('nav button')];
    const prev=host.querySelector('.r17-prev'),next=host.querySelector('.r17-next');
    const dom=(tag,value,cls='')=>{const n=document.createElement(tag);n.textContent=value;n.className=cls;return n};
    let index=0,seq=0;
    function notice(target,message){target.replaceChildren(dom('p',message,'r17-quiet'))}
    function retry(target,i){
      notice(target,'暂时无法读取，请检查网络后重试。');
      const b=dom('button','重新读取');b.onclick=()=>show(i);target.append(b);
    }
    async function evidence(box,num){
      notice(box,'正在读取本次送审记录…');
      const r=await api('/api/human/tasks/1');
      if(num!==seq||!dialog.open)return;
      if(!r.ok||!r.submissions?.length)throw Error();
      const item=r.submissions[0],criteria=r.task.criteria;
      box.replaceChildren(dom('h2',r.task.title));
      box.append(dom('p','先看负责人提供的证据，再对照 AI 的判断依据。最终结论由人工审核人决定。','r17-sub'));
      const grid=dom('div','','r17-grid');box.append(grid);
      criteria.forEach((c,i)=>{
        const card=dom('article',''),check=item.checks?.find(t=>t.item===c),ai=item.ai?.items?.find(t=>t.item===c);
        card.append(dom('small','标准 0'+(i+1)),dom('h3',c),dom('b','负责人自检'),dom('p',check?.evidence||'尚无自检说明'),dom('b','AI 预审 · '+({pass:'通过',fail:'未通过'}[ai?.verdict]||'供参考')),dom('p',ai?.reason||'暂无预审说明'));
        grid.append(card);
      });
      const box2=dom('div','','r17-footnote');
      box2.append(dom('span','当前状态 · '+({submitted:'待人工审核',approved:'已通过',rework:'待修改',rejected:'已驳回',cancelled:'已取消'}[r.task.status]||'请查看任务记录')));
      const file=item.asset_rows?.find(f=>/报告/.test(f.name))||item.asset_rows?.[0];
      if(file){
        const link=dom('button','在线读报告');link.onclick=()=>readReport(file);box2.append(link);
      }
      box.append(box2);
    }
    async function readReport(file){
      const out=panel(file.name);out.textContent='正在读取附件…';
      try{
        if(!Number.isInteger(file.id))throw Error();
        const r=await api('/api/assets/'+file.id+'/text');
        if(!r.ok)throw Error();
        out.replaceChildren();
        if(file.id===2)out.append(dom('p','以下为送审原件，记录当时的 4 项测试。工程复测结果请看「验证交付」。','rd-note'));
        out.append(dom('div',r.text));
      }catch{out.textContent='报告暂时无法打开，请在资料库中重试。'}
    }
    async function verify(box,num){
      notice(box,'正在核对仓库文件与复测版本…');
      const t=await api('/api/repo/tree');
      if(num!==seq||!dialog.open)return;
      if(!t.ok||!Array.isArray(t.files))throw Error();
      const ok=t.rev===snapshot.rev&&t.files.length===Object.keys(snapshot.hashes).length&&t.files.every(f=>snapshot.hashes[f.path]===f.sha);
      box.replaceChildren(dom('h2','工程 r'+t.rev+' · '+t.files.length+' 个文件'));
      box.append(dom('p',ok&&+alert.dataset.rev===t.rev?'当前文件与 2026 年 12 月 17 日复测版本一致。原送审报告记录 4 项，后续增加了性能降级、优先级冲突和接口联测。':'工程已更新或文件未匹配，以下展示仓库当前内容。','r17-sub'));
      if(ok&&+alert.dataset.rev===t.rev){
        const results=dom('div','','r17-results');
        results.append(dom('strong','7 / 7 项通过'),dom('span','本地 pytest 复测 · 不代表正式签核'));
        box.append(results);
      }
      const bar=dom('div','','r17-source'),pre=dom('pre',''),meta=dom('small','','r17-meta');
      pre.tabIndex=0;
      box.append(bar,meta,pre);
      meta.setAttribute('aria-live','polite');
      let pick=0;
      for(const [path,label] of [['backend/triage_engine.py','分流引擎'],['frontend/app.js','前端实现'],['tests/test_triage.py','测试代码'],['README.md','说明文档']]){
        const file=t.files.find(f=>f.path===path);if(!file)continue;
        const link=dom('button',label);
        link.onclick=async()=>{
          const id=++pick;
          bar.querySelectorAll('button').forEach(t=>t.setAttribute('aria-pressed',String(t===link)));
          meta.textContent=path+'　·　文件版本 r'+file.rev;
          pre.textContent='正在读取源码…';pre.scrollTop=0;pre.scrollLeft=0;
          try{
            const r=await api('/api/repo/file?path='+encodeURIComponent(path));
            if(num!==seq||id!==pick||!dialog.open)return;
            if(!r.ok)throw Error();
            if(r.file.rev!==file.rev){box.querySelector('.r17-results')?.remove();box.querySelector('.r17-sub')?.remove();pre.textContent='文件已更新，请重新打开「验证交付」。';return}
            pre.textContent=new TextDecoder().decode(Uint8Array.from(atob(r.file.content_b64),c=>c.charCodeAt(0)).slice(0,180000));
          }catch{if(id===pick)pre.textContent='读取失败，点击文件名称重试。'}
        };
        bar.append(link);
      }
      if(bar.firstElementChild)bar.firstElementChild.click();else pre.textContent='暂无可预览的文件。';
      const dl=dom('button','下载工程 ↓');dl.dataset.rd='download';bar.append(dl);
    }
    function show(i){
      const num=++seq;index=i;
      title.textContent='评审导览　/　'+steps[i];
      tabs.forEach((t,k)=>{t.setAttribute('aria-current',k===i?'step':'false');pages[k].hidden=k!==i});
      prev.hidden=i===0;
      next.textContent=i===2?'完成导览 ✓':'下一步 · '+steps[i+1]+' →';
      dialog.scrollTop=0;
      if(i===0&&!pages[0].shadowRoot){
        mountBoard(pages[0],false,example);
        const board=pages[0].shadowRoot;
        if(example===0)board.querySelector('.picks b').textContent='再试「门禁申请」，对比人工分流';
        board.querySelector('.picks').addEventListener('click',()=>{board.querySelector('.picks b').textContent='试一张工单'},{once:true});
        board.querySelector('#reset').addEventListener('click',()=>{board.querySelector('.picks b').textContent='试一张工单'});
      }
      if(i>0)(i===1?evidence:verify)(pages[i],num).catch(()=>{if(seq===num)retry(pages[i],i)});
    }
    tabs.forEach((t,i)=>t.onclick=()=>show(i));
    prev.onclick=()=>show(index-1);
    next.onclick=()=>index===2?dialog.close():show(index+1);
    show(start);
  }

  async function perform(what,b){
    if(what==='play'||what==='tour'||what==='sample'){
      reviewJourney(0,what==='tour'?0:what==='sample'?Number(b.dataset.sample):-1);
    }else if(what==='audit'){
      if(canReview())await humanViews.openTodo('human_review',1);
      else await humanViews.detail(1);
    }else if(what==='task'){
      openHubTask('3');
    }else if(what==='report'){
      const out=panel('工单分流规则验收报告');
      out.textContent='正在读取报告…';
      try{
        const r=await api('/api/assets/2/text');
        if(!r.ok)throw Error();
        const note=document.createElement('p');note.className='rd-note';
        note.textContent='此送审原件记录了当时的 4 项测试。当前工程的复测结果见导览第 3 步。';
        const link=document.createElement('button');link.type='button';link.className='btn ghost';link.dataset.rd='verify';link.textContent='查看工程复测 →';
        out.replaceChildren(note,link,document.createTextNode('\n\n'+r.text));
      }catch{out.textContent='预览暂不可用，请在资料库中重试。'}
    }else if(what==='verify'){
      reviewJourney(2);
    }else if(what==='code'||what==='front'||what==='library'){
      b.closest('dialog')?.close();
      showDelivery(what==='front'?'code':what);
      workspaceSection('delivery');
      if(what!=='library'){
        const target=what==='front'?'frontend/app.js':'backend/triage_engine.py';
        by('vhead').textContent='正在打开 '+target+'…';by('vbody').textContent='';
        await Promise.all([loadTree(),openFile(target)]);
        if(CH.sel===target)by('vhead').scrollIntoView({block:'nearest'});
      }
    }else if(what==='download')by('dl').click();
    else if(what==='inspect')await inspectFrontend();
    else if(what==='chat'){
      const box=by('chatin'),target=by('askwho');
      if(box.value.trim()){
        toast('已保留现有草稿和发送对象。清空草稿后可填入示例。');
      }else if(O?.model_account?.ready===false||!target.querySelector('option[value="cloud"]')){
        toast('云端 AI 当前未就绪，仍可试用看板和查看成果。','bad');
      }else{
        target.value='cloud';target.dispatchEvent(new Event('change',{bubbles:true}));
        box.value='请根据当前项目的任务和交付记录，总结已完成的工作、尚待核对的内容，并给出一条可验证的验收建议。';
        box.dispatchEvent(new Event('input',{bubbles:true}));
      }
      workspaceSection('conversation',false);box.focus();
    }
  
  }
  async function inspectFrontend(){
    const host=panel('前端验收 · 任务 #3');
    const url='/api/enterprise/review-desk/frontend';
    host.textContent='正在核对交付版本…';
    let data;
    try{data=await api(url)}catch{}
    if(!data?.ok){host.textContent=data?.error||'版本读取失败，请关闭后重试。';return}
    const labels=['切换队列后，只显示该队列的工单','输入标题后，能看到分流队列和响应时限','桌面和手机均能查看结果并操作看板'];
    host.innerHTML='<div class="rd-check"><strong></strong><p class="rd-note">100% 表示开发进度。这里记录体验意见。正式签核还需负责人提交必验项和检查记录，完成代码验收。</p><details hidden><summary>最近一次评审意见</summary><p></p></details><form><div class="rd-criteria"></div><label>验收意见（建议修改时必填）<textarea maxlength="400" rows="3" placeholder="记录复现步骤或改进建议"></textarea></label><div class="hx-actions"><button type="button" class="btn ghost" data-rd="play">试用看板</button><button class="btn" type="submit">记录验收意见</button></div><p role="status"></p></form></div>';
    const form=host.querySelector('form'),status=form.querySelector('[role=status]'),last=host.querySelector('details');
    host.querySelector('strong').textContent='工单分流看板　·　工程 r'+data.revision;
    const display=x=>x==='pass'?'通过':'建议修改';
    if(data.latest){
      const prev=data.latest;
      last.hidden=false;
      last.querySelector('p').textContent='r'+prev.revision+' · '+new Date(prev.ts*1000).toLocaleString('zh-CN')+'\n'+labels.map((l,i)=>l+'　'+display(prev.checks[i])).join('\n')+'\n'+prev.note;
    }
    if(!O.tasks.some(t=>t.id===3&&t.status==='review')){form.remove();return}
    form.querySelector('.rd-criteria').innerHTML=labels.map((l,i)=>'<fieldset><legend>'+(i+1)+'　'+l+'</legend>'+['pass','revise'].map(x=>'<label><input type="radio" name="c'+i+'" required value="'+x+'"> '+display(x)+'</label>').join('')+'</fieldset>').join('');
    form.onsubmit=async e=>{
      e.preventDefault();
      const fields=new FormData(form),note=form.querySelector('textarea').value.trim(), checks=labels.map((_,i)=>fields.get('c'+i));
      if(checks.includes('revise')&&!note){status.textContent='请补充需要修改的内容。';form.querySelector('textarea').focus();return}
      if(!confirm('确认将这份意见记录到团队审计日志？同一评审账号可以回看，任务状态将保持不变。'))return;
      const btn=form.querySelector('[type=submit]');btn.disabled=true;
      try{
        const r=await api(url,{checks,note,revision:data.revision});
        if(!r.ok)throw Error(r.error||'保存失败');
        form.replaceChildren(status);status.textContent='已记录本次验收意见。可重新打开前端验收查看。';
      }catch(err){status.textContent=err.message||'未能确认保存结果，请重新打开核对记录。';btn.disabled=false}
    };
  }


  function click(e){
    const decision=e.target.closest?.('[data-decision]');
    if(decision && !confirm('确认提交「'+decision.textContent.trim()+'」？这会改变团队的正式审核记录，其他评委也将看到结果。仅试填请点取消。')){
      e.preventDefault();e.stopImmediatePropagation();return;
    }
    const b=e.target.closest?.('[data-rd],.tacts [data-task-detail="human:1"]');
    if(!b||!app.classList.contains('rd-work'))return;
    e.preventDefault();e.stopImmediatePropagation();
    if(b.dataset.waiting)return;
    b.dataset.waiting='1';
    b.setAttribute('aria-busy','true');
    perform(b.dataset.rd||'audit',b).catch(err=>toast(err.message||'暂时无法打开，请重试','bad')).finally(()=>{delete b.dataset.waiting;b.removeAttribute('aria-busy')});
  }
  document.addEventListener('click',click,{capture:true,signal:ac.signal});
  function enhance(dialog){
    if(!dialog.open)return;
    const files=dialog.querySelector('[data-hx-download="2"]')?.closest('.hx-files');
    if(files&&!files.querySelector('[data-rd]')){
      files.insertAdjacentHTML('beforeend','<button type="button" class="btn ghost" data-rd="report">在线读报告</button><button type="button" class="btn ghost" data-rd="play">试算规则</button>');
      if(dialog.querySelector('[data-decision]')){
        const hint=document.createElement('p');hint.className='rd-note';
        hint.textContent='这是共享演示项目。可试填逐条审核表，关闭即可放弃。提交审核结论会修改团队记录。';
        dialog.querySelector('.hx-dh').after(hint);
      }else if(canReview())files.insertAdjacentHTML('beforeend','<button type="button" class="btn" data-rd="audit">去审核</button>');
    }
    if(dialog.dataset.taskId==='3'){
      let actions=dialog.querySelector('.hx-actions');
      if(!actions){
        actions=document.createElement('div');actions.className='hx-actions';
        dialog.querySelector('.hx-dh')?.after(actions);
      }
      if(!actions.querySelector('[data-rd]')){
        actions.insertAdjacentHTML('afterbegin','<button type="button" class="btn" data-rd="inspect">前端验收</button><button type="button" class="btn ghost" data-rd="play">试用看板</button><button type="button" class="btn ghost" data-rd="front">查看源码</button>');
        actions.insertAdjacentHTML('afterend','<p class="rd-note">100% 为开发进度。请先试用看板，再进入前端验收记录意见。</p>');
      }
    }
  }
  const observer=new MutationObserver(changes=>{
    for(const c of changes){
      const dlg=c.target.closest?.('dialog.hx-dialog[open]');
      if(dlg)enhance(dlg);
      for(const n of c.addedNodes)if(n.matches?.('dialog.hx-dialog[open]'))enhance(n);
    }
  });
  observer.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['open']});
  return ()=>{label.textContent=oldLabel;ac.abort();observer.disconnect();document.querySelectorAll('.rd-dialog').forEach(d=>d.close());hero.remove();extra.remove();style.remove();app.classList.remove('rd-work');document.querySelectorAll('dialog.hx-dialog [data-rd],.rd-note').forEach(e=>e.remove())};
}


function mountBoard(host, live = false, preset=-1) {
  const root = host.attachShadow({mode:'open'});
  const rules = [
  {
    "rule": "RULE_A_CRITICAL",
    "priority": "P1",
    "queue": "紧急故障队列",
    "sla_min": 15,
    "keywords": [
      "系统不可用",
      "宕机",
      "全站报错",
      "无法登录",
      "502",
      "支付中断"
    ],
    "reason": "命中核心可用性故障关键词，触发 P1 最高优先级应急响应"
  },
  {
    "rule": "RULE_B_DEGRADED",
    "priority": "P2",
    "queue": "性能响应队列",
    "sla_min": 60,
    "keywords": [
      "超时",
      "变慢",
      "卡顿",
      "延迟",
      "部分失败"
    ],
    "reason": "命中服务性能降级关键词，转入性能响应队列排查"
  },
  {
    "rule": "RULE_C_INQUIRY",
    "priority": "P3",
    "queue": "常规服务队列",
    "sla_min": 240,
    "keywords": [
      "普通咨询",
      "咨询",
      "怎么用",
      "如何导出",
      "密码重置",
      "账单"
    ],
    "reason": "命中常规业务咨询关键词，进入标准客服处理队列"
  }
];
  const samples = [
  {
    "id": "TK-1001",
    "title": "生产环境系统不可用，核心接口全部 502",
    "created_at": "2026-12-15 09:12"
  },
  {
    "id": "TK-1002",
    "title": "普通咨询：如何导出上月工单统计报表？",
    "created_at": "2026-12-15 09:25"
  },
  {
    "id": "TK-1003",
    "title": "华东节点查询接口响应超时 8 秒以上",
    "created_at": "2026-12-15 09:40"
  },
  {
    "id": "TK-1004",
    "title": "其他问题：园区门禁临时权限申请",
    "created_at": "2026-12-15 10:05"
  },
  {
    "id": "TK-1005",
    "title": "教务平台无法登录，影响选课入口",
    "created_at": "2026-12-15 10:18"
  },
  {
    "id": "TK-1006",
    "title": "账单查询：如何申请电子发票抬头变更",
    "created_at": "2026-12-15 10:33"
  }
];
  const fallback = {priority:'P2',queue:'人工待分流队列',sla_min:120,rule:'RULE_D_FALLBACK',reason:'未命中预设规则，已安全回退至人工待分流队列并保留原始标题'};
  function decide(title) {
    for (const r of rules) {
      const kw = r.keywords.find(k=>title.toLowerCase().includes(k.toLowerCase()));
      if (kw) return {...r, title, reason:r.reason+'（关键词：'+kw+'）'};
    }
    return {...fallback,title};
  }
  root.innerHTML = `<style>
    :host{display:block;--ink:#112a47;--sub:#516782;--line:#dce5ef;--accent:#1359c0;color:var(--ink);font:14px/1.55 "Segoe UI","Microsoft YaHei",sans-serif;text-align:left}
    *{box-sizing:border-box}h1,h2,p{margin:0}h1{font-size:24px;letter-spacing:-.5px}h2{font-size:16px}
    header,.bar,form,.picks,.tools{display:flex;align-items:center;gap:10px;flex-wrap:wrap}header,.bar{justify-content:space-between}
    header{margin-bottom:17px}p,small{color:var(--sub);font-size:13px}small{display:block;font-size:12px}
    .tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0}
    button,input,select{font:inherit;color:inherit;padding:8px 12px;border:1px solid #cbd8e7;background:white;border-radius:8px;max-width:100%;min-width:0}
    button,select{cursor:pointer}button:hover{border-color:var(--accent);color:var(--accent)}button:focus-visible,input:focus,select:focus{outline:3px solid #98bfff;outline-offset:2px}
    .tiles button{text-align:left;display:grid;grid-template-columns:1fr auto;align-items:center;padding:12px 14px;border-color:var(--line)}
    .tiles button[aria-pressed=true]{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent);background:#f0f6ff}
    .tiles b{grid-row:1/3;grid-column:2;font-size:26px}.tiles span{font-weight:600}
    form{flex-wrap:nowrap}input{flex:1;padding:11px 12px}button.primary{background:#1259c3;color:white;border-color:#1259c3;font-weight:600;padding:11px 20px}
    button.primary:hover{background:#08469e}button:disabled{opacity:.65}
    .box{background:#fff;border:1px solid var(--line);border-radius:14px;overflow:hidden}
    .sim{background:#edf4ff;padding:16px;border-radius:12px}.picks{margin-bottom:10px;gap:6px}.picks b{margin-right:6px}
    .picks button{font-size:12px;padding:4px 10px;border-color:#d1def4;color:#214b87}
    #result{font-size:13px;margin-top:9px;color:#184888;overflow-wrap:anywhere}#result.bad{color:#ac273c}
    .bar{padding:13px 16px}select,.tools button{font-size:13px;padding:6px 8px}.tools{gap:6px}
    .row{display:grid;grid-template-columns:1.55fr .45fr .95fr .55fr 1.8fr;align-items:center;gap:10px;padding:12px 16px;border-top:1px solid var(--line);font-size:13px;overflow-wrap:anywhere}
    .head{color:var(--sub);background:#f7f9fc;font-size:12px;padding-block:8px}
    .tag{color:#14645a;background:#e1f6ef;border-radius:7px;font-weight:bold;padding:3px 8px;justify-self:start}
    .P1{color:#b52e44;background:#ffeaed}.P2{color:#975300;background:#fff1d7}.manual{color:#6342ad;background:#f0ebff}
    .why{color:var(--sub);font-size:12px}.empty{padding:20px;text-align:center}
    @media(max-width:750px){.tiles{grid-template-columns:1fr 1fr;gap:6px}.tiles button{font-size:13px;padding:7px 9px}.tiles b{font-size:20px}
      .row{grid-template-columns:auto 1fr auto;gap:6px;padding:12px}.row strong,.why{grid-column:1/-1}.row small{display:inline;margin-left:8px}.head{display:none}
      .tools{width:100%}.tools select{flex:1}.sim,.bar{padding:10px}.picks b{width:100%}button.primary{padding:11px 12px}h1{font-size:20px}}
.sim{background:linear-gradient(110deg,#e6f3ff,#e7f7f4);border:1px solid #d3e8f5}
.tiles button{border-top:3px solid var(--tone);position:relative}
.tiles button[aria-pressed=true]{border-color:var(--tone);box-shadow:0 0 0 1px var(--tone);background:#fff}
.tiles button.is-new{background:#f0fcfb;border-color:var(--tone)}
.tiles button b{font-variant-numeric:tabular-nums;color:var(--tone)}
.sim .picks button{font-size:13px;padding:5px 12px}
.sim .picks button[aria-pressed=true]{background:#163965;color:white;border-color:#163965}
#result{min-height:27px;line-height:1.75;font-size:13px}
#result .route{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
#result .route strong{font-size:15px;color:#0c3a64}
#result .route i{font-style:normal;color:#52708e}
#result .route span:last-child{color:#355977;font-size:12px;margin-left:auto}
.row.recent{background:#edfbf7;box-shadow:inset 3px 0 #12a98d}
@media(prefers-reduced-motion:no-preference){
button{transition:background-color .18s,border-color .18s,transform .18s}
button:hover{transform:translateY(-1px)}
@keyframes addRow{from{opacity:.5;transform:translateX(-7px)}to{opacity:1;transform:none}}
@keyframes countUp{0%{transform:scale(.95)}45%{transform:scale(1.22)}100%{transform:none}}
@keyframes routeIn{from{opacity:.32;transform:translateX(-5px)}to{opacity:1;transform:none}}
#result .route>*{animation:routeIn .24s ease-out both}
#result .route strong:nth-child(3){animation-delay:65ms}
#result .route strong:nth-child(5){animation-delay:130ms}
.row.recent{animation:addRow .31s ease-out}
.tiles button.is-new b{animation:countUp .4s ease-out}
}
@media(max-width:750px){
.sim .picks button{padding:6px 9px;font-size:12px}
#result .route{gap:5px}
#result .route strong{font-size:13px}
#result .route span:last-child{width:100%;line-height:1.6}
.tiles button{padding:8px 7px;font-size:12px}
.tiles small{font-size:11px}
header p{font-size:12px}
header{margin-bottom:11px;gap:5px}
header h1{font-size:19px}
#reset{padding:6px 10px;font-size:12px}
.sim .picks b{font-size:13px}
}
.tiles:has(button[aria-pressed=true]) button.is-new[aria-pressed=false]{background:white;border-color:#d1def4;border-top-color:var(--tone)}
@media(max-width:370px){.sim .picks{display:grid;grid-template-columns:1fr 1fr}.sim .picks b{grid-column:1/-1}.sim .picks button{padding:6px 4px}}
  </style>
  <header><div><h1>工单分流看板</h1><p id="mode"></p></div><button id="reset">恢复示例</button></header>
  <section class="sim"><div class="picks"><b>试一张工单</b></div><form><input aria-label="工单标题" maxlength="180" placeholder="输入工单标题" autocomplete="off"><button class="primary">立即分流</button></form>
  <div id="result" role="status">按优先级匹配关键词，无法识别的工单交给人工处理。</div></section>
  <div class="tiles"></div>
  <section class="box"><div class="bar"><h2>工单明细 <span id="count"></span></h2><div class="tools">
  <select aria-label="优先级"><option value="">全部优先级</option><option>P1</option><option>P2</option><option>P3</option></select>
  <select aria-label="目标队列"><option value="">全部队列</option></select><button id="clear">清除筛选</button></div></div>
  <div class="row head"><span>标题 / 编号</span><span>优先级</span><span>目标队列</span><span>响应时限</span><span>分流依据</span></div><div id="list"></div></section>`;
  const $=s=>root.querySelector(s), [level,queue]=root.querySelectorAll('select');
  const output=$('#result'), input=$('input'), groups=[...rules,fallback];
  let rows=[], busy=false;
  function el(tag,text,cls=''){const n=document.createElement(tag);n.textContent=text;n.className=cls;return n}
  function tell(text,bad=false){output.textContent=text;output.className=bad?'bad':''}
  $('#mode').textContent=live?'本地服务 · 试算保存在服务内存，重启后重置':'r6 模拟工单 · 试算仅在此窗口有效';
  $('#reset').hidden=live;
  const cards=groups.map((r,i)=>{
    queue.add(new Option(r.queue,r.queue));
    const card=el('button','');
    card.style.setProperty('--tone',['#b5334d','#aa630b','#06796b','#6a4caf'][i]);
    card.append(el('span',['P1 紧急故障','P2 服务降级','P3 常规咨询','人工待分流'][i]),el('small',r.sla_min+' 分钟内响应'),el('b','0'));
    card.onclick=()=>{level.value='';queue.value=queue.value===r.queue?'':r.queue;render()};
    $('.tiles').append(card);return card;
  });
  function clear(){level.value='';queue.value=''}
  function mark(t){
    cards.forEach((c,i)=>{
      c.classList.remove('is-new');
      if(t&&groups[i].queue===t.queue){void c.offsetWidth;c.classList.add('is-new')}
    });
    root.querySelectorAll('.picks button').forEach(b=>b.setAttribute('aria-pressed',String(b.textContent===t?.title)));
    if(!t)return;
    $('#list .row')?.classList.add('recent');
    const line=el('div','','route');
    line.append(el('strong',t.priority),el('i','→'),el('strong',t.queue),el('i','→'),el('strong',t.sla_min+' 分钟内响应'),el('span',t.reason));
    output.className='';output.replaceChildren(line);
  }
  function render(){
    const filtered=rows.filter(r=>(!level.value||r.priority===level.value)&&(!queue.value||r.queue===queue.value));
    cards.forEach((c,i)=>{c.querySelector('b').textContent=rows.filter(r=>r.queue===groups[i].queue).length;c.setAttribute('aria-pressed',String(queue.value===groups[i].queue))});
    $('#count').textContent=' · '+filtered.length+' / '+rows.length;
    const list=$('#list');list.replaceChildren();
    if(!filtered.length)list.append(el('p','没有符合条件的工单，请调整筛选。','empty'));
    for(const t of filtered){
      const row=el('div','','row'),title=el('strong',t.title);
      title.append(el('small',t.id));
      row.append(title,el('span',t.priority,'tag '+(t.queue===fallback.queue?'manual':t.priority)),el('span',t.queue),el('span',t.sla_min+' 分钟'),el('span',t.reason,'why'));
      list.append(row);
    }
  }
  async function request(path,data){
    const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});
    if(!r.ok)throw Error('服务返回 '+r.status);
    return r.json();
  }
  async function reset(){
    try{
      rows=live?(await request('/api/tickets')).items:samples.map(t=>({...t,...decide(t.title)}));
      input.value='';clear();render();
      mark(null);tell('点选示例直接分流，或输入自己的标题。点击下方队列卡片筛选工单。');
    }catch{tell('未能加载工单，请检查 Flask 服务后刷新。',true)}
  }
  async function run(title){
    if(busy)return;
    if(!title){tell('请先输入工单标题。',true);input.focus();return}
    busy=true;$('.primary').disabled=true;
    try{
      const t=live?await request('/api/triage',{title}):{...decide(title),id:'TK-'+(1001+rows.length)};
      rows.unshift(t);clear();render();input.value='';
      mark(t);
    }catch{tell('分流失败，请检查本地服务后重试。',true)}
    finally{busy=false;$('.primary').disabled=false}
  }
  for(const title of ['系统不可用','查询超时','如何导出账单','门禁申请']){
    const btn=el('button',title);btn.onclick=()=>run(title);$('.picks').append(btn);
  }
  $('form').onsubmit=e=>{e.preventDefault();run(input.value.trim())};
  level.onchange=queue.onchange=render;$('#clear').onclick=()=>{clear();render()};$('#reset').onclick=reset;
  reset();
  if(preset>=0)root.querySelectorAll('.picks button')[preset]?.click();
}


{
 let dispose;
 function updateDesk(){
   if(rdActive && !dispose)dispose=mountReviewDesk();
   if(!rdActive && dispose){dispose();dispose=null;}
 }
 document.addEventListener('teamagent:ready',updateDesk);
 document.addEventListener('rd:leave',updateDesk);
 updateDesk();
}

window.rdDeskReady=true;