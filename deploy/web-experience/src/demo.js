(()=>{
'use strict';
/* 免注册体验：一次可操作的模拟协作。分工按你设置的特长实时计算；AI 与队友的产出是预先写好的示例，页面里有说明。
   help / join 两个入口也在这里。 */
const SCENES={
 event:{label:'活动筹备',title:'校园创意市集',goal:'周六在图书馆前办一场 20 个摊位的创意市集，预算 3000 元',reqs:['图书馆前广场，10:00–16:00','预算 3000 元以内','需要学生处审批'],file:'场地使用规定.pdf',
  me:['场地沟通','活动策划'],pool:['场地沟通','活动策划','文案写作','海报设计','预算核算'],team:[['小周','文案写作、海报设计'],['小许','预算核算、物料采购']],
  tasks:[{t:'提交场地审批并确认动线',need:['场地沟通','活动策划'],who:'human',steps:['已和学生处确认材料清单','审批表已提交','回复：同意使用，需留 3 米消防通道']},
   {t:'撰写摊主招募通知',need:['文案写作'],who:'ai',steps:['读取场地规定和活动时间','写出初稿 420 字','按规定补充用电要求']},
   {t:'编制物料与预算表',need:['预算核算','物料采购'],who:'ai',steps:['列出 14 项物料','查询上次活动单价','汇总金额']}],
  ask:{from:'小周',text:'招募通知里，报名截止写周三还是周四？周四的话摊主更从容，但海报要压到周五才能印。',opts:[['周三 18:00 截止','收到，海报周四就能印，时间稳一些。'],['周四 18:00 截止','好，我先把海报底稿做完，名单一定就印。']]},
  review:{i:2,file:'市集预算表.xlsx',rows:[['帐篷租赁','20 顶 × 60 元','1200'],['桌椅','20 套 × 35 元','700'],['音响与电缆','1 批','480'],['海报与指示牌','1 批','360'],['应急物料','1 批','500']],total:'3240',checks:['每项都有数量和单价依据','合计不超过 3000 元预算','包含应急物料'],bad:1,why:'合计 3240 元，超出预算 240 元。',fix:[['帐篷租赁','18 顶 × 55 元（学生会自有 2 顶）','990'],['桌椅','20 套 × 35 元','700'],['音响与电缆','借用校广播站','200'],['海报与指示牌','1 批','360'],['应急物料','1 批','500']],fixTotal:'2750',note:'改用学生会自有的 2 顶帐篷，音响向广播站借用，合计 2750 元。'}},
 math:{label:'数学建模',title:'国赛模拟：共享单车调度',goal:'三天内完成共享单车调度题，提交论文和可运行代码',reqs:['论文 20 页以内','附代码与运行说明','三天内提交'],file:'赛题与附件数据.zip',
  me:['数学建模','优化算法'],pool:['数学建模','优化算法','Python','数据可视化','论文写作'],team:[['小周','Python、数据清洗'],['小许','论文写作、LaTeX']],
  tasks:[{t:'分析题意并建立调度模型',need:['数学建模','优化算法'],who:'human',steps:['整理约束：车辆数、站点容量、时间窗','确定目标：最小化缺车时长','写出整数规划形式']},
   {t:'清洗骑行数据并求解',need:['Python','数据清洗'],who:'ai',steps:['读取 12.6 万条骑行记录','剔除 1.8% 异常值','求解完成，缺车时长下降 23%']},
   {t:'撰写论文初稿',need:['论文写作','LaTeX'],who:'ai',steps:['搭好摘要与各节结构','插入 4 张结果图','生成参考文献']}],
  ask:{from:'小周',text:'附件里有 214 条骑行时长超过 24 小时。直接删掉，还是截断到 24 小时？会影响站点需求估计。',opts:[['删除，并在论文说明','好，我把剔除规则写进数据预处理一节。'],['截断到 24 小时','好，我再做一次敏感性分析，看看结论稳不稳。']]},
  review:{i:2,file:'论文初稿.pdf',rows:[['摘要','写明模型与主要结论','完成'],['结果','“缺车时长下降 32%”','完成'],['灵敏度分析','需求 ±10% 的影响','完成'],['参考文献','11 条','完成']],total:'18 页',checks:['不超过 20 页','正文数字与求解结果一致','有灵敏度分析'],bad:1,why:'论文写下降 32%，求解结果是 23%，数字写反了。',fix:[['摘要','写明模型与主要结论','完成'],['结果','“缺车时长下降 23%”（附运行记录）','已改'],['灵敏度分析','需求 ±10% 的影响','完成'],['参考文献','11 条','完成']],fixTotal:'18 页',note:'已对照运行记录逐个核对正文里的数字，改正 2 处。'}},
 web:{label:'软件研发',title:'自习室预约系统',goal:'做一个手机能用的自习室预约网页，支持预约、改期和取消',reqs:['同一座位不能重复预约','手机优先','周五前可以演示'],file:'需求说明.docx',
  me:['产品设计','测试'],pool:['产品设计','测试','前端','后端','数据库'],team:[['小周','前端、页面设计'],['小许','后端、数据库']],
  tasks:[{t:'确定流程与验收用例',need:['产品设计','测试'],who:'human',steps:['画出预约、改期、取消流程','写好 8 条验收用例','确认相邻时段可以连着约']},
   {t:'实现预约页面',need:['前端','页面设计'],who:'ai',steps:['生成座位图与时段选择','手机宽度下检查布局','接入预约接口']},
   {t:'实现时段冲突检测',need:['后端','数据库'],who:'ai',steps:['建表并写预约接口','运行测试 7 项通过','提交代码']}],
  ask:{from:'小许',text:'用户迟到多久自动释放座位？这会影响数据库里状态的设计。',opts:[['迟到 15 分钟释放','好，加一个定时任务，到点改成已释放。'],['不自动释放，由管理员处理','好，我给管理端加一个手动释放按钮。']]},
  review:{i:2,file:'接口测试记录',rows:[['09:00–10:00 预约','返回 201','通过'],['同一时段再次预约','返回 409','通过'],['两人同时提交','都返回 201','通过'],['取消后重新预约','返回 201','通过']],total:'4 项',checks:['重复预约会被拒绝','两人同时提交时只有一人成功','取消后可以重新预约'],bad:1,why:'两人同时提交都成功了，座位会被重复占用。',fix:[['09:00–10:00 预约','返回 201','通过'],['同一时段再次预约','返回 409','通过'],['两人同时提交','一个 201，一个 409','通过'],['取消后重新预约','返回 201','通过']],fixTotal:'4 项',note:'在数据库加了座位与时段的唯一约束，并补上并发测试。'}},
 paper:{label:'科研论文',title:'校园通勤方式调研',goal:'比较通勤距离对学生出行方式的影响，写成一篇课程论文',reqs:['样本不少于 200 份','不收集身份信息','两周内完成初稿'],file:'已有文献 8 篇.zip',
  me:['研究设计','访谈'],pool:['研究设计','访谈','统计分析','文献综述','论文写作'],team:[['小周','统计分析、Python'],['小许','文献综述、论文写作']],
  tasks:[{t:'确定研究问题与问卷',need:['研究设计','访谈'],who:'human',steps:['提出两个假设','设计 12 题匿名问卷','预调查 15 人并修改措辞']},
   {t:'清洗数据并检验假设',need:['统计分析','Python'],who:'ai',steps:['收到 236 份有效问卷','完成卡方检验','生成 3 张图表']},
   {t:'整理文献并写综述',need:['文献综述','论文写作'],who:'ai',steps:['归纳 8 篇文献的方法','写出综述 1800 字','标注引用位置']}],
  ask:{from:'小周',text:'有 19 份问卷没填通勤距离。删掉以后还有 217 份，够不够？还是按宿舍区估算？',opts:[['删除，保留 217 份','好，超过 200 份的要求，我在方法里写明。'],['按宿舍区估算','好，我会单独做一次不含估算值的对照。']]},
  review:{i:2,file:'文献综述.docx',rows:[['步行距离阈值','引用 [3] 与 [5]','有出处'],['骑行意愿与天气','引用 [2]','有出处'],['“多数学生偏好公交”','未标注','—'],['研究空白','引用 [1] [7]','有出处']],total:'1800 字',checks:['覆盖已有的 8 篇文献','每个结论都有出处','指出研究空白'],bad:1,why:'“多数学生偏好公交”没有出处，不能直接写进论文。',fix:[['步行距离阈值','引用 [3] 与 [5]','有出处'],['骑行意愿与天气','引用 [2]','有出处'],['距离超过 3 公里后公交占比上升','引用 [6]，表 2','有出处'],['研究空白','引用 [1] [7]','有出处']],fixTotal:'1850 字',note:'改成文献 [6] 实际支持的表述，并标出表格位置。'}}
};
const calm=matchMedia('(prefers-reduced-motion: reduce)').matches;
const dlg=document.createElement('dialog');dlg.id='visit18';dlg.setAttribute('aria-labelledby','v18-heading');document.body.append(dlg);
const $=s=>dlg.querySelector(s),E=t=>String(t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const help=[
 ['从哪里开始','注册后选一个场景，写下目标和要求，上传资料，写清每个人擅长什么。AI 会据此拆任务并分给合适的人。'],
 ['我收到了邀请','直接打开邀请链接，按提示登录或注册，加入后就能看到分给你的任务。拿到 tm_ 开头的登录码时，用「成员登录码」入口，不要转发给别人。'],
 ['怎么交付和验收','在「我的待办」打开任务，填说明、传附件后提交。审核人逐条核对标准，通过或退回修改。'],
 ['需要安装软件吗','不需要，网页和手机都能用。想让 AI 在你的电脑上写代码、跑实验时，再按「接入指南」连接电脑。'],
 ['AI 费用与隐私','谁发起就用谁的额度，新用户有一份赠送额度。上传的资料会用于 AI 分工和写作，不要上传密钥或他人隐私。'],
 ['注册或登录遇到困难','看不清验证码可以点图换一张。收不到邮件时检查垃圾邮件，倒计时结束后可重发。忘记密码可以用绑定的邮箱找回。']
];
const action=(k,t,cls='')=>'<button type="button" class="'+cls+'" data-do="'+k+'">'+t+'</button>';
function shell(title,content,foot){
 dlg.classList.remove('sim');
 dlg.innerHTML='<div class="vbar"><b><img src="/s/brand.svg" width="25" height="25" alt="">TeamAgent <span> / '+title+'</span></b>'+action('close','关闭')+'</div><div class="vmain">'+content+'</div><div class="vfoot">'+foot+'</div>';
 if(!dlg.open)dlg.showModal();dlg.scrollTop=0;
 $('#v18-heading').tabIndex=-1;$('#v18-heading').focus({preventScroll:true});
}
function guide(join=false){
 if(join){
 shell('加入团队','<h2 id="v18-heading">你收到了哪种邀请？</h2><p>两种方式任选其一。登录码和邀请链接请妥善保管。</p><div class="vcard"><h3>邀请链接或邀请码</h3><p>直接打开管理员发来的链接，或粘贴在下方。之后用自己的账号登录或注册。</p><form id="vjoin"><input required type="password" spellcheck="false" maxlength="720" autocomplete="off" aria-label="邀请链接或邀请码" placeholder="粘贴邀请链接或邀请码"><button class="vgo" type="submit">继续</button></form><div role="alert"></div></div><div class="vcard"><h3>成员登录码</h3><p>如果收到 tm_ 开头的登录码，可直接进入成员登录页。</p><a href="/app?entry=member">使用成员登录码 →</a></div>','<a href="/app">账号登录</a>'+action('help','新手指南'));
 const input=$('#vjoin input'),submit=$('#vjoin button'),notice=$('[role=alert]');
 input.addEventListener('input',()=>{
  const member=input.value.trim().startsWith('tm_');
  submit.textContent=member?'转到成员登录':'继续';
  notice.textContent=member?'识别到成员登录码。新标签页会填入登录码，确认后再登录。':'';
 });
 $('#vjoin').onsubmit=e=>{
  e.preventDefault();
  const s=$('#vjoin input').value.trim();
  try{
   if(s.startsWith('tm_')){
    if(!/^tm_[a-f0-9]{32}_[a-f0-9]{32}$/.test(s)){
      notice.textContent='登录码长度或格式不对，请完整复制管理员发来的登录码。';return;
    }
    // Transfer only after a user click and an exact-origin handshake. No URL or storage copy.
    const child=window.open('/app?entry=member&handoff=1','_blank');
    if(!child){notice.textContent='浏览器未打开新页面，请使用下方成员入口并重新粘贴。';return}
    let timer;
    const stop=()=>{clearTimeout(timer);removeEventListener('message',give);dlg.removeEventListener('close',stop);submit.disabled=false};
    function give(ev){
     if(ev.origin!==location.origin||ev.source!==child||ev.data!=='ta-member-ready')return;
     if(dlg.open&&input.isConnected&&input.value.trim()===s){
      child.postMessage({memberCode:s},location.origin);input.value='';notice.textContent='请在新标签页确认登录。';submit.textContent='继续';
     }
     stop();
    }
    submit.disabled=true;timer=setTimeout(()=>{stop();notice.textContent='若新页面没有自动填写，请在成员登录页粘贴登录码。'},20000);
    addEventListener('message',give);dlg.addEventListener('close',stop);return;
   }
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
 shell('使用帮助','<h2 id="v18-heading">第一次使用 TeamAgent</h2><p>从建立团队，到验收第一份成果。</p>'+help.map(([k,v],i)=>'<details '+(!i?'open':'')+'><summary>'+k+'</summary><p>'+v+'</p></details>').join('')+'<p><a href="/connect">连接电脑和其他 AI 工具</a></p>',action('join','受邀加入')+action('try','免注册体验')+'<a class="vgo" href="/app?signup=1">创建团队 →</a>');
}

/* ---------- 模拟协作 ---------- */
const words=s=>s.split(/[、,，\s]+/).filter(Boolean);
/* 与真实产品同样的原则：先看特长匹配，再看谁手上活少 */
function assign(tasks,people){
 const load=people.map(()=>0);
 return tasks.map(task=>{
  let best=0,score=-1e9,hit=[];
  people.forEach((p,i)=>{
   const h=task.need.filter(n=>p.skills.some(s=>s.includes(n)||n.includes(s))),v=h.length*10-load[i]*4-i*.1;
   if(v>score){score=v;best=i;hit=h}
  });
  load[best]++;return {who:best,hit};
 });
}
let S=null,timers=[];
const later=(fn,ms)=>{const run=S;timers.push(setTimeout(()=>{if(S===run&&dlg.open)fn()},calm?Math.min(ms,60):ms))};
const stopSim=()=>{timers.forEach(clearTimeout);timers=[]};
function openDemo(key){
 stopSim();
 const c=SCENES[key]||SCENES.event;key=SCENES[key]?key:'event';
 S={key,c,goal:c.goal,people:[{name:'你',skills:[...c.me]},...c.team.map(([name,s])=>({name,skills:words(s)}))],phase:'setup',chat:[],fixed:false,ticks:[]};
 if(location.hash!=='#demo')history.replaceState(null,'','#demo');
 dlg.classList.add('sim');
 dlg.innerHTML='<div class="vbar"><b><img src="/s/brand.svg" width="25" height="25" alt="">免注册体验</b><div class="s-tabs">'+Object.entries(SCENES).map(([k,x])=>'<button type="button" data-scene="'+k+'" aria-pressed="'+(k===key)+'">'+x.label+'</button>').join('')+'</div>'+action('close','关闭')+'</div><div class="s-body"><section class="s-main"></section><aside class="s-side" aria-label="团队对话"><h3>团队对话</h3><div class="s-chat" aria-live="polite"></div></aside></div>';
 if(!dlg.open)dlg.showModal();
 say('提示','这里的分工按你填的特长现场计算。AI 和队友的产出是写好的示例，不会消耗额度，也不会上传你写的内容。','tip');
 setup();
}
const main=()=>$('.s-main');
function say(who,text,cls=''){
 const d=document.createElement('div');d.className='s-msg '+cls;d.innerHTML='<b>'+E(who)+'</b><p>'+E(text)+'</p>';
 $('.s-chat').append(d);d.scrollIntoView({block:'nearest'});
}
function setup(){
 const {c}=S;
 main().innerHTML='<h2 id="v18-heading">'+E(c.title)+'</h2><p>改一改目标和特长，再让 AI 分工，看看结果会怎么变。</p>'+
 '<label class="s-field"><span>想完成什么</span><textarea rows="2" maxlength="300" id="s-goal"></textarea></label>'+
 '<div class="s-field"><span>要求与资料</span><p class="s-chips">'+c.reqs.map(r=>'<i>'+E(r)+'</i>').join('')+'<i class="f">'+E(c.file)+'</i></p></div>'+
 '<div class="s-field"><span>你擅长（点选）</span><p class="s-chips">'+c.pool.map(s=>'<button type="button" data-skill="'+E(s)+'" aria-pressed="'+S.people[0].skills.includes(s)+'">'+E(s)+'</button>').join('')+'</p></div>'+
 '<div class="s-field"><span>队友擅长（可以改）</span>'+S.people.slice(1).map((p,i)=>'<label class="s-mate"><b>'+E(p.name)+'</b><input data-mate="'+(i+1)+'" maxlength="60" value="'+E(p.skills.join('、'))+'" aria-label="'+E(p.name)+'擅长什么"></label>').join('')+'</div>'+
 '<div class="s-act">'+action('plan','让 AI 分工','vgo')+'</div>';
 $('#s-goal').value=S.goal;
}
function plan(){
 S.goal=$('#s-goal').value.trim()||S.c.goal;
 dlg.querySelectorAll('[data-mate]').forEach(i=>{S.people[+i.dataset.mate].skills=words(i.value)});
 S.phase='plan';
 const steps=['阅读目标和 '+S.c.reqs.length+' 条要求','阅读资料：'+S.c.file,'对照每个人的特长','拆成任务并写验收标准'];
 main().innerHTML='<h2 id="v18-heading">AI 正在分工</h2><ol class="s-plan">'+steps.map(s=>'<li>'+E(s)+'</li>').join('')+'</ol>';
 const li=[...dlg.querySelectorAll('.s-plan li')];
 li.forEach((x,i)=>{later(()=>x.classList.add('on'),i*620);later(()=>x.classList.add('ok'),i*620+560)});
 later(()=>{S.plan=assign(S.c.tasks,S.people);S.prog=S.c.tasks.map(()=>0);board();say('云端 AI','已分好 '+S.c.tasks.length+' 项任务。每项写了分给谁和原因，不合适可以直接改负责人。','ai')},li.length*620+200);
}
function reason(i){const p=S.plan[i],n=S.people[p.who];return p.manual?'由你指定':p.hit.length?n.name+' 擅长'+p.hit.join('、'):'没有人擅长这类工作，先给手上任务最少的 '+n.name}
function board(){
 S.phase='board';
 main().innerHTML='<h2 id="v18-heading">'+E(S.c.title)+'</h2><p class="s-goal">'+E(S.goal)+'</p><ul class="s-tasks">'+S.c.tasks.map((t,i)=>'<li data-task="'+i+'"><div class="s-row"><strong>'+E(t.t)+'</strong><select aria-label="'+E(t.t)+'的负责人" data-owner="'+i+'">'+S.people.map((p,k)=>'<option value="'+k+'"'+(k===S.plan[i].who?' selected':'')+'>'+E(p.name)+'</option>').join('')+'</select></div><p class="s-why">'+E(reason(i))+'</p><div class="s-bar"><i></i></div><p class="s-log">等待开始</p></li>').join('')+'</ul><div class="s-act">'+action('again','改特长，重新分工')+action('run','确认，开始执行','vgo')+'</div>';
}
function run(){
 S.phase='run';dlg.querySelectorAll('[data-owner]').forEach(s=>{s.disabled=true});
 $('.s-act').innerHTML='<span class="s-status">执行中，各自的 Agent 会实时汇报</span>';
 S.c.tasks.forEach((t,i)=>{
  const who=S.people[S.plan[i].who].name,li=$('[data-task="'+i+'"]');
  t.steps.forEach((s,k)=>later(()=>{
   S.prog[i]=Math.round((k+1)/t.steps.length*100);
   li.querySelector('.s-bar i').style.transform='scaleX('+S.prog[i]/100+')';
   li.querySelector('.s-log').textContent=(t.who==='ai'?who+' 的 Agent：':who+'：')+s;
   if(k===t.steps.length-1){li.classList.add('done');if(i===S.c.review.i)li.querySelector('.s-log').textContent='已提交，等你验收'}
  },900+k*1500+i*450));
 });
 later(ask,2700);
 later(()=>{S.ranOut=true;ready()},900+2*1500+3*450+300);
}
function ask(){
 const a=S.c.ask;say(a.from,a.text,'ask');
 const d=document.createElement('div');d.className='s-opts';
 d.innerHTML=a.opts.map((o,i)=>'<button type="button" data-ans="'+i+'">'+E(o[0])+'</button>').join('');
 $('.s-chat').append(d);d.scrollIntoView({block:'nearest'});
}
function ready(){
 if(!S.ranOut||S.phase!=='run')return;
 const bar=$('.s-act');
 bar.innerHTML=S.answered===undefined?'<span class="s-status">'+E(S.c.ask.from)+'在等你回答一个问题，在团队对话里</span>':'<span class="s-status">有一份成果等你验收</span>'+action('review','去验收','vgo');
}
function review(){
 S.phase='review';const r=S.c.review,rows=S.fixed?r.fix:r.rows,who=S.people[S.plan[r.i].who].name;
 main().innerHTML='<h2 id="v18-heading">验收：'+E(S.c.tasks[r.i].t)+'</h2><p>'+E(who)+' 的 Agent 提交了 '+E(r.file)+(S.fixed?'（第 2 版）':'')+'。对照标准逐条核对，AI 的产出也会出错。</p>'+
 (S.fixed?'<p class="s-note">'+E(r.note)+'</p>':'')+
 '<table class="s-table"><tbody>'+rows.map(x=>'<tr>'+x.map(y=>'<td>'+E(y)+'</td>').join('')+'</tr>').join('')+'<tr><th colspan="2">合计</th><th>'+E(S.fixed?r.fixTotal:r.total)+'</th></tr></tbody></table>'+
 '<fieldset class="s-checks"><legend>符合哪些标准</legend>'+r.checks.map((x,i)=>'<label><input type="checkbox" data-check="'+i+'">'+E(x)+'</label>').join('')+'</fieldset><p class="s-warn" role="alert"></p>'+
 '<div class="s-act">'+action('reject','退回修改')+action('pass','通过','vgo')+'</div>';
 main().scrollTop=0;
}
function judge(pass){
 const r=S.c.review,w=$('.s-warn'),all=[...dlg.querySelectorAll('[data-check]')].every(x=>x.checked);
 if(pass&&!S.fixed){w.textContent=all?'再看一眼：'+r.why+' 真实项目里，这样通过会把错误带到后面。':'还有标准没有勾选，不符合的话应该退回修改。';return}
 if(pass&&!all){w.textContent='请先逐条勾选已核对的标准。';return}
 if(!pass&&S.fixed){w.textContent='这一版已经改好了，核对后可以通过。';return}
 if(!pass){
  const who=S.people[S.plan[r.i].who].name;
  say('你','退回「'+S.c.tasks[r.i].t+'」：'+r.why);main().innerHTML='<h2 id="v18-heading">已退回，正在修改</h2><p>'+E(r.why)+'</p><div class="s-bar busy"><i></i></div>';
  later(()=>{S.fixed=true;say(who+' 的 Agent',r.note,'ai');review()},2200);return;
 }
 finish();
}
function finish(){
 S.phase='done';
 const mine=S.c.tasks.filter((_,i)=>S.plan[i].who===0).length;
 main().innerHTML='<h2 id="v18-heading">项目完成</h2><ul class="s-sum"><li>AI 按特长分了 '+S.c.tasks.length+' 项任务，你负责 '+mine+' 项</li><li>你回答了 '+E(S.c.ask.from)+' 的问题：'+E(S.c.ask.opts[S.answered][0])+'</li><li>你退回了一处错误，第 2 版验收通过</li></ul><p>注册后可以带着刚才的目标和特长直接开始，换成你自己的题目和资料。</p><div class="s-act">'+action('again','再试一次')+'<a class="vgo" data-carry href="/app?signup=1&scene='+S.key+'">用我的内容创建团队</a></div>';
 say('云端 AI','三项任务都已验收，成果已归档到资料库。','ai');
}
dlg.addEventListener('click',e=>{
 const b=e.target.closest('button,a[data-carry]');if(!b)return;
 if(b.dataset.scene)return openDemo(b.dataset.scene);
 if(b.dataset.skill){const s=S.people[0].skills,i=s.indexOf(b.dataset.skill);if(i<0)s.push(b.dataset.skill);else s.splice(i,1);b.setAttribute('aria-pressed',i<0);return}
 if(b.dataset.ans){S.answered=+b.dataset.ans;const o=S.c.ask.opts[S.answered];b.parentElement.remove();say('你',o[0],'me');later(()=>say(S.c.ask.from,o[1]),700);ready();return}
 if(b.hasAttribute('data-carry')){try{sessionStorage.setItem('ta_demo_draft',JSON.stringify({scene:S.key,brief:S.goal===S.c.goal?'':S.goal,skills:S.people[0].skills}))}catch{}return}
 switch(b.dataset.do){
  case 'close':dismiss();break;
  case 'help':guide();break;
  case 'join':guide(true);break;
  case 'try':openDemo('event');break;
  case 'plan':plan();break;
  case 'again':stopSim();S.fixed=false;S.ranOut=false;S.answered=undefined;$('.s-chat').replaceChildren();setup();break;
  case 'run':run();break;
  case 'review':review();break;
  case 'reject':judge(false);break;
  case 'pass':judge(true);break;
 }
});
dlg.addEventListener('change',e=>{const i=e.target.dataset?.owner;if(i!==undefined){S.plan[i]={who:+e.target.value,hit:[],manual:true};e.target.closest('li').querySelector('.s-why').textContent=reason(i)}});
function dismiss(){if(dlg.open)dlg.close();if(['#help','#join','#demo'].includes(location.hash))history.replaceState(null,'',location.pathname+location.search)}
function route(){
 if(location.hash==='#demo'){if(!dlg.open)openDemo('event')}
 else if(location.hash==='#help'||location.hash==='#join')guide(location.hash==='#join');
}
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-demo],[data-join],[data-help]');if(!b||e.ctrlKey||e.metaKey)return;
 e.preventDefault();
 if(b.hasAttribute('data-demo'))openDemo(b.dataset.demo);else guide(b.hasAttribute('data-join'));
});
dlg.addEventListener('cancel',e=>{e.preventDefault();dismiss()});
dlg.addEventListener('close',()=>{stopSim();S=null;dlg.replaceChildren()});
addEventListener('hashchange',route);
route();
})();
