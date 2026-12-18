(()=>{
'use strict';
const cases=[
 ['活动筹备','校园创意市集','周六在图书馆前举办 20 个摊位的创意市集。','确认场地和动线','撰写招募通知','安排签到与撤场','招募通知','本周六 10:00–16:00，图书馆前广场。面向全校招募 20 个原创摊位，周四 18:00 前提交作品介绍和用电需求。','写明举办时间和地点','列出名额与报名截止时间'],
 ['方案写作','社区共享书架提案','用 3,000 元预算，在社区布置两处共享书架。','走访居民收集需求','编制预算表','整理提案与汇报稿','预算摘要','书架 2 组 × 800 元，首批图书 100 册 × 12 元，标签及耗材 200 元。合计 3,000 元。','包含书架、图书和耗材','合计控制在预算以内'],
 ['软件研发','小组预约系统','为自习室做一个可以预约、改期和取消的网页。','设计预约页面','实现时段冲突检测','联调并验证取消流程','接口测试记录','同一座位 09:00–10:00 预约成功。重复预约返回 409。10:00–11:00 相邻时段预约成功，取消后可重新预约。','拒绝重复预约','允许相邻时段预约'],
 ['科研论文','校园通勤方式调研','比较不同通勤距离下，学生对步行和骑行的选择。','确定研究问题','设计匿名问卷','汇总分组结果与局限','问卷草稿','Q1 单程距离（1 公里以内、1–3 公里、3 公里以上）。Q2 最常用方式（步行、骑行、公交、其他）。不采集姓名、学号或住址。','覆盖距离和通勤方式','避免采集身份信息']
];
const names=['小林','小周','小许'];
const dlg=document.createElement('dialog');dlg.id='visit18';dlg.setAttribute('aria-labelledby','v18-heading');
document.body.append(dlg);
const $=s=>dlg.querySelector(s);
const help=[
 ['我想创建团队','注册账号后，选择场景模板，或填写团队名称和项目目标。进入团队后，在「团队设置」的「成员与邀请」中生成邀请链接。每位同事使用自己的邀请链接。'],
 ['我收到了邀请','直接打开邀请链接，按页面提示登录或注册。如果收到的是 tm_ 开头的成员登录码，请使用「成员登录码」入口。登录码可用于访问团队，请勿公开。'],
 ['如何分工和交付','在「任务」里新建任务，写下负责人、交付时间和验收标准。成员从「我的待办」找到任务，提交说明和附件。负责人核对标准后通过或退回修改。'],
 ['是否需要安装软件','网页即可分工、讨论、上传文件和验收。需要 AI 在电脑上写代码、运行实验时，再从右上角用户菜单下载电脑端或接入外部工具。'],
 ['AI 费用与隐私','官网试用仅在当前窗口模拟。真实工作台中，让 AI 拆任务或回答问题可能消耗模型额度。发送前请核对收件人和资料权限，避免上传密钥或私人信息。'],
 ['注册或登录遇到困难','看不清图形验证码时可点击换图。收不到邮件时请核对邮箱地址、检查垃圾邮件，倒计时结束后可重新发送。已注册的账号可以点击「忘记密码」。']
];
let scene=0,phase=0,owner=1,draft='';
const action=(k,t,cls='')=>'<button type="button" class="'+cls+'" data-do="'+k+'">'+t+'</button>';
function shell(title,content,foot){
 dlg.innerHTML='<div class="vbar"><b><img src="/s/brand.svg" width="25" height="25" alt="">TeamAgent <span> / '+title+'</span></b>'+action('close','关闭')+'</div><div class="vmain">'+content+'</div><div class="vfoot">'+foot+'</div>';
 if(!dlg.open)dlg.showModal();dlg.scrollTop=0;
 $('#v18-heading').tabIndex=-1;$('#v18-heading').focus({preventScroll:true});
}
function guide(join=false){
 if(join){
 shell('加入团队','<h2 id="v18-heading">你收到了哪种邀请？</h2><p>两种方式任选其一。登录码和邀请链接请妥善保管。</p><div class="vcard"><h3>邀请链接或邀请码</h3><p>直接打开管理员发来的链接，或粘贴在下方。之后用自己的账号登录或注册。</p><form id="vjoin"><input required type="password" spellcheck="false" maxlength="720" autocomplete="off" aria-label="邀请链接或邀请码" placeholder="粘贴邀请链接或邀请码"><button class="vgo" type="submit">继续</button></form><div role="alert"></div></div><div class="vcard"><h3>成员登录码</h3><p>如果收到 tm_ 开头的登录码，可直接进入成员登录页。</p><a href="/app?entry=member">使用成员登录码 →</a></div>','<a href="/app">账号登录</a>'+action('help','新手指南'));
 $('#vjoin').onsubmit=e=>{
  e.preventDefault();
  const s=$('#vjoin input').value.trim();
  try{
   let code=s;
   if(/^https?:/i.test(s)){
    const u=new URL(s);if(u.hostname!==location.hostname&&u.hostname!=='teamagents.top')throw Error();
    code=new URLSearchParams(u.hash.slice(1)).get('invite')||u.searchParams.get('invite')||'';
   }
   if(!/^[a-zA-Z0-9_-]{5,240}$/.test(code)||code.startsWith('tm_'))throw Error();
   location.assign('/app#invite='+encodeURIComponent(code));
  }catch{$('[role=alert]').textContent='请核对本站的邀请链接或邀请码。成员登录码请用下方入口。'}
 };return;
 }
 shell('使用帮助','<h2 id="v18-heading">第一次使用 TeamAgent</h2><p>从建立团队，到验收第一份成果。</p>'+help.map(([k,v],i)=>'<details '+(!i?'open':'')+'><summary>'+k+'</summary><p>'+v+'</p></details>').join('')+'<p><a href="/manual" target="_blank" rel="noopener">开发者与 AI 协作手册 ↗</a></p>',action('join','受邀加入')+action('try','免注册体验')+'<a class="vgo" href="/app?signup=1">创建团队 →</a>');
}
function draw(){
 const c=cases[scene],labels=['拆解目标','分配任务','提交成果','核对验收','完成体验'];
 const steps=labels.slice(0,4).map((s,i)=>'<span class="'+(i===phase?'vnow':i<phase?'vdone':'')+'"><b>'+(phase>i?'✓':'0'+(i+1))+'</b>'+s+'</span>').join('');
 let pane='',desc='',cta='';
 if(!phase){
 desc='选一个场景，看看团队怎样一起完成工作。';
 pane='<div class="vchoices">'+cases.map((x,i)=>'<button data-case="'+i+'" aria-pressed="'+(i===scene)+'">'+x[0]+'</button>').join('')+'</div><div class="vbrief"><small>项目目标</small><h3>'+c[1]+'</h3><p>'+c[2]+'</p><div class="vgraph" aria-hidden="true"><b>目标</b><i></i><b>AI 拆解</b><i></i><b>3 项任务</b></div></div>';
 cta='模拟 AI 拆解 →';
 }else if(phase===1){
 desc='示例目标已拆成三项任务。试着给第二项换一位负责人。';
 pane='<div class="vlist">'+c.slice(3,6).map((t,i)=>'<div><small>0'+(i+1)+'</small><strong>'+t+'</strong>'+(i===1?'<select aria-label="第二项任务的负责人">'+names.map((n,k)=>'<option value="'+k+'" '+(k===owner?'selected':'')+'>'+n+'</option>').join('')+'</select>':'<b>'+names[i]+'</b>')+'</div>').join('')+'</div>';
 cta='确认分工 →';
 }else{
 desc=['','',names[owner]+' 已准备好一份示例成果。可编辑后提交，请勿填入真实私人信息。','以负责人身份查看成果，逐条勾选符合的标准。','你已完成一项任务的交付和验收，其他两项仍在进行。'][phase];
 pane='<div class="vbrief"><small>'+names[owner]+'　/　'+c[4]+'　·　'+['','','待提交','待验收','已通过'][phase]+'</small><h3>'+c[6]+'</h3>'+(phase===2?'<textarea id="v18draft" maxlength="420" aria-label="编辑示例成果" rows="4"></textarea>':'<p class="vsubmitted"></p>')+'</div>';
 if(phase===3)pane+='<div class="vchecks">'+c.slice(8).map(t=>'<label><input type="checkbox">'+t+'</label>').join('')+'</div>';
 if(phase===4)pane+='<div class="vfinal"><b>项目进度　1 / 3</b><progress max="3" value="1">1/3</progress></div>';
 cta=phase===2?'提交示例成果 →':'通过验收 ✓';
 }
 const back=phase===0?action('help','新手指南'):phase===4?action('try','再体验一次'):action('back',phase===3?'返回修改':'上一步');
 shell('免注册体验','<div class="vsteps">'+steps+'</div><h2 id="v18-heading">'+(phase===4?'一份成果，已验收':phase===0?'从一件想做的事开始':c[1])+'</h2><p>'+desc+'</p>'+pane+'<p class="vnote">模拟协作 · 仅在本窗口体验，不会创建团队或消耗 AI 额度</p>',back+(phase===4?'<a class="vgo" href="/app?signup=1">免费创建团队 →</a>':action('next',cta,'vgo')));
 if(phase===2){
  const edit=$('#v18draft');edit.value=draft;
  const validate=()=>{$('[data-do=next]').disabled=!edit.value.trim()};
  edit.oninput=()=>{draft=edit.value;validate()};validate();
 }else if(phase>=3)$('.vsubmitted').textContent=draft;
 if(phase===1)$('select').onchange=e=>owner=+e.target.value;
 if(phase===3){
  const b=$('[data-do=next]');b.disabled=true;
  $('.vchecks').onchange=()=>b.disabled=!!$('.vchecks input:not(:checked)');
 }
}
function openDemo(i=0){phase=0;owner=1;scene=i;draft=cases[i][7];draw()}
dlg.onclick=e=>{
 const b=e.target.closest('button');if(!b)return;
 if(b.hasAttribute('data-case')){scene=+b.dataset.case;draft=cases[scene][7];draw();$('[data-case="'+scene+'"]').focus({preventScroll:true});return}
 switch(b.dataset.do){
  case 'close':dlg.close();break;
  case 'help':guide();break;
  case 'join':guide(true);break;
  case 'try':openDemo(scene);break;
  case 'next':phase++;draw();break;
  case 'back':phase--;draw();break;
 }
};
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-demo],[data-join],[data-help]');if(!b||e.ctrlKey||e.metaKey)return;
 e.preventDefault();
 if(b.hasAttribute('data-demo'))openDemo(Number(b.dataset.demo));else guide(b.hasAttribute('data-join'));
});
const start=document.querySelector('#start .cta a');
function role(r){
 start.removeAttribute('data-join');
 start.href=r==='member'?'#join':r==='admin'?'/app?signup=1':'#skill';
 if(r==='member')start.setAttribute('data-join','');
 start.firstChild.textContent=r==='member'?'受邀加入团队':r==='admin'?'免费创建团队':'查看接入步骤';
}
document.querySelectorAll('[data-role]').forEach(b=>b.addEventListener('click',()=>role(b.dataset.role)));role('admin');
function route(){if(location.hash==='#help')guide();if(location.hash==='#join')guide(true);if(location.hash==='#demo')openDemo()}
dlg.addEventListener('close',()=>{dlg.replaceChildren();draft='';if(['#help','#join','#demo'].includes(location.hash))history.replaceState(null,'',location.pathname+location.search)});
addEventListener('hashchange',route);route();
})();
