import { test } from 'node:test';
import { strict as assert } from 'node:assert';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { Script } from 'node:vm';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
execFileSync(process.execPath, ['build.mjs'], { cwd: new URL('./', import.meta.url) });
const landing = read('dist/landing.html');
const app = read('dist/index.html');

test('all seven assets exist, match their hashes and are loaded by their pages', () => {
  const names = new Set();
  for (const html of [landing, app]) {
    assert.doesNotMatch(html, /\{\{[A-Z_]+\}\}/);
    for (const [, file, hash] of html.matchAll(/(?:href|src)="\/s\/(v4\/desk16\/\w+-([0-9a-f]{12})\.(?:js|css))"/g)) {
      const data = read('dist/' + file);
      assert.equal(createHash('sha256').update(data).digest('hex').slice(0, 12), hash);
      assert.equal(html.split('/s/' + file + '"').length, 3, file + ' preload + tag');
      if (file.endsWith('.js') && !file.includes('workspaces-')) new Script(data);
      names.add(file);
    }
  }
  assert.equal(names.size, 7);
});

test('visitor, invited member and signup entry points are present', () => {
  assert.deepEqual([...landing.matchAll(/<button [^>]*data-demo="(\w+)"/g)].map(m => m[1]).sort(), ['event','math','paper','web']);
  for (const hash of ['#demo','#join','#help']) assert.ok(landing.includes('href="' + hash + '"'));
  for (const id of ['accountForm','tokenForm','accountEmailCode','tok']) assert.ok(app.includes('id="' + id + '"'));
});

test('review scope uses a build setting and never ships an unexpanded marker', () => {
  const path = app.match(/\/s\/(v4\/desk16\/core-[a-f0-9]+\.js)/)[1];
  const js = read('dist/' + path);
  assert.doesNotMatch(js, /__REVIEW_SCOPE_SHA256__/);
  assert.ok(js.includes('join("")===' + JSON.stringify(process.env.TEAMAGENT_REVIEW_SCOPE_SHA256 || '')));
});

test('trial assignment follows the skills the visitor sets', () => {
  const src = read('src/demo.js');
  const code = src.slice(src.indexOf('const words='), src.indexOf('let S=null'));
  const run = people => new Script(code + '\nassign(tasks,people)').runInNewContext({ people,
    tasks: [{need:['Python']},{need:['论文写作']},{need:['Python']}] }).map(x => x.who);
  assert.deepEqual([...run([{skills:['论文写作']},{skills:['Python']}])], [1,0,1]);
  assert.deepEqual([...run([{skills:['Python']},{skills:['论文写作']}])], [0,1,0]);
});

test('every trial scene has a reviewable flaw and a fixed version', () => {
  const src = read('src/demo.js');
  const scenes = new Script('(' + src.slice(src.indexOf('const SCENES=') + 13, src.indexOf('const calm=')).trim().replace(/;$/, '') + ')').runInNewContext({});
  for (const [k, c] of Object.entries(scenes)) {
    assert.ok(c.review.checks[c.review.bad], k);
    assert.notDeepEqual(c.review.rows, c.review.fix, k);
    assert.equal(c.ask.opts.length, 2);
    assert.ok(c.tasks[c.review.i]);
  }
});

test('interactive readyState waits for deferred welcome code', () => {
  const src = read('src/core.js');
  const boot = src.slice(src.indexOf('const _startAccounts ='),src.indexOf('/* 第 14 段：图形验证码'));
  const calls = [];
  const document = { readyState: 'interactive', addEventListener: (name, fn, opts) => calls.push([name, typeof fn, opts.once]) };
  new Script(boot).runInNewContext({document});
  assert.deepEqual(calls, [['DOMContentLoaded','function',true]]);
});

test('every trial scene opens the matching kickoff scene', () => {
  const kick = read('src/kickoff.js');
  const KO = new Script('(' + kick.slice(kick.indexOf('const KO_SCENES = ') + 18, kick.indexOf("const KO_KEY")).trim().replace(/;$/, '') + ')').runInNewContext({});
  for (const key of ['event','math','web','paper']) assert.ok(KO[key], key);
  for (const [k, s] of Object.entries(KO)) {
    assert.ok(['general','dev','research'].includes(s.kind), k);
    assert.ok(s.fields.length && s.skills.length && s.roles.length, k);
  }
});
