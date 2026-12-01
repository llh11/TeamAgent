const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const context={};vm.createContext(context);
vm.runInContext(fs.readFileSync('shared/vendor/highlight.min.js','utf8')+'\n'+fs.readFileSync('shared/source_views.js','utf8'),context);
for(const [path,code] of [['a.js','const value = "safe";'],['a.py','def example():\n    return True'],['a.html','<div class="test">hello</div>'],['a.css','.test { color: red; }'],['a.json','{"enabled": true}'],['a.sql','SELECT * FROM users;']]){
 const html=context.renderSource(path,code);assert.match(html,/hljs-/);assert(!html.includes('<div class="test">'));
}
for(const path of ['unknown.xyz','attack.html','a.js']){
 const html=context.renderSource(path,'<img src=x onerror=alert(1)>');assert(!html.includes('<img'));assert(html.includes('&lt;'));
}
assert.equal(context.renderSource('file.unknown','a < b && c > d'),'a &lt; b &amp;&amp; c &gt; d');
assert(!context.readableFields('{"reason":"<script>x</script>"}').includes('<script>'));
assert(context.readableFields({below_cny:0,model:''}).includes('额度阈值'));
console.log('Source highlighting, unknown language fallback and escaping checks passed');
