// 构建并写入 hub/web：替换两份页面和 v4/desk16 下的资源，删除不再引用的旧哈希文件。
// 评审场景摘要沿用当前已发布的 core，避免重新构建时丢掉专属评审界面。
import { execFileSync } from 'node:child_process';
import { copyFile, mkdir, readdir, readFile, rm } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const root = new URL('./', import.meta.url), web = new URL('../../hub/web/', import.meta.url), assets = 'v4/desk16/';
const current = (await readdir(new URL(assets, web))).find(name => /^core-[0-9a-f]{12}\.js$/.test(name));
const scope = current && (await readFile(new URL(assets + current, web), 'utf8')).match(/join\(""\)==="([0-9a-f]{64})"/)?.[1];
await rm(new URL('dist/', root), { recursive: true, force: true });
execFileSync(process.execPath, ['build.mjs'], { cwd: fileURLToPath(root), stdio: 'inherit',
  env: { ...process.env, TEAMAGENT_REVIEW_SCOPE_SHA256: process.env.TEAMAGENT_REVIEW_SCOPE_SHA256 ?? scope ?? '' } });
await mkdir(new URL(assets, web), { recursive: true });
const fresh = await readdir(new URL('dist/' + assets, root));
for (const name of fresh) await copyFile(new URL('dist/' + assets + name, root), new URL(assets + name, web));
for (const name of ['index.html', 'landing.html']) await copyFile(new URL('dist/' + name, root), new URL(name, web));
for (const name of await readdir(new URL(assets, web))) if (!fresh.includes(name)) await rm(new URL(assets + name, web));
console.log('hub/web updated');
