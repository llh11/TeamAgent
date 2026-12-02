"""Personal tasks use the existing Agent engine with a strictly local hub boundary."""
import contextlib
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid
import zipfile

import teamagent as A
import teamctl as C


PERSONAL_MAX_FILE_BYTES = 50 * 1024 * 1024  # 50 MiB per deliverable (PDF/PPT/images/etc.)


def personal_file_hashes(root, max_bytes=PERSONAL_MAX_FILE_BYTES):
    """Enumerate personal workspace deliverables with independent quota (50 MiB) and explicit skipped list."""
    files = C.local_files(root, max_bytes=None)
    valid, hashes, skipped = {}, {}, []
    for rel, path in files.items():
        if A._skip_sync(rel):
            continue
        try:
            size = Path(path).stat().st_size
            if size > max_bytes:
                skipped.append(f'{rel} ({size // (1024 * 1024)}MiB > {max_bytes // (1024 * 1024)}MiB)')
                continue
            h = hashlib.sha256()
            with open(path, 'rb') as fh:
                while chunk := fh.read(65536):
                    h.update(chunk)
            valid[rel] = path
            hashes[rel] = h.hexdigest()
        except OSError:
            continue
    return valid, hashes, skipped


class Projects:
    def __init__(self, home):
        self.path = Path(home)/'projects.sqlite3'; self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript('CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT,root TEXT UNIQUE,created REAL); CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT,project TEXT,title TEXT,detail TEXT,accept TEXT,status TEXT,progress INTEGER,note TEXT,created REAL);')

    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=20);c.row_factory=sqlite3.Row
        try:
            yield c;c.commit()
        finally:c.close()

    def create(self,name,root):
        if not isinstance(root,str) or not root.strip():raise ValueError('请填写本地项目目录')
        name=str(name).strip()[:100];root=Path(root).expanduser().resolve()
        if not name or root==Path(root.anchor) or root==Path.home() or root==Path(C.HOME).resolve():
            raise ValueError('请选择具体的项目文件夹并填写名称')
        team_dirs = []
        try:
            tcfg = C.load()
            for k in ('dir', 'team_root'):
                if tcfg.get(k):
                    team_dirs.append(tcfg[k])
                    if k == 'team_root':
                        team_dirs.append(str(tcfg[k]) + '.projects')
        except SystemExit:
            pass
        if any(C.paths_overlap(root, td) for td in team_dirs):
            raise ValueError('个人项目请使用团队工作区以外的文件夹')
        for existing in self.list():
            if C.paths_overlap(root, existing['root']):
                raise ValueError('个人项目目录不能相互重叠')
        root.mkdir(parents=True,exist_ok=True)
        ident=uuid.uuid4().hex
        with self.db() as c:
            try:c.execute('INSERT INTO projects VALUES(?,?,?,?)',(ident,name,str(root),time.time()))
            except sqlite3.IntegrityError:raise ValueError('该文件夹已添加为个人项目')
        return ident

    def list(self):
        with self.db() as c:
            return [dict(r) for r in c.execute('SELECT * FROM projects ORDER BY created DESC')]

    def task(self,ident):
        with self.db() as c:
            row=c.execute('SELECT t.*,p.root,p.name project_name FROM tasks t JOIN projects p ON p.id=t.project WHERE t.id=?',(ident,)).fetchone()
        return dict(row) if row else None

    def tasks(self, project=None, limit=150, offset=0):
        limit = max(1, min(500, int(limit or 150)))
        offset = max(0, int(offset or 0))
        with self.db() as c:
            if project:
                rows = c.execute(
                    'SELECT t.*,p.name project_name FROM tasks t JOIN projects p ON p.id=t.project WHERE t.project=? ORDER BY t.id DESC LIMIT ? OFFSET ?',
                    (project, limit, offset)
                ).fetchall()
            else:
                rows = c.execute(
                    'SELECT t.*,p.name project_name FROM tasks t JOIN projects p ON p.id=t.project ORDER BY t.id DESC LIMIT ? OFFSET ?',
                    (limit, offset)
                ).fetchall()
            return [dict(r) for r in rows]

    def task_page(self, project, limit, offset):
        limit = max(1, min(500, limit))
        with self.db() as c:
            c.execute('BEGIN')
            total = c.execute('SELECT count(*) FROM tasks WHERE project=?', (project,)).fetchone()[0]
            offset = max(0, min(offset, ((total - 1) // limit) * limit))
            rows = c.execute(
                'SELECT t.*,p.name project_name FROM tasks t JOIN projects p ON p.id=t.project WHERE t.project=? ORDER BY t.id DESC LIMIT ? OFFSET ?',
                (project, limit, offset),
            ).fetchall()
        return dict(tasks=[dict(r) for r in rows], tasks_total=total, tasks_offset=offset)

    def interrupted_tasks(self):
        """Return all tasks currently marked doing across all projects without row-cap truncation."""
        with self.db() as c:
            return [dict(r) for r in c.execute(
                "SELECT t.*,p.name project_name FROM tasks t JOIN projects p ON p.id=t.project WHERE t.status='doing' ORDER BY t.id DESC"
            ).fetchall()]

    def add_task(self,project,title,detail,accept):
        if not all(isinstance(v,str) and v.strip() for v in (title,detail,accept)):
            raise ValueError('请填写目标、任务说明和验收标准')
        with self.db() as c:
            if not c.execute('SELECT id FROM projects WHERE id=?',(project,)).fetchone():raise ValueError('项目不存在')
            return c.execute('INSERT INTO tasks(project,title,detail,accept,status,progress,note,created) VALUES(?,?,?,?,?,?,?,?)',
                             (project,str(title)[:180],str(detail)[:8000],str(accept)[:4000],'queued',0,'',time.time())).lastrowid

    def update(self,ident,status,progress=None,note=''):
        with self.db() as c:
            if progress is None:c.execute('UPDATE tasks SET status=?,note=? WHERE id=?',(status,str(note)[:1000],ident))
            else:c.execute('UPDATE tasks SET status=?,progress=?,note=? WHERE id=?',(status,max(0,min(100,int(progress))),str(note)[:1000],ident))


class PersonalAgent(A.Agent):
    def __init__(self,acfg,log,projects,task_id,**kw):
        super().__init__(acfg,log,**kw);self.projects=projects;self.task_id=task_id
        self.saved={};self.baseline={};self.saved_once=False;self.skipped_oversized=[]

    def call(self,cfg,path,body=None):
        task=self.projects.task(self.task_id)
        if path=='/api/logs':return {'ok':True}
        if path.endswith('/start'):
            self.projects.update(self.task_id,'doing');return {'ok':True}
        if path.endswith('/progress'):
            self.projects.update(self.task_id,body.get('status','doing'),100 if body.get('status')=='done' else body.get('progress'),body.get('note',''))
            self.emit('progress',**dict(body,task_id=self.task_id))
            return {'ok':True}
        if path==f'/api/tasks/{self.task_id}':
            return {'ok':True,'task':dict(task,assignee=1)}
        return {'ok':False,'error':'个人项目不访问团队API'}

    def pull(self,cfg):return True

    def push(self,cfg,task,msg,touched=()):
        valid,hashes,skipped=personal_file_hashes(cfg['dir'])
        self.skipped_oversized=skipped
        changed=sum(hashes.get(k)!=self.saved.get(k) for k in hashes.keys()|self.saved.keys())
        notes=[]
        if skipped:
            notes.append('以下文件超过个人快照单文件 50MiB 上限已跳过：' + ', '.join(skipped[:5]))
        if changed:
            folder=Path(cfg['dir'])/'.teamhub'/'snapshots';folder.mkdir(parents=True,exist_ok=True)
            with zipfile.ZipFile(folder/(str(task['id'])+'-'+uuid.uuid4().hex[:10]+'.zip'),'w',zipfile.ZIP_DEFLATED) as z:
                for rel,path in valid.items():
                    try: z.write(path,rel)
                    except OSError: pass
            # Keep at most 5 most recent snapshots per task to prevent unbounded disk growth
            snaps = sorted(folder.glob(f"{task['id']}-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in snaps[5:]:
                try: old.unlink()
                except OSError: pass
            self.saved=hashes;self.saved_once=True;self.stats['pushed']+=changed
            self.log(f'已保存本地快照：{changed} 个文件变化')
        return changed,notes,self.saved_once

    def dirty_files(self,cfg,task):
        _,hashes,_=personal_file_hashes(cfg['dir'])
        return [key for key in hashes.keys()|self.saved.keys() if hashes.get(key)!=self.saved.get(key)]

    def execute(self):
        saved=self.projects.task(self.task_id)
        task={**saved,'assignee':1,'owns':[],'deps':[],'last_note':saved['note'],'retry':bool(saved['note'])}
        _,baseline,skipped=personal_file_hashes(saved['root'])
        self.baseline=dict(baseline);self.saved=dict(baseline);self.saved_once=False;self.skipped_oversized=skipped
        if saved['status'] in ('paused','blocked','doing'):
            from agent_memory import Memory
            try:
                task['_resume_trace'] = Memory(self.projects.path.parent).personal_checkpoint(self.task_id)
            except (OSError, ValueError, sqlite3.Error) as exc:
                self.log('未能读取上次执行记录：'+str(exc)[:120])
        self.running[task['id']]=task['title']
        cfg={'dir':saved['root'],'_personal':True}
        try:
            self._guard(cfg,task,'个人项目：只在当前工作目录执行。先ls/read现有文件；先实现验收范围，再验证。文件以本地快照保存，不提交团队仓库。文档、数据处理或代码任务均可；不要删除用户既有成果。')
        finally:
            current=self.projects.task(self.task_id)
            if current and current['status']=='doing':
                self.projects.update(self.task_id,'paused',note='执行已停止，下次可从已有文件继续')
