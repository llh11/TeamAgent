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
