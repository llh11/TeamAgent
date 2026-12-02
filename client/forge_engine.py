"""Forge 2: independently implemented, evidence-linked experience engine.

Standard library only. No model calls, shell execution, or network access here.
Scores measure record completeness; they are not probabilities or benchmarks.

2.0 adds an evolution pipeline in our own format: trigger signals and the
turning point of each run, blast radius, strategy guards / anti-patterns, a
transparent quality index, strategy families, experience gaps and a two-sided
effect summary. New fields are optional, so 1.x strategy and bundle IDs are unchanged.
"""
import contextlib
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

VERSION = '2.0'
SCHEMA = 'teamagent.forge/1'
STATES = ('candidate', 'active', 'quarantined')
POLICY = dict(enabled=True, mode='balanced', context_chars=4000, auto_share=False)


def clean(value, limit=2000):
    s = str(value or '')
    s = re.sub(r'-----BEGIN [\s\S]*?PRIVATE KEY-----[\s\S]*?-----END [\s\S]*?PRIVATE KEY-----', '[已隐藏私钥]', s)
    s = re.sub(r'(?i)\b(?:sk_|sk-|rk_|tm_|ak_)[A-Za-z0-9_.-]{8,}', '[已隐藏令牌]', s)
    s = re.sub(r'(?i)(bearer\s+)[^\s,;]+', r'\1[已隐藏]', s)
    s = re.sub(r'(?i)((?:api[_-]?key|password|secret|token|密码)\s*[=:：]\s*)[^\s,;]+', r'\1[已隐藏]', s)
    s = re.sub(r'https?://[^\s/@]+:[^\s/@]+@', 'https://[已隐藏]@', s)
    return s[:limit]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def words(value):
    text = str(value).lower()
    result = set(re.findall(r'[a-z][a-z0-9_.-]{2,}', text))
    for phrase in re.findall(r'[\u4e00-\u9fff]+', text):
        result.update(phrase[i:i+2] for i in range(max(0, len(phrase)-1)))
    groups = [('测试', 'test', 'pytest', 'unittest'), ('依赖', 'dependency', 'module', 'import', 'pip'),
              ('网页', '界面', 'frontend', 'css', 'browser'), ('权限', 'auth', 'permission', '403'),
              ('超时', 'timeout', 'retry', '网络'), ('数据库', 'sqlite', 'database')]
    for group in groups:
        if any(x in text for x in group): result.update(group)
    return result


def signals_from(text, limit=8):
    """Deterministic error signatures from command output; no model involved."""
    s = str(text or ''); out = []
    for m in re.finditer(r"No module named ['\"]?([\w\-]+)", s): out.append('ModuleNotFoundError:' + m.group(1))
    out += re.findall(r'\b([A-Z][A-Za-z0-9]*(?:Error|Exception))\b', s)
    out += ['npm:' + x for x in re.findall(r'npm ERR! code (E[A-Z0-9]+)', s)]
    out += ['tsc:' + x for x in re.findall(r'\berror (TS\d{4})\b', s)]
    out += ['http:' + x for x in re.findall(r'(?i)\b(?:HTTP/?\d(?:\.\d)?\s+|status(?:\s*code)?\s*[=:]?\s*)([45]\d\d)\b', s)]
    for name, pattern in [('command-not-found', r'(?i)command not found|is not recognized as|不是内部或外部命令'),
                          ('permission-denied', r'(?i)permission denied|EACCES|拒绝访问'),
                          ('timeout', r'(?i)timed? ?out|超时'), ('tests-failed', r'\bFAILED\b|\b\d+ failed\b')]:
        if re.search(pattern, s): out.append(name)
    code = re.match(r'exit=(-?\d+)', s)
    if code and code.group(1) != '0': out.append('exit:' + code.group(1))
    return [clean(x, 80) for x in dict.fromkeys(out)][:limit]


def signal_kind(value):
    return str(value).split(':', 1)[0]


