'use strict';
let workspace='team',teamData=null,teamLoading=false,teamError='',codePath='',codeText='',codeRequest=0;
let teamJumpLatest=true,chatSending=false,teamLoadId=0;
let taskDisplay='list',activityDisplay='team';
const timeText=ts=>ts?new Date(ts*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'—';
/* 第 07 步任务行瘦身（与网页一致）：标题、1 个状态标签（原因在悬停提示）、负责人、进度。确认分工 / 经验指导 / 任务重配在任务详情中，权限不变 */
function teamTask(t,compact=false){const o=teamData.overview,m=o.members.find(m=>m.id===t.assignee);const cs=t.confirm_state||'auto';const tip=[t.execution_wait,t.status==='blocked'?t.last_note:'',t.assign_reason?'分工依据：'+t.assign_reason:'',t.owner_guidance?'经验指导：'+t.owner_guidance:''].filter(Boolean).join('\n');const tag=cs==='pending'&&t.status!=='done'?['warn','待负责人确认']:cs==='declined'&&t.status!=='done'?['bad','已退回改派']:null;return `<article class="team-task team-task-slim"><div class="child-top"><h3><button class="team-task-title" data-action="team-detail" data-id="${t.id}" data-task-focus="agent-${t.id}" data-task-action="open" title="${esc(t.title)}"><span class="quiet">#${t.id}</span> ${esc(t.title)}</button></h3>${tag?`<span class="badge ${tag[0]}"${tip?` title="${esc(tip)}"`:''}>${tag[1]}</span>`:`<span${tip?` title="${esc(tip)}"`:''}>${badge(t.execution_wait&&t.status==='todo'?'pending':t.status,t.execution_wait&&t.status==='todo'?'等待中':'')}</span>`}<span class="quiet team-task-owner">${esc(m?.name||'未分配')}</span></div><div class="child-bottom">${progress(t.progress)}</div></article>`;}
function teamActivity(){return `<section class="panel team-activity"><div class="panel-head"><h2>团队动态</h2><span class="quiet">最近 80 条</span></div><div class="scroll-region" id="activity-scroll">${(teamData.events?.events||[]).map(e=>`<article class="activity-entry"><div class="meta">${timeText(e.ts)} · ${esc(e.member||'系统')}</div><p>${esc(e.msg)}</p></article>`).join('')||empty('pulse','暂无动态','团队任务的进展会出现在这里。')}</div></section>`;}
/* 团队对话消息：Markdown 渲染（chat_markdown.js，与网页共用），成员 Agent 的回答以“某某 的 Agent”身份显示 */
function teamMessage(m){const agent=m.kind==='agent'||!!m.as_agent,ai=m.kind==='ai',who=ai?'云端 AI':agent?`${m.member||'成员'} 的 Agent`:m.member||'成员',tag=m.kind==='ask'?' · 问云端 AI':m.kind==='ask_agent'?` · 问 ${m.target_name||'成员'} 的 Agent`:'';const iv=issueViews();if(iv&&m.kind==='issue')return `<article class="message issue ${agent?'from-agent':''}"><h3><span>${esc(who)} · 提问题</span><span>${timeText(m.ts)}</span></h3>${iv.card(m.issue)}</article>`;if(iv&&m.kind==='issue_ev')return `<article class="message issue-ev ${agent?'from-agent':''}"><h3><span>${esc(who)}</span><span>${timeText(m.ts)}</span></h3>${iv.evLine(m)}</article>`;return `<article class="message ${ai||agent?'from-agent':''}"><h3><span>${esc(who)}${esc(tag)}</span><span>${timeText(m.ts)}<details class="msg-menu"><summary aria-label="消息操作" title="消息操作">⋯</summary><div class="msg-menu-items"><button type="button" class="ix-from" data-ix="from-msg" data-id="${m.id}" title="指定接收方，对方回复并由你确认后关闭">创建需回复的问题</button><button type="button" data-msg-task="${m.id}" title="指定负责人和验收条件，提交成果后审核">创建需验收的任务</button></div></details></span></h3>${chatMarkdown(m.text||'',{members:teamData.overview.members.map(x=>x.name)})}</article>`}
function teamChat(){return `<section class="panel workspace-anchor" id="studio-conversation"><div class="panel-head"><h2>团队对话</h2><span class="quiet">${teamData.chat?.thinking?'云端 AI 正在处理…':'同步团队消息'}</span><button type="button" class="button ghost ix-entry" id="issue-list" data-ix="list" ${teamData.offline?'disabled':''} title="查看我收到的、我提出的和未解决的问题">问题${issueBadge()}</button></div><div class="scroll-region team-messages" id="chat-scroll">${(teamData.chat?.messages||[]).map(teamMessage).join('')||empty('exchange','开始团队对话','讨论项目，或请云端 AI 协助。')}</div><form id="team-chat-form" class="team-composer" data-chat-project="${esc(state.settings.team_context+':'+teamData.project_id)}"><label class="field"><span class="sr-only">团队消息</span><textarea name="text" aria-label="团队消息" maxlength="4000" required placeholder="写给团队，支持 Markdown；@云端AI 或 @成员名的Agent 提问。Enter 发送，Shift+Enter 换行"></textarea></label><div class="composer-actions"><label class="ask-target">提问对象 <select name="ask" aria-label="提问对象"><option value="">发给团队</option><option value="ai">问云端 AI</option>${teamData.overview.members.map(m=>`<option value="${m.id}">问 ${esc(m.name)} 的 Agent</option>`).join('')}</select></label><button type="button" class="button ghost" data-ix="ask" ${teamData.offline?'disabled':''} title="向成员或成员的 Agent 提一个问题，跟进到解决">提问题</button><button class="button primary" type="submit" ${teamData.offline?'disabled':''}>发送 ${icon('arrow')}</button></div></form></section>`;}
function teamTimeline(){const o=teamData.overview;return `<section class="panel team-timeline"><div class="panel-head"><h2>时间轴</h2><span class="quiet">任务顺序 · 预计分钟</span></div><div class="scroll-region timeline-scroll" id="timeline-scroll">${o.members.map((m,i)=>`<div class="sprint-lane"><div class="lane-label"><b>${esc(m.name)}</b><span>${m.device_online?'设备在线':'设备离线'} · ${m.online?'当前项目可接单':'当前项目不可接单'}</span></div><div class="sprint-track lane-${i%4}">${o.tasks.filter(t=>t.assignee===m.id).map(t=>`<button class="sprint-task ${esc(t.status)}" data-action="team-detail" data-id="${t.id}"><span>#${t.id} ${esc(t.title)}</span><small>${t.est_min||0}m · ${t.progress}%</small></button>`).join('')||'<span class="quiet">暂无分配任务</span>'}</div></div>`).join('')||empty('clock','暂无团队成员','连接团队后显示成员任务。')}</div></section>`;}
function teamHumanTask(t){
  const canAi=(t.assignee===teamData.me?.id||teamData.me?.role==='admin')&&['todo','rework'].includes(t.status);
  const canSub=t.assignee===teamData.me?.id&&['todo','doing','rework'].includes(t.status);
  return `<article class="team-task team-task-slim"><div class="child-top"><h3><button class="team-task-title" data-task-detail="human:${t.id}" title="${esc(t.title)}">${esc(t.title)}</button></h3><span class="badge">人完成</span><span class="badge">${esc(t.status_label||t.status)}</span><span class="quiet team-task-owner">${esc(t.assignee_name||'未分配')}</span>${canAi?`<button type="button" class="button ghost btn-compact" data-studio-webai="${t.id}" ${teamData.offline?'disabled':''}>让 AI 做</button>`:''}${canSub?`<button type="button" class="button ghost btn-compact" data-task-detail="human:${t.id}">提交成果</button>`:''}</div></article>`;
}
function _humanBoardStatus(s){
  if(s==='submitted')return 'review';
  if(s==='rework')return 'doing';
  if(['approved','accepted','done'].includes(s))return 'done';
  return ['todo','doing','blocked','review','done'].includes(s)?s:'todo';
}
function teamBoard(){
  const o=teamData.overview;
  const humans=(teamData.humans?.tasks||[]).filter(t=>t.status!=='cancelled');
  return `<div class="status-board">${['todo','doing','blocked','review','done'].map(s=>{
    const aItems=o.tasks.filter(t=>t.status===s);
    const hItems=humans.filter(t=>_humanBoardStatus(t.status)===s);
    const count=aItems.length+hItems.length;
    const cards=aItems.map(t=>teamTask(t,true)).join('')+hItems.map(t=>teamHumanTask(t)).join('');
    return `<section class="panel board-column"><div class="panel-head"><h2>${esc(statuses[s]||s)} <span>${count}</span></h2></div><div class="scroll-region" id="board-${s}">${cards||'<p class="board-empty">暂无任务</p>'}</div></section>`;
  }).join('')}</div>`;
}
function teamCode(){return `<section class="panel code-workspace"><div class="code-files scroll-region" id="files-scroll"><div class="panel-head"><h2>文件</h2><span class="quiet">rev ${teamData.repo?.rev??'—'}</span></div>${(teamData.repo?.files||[]).map(f=>`<button class="file-item ${codePath===f.path?'selected':''}" data-action="team-file" data-path="${esc(f.path)}">${icon('projects')}<span>${esc(f.path)}</span></button>`).join('')||'<p class="board-empty">仓库暂无文件</p>'}</div><div class="code-preview"><div class="panel-head"><h2 title="${esc(codePath)}">${esc(codePath.split('/').pop()||'选择文件')}</h2></div><pre class="scroll-region" id="code-scroll" tabindex="0"><code>${renderSource(codePath,codeText||'从左侧选择文件查看内容。')}</code></pre></div></section>`;}
function teamAccountButton(){
 const settings=state?.settings||{};
 const account=button('team-account',settings.account_session?'我的团队':settings.token_saved?'切换登录':'登录团队',!settings.token_saved);
 const logout=settings.account_session||settings.token_saved
   ? button('team-logout',settings.account_session?'退出账号':'退出当前团队')
   : '';
 return account+logout;
}
function openTeamLogout(){
 const account=state.settings.account_session;
 const team=state.agents.find(a=>a.scope==='team'&&a.alive);
 const label=account?'退出账号':'退出当前团队';
 const info=team?'本机团队 Agent 将先停止并保存进度。':'';
 modal(label,`<p>退出后需要重新登录才能访问团队。个人项目和本地工作文件会保留。</p>
   ${info?`<p>${info}</p>`:''}
   <p role="alert" class="studio-auth-error" id="team-logout-error"></p>
   <div class="form-actions"><button type="button" class="button primary" id="team-logout-confirm">${label}</button></div>`);
 const submit=$('#team-logout-confirm');
 submit.onclick=async()=>{
   submit.disabled=true;
   try{
     await api('account/logout',{});
     location.reload();
   }catch(e){
     $('#team-logout-error').textContent=e.message;
     submit.disabled=false;
   }
 };
 submit.focus();
}
let accountPageRequest=0, accountPageTrigger=null, reminderStage, reminderRequest=Promise.resolve();
function showAccountPage(visible){
 const page=$('#studio-auth');
 if(visible&&page.hidden)accountPageTrigger=document.activeElement;
 page.hidden=!visible;
 document.body.classList.toggle('studio-auth-open',visible);
 if(reminderStage!==visible){
   reminderStage=visible;
   reminderRequest=reminderRequest.then(()=>api('reminder/auth',{open:visible})).catch(()=>{});
 }
}
function renderAccountPage(title,copy,body,options=''){
 const page=$('#studio-auth');
 const mark=page.querySelector('.studio-auth-mark');
 if(!mark.getAttribute('src'))mark.src=$('.topbar .app-symbol').src;
 $('#studio-auth-title').textContent=title;
 $('#studio-auth-copy').textContent=copy;
 $('#studio-auth-copy').hidden=!copy;
 $('#studio-auth-body').innerHTML=body;
 const footer=$('#studio-auth-options');
 footer.innerHTML=options;
 footer.hidden=!options;
 const back=$('#studio-auth-back');
 const canReturnToTeam=Boolean(teamData);
 back.textContent=canReturnToTeam?'返回工作台':'使用个人工作区';
 back.onclick=async()=>{
   accountPageRequest++;
   showAccountPage(false);
   $('#studio-auth-body').replaceChildren();
   footer.replaceChildren();
   if(!canReturnToTeam){
     $('#workspace-scope').value='personal';
     await teamAction('workspace',{dataset:{workspace:'personal'}});
   }else if(accountPageTrigger?.isConnected){
     accountPageTrigger.focus({preventScroll:true});
   }else{
     $('#main').focus({preventScroll:true});
   }
 };
 showAccountPage(true);
 return $('#studio-auth-body');
}
const legalLinks=()=>'<button type="button" class="studio-auth-link" data-legal="terms">用户协议</button> · <button type="button" class="studio-auth-link" data-legal="privacy">隐私政策</button>';
function bindLegalLinks(host,site){
 for(const b of host.querySelectorAll('[data-legal]'))b.onclick=()=>api('open-url',{url:String(site()||'https://www.teamagents.top').replace(/\/+$/,'')+'/'+b.dataset.legal}).catch(e=>notify(e.message,true));
}
function showAccountTeams(teams,account,legal={}){
 const current=state.settings.account_team;
 const choices=teams.map(t=>`<button type="button" class="studio-auth-team" data-team-choice="${esc(t.id)}" ${t.id===current?'disabled':''}>
   <strong>${esc(t.name)}</strong><span>${t.owner?'所有者':t.role==='admin'?'管理员':'成员'} · ${t.id===current?'当前团队':'进入团队'}</span></button>`).join('');
 const host=renderAccountPage('选择团队',`${account.name} · ${account.username}`,`
   <div class="studio-auth-teams">${choices||'<p class="studio-auth-muted">你还没有团队。</p>'}</div>
   <details class="studio-auth-details" ${teams.length?'':'open'}><summary>创建或加入团队</summary>
     <form data-account-team="create" class="studio-auth-form"><label for="studio-team-name">团队名称</label>
       <input id="studio-team-name" name="name" maxlength="80" required>
       <label for="studio-team-kind">项目类型</label>
       <select id="studio-team-kind" name="kind"><option value="general">通用项目（方案/活动/调研）</option><option value="dev">研发项目（网站/App/工具）</option><option value="research">科研 · 论文项目</option></select>
       <p class="studio-auth-muted">新用户有一份赠送额度，创建后即可直接使用 AI；每位成员各用自己的额度。</p>
       <button type="submit" class="studio-auth-submit">创建并进入</button></form>
     <form data-account-team="join" class="studio-auth-form"><label for="studio-team-invite">邀请链接或邀请码</label>
       <input id="studio-team-invite" name="code" required>
       <button type="submit" class="studio-auth-submit">加入团队</button></form></details>
   ${legal.needs_consent?`<div class="studio-auth-legal" role="status"><p>用户协议和隐私政策已更新（版本 ${esc(legal.version)}），请阅读后确认。确认前仍可继续使用。</p><button type="button" class="studio-auth-submit" data-legal-agree="${esc(legal.version)}">我已阅读并同意</button></div>`:''}
   <p class="studio-auth-error" role="alert"></p>
   <p class="studio-auth-muted">${legalLinks()}</p>
   <div class="studio-auth-actions">${current?'<button type="button" class="studio-auth-link" data-account-exit="leave">退出当前团队</button>':''}
     <button type="button" class="studio-auth-link" data-account-exit="logout">退出账号</button></div>`);
 const submit=async (btn,operation,body={})=>{
   const back=$('#studio-auth-back'), status=host.querySelector('.studio-auth-error');
   btn.disabled=back.disabled=true;
   status.textContent='';
   try{const r=await api('account/'+operation,body);if(operation==='create'&&r.model_account==='pending')localStorage.setItem(STUDIO_TEAM_SETUP,r.team_id);location.reload();}
   catch(err){status.textContent=err.message;btn.disabled=back.disabled=false;}
 };
 bindLegalLinks(host,()=>state.settings.hub);
 host.querySelector('[data-legal-agree]')?.addEventListener('click',async e=>{
   const b=e.currentTarget;b.disabled=true;
   try{await api('account/consent',{version:b.dataset.legalAgree});b.closest('.studio-auth-legal').remove();notify('已确认最新的用户协议和隐私政策');}
   catch(err){host.querySelector('.studio-auth-error').textContent=err.message;b.disabled=false;}
 });
 for(const btn of host.querySelectorAll('[data-team-choice]')){
   btn.onclick=()=>submit(btn,'enter',{team_id:btn.dataset.teamChoice});
 }
 for(const btn of host.querySelectorAll('[data-account-exit]'))btn.onclick=()=>submit(btn,btn.dataset.accountExit);
 for(const form of host.querySelectorAll('[data-account-team]'))form.onsubmit=e=>{
   e.preventDefault();
   const values=Object.fromEntries(new FormData(form));
   if(values.code?.includes('#'))values.code=new URLSearchParams(values.code.split('#',2)[1]).get('invite')||'';
   submit(e.submitter,form.dataset.accountTeam,values);
 };
}
function showAccountLogin(mode, hub, error='', username='', siteOpen=false, needCaptcha=false){
 const register=mode==='register', tokenEntry=mode==='token';
 const modes=[['login','账号登录'],['register','注册账号'],['token','其他登录方式']];
 const host=renderAccountPage('让协作，持续进化。','连接团队、执行任务，积累下一次可用的经验。',`
   <div class="studio-auth-modes" role="group" aria-label="登录方式">${modes.map(([key,label])=>
   `<button type="button" data-account-mode="${key}" aria-pressed="${mode===key}">${label}</button>`).join('')}</div>
   <form id="account-login-form" class="studio-auth-form">
   ${tokenEntry?`<label for="studio-auth-token">登录码</label>
     <input id="studio-auth-token" name="token" type="password" autocomplete="off" placeholder="tm_..." required>`:
   `<label for="studio-auth-user">${register?'用户名':'账号或邮箱'}</label>
   <input id="studio-auth-user" name="username" autocomplete="username" minlength="3" maxlength="120" value="${esc(username)}" placeholder="${register?'3 位以上字母、数字或下划线':'账号或绑定的邮箱'}" required>
   <div id="studio-captcha-box" ${register||needCaptcha?'':'hidden'}>
     <label for="studio-auth-captcha">图形验证码</label>
     <div class="studio-auth-row"><input id="studio-auth-captcha" name="captcha" maxlength="5" autocomplete="off" placeholder="输入右侧字符"><button type="button" class="studio-captcha-img" id="studio-captcha-img" title="看不清？点击换一张" aria-label="图形验证码，点击换一张">加载中…</button></div>
   </div>
   ${register?`<div id="studio-email-box">
     <label for="studio-auth-email">邮箱</label>
     <input id="studio-auth-email" name="email" type="email" autocomplete="email" maxlength="200" placeholder="用于接收验证码与找回密码" required>
     <label for="studio-auth-email-code">邮箱验证码</label>
     <div class="studio-auth-row"><input id="studio-auth-email-code" name="email_code" inputmode="numeric" maxlength="6" placeholder="6 位数字" required><button type="button" class="button" id="studio-send-code">发送验证码</button></div>
   </div>
   <label for="studio-auth-name">昵称</label><input id="studio-auth-name" name="name" maxlength="40" autocomplete="nickname" required>`:''}
   <label for="studio-auth-password">密码</label>
   <div class="studio-auth-row"><input id="studio-auth-password" name="password" type="password" autocomplete="${register?'new-password':'current-password'}" ${register?'minlength="10" placeholder="至少 10 位"':''} maxlength="128" required><button type="button" class="button" id="studio-toggle-pass">显示</button></div>`}
   ${register?'<label class="studio-auth-agree"><input type="checkbox" name="agree" value="1" required> 我已阅读并同意《用户协议》和《隐私政策》</label>':''}
   <button type="submit" class="studio-auth-submit">${tokenEntry?'进入团队':register?'注册账号':'登录'}</button>
   ${!tokenEntry&&!register?'<button type="button" class="studio-auth-link" id="studio-forgot-link">忘记密码？去网页端重置</button>':''}
   <p class="studio-auth-error" role="alert">${esc(error)}</p>
   <p class="studio-auth-muted">${legalLinks()}</p></form>`,`
   <details class="studio-auth-details studio-auth-site" ${siteOpen?'open':''}><summary>更改团队站点</summary>
     <label for="studio-auth-hub">团队站点</label><input id="studio-auth-hub" name="hub" type="url" form="account-login-form" value="${esc(hub)}" required>
   </details>${state.settings.token_saved&&!state.settings.account_session?'<button type="button" class="studio-auth-link" data-action="team-logout">退出当前团队</button>':''}`);
 const form=host.querySelector('form'), site=$('#studio-auth-options .studio-auth-site');
 let captchaId='', emailRequired=true;
 const capBox=host.querySelector('#studio-captcha-box'), capImg=host.querySelector('#studio-captcha-img'), capInput=host.querySelector('#studio-auth-captcha');
 async function loadStudioCaptcha(){
   if(!capImg)return;
   try{
     const r=await api('account/captcha',{hub:form.elements.hub.value});
     captchaId=r.id||'';
     capImg.innerHTML=r.svg||'点击重试';
     if(capInput)capInput.value='';
     if(register&&typeof r.email_verify_policy==='boolean'){
       emailRequired=r.email_verify_policy;
       const eb=host.querySelector('#studio-email-box');
       if(eb){eb.hidden=!emailRequired;for(const inp of eb.querySelectorAll('input'))inp.required=emailRequired;}
     }
   }catch(_){capImg.textContent='点击重试';}
 }
 if(capImg){capImg.onclick=loadStudioCaptcha;if(register||needCaptcha)loadStudioCaptcha();}
 const togglePass=host.querySelector('#studio-toggle-pass');
 if(togglePass)togglePass.onclick=()=>{
   const inp=host.querySelector('#studio-auth-password'), show=inp.type==='password';
   inp.type=show?'text':'password'; togglePass.textContent=show?'隐藏':'显示';
 };
 const forgotBtn=host.querySelector('#studio-forgot-link');
 if(forgotBtn)forgotBtn.onclick=()=>api('open-url',{url:String(form.elements.hub.value||'https://www.teamagents.top').replace(/\/+$/,'')+'/app'}).catch(e=>notify(e.message,true));
 const sendCodeBtn=host.querySelector('#studio-send-code');
 if(sendCodeBtn)sendCodeBtn.onclick=async()=>{
   const status=form.querySelector('.studio-auth-error');
   const email=String(form.elements.email?.value||'').trim(), cap=String(capInput?.value||'').trim();
   if(!email){status.textContent='请先填写邮箱地址';form.elements.email?.focus();return;}
   if(!cap){status.textContent='请先输入图形验证码';capInput?.focus();return;}
   sendCodeBtn.disabled=true;status.textContent='';
   try{
     await api('account/register/code',{hub:form.elements.hub.value,email,captcha_id:captchaId,captcha:cap});
     notify('验证码已发送到邮箱，10 分钟内有效');
     let left=60;sendCodeBtn.textContent=`${left}s`;
     const timer=setInterval(()=>{left-=1;if(left<=0){clearInterval(timer);sendCodeBtn.disabled=false;sendCodeBtn.textContent='发送验证码';}else sendCodeBtn.textContent=`${left}s`;},1000);
   }catch(err){status.textContent=err.message;sendCodeBtn.disabled=false;}
   loadStudioCaptcha();
 };
 bindLegalLinks(host,()=>form.elements.hub.value);
 for(const btn of host.querySelectorAll('[data-account-mode]')){
   btn.onclick=()=>{
     const selected=btn.dataset.accountMode;
     if(selected===mode)return;
     const account=form.elements.username?.value??username;
     showAccountLogin(selected,form.elements.hub.value,'',account,site.open);
     host.querySelector(`[data-account-mode="${selected}"]`).focus({preventScroll:true});
   };
 }
 form.elements.hub.addEventListener('invalid',()=>{site.open=true;});
 form.onsubmit=async e=>{
   e.preventDefault();
   const submit=e.submitter,status=form.querySelector('.studio-auth-error'),back=$('#studio-auth-back');
   const tabs=[...host.querySelectorAll('[data-account-mode]')];
   submit.disabled=back.disabled=true;status.textContent='';
   tabs.forEach(btn=>btn.disabled=true);
   try{
     const payload=Object.fromEntries(new FormData(form));
     if(captchaId)payload.captcha_id=captchaId;
     await api('account/'+mode,payload);location.reload();
   }catch(err){
     status.textContent=err.message;
     if(String(err.message||'').includes('图形验证码')&&capBox){capBox.hidden=false;loadStudioCaptcha();}
     else if(capBox&&!capBox.hidden)loadStudioCaptcha();
     submit.disabled=back.disabled=false;tabs.forEach(btn=>btn.disabled=false);
   }
 };
}
async function openTeamAccount(error=''){
 const request=++accountPageRequest, hub=state.settings.hub||'https://www.teamagents.top';
 if(state.settings.account_session){
   renderAccountPage('选择团队','','<p role="status" class="studio-auth-muted">正在读取团队…</p>');
   try{
     const r=await api('account/teams',{});
     if(request===accountPageRequest)showAccountTeams(r.teams,r.account,r.legal);
     return;
   }catch(e){
     await refresh();
     if(request===accountPageRequest)showAccountLogin('login',hub,state.settings.account_session?e.message:error);
     return;
   }
 }
 showAccountLogin('login',hub,error);
}
/* 第 13 段：首次启动三步引导——登录 → 选团队和项目 → 开始接单；每步只有一个主按钮，团队目录自动生成，可在设置里改。 */
function firstRunSteps(){const signed=!!(state.settings.token_saved||state.settings.account),err=state.settings.workspace_error||teamError,step=teamLoading?2:signed?2:1;
const row=(n,title,text,action)=>`<li class="first-step${n<step?' done':n===step?' on':''}" data-first-step="${n}"><b>${n<step?'✓':n}</b><div><h3>${title}</h3><p class="quiet">${text}</p>${n===step?action:''}</div></li>`;
return `<section class="panel first-run" id="first-run"><ol class="first-steps">${row(1,'登录','用网站账号登录；没有账号也可以用登录码进入。',teamAccountButton())}${row(2,'选团队和项目',teamLoading?'正在读取你的团队…':err?esc(err):'登录后选择要参与的团队和项目，本机文件夹会自动建好。',button('refresh-team','选择团队',true))}${row(3,'开始接单','选好后点「开始接单」，这台电脑就会领取分给你的任务。',button('start-team','开始接单',true))}</ol></section>`;}
function teamView(){
if(!teamData)return head('','开始使用','',teamLoading?'':'')+firstRunSteps();
const research=teamData.project_state?.kind==='research';
const o=teamData.overview,elapsedMin=o.started&&!teamData.offline&&teamData._syncedMono!=null?Math.max(0,(performance.now()-teamData._syncedMono)/60000):0,remaining=o.remaining_min-elapsedMin,minutes=Math.max(0,Math.ceil(remaining)),clock=!o.started?'尚未开始':remaining<=0?'时间到':`${Math.floor(minutes/60)}h ${String(minutes%60).padStart(2,'0')}m`;

const agentTasks=o.tasks.map(t=>teamTask(t)).join('');
const humanList=(teamData.humans?.tasks||[]).filter(t=>t.status!=='cancelled');
const humanRows=humanList.map(t=>teamHumanTask(t)).join('');
const allTotal=o.tasks.filter(t=>t.status!=='cancelled').length+humanList.length;
const allDone=o.tasks.filter(t=>t.status==='done').length+humanList.filter(t=>t.status==='done').length;
const taskRows=research?`<div id="research-items">${researchItems()}</div><details class="px-task-details" data-disclosure="research-agent-tasks" ${o.tasks.length?'open':''}><summary>AI 执行明细 · ${o.tasks.filter(t=>t.status==='done').length}/${o.tasks.length} 已完成</summary>${agentTasks}</details>`:(agentTasks+humanRows)||empty('projects','还没有任务','点「新建任务」或「AI 帮我拆任务」开始；电脑端在线时 AI 会自动接单。');
const tasks=`<section class="panel team-task-panel workspace-anchor" id="studio-team-tasks"><div class="panel-head"><h2 id="studio-team-tasks-title" tabindex="-1">${research?'任务清单':`任务 <span>${allDone} / ${allTotal} 已完成</span>`}</h2>${research?'':`<select id="task-display" aria-label="任务显示方式"><option value="list" ${taskDisplay==='list'?'selected':''}>清单</option><option value="board" ${taskDisplay==='board'?'selected':''}>看板</option></select>`}${button('team-new-task',teamData.me.role==='admin'?'新建任务':'发起协助',false,teamData.offline?'disabled':'')}${!research&&teamData.me.role==='admin'?button('team-plan','AI 帮我拆任务',true,`title="把项目目标交给 AI 拆成任务" ${teamData.offline?'disabled':''}`)+button('team-adjust','重新安排',false,teamData.offline?'disabled':''):''}</div><div class="panel-body" id="team-goal-form" hidden></div><div class="scroll-region" id="tasks-scroll">${taskRows}</div></section>`;
const runtime=state.agents.filter(a=>a.scope==='team');
const agent=state.agents.findLast(a=>a.scope==='team');
 const control=`<div class="local-agent-control"><h2>接单状态</h2>${agent?.alive?button('stop',agent.stopping?'正在停止…':'停止接单',false,`data-id="${esc(agent.id)}" ${agent.stopping?'disabled':''}`):button('start-team','开始接单',true)}</div>`;
 const coordination=control+coordinationOverview(exchange?.nodes||[],exchange?.messages||[],{members:o.members,manage:teamData.team_projects?.can_manage,me:exchange?.me,active:teamData.project_state?.state==='active',offline:teamData.offline});
 const taskContent=!research&&taskDisplay==='board'?tasks.slice(0,tasks.indexOf('<div class="scroll-region"'))+`<div class="scroll-region" id="tasks-scroll">${teamBoard()}</div></section>`:tasks;
 const body=`${studioStatusStrip(o,remaining)}<div class="work-primary">${taskContent}${teamChat()}</div><section class="work-coordination workspace-anchor" id="studio-coordination">${coordination}</section>${research?'<section class="panel research-panel workspace-anchor" id="studio-papers"><div class="panel-head"><h2>论文工作区</h2></div><div id="paper-root" class="human-tool paper-tool"></div></section>':''}`;
 teamTimelinePane=`<div class="task-timeline">${teamTimeline()}${teamActivity()}<section class="panel"><div class="panel-body">${runtime.slice(-8).map(agentBlock).join('')}</div><div class="logs scroll-region" id="logs">${logs()}</div></section></div>`;
 
return `<div class="sync-line ${teamData.offline?'offline':''}"><span>${teamData.offline?'离线缓存 · 仅查看':'团队已同步'} · ${timeText(teamData.synced)}</span><span>${esc(teamData.me.name)} · ${teamData.me.owner?'团队所有者':teamData.me.role==='admin'?'管理员':'成员'}</span>${teamAccountButton()}</div>${Object.keys(teamData.errors||{}).length?'<p class="sync-error">部分内容未同步，请稍后刷新。</p>':''}${teamProjectBar()}${body}`;
}
/* 首屏状态条（与网页一致）：进度、需要我处理、阻塞、截止；临近截止日期时显示倒计时 */
function studioDeadline(ts,now){const d=new Date(ts*1000),days=Math.ceil((ts-now)/86400),date=`${d.getMonth()+1} 月 ${d.getDate()} 日`;return ts<=now?`${date} · 已过期`:`${date} · ${days<=1?'今天截止':'剩 '+days+' 天'}`;}
function studioCountdown(o,remainingMin){if(!o.started)return '未开始';const s=Math.max(0,Math.ceil(remainingMin*60));if(!s)return '时间到';const p=n=>String(n).padStart(2,'0');return `${p(Math.floor(s/3600))}:${p(Math.floor(s/60)%60)}:${p(s%60)}`;}
function studioStatusStrip(o,remainingMin){const hlive=(teamData.humans?.tasks||[]).filter(t=>t.status!=='cancelled'),live=o.tasks.filter(t=>t.status!=='cancelled'),total=live.length+hlive.length,done=live.filter(t=>t.status==='done').length+hlive.filter(t=>t.status==='done').length,blocked=live.filter(t=>t.status==='blocked').length,mine=teamData.my_todo;
 return `<section class="status-strip" aria-label="项目状态"><div class="ss-item ss-progress"><span>进度</span><b>${done} / ${total}</b>${progress(total?Math.round(done/total*100):0)}</div><div class="ss-item"><span>需要我处理</span><b>${Number.isFinite(mine)?mine:'—'}</b></div><div class="ss-item ${blocked?'bad':''}"><span>阻塞</span><b>${blocked}</b></div>${o.deadline_ts?`<div class="ss-item"><span>截止</span><b>${esc(studioDeadline(o.deadline_ts,o.server_ts))}</b></div>`:''}${o.timed?`<div class="ss-item ss-timer"><span>剩余时间</span><b>${studioCountdown(o,remainingMin)}</b></div>`:''}</section>`;}
function resetTeamProject(){
 storeChatDraft(document.getElementById('team-chat-form'));
 teamLoadId++;teamLoading=false;teamData=null;teamError='';teamJumpLatest=true;
 if(typeof manageOpen!=='undefined'&&manageOpen?.clear)manageOpen.clear();
 codeRequest++;codePath='';codeText='';exchange=null;exchangeRequest++;loadingExtra='';forgeRequest++;forgeState=null;paperBoard=null;
 issueView?.stop();issueView=null;issueKey='';issueCounts=null;
 humanViews?.stop();humanViews=null;orchView?.stop();orchView=null;paperView?.stop();paperView=null;paperKey='';
 for(const key of Object.keys(humanBadges))delete humanBadges[key];
 for(const dialog of document.querySelectorAll('dialog.hx-dialog[open]'))dialog.close();
 if(workspace==='team'&&$('#dialog').open)$('#dialog').close();
}

async function syncTeamProject(){
 await loadTeam();
 if(!teamData||workspace!=='team')return;
 if(toolTab==='orch')await mountOrchViews()?.load(true);
 if(toolTab==='library')await mountHumanViews()?.loadLibrary();
 await Promise.all([loadExchange(),loadForge()]);
}

async function loadTeam(force=false){
 if((teamLoading&&!force)||!state?.settings.token_saved||!$('#studio-auth').hidden)return;
 const load=++teamLoadId, project=state.settings.project_id||'default';
 teamLoading=true;
 try{
   const next=await api(force?'team?fresh=1':'team');
   if(load!==teamLoadId)return;
   if(next.project_id!==project){
     await refresh(true);
     return;
   }
   if(next)next._syncedMono=performance.now();
   teamData=next;
   teamError='';
   if(localStorage.getItem(STUDIO_TEAM_SETUP)&&!$('#dialog').open)setTimeout(()=>openStudioTeamSetup().catch(e=>notify(e.message,true)),0);
   return next;
 }catch(e){
   if(load!==teamLoadId)return;
   teamError=e.message;
   if(e.code==='team_signin_required'){
     teamData=null;
     if(!studioStarting&&workspace==='team')await openTeamAccount(teamError);
   }else if(force)notify(teamError,true);
 }finally{
   if(load===teamLoadId){
     teamLoading=false;
     const active=document.activeElement;
     const busySelect=active?.tagName==='SELECT'&&!active.closest('#team-chat-form');
     if(view==='team'&&!$('#dialog').open&&!busySelect)render();
   }
 }
}
function teamReassign(id){const t=teamData.overview.tasks.find(t=>t.id===id),members=teamData.overview.members.filter(m=>m.online);if(!t)return;formModal('任务重配 · #'+id,`<label class="field full">接手成员<select name="assignee"><option value="">自动选择其他在线 Agent</option>${members.map(m=>`<option value="${m.id}">${esc(m.name)} · Agent 在线</option>`).join('')}</select></label>${area('交接说明','note')}`,async d=>{await api('team/reassign',{task:id,assignee:d.assignee?Number(d.assignee):null,note:d.note});await loadTeam();},'重新分配');}
function teamConfirm(id){const t=teamData.overview.tasks.find(x=>x.id===id);if(!t)return;formModal('确认分工与经验指导 · #'+id,`${t.assign_reason?`<p class="quiet">分工依据：${esc(t.assign_reason)}</p>`:''}${area('我的专业经验与 AI 执行指导','owner_guidance',t.owner_guidance||'')}`,async d=>{await api('team/task/confirm',{task:id,owner_guidance:d.owner_guidance});notify('已确认分工并同步执行指导');await loadTeam();},'确认并放行');}
async function switchStudioWorkspace(next,loadTools=true){
 if(workspace===next)return;
 storeChatDraft(document.getElementById('team-chat-form'));
 forgeRequest++;forgeState=null;forgeSource='local';workspace=next;toolTab=lastTool(workspace);
 try{localStorage.setItem('tm_studio_workspace',workspace);}catch(_){}
 view='team';
 if(workspace==='personal'){
   humanViews?.stop();orchView?.stop();paperView?.stop();issueView?.stop();
   const loadSelected=selectedProject&&loadedTasksProject!==selectedProject;
   render();
   if(loadSelected)await refresh(true);
   if(loadTools&&toolTab&&toolTab!=='activity'&&(!manageOpen.has(toolTab)||(toolTab==='design'&&!design))){
     openManagement(toolTab,false).catch(e=>notify(e.message,true));
   }
 }else{
   const pending=loadTeam();
   render();
   await pending;
   if(loadTools&&workspace==='team'&&teamData&&!teamData.offline)await loadExchange();
 }
 if(workspace===next&&!studioStarting){
   window.scrollTo({top:0,behavior:'instant'});
   if(loadTools&&state)await loadForge();
 }
 return;
 }
async function teamAction(name,el){if(name.startsWith('team-')&&['team-select-project','team-auto-project','team-new-project','team-edit-project','team-manage','team-control'].includes(name))return projectAction(name,el);switch(name){case'workspace':return switchStudioWorkspace(el.dataset.workspace);case'refresh-team':{const current=await loadTeam(true);if(current)notify(current.offline?'团队离线，显示本机缓存':'团队已重新同步',current.offline);return;}case'team-detail':return studioOpenTask(el.dataset.id);case'team-new-task':return studioNewTask();case'team-adjust':return studioPlanAdjust();case'team-confirm':return teamConfirm(Number(el.dataset.id));case'team-reassign':return teamReassign(Number(el.dataset.id));case'research-item':{if(el.dataset.kind==='human'){return openManagement('humans');}return mountPaperViews()?.open(Number(el.dataset.id),el.dataset.kind==='review',Number(el.dataset.paper)||0);}case'team-plan':{if(teamData.project_state?.kind==='research'){mountPaperViews()?.plan();return;}const project=displayedProject();
 const started=(j,goal)=>{if(goal&&teamData?.project_id===project)teamData.overview.brief=goal;notify((goal?'项目目标已保存，':'')+'规划已提交 · 作业 #'+j.job_id);};
 if(!teamData.overview.brief?.trim()){
   openProjectGoalForm($('#team-goal-form'),()=>document.querySelector('[data-action=team-plan]'),'button primary',
     body=>api('team/plan',body,project),started);
 }else started(await api('team/plan',{},project));
 return;}case'team-recover':return studioPlanAdjust('recover');case'team-file':{codePath=el.dataset.path;codeText='正在加载…';const req=++codeRequest;render();try{const r=await api('team/file?path='+encodeURIComponent(codePath));if(req!==codeRequest)return;const bytes=Uint8Array.from(atob(r.file.content_b64||''),c=>c.charCodeAt(0));codeText=bytes.includes(0)?'二进制文件，请在团队目录中查看。':new TextDecoder().decode(bytes).slice(0,180000);}catch(e){if(req===codeRequest)codeText=e.message;}if(req===codeRequest&&['team','manage'].includes(view))render();return;}case'promote-memory':await api('memory/promote',{id:el.dataset.id});await loadMemories();$('#dialog').close();render();notify('已提炼为技能候选');return;default:return false;}}
document.addEventListener('submit',async e=>{
 if(e.target.id!=='team-chat-form')return;
 e.preventDefault();
 if(chatSending)return;
 const form=e.target, project=displayedProject(), key=form.dataset.chatProject;
 const raw=form.elements.text.value,text=raw.trim(),ask=form.elements.ask.value;
 if(!text||!project)return;
 if(text.length>4000){notify('消息过长（'+text.length+' / 4000 字），请精简后再发送',true);return;}
 chatSending=true;
 const submit=form.querySelector('button[type=submit]');
 if(submit)submit.disabled=true;
 try{
   await api('team/chat',{text,ask_ai:ask==='ai',ask_agent:/^\d+$/.test(ask)?Number(ask):null},project);
   const current=document.getElementById('team-chat-form');
   if(current?.dataset.chatProject===key)storeChatDraft(current);
   const draft=chatDrafts.get(key)||{text:raw,ask};
   if(draft.text===raw||draft.text.trim()===text)draft.text='';
   else if(draft.text.startsWith(raw))draft.text=draft.text.slice(raw.length).replace(/^\s+/,'');
   chatDrafts.set(key,draft);
   if(current?.dataset.chatProject===key)restoreChatDraft(current);
   if(displayedProject()===project)await loadTeam(true);
 }catch(err){
   notify(err.message,true);
 }finally{
   chatSending=false;
   const currentSubmit=document.querySelector('#team-chat-form button[type=submit]');
   if(currentSubmit)currentSubmit.disabled=!!teamData?.offline;
 }
});
async function showUsage(){if(!state)return;if(!manageOpen.has('usage')){manageOpen.add('usage');render();}const calls=state.agents.reduce((n,a)=>n+a.stats.calls,0);document.getElementById('team-usage').innerHTML=`<div class="usage-total">${calls}<small>本次模型调用</small></div><p>调用次数包含视觉审阅；个人模型费用以供应商账单为准。</p>${workspace==='team'?'<div id="team-billing"><p>正在读取团队用量…</p></div>':''}`;if(workspace!=='team')return;try{const {budget:b}=await api('team/usage');const el=$('#team-billing');if(!el)return;el.innerHTML=`<div class="separator"></div><h3>团队额度 · CNY</h3><p>已计费 ¥${Number(b.spent).toFixed(6)} · 剩余 ¥${Number(b.left).toFixed(6)}</p><p>单价单位：元 / 百万 token · 使用用户配置的价格与时段</p>${b.by_model.map(m=>`<article class="activity-entry"><h3>${esc(m.model)}</h3><p>输入 ${Number(m.in_tok||0).toLocaleString()} · 输出 ${Number(m.out_tok||0).toLocaleString()}<br>缓存读 ${Number(m.cache_read_tok||0).toLocaleString()} · 缓存写 ${Number(m.cache_write_tok||0).toLocaleString()}<br>已计费 ¥${Number(m.cost||0).toFixed(6)}</p></article>`).join('')||'<p>暂无团队调用记录</p>'}<p>${(b.statuses||[]).map(s=>`${esc(s.billing_status)}：${s.calls} 次`).join(' · ')}</p><details><summary>查看自定义单价与峰谷时段</summary>${readableFields(b.prices)}</details>`;}catch(e){const el=$('#team-billing');if(el)el.textContent=e.message;}}
setInterval(()=>{if(view==='team'&&workspace==='team'&&!document.hidden&&!$('#dialog').open)loadTeam();},7000);

const teamProjectStates={active:'进行中',paused:'已暂停',completed:'已完成',archived:'已归档'};
function teamProjectBar(){const r=teamData.team_projects;if(!r)return '';const current=r.projects.find(p=>p.id===teamData.project_id);const teamRunning=state?.agents?.some(a=>a.scope==='team'&&a.alive);return `<section class="project-navigation project-strip"><div class="studio-project-context"><span>${esc(r.team_name)} · ${current?.kind==='research'?'科研项目':'研发项目'} · ${esc(teamProjectStates[current?.state]||'')} · 优先级 ${esc(current?.priority||'')}</span></div><label>项目 <select id="team-project-picker" aria-label="团队项目分区" title="${esc(teamRunning?'本机团队 Agent 运行中，请先停止后再切换项目':current?.name||'')}">${r.projects.map(p=>`<option value="${esc(p.id)}" ${p.id===teamData.project_id?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label><details class="compact-menu" data-disclosure="project-management"><summary>项目操作</summary><div class="menu-items">${button('refresh-team','重新同步')}${button('team-auto-project',state.settings.project_auto?'自动选项目：开启':'自动选项目：关闭')}${r.can_manage?button('team-new-project','新建团队项目')+button('team-edit-project','项目调控'):''}${button('team-manage','团队管理')}</div></details></section>`;}
document.addEventListener('change',async e=>{if(e.target.id!=='team-project-picker')return;const prev=teamData?.project_id||'';if(state?.agents?.some(a=>a.scope==='team'&&a.alive)){if(prev)e.target.value=prev;notify('先停止本机团队 Agent，待保存进度后再切换项目',true);return;}e.target.disabled=true;try{await projectAction('team-select-project',{dataset:{id:e.target.value}});}catch(err){if(prev)e.target.value=prev;notify(err.message,true);}finally{e.target.disabled=false;}});

const kindField=k=>`<label class="field">项目性质<select name="kind"><option value="dev" ${k==='dev'?'selected':''}>开发项目</option><option value="research" ${k==='research'?'selected':''}>科研 · 论文项目</option></select></label>`;
let paperBoard=null;
function researchItems(){
 const board=paperBoard?.project===teamData.project_id?paperBoard:null, me=teamData.me.id;
 const items=(board?.items||[]).filter(x=>!x.waiting).sort((a,b)=>Number(b.member===me)-Number(a.member===me));
 if(!items.length)return `<p class="quiet research-empty">${board?'暂无人工待办':'正在读取待办…'}</p>`;
 return `<div class="section-label">人工待办 <span class="quiet">${items.length} 项</span></div>`+items.map(x=>`<article class="team-task research-item"><div class="child-top"><h3><button class="team-task-title" data-action="research-item" data-kind="${esc(x.kind)}" data-id="${x.id}" data-paper="${x.paper_id||''}">${esc(x.action)}：${esc(x.title)}</button></h3></div><div class="team-task-meta"><span>${esc(board.names[x.member]||'未分配')}</span><span>${esc(x.status_label)}</span></div></article>`).join('');
}
async function projectAction(name,el,syncTools=true){
 const r=teamData.team_projects;
 if(name==='team-select-project'||name==='team-auto-project'){
  await api('team/project/select',{project_id:name==='team-select-project'?el.dataset.id:teamData.project_id,auto:name==='team-auto-project'?!state.settings.project_auto:false});
  await refresh(true,syncTools);return;
 }
 if(name==='team-new-project')return formModal('新建团队项目',field('项目名称','name','text','','',true)+kindField('dev')+area('项目说明（科研项目会作为论文的研究目标）','brief')+area('所有者要求','instructions'),async d=>{await api('team/project/create',d);await loadTeam();},'创建项目');
 if(name==='team-edit-project'){
  const p=r.projects.find(p=>p.id===teamData.project_id);
  return formModal('项目调控',field('项目名称','name','text',p.name,'',true)+`<label class="field">项目状态<select name="state">${Object.entries(teamProjectStates).map(([k,v])=>`<option value="${k}" ${p.state===k?'selected':''}>${v}</option>`).join('')}</select></label>`+field('优先级 · 1最高','priority','number',p.priority)+kindField(p.kind||'dev')+area('项目目标 / 规划依据','brief',teamData.overview.brief||'')+area('所有者要求','instructions',p.instructions),async d=>{await api('team/project/edit',{...d,id:p.id});await loadTeam();});
 }
 if(name==='team-control'){await api('team/control',{member_id:Number(el.dataset.id),paused:el.dataset.paused==='true'});await loadTeam();if(view==='team')await loadExchange();await loadForge();return;}
 if(name==='team-manage')return openManagement('team');
}
async function manageTeam(){
 if(workspace!=='team'||!teamData||teamData.offline)return;
 const host=$('#inline-team');
 if(!host||host.dataset.loading)return;
 host.dataset.loading='true';
 host.innerHTML='<p class="quiet" role="status">正在读取团队资料…</p>';
 let t;
 try{
  t=await api('team/manage');
 }catch(err){
  if(host.isConnected){
   host.innerHTML=`<div class="team-manage-status"><p role="alert">${esc(err.message)}</p><button type="button" class="button" data-team-retry>重试</button></div>`;
   host.querySelector('[data-team-retry]').onclick=manageTeam;
  }
  return;
 }finally{
  delete host.dataset.loading;
 }
 if(!host.isConnected)return;
 const role=m=>m.id===t.owner_id?'所有者':m.role==='admin'?'管理员':'成员';
 const current=t.members.find(m=>m.id===t.me);
 const editAllowed=m=>m.id===t.me||t.me===t.owner_id||(t.admin&&m.role==='member');
 host.innerHTML=`<header class="team-manage-header"><div><h2>${esc(t.team.name)}</h2>${current?`<p class="quiet">${esc(current.name)} · ${role(current)}</p>`:''}</div>
  <div class="head-actions"><button type="button" class="button" id="team-wallet">我的 AI 额度</button>${t.admin?'<button type="button" class="button" id="team-settings-local">团队资料</button>':''}
  ${t.admin&&!t.token_only?'<button type="button" class="button" id="team-invite-local">创建邀请</button>':''}</div></header>
  ${t.members.map(m=>`<div class="member-row"><div><h3>${esc(m.name)} · ${role(m)}${m.ai_endpoint?' · '+esc(m.ai_endpoint):''}</h3>${m.skills?`<p>擅长知识与经验：${esc(m.skills)}</p>`:''}${m.ai_experience?`<p class="quiet">使用 AI 经验：${esc(m.ai_experience)}</p>`:''}</div>
  ${editAllowed(m)?`<button type="button" class="button" data-edit-member="${m.id}">编辑</button>`:''}</div>`).join('')}`;
 host.querySelector('#team-wallet')?.addEventListener('click',()=>openStudioTeamSetup().catch(e=>notify(e.message,true)));
 host.querySelector('#team-settings-local')?.addEventListener('click',()=>formModal('团队资料',field('团队名称','name','text',t.team.name,'',true)+field('团队领域','track','text',t.team.track)+area('团队说明','brief',t.team.brief),async d=>{await api('team/settings',d);await loadTeam();await manageTeam();}));
 host.querySelector('#team-invite-local')?.addEventListener('click',async()=>{try{const inv=await api('team/invite',{});modal('团队邀请',`<p>邀请代码7天内有效，使用一次后失效。</p><pre>${esc(inv.code)}</pre>`);}catch(e){notify(e.message,true);}});
 host.querySelectorAll('[data-edit-member]').forEach(b=>b.onclick=()=>{
  const m=t.members.find(x=>x.id===Number(b.dataset.editMember)),own=t.me===m.id;
  formModal('成员画像与人机端口',field('姓名','name','text',m.name,'',true)+area('擅长领域知识与经验','skills',m.skills||'')+area('使用 AI 的经验（擅长工具/提示词/审查方法）','ai_experience',m.ai_experience||'')+field('人机终端端口（如 WorkBuddy / 小豆提醒）','ai_endpoint','text',m.ai_endpoint||'')+(!own&&t.me===t.owner_id?`<label class="field">角色<select name="role"><option value="member" ${m.role==='member'?'selected':''}>成员</option><option value="admin" ${m.role==='admin'?'selected':''}>管理员</option><option value="removed">移出团队</option></select></label>`:''),async d=>{await api(own?'team/profile':'team/member',{...d,id:m.id,role:d.role||m.role});await loadTeam();await manageTeam();});
 });
}

document.addEventListener('change',e=>{if(e.target.id==='task-display'){taskDisplay=e.target.value;render();}if(e.target.id==='activity-display'){activityDisplay=e.target.value;render();}});

/* 人员协同与资料库：共用渲染在 human_views.js。请求经本机白名单代理，令牌不离开本机；文件保存到“下载/TeamAgent”。 */
let humanViews=null;const humanBadges={};
const humanIo={
 newTask:pre=>studioNewTask(pre),
 get:(path,project)=>api('hub?path='+encodeURIComponent(path),undefined,project),
 post:(path,body,project)=>api('hub',{path,body},project),
 async upload(files,fields,project=displayedProject()){
  const out=[];
  for(const f of files){
   if(f.size>50*1048576)throw Error(`${f.name} 超过单个文件 50 MB 的上限`);
   const q=new URLSearchParams(Object.entries(fields||{}).filter(([,v])=>v!==undefined&&v!==null&&v!==''));
   const r=await fetch('/api/hub/upload?'+q,{method:'POST',headers:{...workspaceHeaders(project),'Content-Type':'application/octet-stream','X-File-Name':encodeURIComponent(f.name)},body:f});
   const d=await r.json();if(!r.ok||d.error){if(d.code==='workspace_changed')refresh(true);throw Error(d.error||'上传失败');}out.push(...d.assets);
  }
  return out;
 },
 async download(a,project){const r=await api('hub/download',{id:a.id,name:a.name},project);notify('已保存到 '+r.path);},
 async image(id,project){return (await api('hub/image?id='+id,undefined,project)).url;},
 async waitJob(id,project){let failures=0;for(;;){try{const r=await api('hub?path='+encodeURIComponent('/api/jobs/'+id),undefined,project);if(r&&(r.missing||(!r.ok&&!r.job)))throw Object.assign(Error(r.error||'作业不存在或已过期'),{missing:true});const j=r.job;failures=0;if(j&&j.state!=='running')return j;}catch(e){if(e.missing||e.code==='workspace_changed'||++failures>=6)throw e;}await new Promise(r=>setTimeout(r,1800));}},
 toast:(msg,kind)=>notify(msg,kind==='bad'),
 me:()=>teamData?.me||null,
 isOpen:id=>toolTab===id&&!!document.getElementById('manage-'+id)&&!document.getElementById('manage-'+id).hidden,
 badge(id,n){humanBadges[id]=n;paintHumanBadges();}
};
function bindHubView(io,project){
 const bound={...io,get:path=>io.get(path,project),post:(path,body)=>io.post(path,body,project)};
 if(io.upload)bound.upload=(files,fields)=>io.upload(files,fields,project);
 if(io.download)bound.download=asset=>io.download(asset,project);
 if(io.image)bound.image=id=>io.image(id,project);
 if(io.waitJob)bound.waitJob=id=>io.waitJob(id,project);
 if(io.repro)bound.repro=pid=>io.repro(pid,project);
 if(io.badge)bound.badge=(...args)=>{if(displayedProject()===project)io.badge(...args);};
 return bound;
}
function paintHumanBadges(){for(const [id,n] of Object.entries(humanBadges)){const b=document.querySelector(`.tool-tab[data-tool="${id}"]`);if(!b)continue;let s=b.querySelector('.hx-bd');if(!n){s?.remove();continue;}if(!s){s=document.createElement('span');s.className='hx-bd';b.appendChild(s);}s.textContent=n;}}
function mountHumanViews(){
 paintHumanBadges();
 const h=document.getElementById('human-root'),l=document.getElementById('library-root');
 if(workspace!=='team'||!h||!l||!teamData)return null;
 if(!humanViews||humanViews.roots[0]!==h||humanViews.roots[1]!==l){humanViews?.stop();humanViews=installHumanViews(h,l,bindHubView(humanIo,teamData.project_id));}
 mountPaperViews();
 if(teamData?.me&&!teamData.offline&&!humanViews.loaded){humanViews.loaded=true;humanViews.loadHumans(true).then(()=>toolTab==='library'&&humanViews.loadLibrary()).catch(()=>{humanViews.loaded=false;});}
 return humanViews;
}
setInterval(()=>{if(humanViews&&workspace==='team'&&teamData?.me&&!teamData.offline&&!document.hidden)humanViews.tick();},20000);

/* 任务编排：共用渲染在 orchestration_views.js，请求经本机白名单代理。 */
let orchView=null;
const orchIo={get:humanIo.get,post:humanIo.post,toast:humanIo.toast,
 isOpen:()=>toolTab==='orch'&&!!document.getElementById('manage-orch')&&!document.getElementById('manage-orch').hidden,
 changed(){loadTeam(true);}};
function mountOrchViews(){
 const r=document.getElementById('orch-root');if(!r||!teamData||typeof installOrchViews!=='function')return null;
 if(!orchView||orchView.roots[0]!==r){orchView?.stop();orchView=installOrchViews(r,bindHubView(orchIo,teamData.project_id));}
 return orchView;
}
setInterval(()=>{if(orchView&&workspace==='team'&&teamData?.me&&!teamData.offline&&!document.hidden)orchView.tick();},20000);

/* 协同科研写作：共用渲染在 paper_views.js。请求经本机白名单代理；导出先存入资料库“论文”目录，再保存到“下载/TeamAgent”。 */
let paperView=null,paperKey='';
async function loadPaperBoard(){
 if(teamData?.project_state?.kind!=='research'||teamData.offline)return;
 const project=teamData.project_id;
 try{
  const board=await humanIo.get('/api/papers/board',project);
  if(teamData?.project_id!==project)return;
  paperBoard={...board,project};
  const box=document.getElementById('research-items');
  if(box&&view==='team'&&!box.contains(document.activeElement))box.innerHTML=researchItems();
 }catch(e){}
}
const paperIo={changed:()=>loadPaperBoard(),saveText:null,get:humanIo.get,
 async post(path,body,project){const d=await api('hub',{path,body},project);if(d.paper_error){const e=Error(d.paper_error);e.data=d;throw e;}return d;},
 upload:humanIo.upload,download:humanIo.download,waitJob:humanIo.waitJob,toast:humanIo.toast,me:()=>teamData?.me||null,
 async repro(pid,project){const r=await api('hub/download',{repro:pid,name:`paper-${pid}-repro.zip`},project);notify('已保存到 '+r.path);},
 isOpen:()=>teamData?.project_state?.kind==='research'&&view==='team',
 badge(){}};
function mountPaperViews(){
 const p=document.getElementById('paper-root');if(!p||typeof installPaperViews!=='function'||teamData?.project_state?.kind!=='research')return paperView;
 const key=teamData.project_id+'|'+(teamData?.me?.id||'');
 if(!paperView||paperView.roots[0]!==p){paperView?.stop();paperView=installPaperViews(p,bindHubView(paperIo,teamData.project_id));paperKey='';}
 if(key!==paperKey&&teamData?.me){paperKey=key;paperView.reset();paperView.load(true).catch(()=>{paperKey='';});}
 return paperView;
}
setInterval(()=>{if(paperView&&workspace==='team'&&teamData?.me&&!teamData.offline&&!document.hidden&&teamData.project_state?.kind==='research'){paperView.tick();loadPaperBoard();}},18000);

/* 团队问题：共用渲染在 issue_views.js。请求经本机白名单代理，附件走资料库上传，令牌不离开本机。 */
let issueView=null,issueCounts=null,issueKey='';
const issueIo={newTask:pre=>studioNewTask(pre),get:humanIo.get,post:humanIo.post,upload:humanIo.upload,image:humanIo.image,download:humanIo.download,toast:humanIo.toast,
 me:()=>teamData?.me||null,
 message:id=>(teamData?.chat?.messages||[]).find(m=>m.id===id),
 changed(){loadTeam();},
 badge(c){issueCounts=c;const b=document.getElementById('issue-list');if(!b)return;b.querySelector('.hx-bd')?.remove();b.insertAdjacentHTML('beforeend',issueBadge());}};
function issueBadge(){const n=(issueCounts?.inbox||0)+(issueCounts?.confirm||0);return n?`<span class="hx-bd">${n>99?'99+':n}</span>`:'';}
function issueViews(){
 if(!teamData||typeof installIssueViews!=='function')return null;
 const key=teamData.project_id+'|'+(teamData.me?.id||'');
 if(key!==issueKey||!issueView){
   issueView?.stop();issueView=installIssueViews(bindHubView(issueIo,teamData.project_id));
   issueKey=key;issueCounts=null;
 }
 return issueView;
}
setInterval(()=>{if(workspace==='team'&&teamData?.me&&!teamData.offline&&!document.hidden)issueViews()?.tick();},12000);
new MutationObserver(()=>{if(issueView&&document.querySelector('img[data-ix-img]:not([src])'))issueView.paintImages();}).observe(document.body,{childList:true,subtree:true});

/* 团队对话：Enter 发送、Shift+Enter 换行；消息里的链接交给系统浏览器打开，不离开工作台 */
document.addEventListener('keydown',e=>{if(e.target.matches?.('#team-chat-form textarea')&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();if(!chatSending)e.target.form.requestSubmit();}});
document.addEventListener('click',e=>{const a=e.target.closest?.('a.md-link');if(!a)return;e.preventDefault();api('open-url',{url:a.href}).catch(err=>notify(err.message,true));});

/* 编排标签：可并行 / 按约定先行 / 串行等待 / 关键路径（来自 hub overview 的 flow） */
function flowTag(t){const f=t.flow;if(!f||f.mode==='done'||f.mode==='running')return f&&f.critical&&f.mode==='running'?'<span class="flow-tag crit">关键路径</span>':'';const ref=k=>k[0]==='a'?'#'+k.slice(1):'人员任务 '+k.slice(1);const txt={parallel:'可并行',contract:'按约定先行 · 上游 '+(f.unlocked_by||[]).map(ref).join('、'),serial:'串行 · 等待 '+(f.blocked_by||[]).map(ref).join('、')}[f.mode]||'';return (txt?`<span class="flow-tag m-${f.mode}">${esc(txt)}</span>`:'')+(f.critical?'<span class="flow-tag crit">关键路径</span>':'');}

/* 任务入口：新建任务、任务详情、调整计划共用 task_views.js；请求经本机白名单代理，作用域固定为当前显示的项目。 */
function studioTaskIo(){const project=teamData.project_id;return {get:path=>humanIo.get(path,project),post:(path,body)=>humanIo.post(path,body,project),waitJob:id=>humanIo.waitJob(id,project)};}
function studioTaskContext(){const o=teamData.overview,admin=teamData.me?.role==='admin';
 return {tasks:o.tasks,members:o.members,me:teamData.me,admin,toast:humanIo.toast,actions:{
  confirm:t=>teamConfirm(t.id),reassign:t=>teamReassign(t.id),
  contract:async preset=>{await openManagement('orch');mountOrchViews()?.edit(preset);},
  gates:async()=>{await openManagement('humans');mountHumanViews()?.gates();},
  humans:async id=>{await openManagement('humans');mountHumanViews()?.detail(Number(id));},
  adjust:key=>studioPlanAdjust(key)}};}
function studioOpenTask(id){if(!teamData?.overview)return;const t=teamData.overview.tasks.find(x=>x.id===Number(id));if(!t){notify('该任务已移除或不在当前项目',true);return;}openTaskDetail(t,studioTaskContext());}
function studioNewTask(prefill){if(!teamData?.me||teamData.offline)return;const research=teamData.project_state?.kind==='research';
 openNewTask({io:studioTaskIo(),tasks:teamData.overview.tasks,members:teamData.overview.members,me:teamData.me,admin:teamData.me.role==='admin',research,prefill,modelReady:teamData.overview.model_account?teamData.overview.model_account.ready!==false:true,
  openPaperWork:()=>mountPaperViews()?.addWork().catch(e=>notify(e.message,true)),
  done(r,mode){notify(mode==='agent'?`已创建任务 #${r.task_id}${r.confirm_state==='pending'?'，等待负责人确认':''}`:r.task?.agent_task?`已创建人员任务「${r.task.title}」，Agent 已接手并会提交独立审核`:`已创建人员任务「${r.task?.title||''}」，分配给 ${r.task?.assignee_name||'负责人'}`);
   loadTeam(true).catch(()=>{});humanViews?.loadHumans(true).catch(()=>{});if(research)loadPaperBoard();}});}
