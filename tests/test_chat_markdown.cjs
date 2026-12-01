/* 团队对话 Markdown：格式识别与转义（网页与 Studio 共用的 shared/chat_markdown.js）。 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ctx = vm.createContext({window: {}, document: {addEventListener() {}}});
vm.runInContext(fs.readFileSync('shared/chat_markdown.js', 'utf8') + ';this.md = chatMarkdown;', ctx);
const md = (t, members = ['张三']) => ctx.md(t, {members});

const out = md('## 标题\n**粗** *斜* ~~删~~ `code` #12 @张三的Agent\n- a\n  - b\n- [x] 完成\n1. 一\n> 引用\n\n| A | B |\n|:-|-:|\n| 1 | 2 |\n\n---\n```js\nlet a = 1\n```');
for (const frag of ['<div class="md-h md-h2">标题</div>', '<b>粗</b>', '<i>斜</i>', '<s>删</s>', '<code class="md-ic">code</code>',
  '<span class="md-ref">#12</span>', '<span class="md-at">@张三的Agent</span>', '<ul><li>a<ul><li>b</li></ul></li>',
  'type="checkbox" disabled checked', '<ol><li>一</li></ol>', '<blockquote class="md-quote">', '<th class="md-al-r">B</th>',
  '<hr class="md-hr">', '<div class="md-code">', 'let a = 1'])
  assert.ok(out.includes(frag), 'missing ' + frag);

const evil = md('<img src=x onerror=alert(1)> [x](javascript:alert(1)) <script>alert(1)</script> " onmouseover="x [ok](https://a.b/?q="x")');
assert.ok(!/<img|<script|href="javascript/i.test(evil), evil);
assert.ok(!/onmouseover="x/.test(evil.replace(/&quot;/g, '')) || !evil.includes('" onmouseover'), evil);
assert.ok(evil.includes('href="https://a.b/?q=&quot;x&quot;"'), evil);
assert.ok(md("it's &#39; #5").includes('<span class="md-ref">#5</span>'));
assert.ok(!md('a_b_c snake_case').includes('<i>'));
assert.ok(!md('```\nunclosed <b>').includes('<b>'));
console.log('Chat markdown formatting and escaping checks passed');