def tokens_estimate(value):
    """Rough size used for the strategy budget (约 200–300，上限 500); labelled as an estimate."""
    text = canonical(value) if not isinstance(value, str) else value
    cjk = len(re.findall(r'[一-鿿]', text))
    return int(cjk * 0.9 + (len(text) - cjk) / 3.6) + 1


def _texts(value, count, size, label):
    if value in (None, ''): return []
    if not isinstance(value, list) or len(value) > count or not all(isinstance(x, str) for x in value): raise ValueError(label + '格式错误')
    return [clean(x, size).strip() for x in dict.fromkeys(value) if str(x).strip()]


def quality(s, evidences, reuse=None, reported=False):
    """Forge quality index: this product's transparent record-quality formula (not GDI, not a probability)."""
    g = gate(evidences, reported); reuse = reuse or {}
    favorable, failed_reuse = int(reuse.get('favorable') or 0), int(reuse.get('failed') or 0)
    passed = sum(e['outcome'] == 'checks_passed' for e in evidences) + favorable
    failed = sum(e['outcome'] == 'failed' for e in evidences) + failed_reuse
    tokens = tokens_estimate(s)
    parts = dict(completeness=g['score'] * .35, observed=(passed + 1) / (passed + failed + 2) * 30,
                 adoption=min(1, favorable / 5) * 15, compactness=(1 if tokens <= 300 else .6 if tokens <= 500 else .25) * 10,
                 structure=sum([bool(s.get('signals')), bool(s.get('guards') or s.get('anti_patterns')), bool(s.get('validation'))]) / 3 * 10)
    return dict(index=round(sum(parts.values())), components={k: round(v, 1) for k, v in parts.items()}, tokens=tokens,
                observed_passed=passed, observed_failed=failed, kind='forge_quality_index',
                note='完整度35 + 观察通过率30（贝叶斯平滑）+ 复用采纳15 + 体积10 + 结构10；记录质量，不是成功概率')


def asset_signals(a):
    found = list(a['strategy'].get('signals', []))
    for e in a['evidence']:
        found += e.get('signals', []) + (e.get('turning_point') or {}).get('resolved', [])
    return list(dict.fromkeys(found))


def family_key(a):
    kinds = sorted({signal_kind(x) for x in asset_signals(a)} - {'exit'})
    return digest(kinds)[:12] if kinds else ''


def _fix_tokens(steps):
    text = ' '.join(str(x or '').lower() for x in (steps or [])[:6])
    return set(re.findall(r'[a-z0-9_.-]{3,}|[\u4e00-\u9fff]{2,}', text))


def fixes_compatible(current_steps, existing_steps):
    """Return True only when two fix/step lists share meaningful method overlap (prevents merging distinct solutions)."""
    a, b = _fix_tokens(current_steps), _fix_tokens(existing_steps)
    if not a or not b:
        return False
    overlap = len(a & b)
    union = len(a | b)
    return overlap >= 2 and (overlap / max(union, 1)) >= 0.35


def distill_value(s, e):
    """Selective Gene Distillation Gate: score whether a run carries real reusable
    evolutionary value instead of bloating the store with trivial runs.
    Returns dict(valuable: bool, score: int, reason: str)."""
    score = 0
    reasons = []
    outcome = e.get('outcome', '')
    checks = e.get('checks') or []
    signals = [x for x in (e.get('signals') or []) if signal_kind(x) != 'exit']
    turning = e.get('turning_point') or {}
    if turning and (turning.get('resolved') or turning.get('method')):
        score += 45
        reasons.append('包含从失败到修复的进化转折点')
    if signals:
        score += 25
        reasons.append('命中可复用的错误信号')
    if outcome == 'checks_passed' and checks:
        score += 20
        reasons.append('具备完整通过的命令检查证据')
        if e.get('artifacts'):
            score += 10
    elif outcome == 'failed' and signals:
        score += 15
        reasons.append('记录了明确的失败信号与反模式')
    if (s or {}).get('anti_patterns'):
        score += 10
    if (s or {}).get('guards') and len((s or {}).get('guards')) >= 2:
        score += 5
    # Trivial incomplete runs without signals or turning points are not worth storing
    if outcome == 'incomplete' and not signals and not turning:
        score = min(score, 15)
    score = min(100, score)
    valuable = score >= 35
    return dict(valuable=valuable, score=score,
                reason='；'.join(reasons) if reasons else '缺少明确进化信号或验证证据，跳过沉淀')


