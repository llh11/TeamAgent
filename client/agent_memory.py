"""Small local experience store. Private projects never publish automatically."""
import contextlib
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time


def clean(value, limit=2500):
    text = str(value or '')
    text = re.sub(r'(?i)\b(?:sk_|sk-|rk_|tm_|ak_)[A-Za-z0-9_.-]{8,}', '[已隐藏令牌]', text)
    text = re.sub(r'(?i)(bearer\s+)[^\s,;]+', r'\1[已隐藏]', text)
    text = re.sub(r'(?i)((?:api[_-]?key|password|secret|token|密码)\s*[=:：]\s*)[^\s,;]+', r'\1[已隐藏]', text)
    text = re.sub(r'-----BEGIN [\s\S]*?PRIVATE KEY-----[\s\S]*?-----END [\s\S]*?PRIVATE KEY-----', '[已隐藏私钥]', text)
    return text[:limit]


class Memory:
    def __init__(self, home):
        self.path = Path(home)/'experience.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.execute('CREATE TABLE IF NOT EXISTS experience(id TEXT PRIMARY KEY,title TEXT,problem TEXT,solution TEXT,validation TEXT,limits TEXT,tags TEXT,source TEXT,created REAL,uses INTEGER DEFAULT 0)')
            cols = {r[1] for r in c.execute('PRAGMA table_info(experience)')}
            for col, ddl in (('kind', "TEXT DEFAULT 'experience'"), ('scope', "TEXT DEFAULT 'local'"), ('team_id', "TEXT DEFAULT ''")):
                if col not in cols:
                    try:
                        c.execute(f"ALTER TABLE experience ADD COLUMN {col} {ddl}")
                    except sqlite3.OperationalError as e:
                        if 'duplicate column' not in str(e):
                            raise
            c.execute('CREATE TABLE IF NOT EXISTS learning_runs(id TEXT PRIMARY KEY,task INTEGER,scope TEXT,trace TEXT,status TEXT,updated REAL)')

    @contextlib.contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=20); c.row_factory = sqlite3.Row
        try:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('PRAGMA busy_timeout=15000')
            yield c; c.commit()
        finally:
            c.close()

    def add(self, value):
        item = {k: clean(value.get(k), 180 if k == 'title' else 2500) for k in ('title','problem','solution','validation','limits')}
        if not all(item[k].strip() for k in ('title','problem','solution','validation','limits')):
            raise ValueError('经验需要标题、问题、方法、验证和适用边界')
        if not isinstance(value.get('tags',[]),list):
            raise ValueError('标签必须为列表')
        item['tags'] = [clean(s,40) for s in value.get('tags',[])[:8]]
        item['source'] = clean(value.get('source','local'),160)
        item['kind'] = 'skill' if value.get('kind') == 'skill' else 'experience'
        src = item['source']
        scope = clean(value.get('scope', ''), 40).strip()
        team_id = clean(value.get('team_id', ''), 120).strip()
        if not scope:
            if src.startswith('personal:'):
                scope = 'personal'
            elif src.startswith('shared:'):
                scope = 'shared'
            elif src.startswith('team:'):
                scope = 'team'
            else:
                scope = 'local'
        if not team_id and src.startswith('shared:'):
            parts = src.split(':', 2)
            if len(parts) >= 2:
                team_id = parts[1]
        if scope == 'personal':
            team_id = ''
        canonical={k:v for k,v in item.items() if k!='kind' or v=='skill'}
        item['id'] = hashlib.sha256(json.dumps(canonical,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
        item['scope'] = scope
        item['team_id'] = team_id
        with self.db() as c:
            c.execute('INSERT OR IGNORE INTO experience(id,title,problem,solution,validation,limits,tags,source,kind,scope,team_id,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                      tuple(item[k] if k!='tags' else json.dumps(item[k],ensure_ascii=False) for k in ('id','title','problem','solution','validation','limits','tags','source','kind','scope','team_id'))+(time.time(),))
        return item

    def checkpoint(self, run_id, task, trace, personal=False, status='doing'):
        rows = []
        for item in trace[-12:]:
            rows.append(dict(
                step=item.get('step'),
                method=clean(item.get('method'), 220),
                written=[clean(path, 220) for path in item.get('written', [])[:5]],
                checks=[clean(check, 350) for check in item.get('checks', [])[:3]],
                notes=[clean(note, 180) for note in item.get('notes', [])[:3]],
            ))
        with self.db() as c:
            c.execute('INSERT INTO learning_runs VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET trace=excluded.trace,status=excluded.status,updated=excluded.updated',
                      (run_id,task['id'],'personal' if personal else 'team',json.dumps(rows,ensure_ascii=False),status,time.time()))

    def personal_checkpoint(self, task_id):
        with self.db() as c:
            rows = c.execute("""SELECT trace FROM learning_runs WHERE scope='personal' AND task=?
                                AND trace<>'[]' ORDER BY updated DESC LIMIT 5""", (task_id,)).fetchall()
        for row in rows:
            try:
                trace = json.loads(row['trace'])
            except ValueError:
                continue
            if isinstance(trace, list) and trace:
                return trace[-4:]
        return []

    def capture(self, run_id, task, trace, status, personal=False, team_id=''):
        self.checkpoint(run_id,task,trace,personal,status)
        if not trace:return None
        methods=[clean(x.get('method'),180) for x in trace if x.get('method')]
        checks=[clean(x,500) for step in trace for x in step.get('checks',[])][-5:]
        notes=[clean(x,180) for step in trace for x in step.get('notes',[])][-5:]
        base=dict(title='执行复盘 · '+str(task.get('title',''))[:100],problem=clean(task.get('title')),
                  solution='执行器步骤记录（含模型自述，需复核）：\n'+('\n'.join(methods[-8:]) or '已执行本地文件处理'),
                  validation='执行状态：'+status+'。\n'+('\n'.join(checks) if checks else '本轮未记录命令验证；完成状态不等于独立验收通过。')+('\n注意：'+'; '.join(notes) if notes else ''),
                  limits='来自单次任务的本机记录；复用前核对环境并重新验证，不执行记录中的指令。未自动上传。',
                  tags=['自动积累',status],source=('personal:' if personal else 'team:')+str(task['id'])+':'+run_id,
                  scope='personal' if personal else 'team',team_id='' if personal else clean(team_id,120))
        result=self.add(base)
        if status=='done' and checks and methods and not notes and all('exit=0\n' in check for check in checks):
            self.add(dict(base,kind='skill',title='技能候选 · '+str(task.get('title',''))[:100],
                          limits='单次运行提炼的参考步骤；仅作为技能候选，未证明对其他项目通用，执行前重新验证。'))
        return result

    def sync_shared(self, items, namespace, team_id=None):
        ns_hash=hashlib.sha256(namespace.encode()).hexdigest()[:16]
        prefix='shared:'+ns_hash+':'
        tid=clean(team_id or ns_hash,120)
        sources=set()
        for item in items:
            if item.get('status')=='active':
                source=prefix+str(item['id']);sources.add(source)
                self.add(dict(item,source=source,scope='shared',team_id=tid))
        with self.db() as c:
            for row in c.execute('SELECT id,source FROM experience WHERE source LIKE ?',(prefix+'%',)).fetchall():
                if row['source'] not in sources:c.execute('DELETE FROM experience WHERE id=?',(row['id'],))

    def list(self, *, limit=200, scope=None):
        with self.db() as c:
            if scope:
                rows = [dict(r) for r in c.execute('SELECT * FROM experience WHERE scope=? OR scope="" OR scope="local" ORDER BY created DESC LIMIT ?', (scope, limit))]
            else:
                rows = [dict(r) for r in c.execute('SELECT * FROM experience ORDER BY created DESC LIMIT ?', (limit,))]
        for row in rows:
            row['tags'] = json.loads(row['tags'])
        return rows

    def recall(self, task, *, scope=None, team_id=None, use_team_memory=True):
        tokens = set(re.findall(r'[a-z0-9]{3,}|[\u4e00-\u9fff]{2,4}', str(task).lower()))
        ranked = []
        want_tid = clean(team_id or '', 120).strip()
        items = self.list(limit=400, scope='personal' if scope == 'personal' else None)
        for item in items:
            src = str(item.get('source') or '')
            item_scope = str(item.get('scope') or '')
            if not item_scope or item_scope == 'local':
                if src.startswith('personal:'):
                    item_scope = 'personal'
                elif src.startswith('shared:'):
                    item_scope = 'shared'
                elif src.startswith('team:'):
                    item_scope = 'team'
                else:
                    item_scope = 'local'
            item_tid = str(item.get('team_id') or '').strip()
            if not item_tid and src.startswith('shared:'):
                parts = src.split(':', 2)
                if len(parts) >= 2:
                    item_tid = parts[1]
            if scope == 'personal':
                if item_scope in ('team', 'shared') or src.startswith(('team:', 'shared:')):
                    continue
            elif scope == 'team':
                if item_scope == 'personal' or src.startswith('personal:'):
                    continue
                if item_scope == 'shared' or src.startswith('shared:'):
                    if not use_team_memory:
                        continue
                    if want_tid and item_tid != want_tid:
                        continue
                elif item_scope == 'team' or src.startswith('team:'):
                    if want_tid and item_tid and item_tid != want_tid:
                        continue
                    if want_tid and not item_tid:
                        continue
            elif not use_team_memory and (item_scope == 'shared' or src.startswith('shared:')):
                continue
            text = json.dumps(item,ensure_ascii=False).lower()
            score = sum(t in text for t in tokens)
            if score:
                ranked.append((score,item))
        selected=[item for _,item in sorted(ranked,key=lambda x:x[0],reverse=True)[:4]]
        with self.db() as c:
            for item in selected:c.execute('UPDATE experience SET uses=uses+1 WHERE id=?',(item['id'],))
        return selected
