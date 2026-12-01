"""Regression coverage for minimum planning, automatic handoff and evidence-bound review."""
import base64
import io
import json
import time
import zipfile
from unittest.mock import patch

try:
    from .test_paper_work import PaperWork as Fixture
except ImportError:
    from test_paper_work import PaperWork as Fixture
import llm
import store
import task_review


class FastDraft(Fixture):
    # Inherit only helpers/fixtures; avoid rerunning the formal planning suite.
    def test_minimal_plan_reuses_existing_outline_and_rejects_unrequested_work(self):
        pid=self.req('/api/papers',{'title':'短文','template':'draft'})['paper_id']
        old=self.req(f'/api/papers/{pid}')['sections']
        result={'sections':[{'title':'重新建立一套大纲'}],
                'work':[{'title':'索取签名扫描件','type':'human'}, {'title':'专家评审','type':'human'},
                        {'title':'公开文献检索','type':'search','sections':[f'e{old[0]["id"]}'],'accept':'有两条真实文献'}]}
        with patch.object(llm,'chat',return_value=json.dumps(result)):
            self.req(f'/api/papers/{pid}/plan',{'goal':'初稿只需要简述背景'})
        prop=self.req(f'/api/papers/{pid}')['paper']['proposal']
        self.assertEqual(prop['sections'],[])
        self.assertEqual([x['title'] for x in prop['work']],['公开文献检索'])
        applied=self.req(f'/api/papers/{pid}/proposal',{'created':prop['created']})
        self.assertEqual(applied['human_tasks'],[])
        self.assertEqual(len(self.req(f'/api/papers/{pid}')['sections']),4)
        self.assertEqual(store.row('SELECT draft_instruction FROM papers WHERE id=?',(pid,))['draft_instruction'],'初稿只需要简述背景')

    def test_section_block_has_one_executor_and_one_reviewed_package(self):
        pid=self.req('/api/papers',{'title':'板块论文','template':'draft'})['paper_id']
        sections=self.req(f'/api/papers/{pid}')['sections']
        sid=sections[0]['id']
        self.req(f'/api/papers/{pid}/dispatch-writing',{})
        original=store.row("SELECT ref_id FROM paper_links WHERE paper_id=? AND key=?",(pid,f's{sid}'))['ref_id']
        proposal={'sections':[],'work':[{
            'type':'search','key':'local','title':'检索本章公开文献','assignee':'wang',
            'sections':[f'e{sid}'],'accept':'来源可以核对'}]}
        with patch.object(llm,'chat',return_value=json.dumps(proposal)):
            self.req(f'/api/papers/{pid}/plan',{'goal':'完成初稿'})
        self.req(f'/api/papers/{pid}/proposal',{})
        work=self.req(f'/api/papers/{pid}/work')['items']
        self.assertEqual(len(work),len(sections))
        block=next(x for x in work if x['ref_id']==original)
        self.assertEqual(block['assignee'],sections[0]['owner'])
        self.assertTrue(block['block'])
        self.assertEqual(len(block['block_steps']),1)
        req_path=f"/api/papers/{pid}/package/block/{block['id']}"
        self.req(req_path,{},status=409)
        token={self.wang:'b',self.li:'c',self.admin:'a'}[block['assignee']]
        pre=block['prefix']
        folder=pre+'steps/'+block['block_steps'][0]['key']+'/'
        self.req(f'/api/tasks/{original}/start',{},token)
        def push(files):
            self.req('/api/repo/push',{'task_id':original,'files':[
                {'path':p,'content_b64':base64.b64encode(v.encode()).decode()} for p,v in files]},token)
        push([(pre+'draft.md','这是一段初稿正文，详细说明研究边界和已有依据。'),
              (pre+'evidence.md','依据见检索记录')])
        with patch.object(task_review.jobs,'model_json') as reviewer:
            self.req(f'/api/tasks/{original}/agent-review',{},token)
            reviewer.assert_not_called()
        self.req(f'/api/tasks/{original}/progress',{'status':'done'},token,409)
        push([(folder+'refs.bib','@article{k, title={Example}}'),(folder+'notes.md','来源与相关性')])
        checks=[{'index':n,'criterion':c,'verdict':'pass','path':path,'evidence':'交付文件包含所需内容'}
                for n,(c,path) in enumerate([('正文',pre+'draft.md'),('公开来源',folder+'notes.md')])]
        with patch.object(task_review.jobs,'model_json',return_value={'checks':checks,'summary':'板块通过'}):
            self.req(f'/api/tasks/{original}/agent-review',{},token)
        self.req(f'/api/tasks/{original}/progress',{'status':'done'},token)
        package=self.req(req_path,{})
        r=self.c.get(f"/api/assets/{package['asset']['id']}/file",headers={'Authorization':'Bearer a'})
        with zipfile.ZipFile(io.BytesIO(r.data)) as z:
            self.assertEqual(z.read('draft.md').decode(),'这是一段初稿正文，详细说明研究边界和已有依据。')
            self.assertTrue(any(path.endswith('/refs.bib') for path in z.namelist()))

    def test_guarded_output_requires_independent_review_and_preserves_human_tasks(self):
        h=self.req('/api/human/tasks',{'title':'整理文字简报','detail':'汇总三条已提供记录','criteria':['写出三条记录'],
                                       'deliverable':'brief.md','need_files':1,'assignee':self.wang})['task']
        self.assertTrue(h['agent_task'])
        manual=self.req('/api/human/tasks',{'title':'整理原始扫描件','criteria':['来源可核对']})['task']
        self.assertIsNone(manual['agent_task'])
        tid=h['agent_task']
        path=f"deliver/h{h['id']}/brief.md"
        self.req(f'/api/tasks/{tid}/start',{},'b')
        def push(content):
            previous = store.row('SELECT rev FROM files WHERE path=?', (path,))
            result = self.req('/api/repo/push', {'task_id': tid, 'files': [{
                'path': path, 'content_b64': base64.b64encode(content).decode(),
                'base_rev': previous['rev'] if previous else 0}]}, 'b')
            self.assertEqual(len(result['accepted']), 1)
        push(b'one item')
        self.req(f'/api/tasks/{tid}/progress',{'status':'done'},'b',409)
        def review(verdict):
            return {'checks':[{'index':0,'criterion':'写出三条记录','verdict':verdict,'path':path,
                               'evidence':'核对正文列表','fix':'补齐条目'}],'summary':'检查简报'}
        with patch.object(task_review.jobs,'model_json',return_value=review('rework')):
            self.req(f'/api/tasks/{tid}/agent-review',{},'b')
        self.req(f'/api/tasks/{tid}/progress',{'status':'done'},'b',409)
        push(b'first\nsecond\nthird')
        with patch.object(task_review.jobs,'model_json',return_value=review('pass')):
            self.req(f'/api/tasks/{tid}/agent-review',{},'b')
        push(b'changed after review')
        self.req(f'/api/tasks/{tid}/progress',{'status':'done'},'b',409)
        with patch.object(task_review.jobs,'model_json',return_value=review('pass')):
            self.req(f'/api/tasks/{tid}/agent-review',{},'b')
        self.req(f'/api/tasks/{tid}/progress',{'status':'done'},'b')
        self.assertEqual(store.row('SELECT status FROM human_tasks WHERE id=?',(h['id'],))['status'],'approved')
        self.assertIsNone(store.row('SELECT reviewer FROM human_reviews WHERE task_id=?',(h['id'],))['reviewer'])

    def test_triage_moves_expired_assignment_without_growing_work_and_package_is_generated(self):
        store.set_cfg('project_kind','research')
        pid=self.req('/api/papers',{'title':'短文','template':'draft'})['paper_id']
        lid=self.req(f'/api/papers/{pid}/work',{'type':'code','title':'整理已有脚本','assignee':self.wang})['link_id']
        tid=store.row('SELECT ref_id FROM paper_links WHERE id=?',(lid,))['ref_id']
        store.run("UPDATE tasks SET progress=35,schedule_issue='无可用时段' WHERE id=?",(tid,))
        store.run("INSERT INTO agent_runtime(node,member_id,state,accepting,seen) VALUES('test-node',?,'idle',1,?)",
                  (self.li,time.time()))
        result=self.req(f'/api/papers/{pid}/triage',{})
        self.assertEqual([m['task'] for m in result['moves']],[tid])
        t=store.row('SELECT assignee,progress,schedule_issue FROM tasks WHERE id=?',(tid,))
        self.assertEqual((t['assignee'],t['progress'],t['schedule_issue']),(self.li,35,''))
        self.assertEqual(len(store.rows('SELECT id FROM tasks')),1)
        pack=self.req(f'/api/papers/{pid}/package/generate',{})
        r=self.c.get(f"/api/assets/{pack['asset']['id']}/file",headers={'Authorization':'Bearer a'})
        with zipfile.ZipFile(io.BytesIO(r.data)) as z:
            self.assertEqual(set(z.namelist()),{'draft.md','README.md','references.bib'})
            self.assertIn('尚未撰写',z.read('README.md').decode())


for _name in dir(Fixture):
    if _name.startswith('test_'):
        setattr(FastDraft,_name,None)
del Fixture