def policy(value=None):
    d = dict(POLICY)
    for key in ('enabled', 'auto_share'):
        if key in (value or {}):
            if not isinstance(value[key], bool): raise ValueError('开关必须为布尔值')
            d[key] = value[key]
    d['mode'] = (value or {}).get('mode', d['mode'])
    if d['mode'] not in ('balanced', 'repair'): raise ValueError('引擎模式无效')
    d['context_chars'] = max(1000, min(8000, int((value or {}).get('context_chars', d['context_chars']))))
    return d


def strategy(value):
    if not isinstance(value, dict): raise ValueError('策略必须为对象')
    item = {k: clean(value.get(k), n).strip() for k, n in [('title', 120), ('when', 600), ('preconditions', 600), ('validation', 600), ('limits', 600)]}
    if not all(item.values()): raise ValueError('策略需要标题、触发条件、前提、验证与边界')
    steps = value.get('steps')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 6 or not all(isinstance(x, str) and x.strip() for x in steps):
        raise ValueError('策略需要 1–6 个有序步骤')
    item['steps'] = [clean(x, 400) for x in steps]
    item['intent'] = value.get('intent', 'repair')
    if item['intent'] not in ('repair', 'optimize', 'implement'): raise ValueError('策略方向无效')
    item['platform'] = clean(value.get('platform', 'unknown'), 40)
    # 2.0 optional Gene-style fields: WHEN signals match / GUARD constraints / anti-patterns from failures.
    for key, count, size, label in [('signals', 8, 80, '触发信号'), ('guards', 6, 200, '约束'), ('anti_patterns', 6, 200, '反模式')]:
        found = _texts(value.get(key), count, size, label)
        if found: item[key] = found
    return item


def gate(evidences, reported=False):
    passed = [e for e in evidences if e['outcome'] == 'checks_passed']
    failed = [e for e in evidences if e['outcome'] == 'failed']
    score = (40 if passed else 0) + (20 if len(passed) >= 2 else 0)
    score += 15 if evidences and all(e['checks'] for e in evidences) else 0
    score += 15 if evidences and all(e.get('environment') for e in evidences) else 0
    score += 10 if evidences and all(e.get('artifacts') for e in passed) and passed else 0
    score = max(0, score - 20 * len(failed))
    reasons = []
    if len(passed) < 2: reasons.append('需要至少两次不同运行的完成与命令检查证据')
    if score < 80: reasons.append('证据完整度需达到 80/100')
    if len(failed) >= 2: reasons.append('存在重复失败，应保持隔离并修订策略')
    return dict(score=score, eligible=not reasons, reasons=reasons, successful_runs=len(passed), failed_runs=len(failed),
                evidence_kind='client_reported' if reported else 'local_observed', score_kind='evidence_completeness')


