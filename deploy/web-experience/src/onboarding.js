const HELP=[
 ['从哪里开始','新建团队时选一个场景，写下目标、要求和截止时间，上传题目或资料，再写清每个人擅长什么。AI 会据此拆任务并分给合适的人，进入工作台就能看到结果。'],
 ['AI 分得不合适怎么办','点开任务直接改负责人，或点「重新安排」告诉 AI 怎么调。补充了新要求，可以在「要求与资料」里点「保存并重新分工」。'],
 ['队友还没来','先在「团队设置 → 成员与邀请」登记称呼和特长，AI 会给他们留好任务。把专属邀请发给本人，加入后直接接手。'],
 ['怎么交付和验收','在「我的待办」打开任务，填说明、传附件后提交。审核人逐条核对标准，通过或退回修改。'],
 ['要不要装软件','不用。网页和手机都能分工、讨论、传文件和验收。想让 AI 在你电脑上写代码、跑实验时，再打开「连接我的电脑」。'],
 ['AI 怎么收费','谁发起就用谁的额度。新用户有一份赠送额度，用完后在「我的 AI 额度」连接自己的 TokenPay。'],
];
function openHelp(){
 const d=document.createElement('dialog');d.className='usage-dialog help-dialog';d.setAttribute('aria-labelledby','helpTitle');
 d.innerHTML='<div class="dh"><h2 id="helpTitle">怎么开始用</h2><button class="btn ghost" type="button">关闭</button></div>'+HELP.map(([k,v],i)=>'<details'+(i?'':' open')+'><summary>'+k+'</summary><p>'+v+'</p></details>').join('')+'<p class="sub"><a href="/connect" target="_blank" rel="noopener">连接电脑和其他 AI 工具</a></p>';
 d.querySelector('button').onclick=()=>d.close();d.addEventListener('close',()=>d.remove());document.body.append(d);d.showModal();
}
(()=>{
'use strict';
const id=s=>document.getElementById(s),login=id('login'),app=id('app'),form=id('accountForm');
const isReview=new URLSearchParams(location.search).get('entry')==='review';
const el=(tag,c,t)=>{let a=document.createElement(tag);a.className=c;a.textContent=t;return a};
const btn=(c,t)=>{const b=el('button',c,t);b.type='button';return b};
const guide=(t='新手指南')=>{const b=btn('u18-help',t);b.onclick=()=>openHelp();return b};
if(!isReview){
 login.classList.add('u18-login');
 const tabs=login.querySelector('.auth-tabs'),err=id('loginerr'),submit=id('accountSubmit'),
 user=id('accountUser'),pass=id('accountPass'),mail=id('accountEmail'),name=id('accountName'),code=id('accountEmailCode'),pic=id('captchaImg');
 tabs.querySelector('[data-auth=token]').textContent='成员登录码';
 id('tok').placeholder='粘贴管理员提供的登录码';
 const original=login.querySelector('a[href="/manual"]');
 if(original)original.replaceWith(guide());
 const shortcuts=el('div','u18-links','');
 shortcuts.innerHTML='<a href="/#join">受邀加入团队</a><a href="/#demo">免注册体验</a>';
 login.querySelector('.legal-links').before(shortcuts);
 const next=btn('btn wide u18-next','下一步 · 安全验证 →'),back=btn('btn ghost u18-back','← 修改资料');
 const progress=el('div','u18-steps','');
 progress.innerHTML='<b>1　账号资料</b><b>2　安全验证</b>';
 const hint=el('p','u18-hint','');
 hint.setAttribute('role','status');hint.hidden=true;
 tabs.after(progress);
 submit.before(next);submit.after(back);id('registerEmail').after(hint);
 pic.setAttribute('role','button');pic.tabIndex=0;
 pic.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();pic.click()}};
 const send=id('sendEmailCode');
 code.autocomplete='one-time-code';
 const errors=new Map();
 for(const input of [user,name,pass,mail,code]){
  const msg=el('div','u18-field-error','');msg.hidden=true;msg.id=input.id+'Hint';input.setAttribute('aria-describedby',msg.id);
  (input.closest('.row')||input).after(msg);errors.set(input,msg);
  input.addEventListener('blur',()=>{if(AUTH_MODE==='signup'&&input.value)check(input)});
  input.addEventListener('input',()=>{if(!errors.get(input).hidden)check(input)});
 }
 function check(input,clear=false){
  const val=input.value.trim();
  const msg=clear?'':input===user?(/^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,39}$/.test(val)?'':'使用 3–40 位字母、数字、点、下划线或连字符，以字母或数字开头。'):
  input===name?(val?'':'请填写团队成员看到的昵称。'):input===pass?([...input.value].length>=10?'':'密码至少需要 10 个字符。'):
  input===mail?(val&&input.validity.valid&&/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(val)?'':'请输入有效的邮箱地址。'):(/^\d{6}$/.test(val)?'':'请输入邮件中的 6 位数字。');
  const box=errors.get(input);box.hidden=!msg;box.textContent=msg;
  if(msg)input.setAttribute('aria-invalid','true');else input.removeAttribute('aria-invalid');
  return !msg;
 }
 let phase=1,previous='',sentTo='';
 function sync(){
  const mode=AUTH_MODE,signup=mode==='signup',recover=!id('forgotForm').hidden;
  if(previous!==mode){phase=1;previous=mode;for(const a of errors.keys())check(a,true)}
  const details=signup&&phase===1,proof=signup&&!details;
  login.dataset.phase=details?'first':proof?'second':mode;
  login.querySelector('h1').textContent=recover?'找回密码':signup?'创建账号':mode==='token'?'用登录码进入团队':'登录 TeamAgent';
  login.querySelector('.login-copy').textContent=recover?'使用绑定的邮箱重新设置密码。':signup?(pendingInvite?'验证完成后继续加入受邀团队。':'注册后可选择项目模板，邀请同事一起协作。'):mode==='token'?'请使用管理员提供的成员登录码。请勿向他人转发。':'查看待办、讨论项目、验收团队成果。';
  progress.hidden=!signup;next.hidden=!details;back.hidden=!proof;submit.hidden=details;
  for(const b of tabs.querySelectorAll('[data-auth]'))b.setAttribute('aria-pressed',String(b.dataset.auth===mode));
  for(const [a,m] of errors)if(!m.hidden)check(a,!signup||(proof?[user,name,pass].includes(a):[mail,code].includes(a)));
  const v=EMAIL_VERIFY_ENABLED!==false;
  hint.hidden=!proof;
  if(proof)hint.textContent=!v?'看不清图形验证码时可点击换一张。':sentTo&&sentTo===mail.value.trim()?'请查收邮件并输入 6 位数字。重新发送时才需要填写新图形验证码。':'填写图形验证码和邮箱，再点击「发送验证码」。';
  const scene=wlScene();
  if(signup&&scene&&!pendingInvite)login.querySelector('.login-copy').textContent='注册后将推荐「'+KO_SCENES[scene].label+'」场景。示例草稿不会上传。';
  if(signup){user.placeholder='3–40 位，以字母或数字开头';name.placeholder='团队里显示的名字';}
 }
 function first(){
  const invalid=[user,name,pass].filter(a=>!check(a));
  if(invalid.length){invalid[0].focus();return false}
  return true;
 }
 next.onclick=()=>{if(!first())return;phase=2;err.textContent='';sync();id('captchaInput').focus()};
 back.onclick=()=>{phase=1;err.textContent='';sync();user.focus()};
 form.addEventListener('submit',e=>{
  if(AUTH_MODE!=='signup')return;
  if(phase===1){e.preventDefault();e.stopImmediatePropagation();next.click();return}
  if(!first()){e.preventDefault();e.stopImmediatePropagation();phase=1;sync();first();user.focus();return}
  if(EMAIL_VERIFY_ENABLED!==false){
   const invalid=[mail,code].filter(a=>!check(a));
   if(invalid.length){e.preventDefault();e.stopImmediatePropagation();invalid[0].focus()}
  }
 },true);
 send.addEventListener('click',e=>{if(!check(mail)){e.preventDefault();e.stopImmediatePropagation();mail.focus()}},true);
 mail.addEventListener('input',sync);
 new MutationObserver(()=>{if(AUTH_MODE==='signup'&&phase===2&&err.classList.contains('ok')&&err.textContent.includes('验证码已发送')){sentTo=mail.value.trim();sync();code.focus()}}).observe(err,{childList:true});
 const observer=new MutationObserver(sync);
 for(const t of tabs.children)observer.observe(t,{attributes:true,attributeFilter:['class']});
 for(const n of [id('forgotForm'),id('registerEmail')])observer.observe(n,{attributes:true,attributeFilter:['hidden']});
 if(new URLSearchParams(location.search).get('entry')==='member'&&!pendingInvite&&!TOKEN){
  tabs.querySelector('[data-auth=token]').click();
  const parentTab=window.opener;
  if(parentTab&&new URLSearchParams(location.search).get('handoff')==='1'){
   const receive=ev=>{
    if(ev.source!==parentTab||ev.origin!==location.origin||!/^tm_[a-f0-9]{32}_[a-f0-9]{32}$/.test(ev.data?.memberCode))return;
    removeEventListener('message',receive);
    if(!id('tok').value&&!TOKEN&&AUTH_MODE==='token'){id('tok').value=ev.data.memberCode;id('go').focus()}
    window.opener=null;
   };
   addEventListener('message',receive);
   parentTab.postMessage('ta-member-ready',location.origin);
   setTimeout(()=>removeEventListener('message',receive),20000);
   history.replaceState(null,'','/app?entry=member');
  }
 }
 if(login.hasAttribute('data-early-signup')) {
   document.addEventListener('DOMContentLoaded',sync,{once:true});
 }else sync();
 login.dataset.authReady='1';
}
function desk(){
 const eligible=!!(ME&&O&&!rdActive&&!app.hidden);
 app.classList.toggle('u18-desk',eligible);
 if(!eligible)return;
 const strip=id('status-strip'),kind=typeof PROJECT_KIND==='string'?PROJECT_KIND:'';
 if(!strip)return;
 const blocked=id('ssBlockedItem')?.querySelector('.ss-label');
 if(blocked)blocked.textContent=kind==='general'?'等待处理':'阻塞';
 let row=id('u18-tools');
 if(!row){
  row=el('div','u18-tools','');row.id='u18-tools';
  const tour=btn('u18-tour','新手引导');tour.onclick=()=>id('tourStart').click();
  const find=btn('u18-tour','搜索');find.id='ta-find';find.title='搜索任务、已加载资料和常用入口 (Ctrl / ⌘ + K)';
  find.onclick=()=>document.dispatchEvent(new Event('ta:finder'));
  row.append(tour,find,guide('使用帮助'));strip.append(row);
 }
 const refresh=()=>{row.querySelector('button').textContent=typeof TOUR!=='undefined'&&TOUR.resume()>0?'继续引导':'新手引导'};
 refresh();
 if(!row.dataset.bind){row.dataset.bind='1';document.addEventListener('tour:checkpoint',refresh)}
}
document.addEventListener('teamagent:ready',()=>queueMicrotask(desk));
document.addEventListener('rd:leave',()=>app.classList.remove('u18-desk'));
const welcome=id('welcome');
function intro(){
 if(!welcome||welcome.hidden||welcome.querySelector('.u18-help'))return;
 const lead=welcome.querySelector('.wl-lead');
 if(lead){
  lead.textContent=pendingInvite?'核对团队与邀请信息后，再确认加入。':'写下要做的事，AI 来拆任务和分工。收到邀请的话，直接加入即可。';
  lead.after(guide('第一次使用？看看怎么开始'));
 }
}
if(welcome)new MutationObserver(intro).observe(welcome,{attributes:true,attributeFilter:['hidden'],childList:true});
intro();desk();
})();

