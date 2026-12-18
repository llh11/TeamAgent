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
  assert.deepEqual([...landing.matchAll(/<button [^>]*data-demo="(\d)"/g)].map(m => m[1]), ['0','1','2','3']);
  for (const hash of ['#demo','#join','#help']) assert.ok(landing.includes('href="' + hash + '"'));
  for (const id of ['accountForm','tokenForm','accountEmailCode','tok']) assert.ok(app.includes('id="' + id + '"'));
});

test('review scope uses a build setting and never ships an unexpanded marker', () => {
  const path = app.match(/\/s\/(v4\/desk16\/core-[a-f0-9]+\.js)/)[1];
  const js = read('dist/' + path);
  assert.doesNotMatch(js, /__REVIEW_SCOPE_SHA256__/);
  assert.ok(js.includes('join("")===' + JSON.stringify(process.env.TEAMAGENT_REVIEW_SCOPE_SHA256 || '')));
});

test('drafts are isolated per scene and expired records are pruned', () => {
  const src = read('src/demo.js');
  const logic = src.slice(src.indexOf('let direct='), src.indexOf('function record('));
  const storage = new Map();
  const context = {
    sessionStorage: {
      getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value),
      removeItem: key => storage.delete(key)
    },
    cases: Array.from({length:4}, () => ({7:'initial'}))
  };
  const run = code => new Script(logic + '\n' + code).runInNewContext({...context});
  run("draft='A';keep();recall(1);draft='B';keep()");
  assert.equal(run('recall(0);draft'), 'A');
  assert.equal(run('recall(1);draft'), 'B');
  const [key, raw] = [...storage][0];
  const data = JSON.parse(raw);
  data.items[0].at -= 3600001;
  storage.set(key, JSON.stringify(data));
  assert.equal(run('recall(0);draft'), 'initial');
  assert.deepEqual(Object.keys(JSON.parse(storage.get(key)).items), ['1']);
  storage.set(key, '{');
  assert.equal(run('recall(0);draft'), 'initial');
});

test('interactive readyState waits for deferred welcome code', () => {
  const src = read('src/core.js');
  const boot = src.slice(src.indexOf('const _startAccounts ='),src.indexOf('/* 第 14 段：图形验证码'));
  const calls = [];
  const document = { readyState: 'interactive', addEventListener: (name, fn, opts) => calls.push([name, typeof fn, opts.once]) };
  new Script(boot).runInNewContext({document});
  assert.deepEqual(calls, [['DOMContentLoaded','function',true]]);
});

test('all trial routes have a matching team template', () => {
  const js = read('src/features.js');
  const scene = js.slice(js.indexOf('function wlScene()'),js.indexOf('const WL_TEMPLATES ='));
  const demo = read('src/demo.js');
  const names = new Script(demo.match(/const keys=(\[.*?\]);/)[1]).runInNewContext({});
  assert.equal(names.length,4);
  for(const key of [...names,'unknown']){
    const result = new Script(scene + '\nwlScene()').runInNewContext({URLSearchParams,location:{search:'?scene='+key}});
    assert.equal(result, key === 'unknown' ? '' : key);
    if(result) assert.match(js, new RegExp('^\\s*'+key+':\\s*\\{label:', 'm'));
  }
});