def check_evidence(value):
    if not isinstance(value, dict): raise ValueError('证据必须为对象')
    checks = value.get('checks', [])
    if not isinstance(checks, list) or len(checks) > 24: raise ValueError('检查记录过多')
    cleaned = []
    for x in checks:
        if not isinstance(x, dict) or type(x.get('exit')) is not int or not x.get('command'): raise ValueError('检查需包含命令和实际退出码')
        cleaned.append(dict(command=clean(x['command'], 300), exit=x['exit'], output_sha256=clean(x.get('output_sha256'), 64), excerpt=clean(x.get('excerpt'), 300)))
    outcome = value.get('outcome')
    if outcome not in ('checks_passed', 'failed', 'incomplete'): raise ValueError('执行结果无效')
    if outcome == 'checks_passed' and (value.get('status') != 'done' or not cleaned or any(x['exit'] != 0 for x in cleaned)):
        raise ValueError('成功检查必须来自已完成运行及全部通过的最终检查')
    if outcome == 'failed' and not any(x['exit'] != 0 for x in cleaned): raise ValueError('失败证据需要失败退出码')
    item = dict(run_id=clean(value.get('run_id'), 100), task=clean(value.get('task'), 180), status=clean(value.get('status'), 30),
                outcome=outcome, checks=cleaned, environment=clean(value.get('environment'), 300),
                artifacts=clean(value.get('artifacts'), 2000), duration=max(0, min(604800, float(value.get('duration', 0)))),
                model_calls=max(0, min(10000, int(value.get('model_calls', 0)))))
    # 2.0 optional Capsule-style fields, only stored when observed.
    found = _texts(value.get('signals'), 8, 80, '触发信号')
    if found: item['signals'] = found
    turn = value.get('turning_point')
    if turn:
        if not isinstance(turn, dict) or type(turn.get('step')) is not int: raise ValueError('进化点格式错误')
        point = dict(step=max(0, min(1000, turn['step'])), resolved=_texts(turn.get('resolved'), 8, 80, '已解决信号'))
        if clean(turn.get('method'), 300).strip(): point['method'] = clean(turn.get('method'), 300).strip()
        item['turning_point'] = point
    radius = value.get('blast_radius')
    if radius:
        if not isinstance(radius, dict) or not all(type(radius.get(k)) is int for k in ('files', 'dirs')): raise ValueError('影响范围格式错误')
        item['blast_radius'] = dict(files=max(0, min(10000, radius['files'])), dirs=max(0, min(10000, radius['dirs'])))
    if clean(value.get('model'), 80).strip(): item['model'] = clean(value.get('model'), 80).strip()
    return item