function studioPlanAdjust(preset){if(!teamData?.me||teamData.me.role!=='admin'||teamData.offline)return;
 openPlanAdjust({io:studioTaskIo(),members:teamData.overview.members,research:teamData.project_state?.kind==='research',toast:humanIo.toast,
  refresh:()=>loadTeam(true),paperSchedule:()=>mountPaperViews()?.schedule().catch(e=>notify(e.message,true))},preset);}
document.addEventListener('click',e=>{
 const wai=e.target.closest?.('[data-studio-webai]');
 if(wai&&teamData){
  wai.disabled=true;
  humanIo.post(`/api/human/tasks/${wai.dataset.studioWebai}/web-ai`,{}).then(()=>{notify('已交给网页 AI 执行，完成后会进入审核');loadTeam(true);}).catch(err=>{notify(err.message||'暂时无法启动网页 AI',true);wai.disabled=false;});
  return;
 }
 const d=e.target.closest?.('[data-task-detail]');
 if(d&&teamData?.overview){const [kind,id]=d.dataset.taskDetail.split(':');if(kind==='agent')studioOpenTask(id);else openManagement('humans').then(()=>mountHumanViews()?.detail(Number(id))).catch(err=>notify(err.message,true));return;}
 const b=e.target.closest?.('[data-msg-task]');
 document.querySelectorAll('.msg-menu[open]').forEach(x=>{if(!x.contains(e.target)||b)x.open=false;});
 if(!b||!teamData)return;
 const m=(teamData.chat?.messages||[]).find(x=>x.id===Number(b.dataset.msgTask));if(!m)return;
 const who=m.kind==='ai'?'云端AI':m.kind==='agent'||m.as_agent?`${m.member||'成员'} 的 Agent`:m.member||'成员',text=(m.text||'').trim();
 studioNewTask({title:text.split('\n')[0].replace(/^[#>*\s-]+/,'').slice(0,60),detail:text.slice(0,4000),source:`${who} ${timeText(m.ts)} 的消息`,quote:text.slice(0,600)});
});
document.addEventListener('keydown',e=>{if(e.key!=='Escape')return;const o=document.querySelector('.msg-menu[open]');if(o){o.open=false;o.querySelector('summary')?.focus();}});

/* 本人的 TokenPay：谁发起 AI 就用谁的额度，每位成员各自连接。
   授权在系统浏览器完成，回到桌面端后点“我已完成授权”刷新状态。 */
const STUDIO_TEAM_SETUP='studio_team_setup';
async function openStudioTeamSetup(reason=''){
 const s=await api('team/model-account',{});
 if(s.tokenpay)return studioTeamSetupDone();
 if(!s.can_connect){localStorage.removeItem(STUDIO_TEAM_SETUP);notify('请先绑定账号，赠送额度和 TokenPay 都跟随个人账号',true);return;}
 modal('连接 TokenPay',`<div class="form-grid">
   <p class="full"><strong>用自己的 TokenPay 支付 AI 费用</strong></p>
   <ul class="full"><li>只为你自己发起的 AI 付费，其他成员的用量不会算到你头上。</li><li>可以设置消费限额，用到限额后停止扣费。</li><li>TeamAgent 不经手资金：充值和扣费都在 TokenDance 完成。</li></ul>
   ${field('消费限额（元，可留空）','limit','number','','不限额')}
   <label class="field">限额周期<select name="quota_period"><option value="month">每月</option><option value="week">每周</option><option value="day">每天</option><option value="total">总额</option></select></label>
   <p class="full studio-setup-note" role="status">${esc(s.blocked?`${s.message}。建任务、对话和上传照常可用。`:`赠送额度剩余 ¥${Number(s.trial_remaining||0).toFixed(2)}，用完后自动切换到 TokenPay。`)}</p></div>
   <div class="form-actions"><button class="button primary" type="button" data-setup="connect">连接 TokenPay</button>
   <button class="button" type="button" data-setup="check">我已完成授权</button>
   ${s.trial_available?'<button class="button" type="button" data-setup="trial">领取赠送额度</button>':''}
   <button class="button" type="button" data-setup="later">稍后连接</button></div>
   <div class="inline-error" role="alert">${esc(reason)}</div>`);
 const dlg=$('#dialog'),err=dlg.querySelector('.inline-error');
 for(const b of dlg.querySelectorAll('[data-setup]'))b.onclick=async()=>{
   b.disabled=true;err.textContent='';
   try{
     const kind=b.dataset.setup;
     if(kind==='connect'){
       const limit=dlg.querySelector('[name=limit]').value,quota_period=dlg.querySelector('[name=quota_period]').value;
       await api('team/tokendance/connect',{limit,quota_period});
       dlg.querySelector('.studio-setup-note').textContent='已在浏览器打开 TokenDance，确认授权后回到这里点“我已完成授权”。';
     }else if(kind==='check'){
       const r=await api('team/model-account',{});
       if(r.tokenpay)return studioTeamSetupDone();
       err.textContent='还没有收到授权结果。如果取消了授权或授权已过期，请重新点“连接 TokenPay”。';
     }else if(kind==='trial'){
       await api('team/model-account/trial',{});localStorage.removeItem(STUDIO_TEAM_SETUP);dlg.close();notify('赠送额度已到账');
     }else{localStorage.removeItem(STUDIO_TEAM_SETUP);dlg.close();}
   }catch(e){err.textContent=e.message;}finally{b.disabled=false;}
 };
}
async function studioTeamSetupDone(){
 let text='已连接 TokenPay。';
 try{const r=await api('team/tokendance/status',{});if(r.connected)text=['已连接 TokenPay',r.balance!=null?`账户余额 ¥${Number(r.balance).toFixed(2)}`:'',r.default_model?`默认模型 ${r.default_model}`:''].filter(Boolean).join(' · ')+'。';}catch{/* 余额读取失败不影响进入工作台 */}
 modal('TokenPay 已连接',`<p>${esc(text)}</p><div class="form-actions"><button class="button primary" type="button" data-setup-enter>回到工作台</button></div>`);
 $('#dialog').querySelector('[data-setup-enter]').onclick=()=>{localStorage.removeItem(STUDIO_TEAM_SETUP);$('#dialog').close();loadTeam(true);};
}
