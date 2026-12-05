/* Exercise the actual chat code with deliberately reordered network responses. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const elements = new Map();
const el = id => {
  if (!elements.has(id)) elements.set(id, {value: '', addEventListener() {}, focus() {}});
  return elements.get(id);
};
const ctx = vm.createContext({$: el, TOKEN: 'test', ME: {id: 1}, O: null,
  PROJECT_ID: 'default', workspaceDraftScope: () => 'tm_draft_v1/member/team/1/',
  document: {querySelectorAll: () => [], addEventListener() {}}, setInterval() {}, toast() {}, console});
vm.runInContext(fs.readFileSync('hub/web/chat.js', 'utf8'), ctx);
vm.runInContext('appendMsgs = rows => CH.list.push(...rows); setThinking = () => {}; renderAll = () => {};', ctx);

(async () => {
  const pending = [];
  ctx.api = () => new Promise(resolve => pending.push(resolve));
  const p1 = vm.runInContext('pollChat(false)', ctx);
  const p2 = vm.runInContext('pollChat(false)', ctx);
  pending[1]({ok: true, messages: [{id: 1}, {id: 2}, {id: 3}]});
  await p2;
  pending[0]({ok: true, messages: [{id: 1}, {id: 2}]});
  await p1;
  assert.equal(vm.runInContext('JSON.stringify(CH.list.map(m => m.id))', ctx), '[1,2,3]');
  assert.equal(vm.runInContext('CH.chatLast', ctx), 3);
  el('chatin').value = 'one message';
  let posts = 0;
  ctx.api = (path, body) => { if (body) posts++; return new Promise(resolve => pending.push(resolve)); };
  const sending = vm.runInContext('send()', ctx);
  await vm.runInContext('send()', ctx);
  assert.equal(posts, 1, 'Repeated Enter must not send twice while pending');
  pending[2]({ok: false, error: 'test failure'});
  await sending;
  assert.equal(vm.runInContext('CH.sending', ctx), false);
  assert.equal(el('chatin').value, 'one message');

  const targets = [];
  ctx.api = async (path, body) => { targets.push(body); return {ok: false, error: 'test failure'}; };
  const enter = {key: 'Enter', preventDefault() {}};
  el('askwho').value = '17';
  await el('chatin').onkeydown({...enter, isComposing: true});
  assert.equal(targets.length, 0, 'Confirming an IME composition must not send the message');
  await el('chatin').onkeydown(enter);
  await el('chatsend').onclick();
  el('askwho').value = 'cloud';
  await el('chatin').onkeydown(enter);
  el('askwho').value = '';
  await el('chatsend').onclick();
  assert.equal(JSON.stringify(targets), JSON.stringify([
    {text: 'one message', ask_agent: 17}, {text: 'one message', ask_agent: 17},
    {text: 'one message', ask_ai: true}, {text: 'one message', ask_ai: false},
  ]));
  console.log('Chat response ordering, duplicate sends, and recipient routing checks passed');
})().catch(err => { console.error(err); process.exitCode = 1; });