class Forge:
    def __init__(self, path, scope, reported=False, connect=None):
        self.path = Path(path); self.path.parent.mkdir(parents=True, exist_ok=True)
        self.scope = str(scope); self.reported = reported
        self.connect = connect
        with self.db() as c:
            c.executescript('''
CREATE TABLE IF NOT EXISTS forge_assets(scope TEXT,id TEXT,payload TEXT,state TEXT,created REAL,PRIMARY KEY(scope,id));
CREATE TABLE IF NOT EXISTS forge_evidence(scope TEXT,id TEXT,strategy TEXT,run TEXT,payload TEXT,created REAL,PRIMARY KEY(scope,id),UNIQUE(scope,run));
CREATE TABLE IF NOT EXISTS forge_reuse(scope TEXT,run TEXT,asset TEXT,outcome TEXT,PRIMARY KEY(scope,run,asset));
CREATE TABLE IF NOT EXISTS forge_events(seq INTEGER PRIMARY KEY AUTOINCREMENT,scope TEXT,kind TEXT,asset TEXT,body TEXT,prev TEXT,hash TEXT,ts REAL);
CREATE INDEX IF NOT EXISTS forge_event_scope ON forge_events(scope,seq);
CREATE TABLE IF NOT EXISTS forge_meta(scope TEXT,key TEXT,value TEXT,PRIMARY KEY(scope,key));
''')

    @contextlib.contextmanager
    def db(self):
        if self.connect is None:
            c = sqlite3.connect(self.path, timeout=20)
            c.row_factory = sqlite3.Row
        else:
            c = self.connect(self.path)
        try:
            yield c; c.commit()
        except BaseException:
            c.rollback(); raise
        finally: c.close()

    def _event(self, c, kind, asset, body):
        last = c.execute('SELECT hash FROM forge_events WHERE scope=? ORDER BY seq DESC LIMIT 1', (self.scope,)).fetchone()
        prev = last['hash'] if last else ''
        ts = time.time(); body = canonical(body)
        h = digest(dict(scope=self.scope, kind=kind, asset=asset, body=body, prev=prev, ts=ts))
        c.execute('INSERT INTO forge_events(scope,kind,asset,body,prev,hash,ts) VALUES(?,?,?,?,?,?,?)', (self.scope, kind, asset, body, prev, h, ts))

    def configure(self, value=None):
        with self.db() as c:
            row = c.execute("SELECT value FROM forge_meta WHERE scope=? AND key='policy'", (self.scope,)).fetchone()
            current = policy(json.loads(row['value']) if row else {})
            if value is not None:
                current = policy(dict(current, **value)); c.execute('BEGIN IMMEDIATE')
                c.execute("INSERT OR REPLACE INTO forge_meta VALUES(?,'policy',?)", (self.scope, canonical(current)))
                self._event(c, 'policy', '', current)
        return current

    def record(self, strat, evidence):
        s = strategy(strat); e = check_evidence(evidence)
        if not e['run_id']: raise ValueError('缺少运行标识')
        aid = digest(s); eid = digest(dict(strategy=aid, evidence=e))
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            return self._record(c, s, e, aid, eid)

    def _record(self, c, s, e, aid, eid):
        existing = c.execute('SELECT id,strategy FROM forge_evidence WHERE scope=? AND run=?', (self.scope, e['run_id'])).fetchone()
        if existing:
            if existing['id'] != eid: raise ValueError('同一运行的证据不可覆盖')
            return existing['strategy']
        c.execute('INSERT OR IGNORE INTO forge_assets VALUES(?,?,?,?,?)', (self.scope, aid, canonical(s), 'candidate', time.time()))
        c.execute('INSERT INTO forge_evidence VALUES(?,?,?,?,?,?)', (self.scope, eid, aid, e['run_id'], canonical(e), time.time()))
        self._event(c, 'record', aid, dict(evidence_id=eid, run=e['run_id'], outcome=e['outcome']))
        evidence_rows = [json.loads(r['payload']) for r in c.execute('SELECT payload FROM forge_evidence WHERE scope=? AND strategy=?', (self.scope, aid))]
        result = gate(evidence_rows, self.reported)
        row = c.execute('SELECT state FROM forge_assets WHERE scope=? AND id=?', (self.scope, aid)).fetchone()
        new = 'quarantined' if result['failed_runs'] >= 2 else 'active' if result['eligible'] and not self.reported and row['state'] != 'quarantined' else row['state']
        if new != row['state']:
            c.execute('UPDATE forge_assets SET state=? WHERE scope=? AND id=?', (new, self.scope, aid)); self._event(c, 'gate', aid, dict(state=new, **result))
        return aid

    def assets(self):
        with self.db() as c:
            rows = [dict(r) for r in c.execute('SELECT * FROM forge_assets WHERE scope=? ORDER BY created DESC LIMIT 300', (self.scope,))]
            if not rows:
                return []
            ev_map = {}
            for r in c.execute('SELECT id,strategy,payload FROM forge_evidence WHERE scope=? ORDER BY created DESC', (self.scope,)):
                ev_map.setdefault(r['strategy'], []).append(dict(json.loads(r['payload']), id=r['id']))
            reuse_map = {}
            for r in c.execute("SELECT asset,COUNT(*) uses,SUM(outcome='checks_passed') favorable,SUM(outcome='failed') failed FROM forge_reuse WHERE scope=? GROUP BY asset", (self.scope,)):
                reuse_map[r['asset']] = dict(uses=r['uses'], favorable=r['favorable'], failed=r['failed'])
            for row in rows:
                row['strategy'] = json.loads(row.pop('payload')); row.pop('scope')
                row['evidence'] = ev_map.get(row['id'], [])
                row['gate'] = gate(row['evidence'], self.reported)
                row['reuse'] = reuse_map.get(row['id'], {'uses': 0, 'favorable': None, 'failed': None})
                row['quality'] = quality(row['strategy'], row['evidence'], row['reuse'], self.reported)
                row['signals'] = asset_signals(row); row['family'] = family_key(row)
                row['models'] = sorted({e['model'] for e in row['evidence'] if e.get('model') and e['outcome'] == 'checks_passed'})
        sizes = {}
        for row in rows:
            if row['family']: sizes[row['family']] = sizes.get(row['family'], 0) + 1
        for row in rows:
            ev = row['evidence']
            row['family_size'] = sizes.get(row['family'], 1)
            # Evolution pipeline: collect -> locate the turning point -> converge -> local gate (-> team / network on the hub).
            row['stages'] = dict(collected=bool(ev), located=any(e.get('turning_point') or e.get('signals') for e in ev),
                                 converged=row['gate']['successful_runs'] >= 2 or row['family_size'] >= 2,
                                 admitted=row['state'] == 'active' and row['gate']['eligible'])
        return rows

    def prune(self, max_assets=120, stale_days=45):
        """Auto-prune stale, unused, low-value candidates/quarantined entries so engine stays fast."""
        assets = self.assets()
        if len(assets) <= max_assets:
            return 0
        cutoff = time.time() - max(1, int(stale_days)) * 86400
        droppable = [a for a in assets if a['state'] != 'active' and (a['reuse']['uses'] or 0) == 0]
        droppable.sort(key=lambda a: (a['state'] == 'candidate', a['quality']['index'], a['created']))
        excess = len(assets) - max_assets
        targets = [a['id'] for a in droppable if a['created'] < cutoff or a['quality']['index'] < 45][:excess]
        if not targets:
            targets = [a['id'] for a in droppable[:excess]]
        if not targets:
            return 0
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            for aid in targets:
                c.execute('DELETE FROM forge_evidence WHERE scope=? AND strategy=?', (self.scope, aid))
                c.execute('DELETE FROM forge_reuse WHERE scope=? AND asset=?', (self.scope, aid))
                c.execute('DELETE FROM forge_assets WHERE scope=? AND id=?', (self.scope, aid))
            self._event(c, 'prune', '', dict(removed=len(targets), kept=len(assets) - len(targets)))
        return len(targets)

    def review(self, aid, state, actor='local'):
        if state not in STATES: raise ValueError('策略状态无效')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT id FROM forge_assets WHERE scope=? AND id=?', (self.scope, aid)).fetchone()
            if not row: raise ValueError('策略不存在')
            es = [json.loads(r['payload']) for r in c.execute('SELECT payload FROM forge_evidence WHERE scope=? AND strategy=?', (self.scope, aid))]
            if state == 'active' and not gate(es, self.reported)['eligible']: raise ValueError('未通过证据门槛，不能启用')
            c.execute('UPDATE forge_assets SET state=? WHERE scope=? AND id=?', (state, self.scope, aid))
            self._event(c, 'review', aid, dict(state=state, actor=clean(actor, 80)))

    def select(self, query, platform='', run_id='', limit=3):
        config = self.configure()
        if not config['enabled']: return []
        tokens = words(query); wanted = set(signals_from(query)); selected = []
        for a in self.assets():
            if a['state'] != 'active' or not a['gate']['eligible']: continue
            s = a['strategy']
            if platform and s['platform'] not in (platform, 'any'): continue
            if config['mode'] == 'repair' and s['intent'] != 'repair': continue
            # Precise: identical error signatures; approximate: shared words of title / conditions / steps.
            precise = sorted(wanted & set(a['signals'])) or sorted({x for x in a['signals'] if signal_kind(x) in {signal_kind(w) for w in wanted} and signal_kind(x) != 'exit'})
            match = len(tokens & words(canonical(s)))
            if not match and not precise: continue
            score = match / max(1, len(tokens)) + .5 * min(2, len(precise)) + a['quality']['index'] / 500
            selected.append(dict(id=a['id'], strategy=s, score=round(score, 3), gate=a['gate'], quality=a['quality']['index'],
                                 matched=dict(signals=precise, words=match), family=a['family'], models=a['models'],
                                 reason=('错误信号一致：' + '、'.join(precise[:3]) + '；' if precise else '') + '触发词与适用条件匹配；复用前须重新验证'))
        selected.sort(key=lambda a: (a['score'], a['gate']['successful_runs']), reverse=True)
        seen = set(); unique = []
        for a in selected:  # One representative per strategy family keeps the context budget for distinct methods.
            if a['family'] and a['family'] in seen: continue
            seen.add(a['family']); unique.append(a)
        selected = unique[:limit]
        if run_id and selected:
            self.register_reuse([a['id'] for a in selected], run_id)
        return selected

    def register_reuse(self, ids, run_id):
        if ids:
            with self.db() as c:
                c.execute('BEGIN IMMEDIATE')
                for aid in dict.fromkeys(ids):
                    if not c.execute("SELECT 1 FROM forge_assets WHERE scope=? AND id=?", (self.scope, aid)).fetchone(): raise ValueError("策略不存在")
                    cur = c.execute("INSERT OR IGNORE INTO forge_reuse VALUES(?,?,?,'pending')", (self.scope, run_id, aid))
                    if cur.rowcount: self._event(c, 'recall', aid, dict(run=run_id, reason='已插入当前任务上下文'))

    def finish_reuse(self, run_id, outcome):
        if outcome not in ('checks_passed', 'failed', 'incomplete'): raise ValueError('反馈结果无效')
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            for row in c.execute("SELECT asset FROM forge_reuse WHERE scope=? AND run=? AND outcome='pending'", (self.scope, run_id)).fetchall():
                aid = row['asset']; c.execute('UPDATE forge_reuse SET outcome=? WHERE scope=? AND run=? AND asset=?', (outcome, self.scope, run_id, aid))
                self._event(c, 'reuse_result', aid, dict(run=run_id, outcome=outcome, attribution='task_outcome_not_causation'))
                recent = c.execute("SELECT body FROM forge_events WHERE scope=? AND asset=? AND kind='reuse_result' ORDER BY seq DESC LIMIT 2", (self.scope, aid)).fetchall()
                if len(recent) == 2 and all(json.loads(r['body']).get('outcome') == 'failed' for r in recent):
                    c.execute("UPDATE forge_assets SET state='quarantined' WHERE scope=? AND id=?", (self.scope, aid))
                    self._event(c, 'quarantine', aid, dict(reason='连续两次复用任务检查失败，等待复核'))

    def bundle(self, aid):
        a = next((a for a in self.assets() if a['id'] == aid), None)
        if not a: raise ValueError('策略不存在')
        evidence = [dict((k, v) for k, v in e.items() if k != 'id') for e in a['evidence'][:24]]
        body = dict(schema=SCHEMA, strategy=a['strategy'], strategy_id=aid, evidence=evidence)
        return dict(body, bundle_id=digest(body))

    def ingest(self, value):
        if not self.reported: raise ValueError('外部证据只能导入待审核的团队注册表')
        if not isinstance(value, dict) or value.get('schema') != SCHEMA: raise ValueError('不支持的 Forge 数据格式')
        body = {k: value[k] for k in ('schema', 'strategy', 'strategy_id', 'evidence')}
        if digest(body) != value.get('bundle_id') or digest(body['strategy']) != body['strategy_id']: raise ValueError('策略或证据的 SHA-256 不匹配')
        s = strategy(body['strategy'])
        if canonical(s) != canonical(body['strategy']): raise ValueError('策略包含非规范字段')
        es = body['evidence']
        if not isinstance(es, list) or not 1 <= len(es) <= 24: raise ValueError('必须同时包含策略与 1–24 份运行证据')
        for e in es:
            if canonical(check_evidence(e)) != canonical(e): raise ValueError('证据格式不规范')
        if len({e['run_id'] for e in es}) != len(es): raise ValueError('运行标识重复')
        # One write transaction: a later collision rolls back the entire import.
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            for e in es:
                old = c.execute('SELECT id FROM forge_evidence WHERE scope=? AND run=?', (self.scope, e['run_id'])).fetchone()
                if old and old['id'] != digest(dict(strategy=body['strategy_id'], evidence=e)): raise ValueError('运行证据冲突')
            for e in es: self._record(c, s, e, body['strategy_id'], digest(dict(strategy=body['strategy_id'], evidence=e)))
        return body['strategy_id']

    def audit(self):
        with self.db() as c:
            rows = c.execute('SELECT * FROM forge_events WHERE scope=? ORDER BY seq', (self.scope,)).fetchall()
        prev = ''
        for r in rows:
            h = digest(dict(scope=self.scope, kind=r['kind'], asset=r['asset'], body=r['body'], prev=prev, ts=r['ts']))
            if r['prev'] != prev or r['hash'] != h: return dict(ok=False, events=len(rows), failed_at=r['seq'])
            prev = h
        return dict(ok=True, events=len(rows), head=prev, note='本机哈希链校验；不是第三方签名或不可篡改证明')

    def insights(self, assets=None):
        """Pipeline funnel, families, gaps and a two-sided outcome summary, all derived from stored records."""
        assets = self.assets() if assets is None else assets
        evidence = [e for a in assets for e in a['evidence']]
        funnel = dict(runs=len(evidence), located=sum(bool(e.get('turning_point') or e.get('signals')) for e in evidence),
                      strategies=len(assets), converged=sum(a['stages']['converged'] for a in assets),
                      admitted=sum(a['stages']['admitted'] for a in assets))
        families = {}
        for a in assets:
            if a['family']: families.setdefault(a['family'], []).append(a)
        family_view = [dict(id=k, size=len(v), signals=sorted({signal_kind(x) for a in v for x in a['signals']} - {'exit'})[:6],
                            passed=sum(a['gate']['successful_runs'] for a in v), best=max(v, key=lambda a: a['quality']['index'])['id'],
                            anti_patterns=list(dict.fromkeys(x for a in v for x in a['strategy'].get('anti_patterns', [])))[:4])
                       for k, v in families.items() if len(v) >= 2]
        family_view.sort(key=lambda f: (f['size'], f['passed']), reverse=True)
        # Experience gaps: failure signals that no admitted strategy has resolved yet (bounty-like worklist).
        covered = {x for a in assets if a['stages']['admitted'] for x in a['signals']}
        covered_kinds = {signal_kind(x) for x in covered}
        gaps = {}
        for a in assets:
            for e in a['evidence']:
                if e['outcome'] != 'failed': continue
                for x in e.get('signals', []):
                    if x in covered or signal_kind(x) == 'exit' or (':' not in x and x in covered_kinds): continue
                    g = gaps.setdefault(x, dict(signal=x, failures=0, task=e.get('task', '')))
                    g['failures'] += 1
        with self.db() as c:
            reused = {r['run']: r['outcome'] for r in c.execute("SELECT run,MIN(outcome) outcome FROM forge_reuse WHERE scope=? AND outcome!='pending' GROUP BY run", (self.scope,))}
        def tally(outcomes):
            outcomes = list(outcomes); done = [o for o in outcomes if o != 'incomplete']
            return dict(runs=len(outcomes), passed=sum(o == 'checks_passed' for o in outcomes), failed=sum(o == 'failed' for o in outcomes),
                        rate=round(sum(o == 'checks_passed' for o in done) / len(done) * 100, 1) if done else None)
        effect = dict(with_reference=tally(reused.values()), without_reference=tally(e['outcome'] for e in evidence if e['run_id'] not in reused),
                      note='按已记录运行统计：引用策略的任务与未引用任务的检查结果对照；任务难度不同，不能视为因果提升')
        return dict(funnel=funnel, families=family_view[:8], gaps=sorted(gaps.values(), key=lambda g: -g['failures'])[:8], effect=effect,
                    quality_note='质量指数 = 完整度35 + 观察通过率30 + 复用采纳15 + 体积10 + 结构10，为本产品记录质量规则')

    def snapshot(self):
        assets = self.assets()
        with self.db() as c:
            events = [dict(r) for r in c.execute('SELECT seq,kind,asset,body,hash,ts FROM forge_events WHERE scope=? ORDER BY seq DESC LIMIT 50', (self.scope,))]
        return dict(name='Forge 协进引擎', version=VERSION, schema=SCHEMA, policy=self.configure(), assets=assets, insights=self.insights(assets),
                    counts=dict(strategies=len(assets), active=sum(a['state'] == 'active' for a in assets),
                                evidence=sum(len(a['evidence']) for a in assets), failed=sum(a['gate']['failed_runs'] for a in assets),
                                reuse=sum(a['reuse']['uses'] for a in assets)), events=events, audit=self.audit(),
                    evidence_kind='client_reported' if self.reported else 'local_observed')
