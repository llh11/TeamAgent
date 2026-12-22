import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { minify } from 'terser';

const root = new URL('./', import.meta.url);
const src = name => readFile(new URL('src/' + name, root), 'utf8');
const out = new URL('dist/', root);
const assets = 'v4/desk16/';
const sha = data => createHash('sha256').update(data).digest('hex');
const scope = process.env.TEAMAGENT_REVIEW_SCOPE_SHA256 || '';
if (scope && !/^[a-f0-9]{64}$/.test(scope)) throw Error('Expected a SHA-256 hex digest');
const fields = new Map();
const files = new Map();

async function compile(code, module = false) {
  const result = await minify(code, {
    module, ecma: 2022, compress: false, mangle: false,
    format: { comments: /^!|@license|@preserve/i }
  });
  return result.code;
}

function add(name, text) {
  const file = name.replace('.', '-' + sha(text).slice(0, 12) + '.');
  fields.set(name.toUpperCase().replace('.', '_'), file);
  files.set(assets + file, text);
}

function inlineCss(css) {
  return css.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\s+/g, ' ');
}

const core = (await src('core.js')).replace('__REVIEW_SCOPE_SHA256__', scope);
add('core.js', await compile(core));
add('entry.js', await compile(await src('entry.js')));
// Preserve the deployed line boundaries so the existing content-addressed URLs stay valid.
const features = (await compile(await src('features.js')))
  .replace(/;(?=TOUR\.(?:resume|save)=|function tourSteps\(\))/g, ';\n');
add('features.js', features + ';\n' + await compile(await src('kickoff.js')) + ';\n' + await compile(await src('onboarding.js')));
add('workspaces.js', await compile(await src('workspaces.js'), true));
const landing = await Promise.all(['demo.js', 'landing.js', 'site-views.js'].map(src));
add('landing.js', await compile(landing.join(';\n')));
for (const name of ['app.css', 'features.css']) add(name, await src(name));
fields.set('LANDING_CSS', inlineCss(await src('landing.css') + await src('demo.css')));
fields.set('ONBOARDING_CSS', inlineCss(await src('onboarding.css')));
for (const page of ['index.html', 'landing.html']) {
  const html = (await src(page)).replace(/\{\{([A-Z_]+)\}\}/g, (_, key) => {
    if (!fields.has(key)) throw Error('Unknown placeholder ' + key);
    return fields.get(key);
  });
  files.set(page, html);
}
await mkdir(new URL(assets, out), { recursive: true });
for (const [name, data] of files) {
  await writeFile(new URL(name, out), data);
  console.log(sha(data), name);
}