// Workspace finder. Read only data already available to this signed-in project.
(()=>{
 const by=id=>document.getElementById(id);
 const root=by('app');
 const allowed=()=>!!(TOKEN&&ME&&O&&!rdActive&&!root.hidden&&root.classList.contains('u18-desk'));
 const key=()=>JSON.stringify([ME?.team_id,ME?.id,PROJECT_ID]);
 const recent=new Map();
 let scope='';
 const box=document.createElement('dialog');
 box.id='ta-finder';box.setAttribute('aria-labelledby','finder-title');
 box.innerHTML='<header><b id="finder-title">项目搜索</b><button type="button">关闭</button></header><input type="search" autocomplete="off" aria-label="搜索当前项目" placeholder="任务、已加载的资料或功能"><p aria-live="polite"></p><section></section>';
 document.body.append(box);
 const input=box.querySelector('input'),out=box.querySelector('section'),note=box.querySelector('p');
 box.querySelector('button').onclick=()=>box.close();
 function show(){
   if(!allowed()||scope!==key()){box.close();return}
   const q=input.value.trim().toLowerCase();
   const all=unifiedTasks(O).live;
   const labels={todo:'待处理',review:'待审核',blocked:'阻塞',doing:'进行中',done:'已完成'};
   const now=Date.now()/1000;
   const rows=all.map(t=>({
    title:t.title,tag:t.kind+':'+t.id,
    info:[t.review?'待我审核':t.mine?'我的任务':'团队任务', t.review?'':t.label||labels[t.status]||'',
      t.due>0&&t.due<now&&t.status!=='done'?'已逾期':''].filter(Boolean).join(' · '),
    priority:t.review||(t.mine&&t.status!=='done'),
    run:()=>t.kind==='agent'?openHubTask(t.id):humanViews.detail(t.id).catch(e=>toast(e.message,'bad'))
   }));
   for(const row of root.querySelectorAll('.hx-lib tbody tr')){
     const preview=row.querySelector('[data-lib=preview]'),name=row.querySelector('.hx-name');
     if(name&&preview)rows.push({title:name.textContent,tag:'file:'+preview.dataset.id,info:'资料 · 预览',run:()=>preview.click()});
   }
   const tools=[
    ['我的待办',()=>root.querySelector('[data-workspace-todo]')?.click()],
    ['资料库',()=>hubTab('library')],['团队对话',()=>workspaceSection('conversation',false)],
    ['成员日程',()=>hubTab('schedule')],['通知中心',()=>openNotifyDrawer(true)],
    ['费用与用量',()=>hubTab('usage')],['新手引导',()=>by('tourStart').click()]
   ].map(([title,run])=>({title,run,info:'快捷入口',tag:'tool:'+title}));
   const list=[...tools,...rows],last=recent.get(scope)||[];
   const matched=q?list.filter(t=>(t.title+' '+t.info).toLowerCase().includes(q)):
     [...last.map(id=>list.find(t=>t.tag===id)).filter(Boolean),...rows.filter(t=>t.priority).slice(0,4),...tools];
   const results=[...new Set(matched)];
   note.textContent=q?(results.length?'找到 '+results.length+' 项'+(results.length>50?'，仅显示前 50 项':''):'没有匹配结果，换个关键词试试。'):'优先显示最近打开的内容、待办与常用入口';
   out.replaceChildren();
   for(const t of results.slice(0,50)){
    const b=document.createElement('button'),label=document.createElement('span'),meta=document.createElement('small');
    b.type='button';label.textContent=t.title;meta.textContent=t.info;
    b.append(label,meta);b.onclick=()=>{
      box.close();if(!allowed()||scope!==key())return;
      recent.set(scope,[t.tag,...last.filter(x=>x!==t.tag)].slice(0,3));
      t.run();
    };out.append(b);
   }
   out.scrollTop=0;
 }
 function open(){
   if(!allowed()||document.querySelector('dialog[open],.tour'))return;
   scope=key();input.value='';show();box.showModal();input.focus();
 }
 document.addEventListener('ta:finder',open);
 document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&!e.altKey&&e.key.toLowerCase()==='k'&&allowed()){
   if(!box.open&&document.querySelector('dialog[open],.tour'))return;
   e.preventDefault();if(box.open)box.close();else open();
  }
 });
 box.onclose=()=>{if(!box.open){out.replaceChildren();input.value=''}};
 box.onkeydown=e=>{
  if(e.isComposing)return;
  if(e.key==='Escape'){e.preventDefault();box.close();return}
  const rows=[...out.children],i=rows.indexOf(e.target);
  if(e.key==='Enter'&&e.target===input){e.preventDefault();rows[0]?.click()}
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
    e.preventDefault();(rows[i+(e.key==='ArrowUp'?-1:1)]||input).focus();
  }
 };
 input.oninput=show;
 new MutationObserver(()=>{if(!allowed()){box.close();recent.clear()}}).observe(root,{attributes:true,attributeFilter:['hidden']});
 document.addEventListener('teamagent:ready',()=>{if(box.open&&(!allowed()||scope!==key()))box.close()});
 const bar=document.createElement('div');bar.id='ta-offline';bar.setAttribute('role','status');bar.hidden=true;
 bar.textContent='网络已断开，请保留当前页面。连接恢复后再提交。';document.body.append(bar);
 function network(){bar.hidden=navigator.onLine}
 window.addEventListener('offline',network);
 window.addEventListener('online',()=>{network();if(allowed())refresh(true).catch(()=>toast('连接暂未恢复，请稍后刷新','bad'))});
 network();
})();
