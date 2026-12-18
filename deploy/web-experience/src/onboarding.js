(()=>{
'use strict';
const id=s=>document.getElementById(s),login=id('login'),app=id('app'),form=id('accountForm');
const isReview=location.search==='?entry=review';
const el=(tag,c,t)=>{let a=document.createElement(tag);a.className=c;a.textContent=t;return a};
const btn=(c,t)=>{const b=el('button',c,t);b.type='button';return b};
const guide=(t='新手指南')=>{const a=el('a','u18-help',t);a.href='/#help';a.target='_blank';a.rel='noopener';return a};
if(!isReview){
 login.classList.add('u18-login');
 const tabs=login.querySelector('.auth-tabs'),err=id('loginerr'),submit=id('accountSubmit'),
 user=id('accountUser'),pass=id('accountPass'),mail=id('accountEmail'),name=id('accountName'),code=id('accountEmailCode'),pic=id('captchaImg');
 tabs.querySelector('[data-auth=token]').textContent='成员登录码';
 id('tok').placeholder='粘贴管理员提供的登录码';
 const original=login.querySelector('a[href="/manual"]');
 if(original)original.replaceWith(guide());
 const shortcuts=el('div','u18-links','');
 shortcuts.innerHTML='<a href="/#join" target="_blank" rel="noopener">受邀加入团队</a><a href="/#demo" target="_blank" rel="noopener">免注册体验 →</a>';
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
 if(location.search==='?entry=member'&&!pendingInvite&&!TOKEN){tabs.querySelector('[data-auth=token]').click()}
 sync();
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
  row.append(tour,guide('使用帮助'));strip.append(row);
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
  lead.textContent='自己发起项目，先选一个模板。收到队友的邀请，直接使用「加入团队」。只做分工和验收，打开网页就够了。';
  lead.after(guide('第一次使用？打开新手指南 ↗'));
 }
}
if(welcome)new MutationObserver(intro).observe(welcome,{attributes:true,attributeFilter:['hidden'],childList:true});
intro();desk();
})();
