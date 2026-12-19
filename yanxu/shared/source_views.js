/* Common, escaped rendering for both clients. Highlight.js is bundled offline. */
function sourceEscape(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function renderSource(path,text){
 const ext=String(path).split('.').pop().toLowerCase();
 const languages={js:'javascript',cjs:'javascript',mjs:'javascript',jsx:'javascript',ts:'typescript',tsx:'typescript',py:'python',html:'xml',htm:'xml',svg:'xml',xml:'xml',css:'css',json:'json',yaml:'yaml',yml:'yaml',md:'markdown',sh:'bash',bat:'dos',ps1:'powershell',sql:'sql',php:'php',c:'c',h:'c',cpp:'cpp',java:'java',go:'go',rs:'rust',ini:'ini',toml:'ini',txt:'plaintext'};
 const language=languages[ext],safe=sourceEscape(text);
 if(!language||typeof hljs==='undefined'||!hljs.getLanguage(language))return safe;
 try{return hljs.highlight(String(text),{language,ignoreIllegals:true}).value;}catch{return safe;}
}
function readableFields(value,depth=0){
 if(typeof value==='string'){try{value=JSON.parse(value);}catch{return `<p>${sourceEscape(value)}</p>`;}}
 const labels={cny_per_unit:'人民币换算汇率',weekdays:'适用星期',effective_from:'生效日期',effective_to:'结束日期',below_cny:'额度阈值（元）',model:'模型',state:'状态',mode:'方向',enabled:'已启用',auto_share:'自动分享',context_chars:'检索字数',reason:'原因',reasons:'依据',score:'完整度',eligible:'达到门槛',successful_runs:'通过检查的运行',run_id:'运行编号',outcome:'检查结果',task:'任务',environment:'环境',duration:'用时（秒）',model_calls:'模型调用次数',checks:'检查',exit:'退出码',command:'命令',excerpt:'输出摘要',strategy_id:'策略编号',event:'事件',id:'编号',asset:'策略',actor:'操作者',validation:'重验方法',reuse_id:'引用编号',uses:'引用次数',status:'状态',input:'输入',output:'输出',cache_read:'缓存读取',cache_write:'缓存写入',in_cny:'输入单价',out_cny:'输出单价',cache_read_cny:'缓存读取单价',cache_write_cny:'缓存写入单价',periods:'计费时段',default:'默认',rules:'价格规则',name:'名称',start:'开始',end:'结束',timezone:'时区',price:'单价',input_per_million:'输入单价 / 百万',output_per_million:'输出单价 / 百万',start_hour:'开始时间',end_hour:'结束时间',currency:'币种',from:'开始',to:'结束',multiplier:'倍率'};
 const words={true:'是',false:'否',active:'已启用',candidate:'待验证',quarantined:'已隔离',balanced:'均衡',repair:'仅修复',checks_passed:'检查通过',incomplete:'记录未完备',failed:'检查失败'};
 if(value===null||value===undefined)return '<span>未设置</span>';
 if(typeof value!=='object'||depth>6)return sourceEscape(words[String(value)]||String(value));
 if(Array.isArray(value))return value.length?`<ul class="readable-list">${value.map(v=>`<li>${readableFields(v,depth+1)}</li>`).join('')}</ul>`:'<span>无</span>';
 return `<dl class="readable-fields">${Object.entries(value).map(([k,v])=>`<dt>${sourceEscape(labels[k]||k)}</dt><dd>${readableFields(v,depth+1)}</dd>`).join('')}</dl>`;
}
