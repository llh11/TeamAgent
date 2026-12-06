// 第 25 步：新增的 !important 必须在同一行写明理由（/* important: 理由 */），否则检查失败。
// 已有的 !important 记在 tests/css_important_baseline.json；减少后运行 python scripts/css_stats.py --baseline 更新基线。
const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')

const ROOT = path.resolve(__dirname, '..')
const BUILT = new Set(['app-bundle.css', 'features-bundle.css'])
const MIRRORS = new Set(['paper-views.css', 'human-views.css', 'issue-views.css', 'orchestration-views.css', 'chat-markdown.css', 'two-surface.css', 'minimal.css'])

function sources() {
  const out = []
  for (const folder of ['hub/web', 'shared', 'client/studio']) {
    for (const name of fs.readdirSync(path.join(ROOT, folder)).filter(n => n.endsWith('.css')).sort()) {
      if (folder === 'hub/web' && (BUILT.has(name) || MIRRORS.has(name))) continue
      out.push(`${folder}/${name}`)
    }
  }
  return out
}

function unexplained(file) {
  return fs.readFileSync(path.join(ROOT, file), 'utf8').split(/\r?\n/)
    .filter(line => !/\/\*\s*important:/.test(line))
    .reduce((n, line) => n + (line.match(/!important/g) || []).length, 0)
}

test('new !important declarations need a written reason', () => {
  const baseline = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/css_important_baseline.json'), 'utf8'))
  const over = []
  for (const file of sources()) {
    const n = unexplained(file), allowed = baseline[file] || 0
    if (n > allowed) over.push(`${file}: ${n} 个未注明理由的 !important（基线 ${allowed}）`)
  }
  assert.deepStrictEqual(over, [], '新增 !important 请在同一行加 /* important: 理由 */，或改用更具体的选择器')
})
