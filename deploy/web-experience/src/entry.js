(function () {
  try {
    var saved = localStorage.getItem('teamagent-theme');
    var dark = saved === 'dark' || (saved !== 'light' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    if (dark) {
      document.documentElement.dataset.theme = 'dark';
      var meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.content = '#0d1117';
    }
  } catch (_) {}
})();

 ;(function(){
 const start=document.getElementById('ta-starting');
 const retry=document.getElementById('ta-retry');
 if(start && retry){
  retry.onclick=()=>location.reload();
  const hint=()=>{if(start.getClientRects().length){
   start.querySelector('span').textContent=navigator.onLine?'连接较慢，正在等待工作台资源…':'网络已断开，请检查连接。';
   retry.hidden=false;
  }};
  setTimeout(hint,5500);
  if(!navigator.onLine)hint();
 }
})();
;// Start read-only requests on an explicit click, even while the workbench scripts load.
function rdFetchEntry(code,parallel){
  const read=path=>fetch(path,{headers:{Authorization:'Bearer '+code,'X-Project-ID':'default'},
    cache:'no-store',signal:AbortSignal.timeout(20000),priority:'high'}).then(async r=>{
      if(!r.ok)throw Object.assign(Error(),{status:r.status});
      return await r.json();
    });
  const overview=read('/api/overview').then(data=>({data}),error=>({error}));
  const humans=parallel&&/^tm_[a-f0-9]{32}_[a-f0-9]{32}$/.test(code)
    ? read('/api/human/tasks').catch(()=>null):null;
  return {overview,humans,code};
}
(function(){
  try{
    if(new URLSearchParams(location.search).get('entry')!=='review'||new URLSearchParams(location.hash.slice(1)).has('invite')||localStorage.getItem('tm_token')||
       sessionStorage.getItem('tm_review_session')||sessionStorage.getItem('tm_pending_invite'))return;
    const by=id=>document.getElementById(id);
    const login=by('login'),btn=by('go'),field=by('tok'),tabs=login.querySelector('.auth-tabs');
    const heading=active=>{
      login.dataset.reviewEntry=active?'1':'';
      login.querySelector('h1').textContent=active?'进入评审工作台':'登录 TeamAgent';
      login.querySelector('.login-copy').textContent=active?'粘贴成员登录码。进入后先点「试用看板」，约 3 分钟即可体验分流和人工复核。':'登录账号或用其他方式进入团队工作台。';
    };
    heading(true);
    login.hidden=false;
    by('accountForm').hidden=true;by('forgotOpen').hidden=true;by('tokenForm').hidden=false;
    tabs.querySelector('[data-auth="token"]').textContent='成员登录码';
    tabs.querySelectorAll('[data-auth]').forEach(t=>{t.disabled=true;t.classList.toggle('on',t.dataset.auth==='token')});
    let job=null;
    const early=e=>{
      if(e.type==='keydown'&&e.key!=='Enter')return;
      e.preventDefault();e.stopImmediatePropagation();
      if(job)return;
      const code=field.value.trim();
      if(!code){by('loginerr').textContent='请填写登录码';return}
      by('loginerr').textContent='';
      job=rdFetchEntry(code,true);btn.disabled=field.disabled=true;
      btn.textContent='正在进入团队…';
      job.overview.then(r=>{if(job&&r.data?.ok)btn.textContent='正在加载看板…'});
    };
    btn.addEventListener('click',early,true);
    field.addEventListener('keydown',early,true);
    const slow=setTimeout(()=>{by('loginerr').textContent='网络较慢，仍在加载。若长时间未进入，请刷新重试。'},10000);
    document.addEventListener('DOMContentLoaded',()=>{
      clearTimeout(slow);
      if(typeof authMode!=='function'||typeof rdSignIn!=='function'||typeof siteViews==='undefined'||!window.rdDeskReady){
        field.value='';job=null;btn.disabled=true;btn.textContent='请刷新重试';
        by('loginerr').textContent='资源加载不完整，请刷新重试。';return;
      }
      authMode('token');
      btn.removeEventListener('click',early,true);
      field.removeEventListener('keydown',early,true);
      btn.disabled=field.disabled=false;btn.textContent='进入团队';
      tabs.querySelectorAll('[data-auth]').forEach(t=>t.disabled=false);
      tabs.addEventListener('click',e=>{
        const tab=e.target.closest('[data-auth]');
        if(tab)heading(tab.dataset.auth==='token'&&new URLSearchParams(location.search).get('entry')==='review');
      });
      if(job){const staged=job;job=null;rdSignIn(staged)}
    },{once:true});
  }catch{}
})();

// Keep the same inputs across slow startup. Never submit before validation is ready.
;(function(){
 const q=new URLSearchParams(location.search);
 if(q.get('signup')!=='1'||['member','review'].includes(q.get('entry'))||new URLSearchParams(location.hash.slice(1)).has('invite'))return;
 try{if(localStorage.getItem('tm_token')||sessionStorage.getItem('tm_review_session')||sessionStorage.getItem('tm_pending_invite'))return}catch{return}
 const by=id=>document.getElementById(id), login=by('login'),form=by('accountForm'),submit=by('accountSubmit');
 const tabs=login.querySelectorAll('[data-auth]'),toggle=by('toggleAccountPass');
 const block=e=>{e.preventDefault();e.stopImmediatePropagation()};
 form.addEventListener('submit',block,true);
 login.classList.add('u18-login');login.dataset.earlySignup='1';login.dataset.phase='first';
 login.querySelector('h1').textContent='创建账号';
 login.querySelector('.login-copy').textContent='可以先填写资料，安全验证正在加载。';
 for(const t of tabs){t.disabled=true;t.classList.toggle('on',t.dataset.auth==='signup')}
 login.querySelector('[data-auth=token]').textContent='成员登录码';
 login.querySelector('label[for=accountUser]').textContent='用户名';
 by('accountUser').placeholder='3–40 位，以字母或数字开头';
 by('registerName').hidden=false;by('accountName').placeholder='团队里显示的名字';
 by('accountPass').autocomplete='new-password';by('accountPass').placeholder='至少 10 位';
 by('forgotOpen').hidden=true;toggle.disabled=submit.disabled=true;
 submit.textContent='正在加载安全验证…';login.hidden=false;
 const retry=()=>{
   const msg=by('loginerr'),link=document.createElement('a');
   link.href=location.href;link.textContent='重新加载';
   msg.replaceChildren('验证组件尚未就绪，请稍候或',link);
 };
 const slow=setTimeout(retry,9000);
 document.addEventListener('DOMContentLoaded',()=>{
   clearTimeout(slow);
   if(login.dataset.authReady!=='1'||typeof authMode!=='function'||typeof showWelcome!=='function'){
     retry();return;
   }
   form.removeEventListener('submit',block,true);
   for(const t of tabs)t.disabled=false;
   toggle.disabled=submit.disabled=false;
   delete login.dataset.earlySignup;
 },{once:true});
})();
