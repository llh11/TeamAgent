import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'client'),str(ROOT/'hub'),str(ROOT/'shared')]
import agent_design as D
import teamagent as A
import teamctl as C

BRIEF={'audience':'项目协作团队','direction':'清晰克制的蓝色协作工作台','palette':{'paper':'#f3f7f8','text':'#183342','accent':'#1662ce','line':'#dbe5e9'},'typography':'微软雅黑中文回退，正文15px标题38px','layout':'桌面主任务与右侧协作栏，手机单列','signature':'以任务进度与明确交接构建信息层级','states':['空状态指引','错误与修复','键盘焦点','移动导航展开']}
BROWSER=os.environ.get('TEAMHUB_BROWSER_TESTS')=='1'


class AgentDesignTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'web').mkdir()
        shutil.copy2(ROOT/'tests/fixtures/design-review.html',self.root/'web/index.html')
        self.task={'id':7,'title':'实现工作台界面','detail':'响应式团队任务','assignee':2,'owns':['web/'],'accept':'双端可用'}
        self.session=D.DesignSession(self.root,self.task)

    def fake_evidence(self):
        png=self.session.folder/'stub.png'
        png.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9S0AAAAASUVORK5CYII='))
        self.session.evidence={'id':'test','ok':True,'fingerprint':D.fingerprint(self.root),'images':[str(png),str(png)],'views':[{'view':'desktop'},{'view':'mobile'}]}

    def test_official_bundle_license_and_source_hashes(self):
        with zipfile.ZipFile(D.BUNDLE) as z:
            source=json.loads(z.read('SOURCE.json'))
            self.assertEqual(source['license'],'Apache-2.0')
            for name,want in source['sha256'].items():
                self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(),want)
                self.assertEqual(z.read(name),(ROOT/'client/vendor/anthropic-frontend-design'/name).read_bytes())
        self.assertIn('Frontend Design',D.skill_text())

    def test_backend_stays_light_and_ui_is_detected(self):
        self.assertFalse(D.needs_design({'title':'登录API接口','owns':['backend/']}))
        for own in ('web/','src/App.tsx','static/main.js','templates/index.html'):
            self.assertTrue(D.needs_design({'title':'任务','owns':[own]}))
        self.assertTrue(D.needs_design({'title':'改善界面审美','owns':['src/']}))

    def test_deepseek_action_budget_uses_low_effort_without_changing_model(self):
        bodies=[]
        def response(request,**kw):
            bodies.append(json.loads(request.data))
            stream=io.BytesIO(b'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n')
            stream.headers={'Content-Type':'text/event-stream'}
            return stream
        for model,effort,want in [('deepseek-flash',None,'low'),('deepseek-flash','high','high'),('claude-opus-5-5',None,None)]:
            cfg={'llm_base':'http://localhost:1234/v1','llm_key':'test','model':model}
            if effort:cfg['reasoning_effort']=effort
            with patch.object(A.urllib.request,'urlopen',side_effect=response):
                self.assertEqual(A.llm_chat(cfg,[],tries=1)[0],'OK')
            self.assertEqual(bodies[-1].get('reasoning_effort'),want)
            self.assertEqual(bodies[-1]['model'],model)
        with patch.object(A.urllib.request,'urlopen',side_effect=response):
            A.llm_chat({'llm_base':'http://localhost:1234/v1','llm_key':'test','model':'deepseek-flash','_design_review':True},[],tries=1)
        self.assertEqual(bodies[-1]['reasoning_effort'],'none')

    def test_reasoning_only_truncation_is_actionable(self):
        stream=io.BytesIO(b'data: {"model":"deepseek-flash","choices":[{"delta":{"reasoning_content":"private thinking"},"finish_reason":"length"}]}\n\ndata: [DONE]\n')
        stream.headers={'Content-Type':'text/event-stream'}
        cfg={'llm_base':'http://localhost:1234/v1','llm_key':'test','model':''}
        import time
        with patch.object(A.urllib.request,'urlopen',return_value=stream):
            with self.assertRaises(A.LLMError) as raised:A._llm_once(cfg,[],8000,30,time.monotonic()+60,None)
        self.assertEqual(raised.exception.code,-3)
        self.assertNotIn('private thinking',str(raised.exception))

    def test_relay_default_reasoning_fallback_once_within_same_deadline(self):
        cfg={'llm_base':'http://localhost:1234/v1','llm_key':'test','model':''}
        error=A.LLMError('reasoning budget exhausted',-3);error.response_model='deepseek-flash'
        with patch.object(A,'_llm_once',side_effect=[error,('OK','stop')]) as once:
            self.assertEqual(A.llm_chat(cfg,[],tries=1),('OK','stop'))
        self.assertNotIn('reasoning_effort',cfg)
        self.assertEqual(once.call_args_list[1].args[0]['reasoning_effort'],'low')
        self.assertEqual(once.call_args_list[0].args[4],once.call_args_list[1].args[4])
        with patch.object(A,'_llm_once',side_effect=error) as once:
            with self.assertRaises(A.LLMError):A.llm_chat(cfg,[],tries=1)
            self.assertEqual(once.call_count,2)
        with patch.object(A,'_llm_once',side_effect=error) as once:
            with self.assertRaises(A.LLMError):A.llm_chat(dict(cfg,model='deepseek-flash'),[],tries=1)
            self.assertEqual(once.call_count,1)

    def test_quality_gate_requires_brief_current_preview_and_review(self):
        self.assertTrue(self.session.completion_problems())
        with self.assertRaises(ValueError):self.session.save_brief({'direction':'blue'})
        self.session.save_brief(BRIEF);self.assertTrue(self.session.completion_problems())
        self.fake_evidence();self.assertTrue(self.session.completion_problems())
        self.session.record_review({'pass':True,'summary':'测试桩审阅通过','findings':[]})
        self.assertEqual(self.session.completion_problems(),[])
        (self.root/'web/index.html').write_text('<p>changed</p>',encoding='utf-8')
        self.assertTrue(self.session.completion_problems())
        self.assertFalse(D.DesignSession(self.root,self.task).evidence)

    def test_reviewer_sees_images_bounded_and_cannot_claim_pass_with_issues(self):
        self.session.save_brief(BRIEF);self.fake_evidence()
        msgs=self.session.review_messages(self.task)
        self.assertEqual(len([x for x in msgs[1]['content'] if x['type']=='image_url']),2)
        self.session.record_review({'pass':True,'summary':'仍有问题','findings':[{'severity':'medium','issue':'标题遮挡','fix':'调整边距'}]})
        self.assertFalse(self.session.review['pass'])
        self.session.review_messages(self.task);self.session.review_messages(self.task)
        with self.assertRaises(ValueError):self.session.review_messages(self.task)
        with self.assertRaises(ValueError):self.session.record_review({'pass':True})

    def test_local_preview_rejects_external_urls_commands_and_traversal(self):
        self.session.save_brief(BRIEF)
        for url in ('https://example.com/','http://127.0.0.1/','http://user:secret@localhost:9000/','file:///a'):
            with self.assertRaises(ValueError):D.local_url(url)
        with self.assertRaises(ValueError):self.session.capture({'entry':'../x.html'},A.is_dangerous,threading.Event())
        with self.assertRaises(ValueError):self.session.capture({'command':'shutdown /s','url':'http://localhost:8123/'},A.is_dangerous,threading.Event())
        with self.assertRaises(ValueError):self.session.capture({'command':'python app.py --host 0.0.0.0'},A.is_dangerous,threading.Event())

    def test_manual_claude_skill_install_preserves_customization(self):
        dest=Path(D.install_manual_skill(self.root))
        self.assertIn('Frontend Design',(dest/'SKILL.md').read_text(encoding='utf-8'))
        self.assertTrue(C.ignored('.claude/skills/teamhub-frontend-design/SKILL.md'))
        (dest/'SKILL.md').write_text('my custom',encoding='utf-8')
        with self.assertRaises(ValueError):D.install_manual_skill(self.root)
        self.assertEqual((dest/'SKILL.md').read_text(),'my custom')

    def test_updater_installs_new_assets_and_validates_whole_batch(self):
        folder=self.root/'bin';folder.mkdir()
        sources={name:(ROOT/'client'/name).read_bytes() for name in C.CLIENT_FILES}
        manifest={'files':{name:C.sha(data) for name,data in sources.items()}}
        def fetch(path,**kw):return manifest if path=='/client/manifest' else sources[path[1:]]
        with patch.object(C,'__file__',str(folder/'teamctl.py')),patch.object(C,'call',side_effect=fetch):
            self.assertEqual(set(C.selfupdate({'dir':str(self.root)},log=lambda _:None)),set(sources))
        for name,data in sources.items():self.assertEqual((folder/name).read_bytes(),data)
        (folder/'agent_design.py').write_text('old=1\n')
        sources['frontend-design.skill.zip']=b'invalid zip';manifest['files']['frontend-design.skill.zip']=C.sha(b'invalid zip')
        with patch.object(C,'__file__',str(folder/'teamctl.py')),patch.object(C,'call',side_effect=fetch):
            self.assertEqual(C.selfupdate({},log=lambda _:None),[])
        self.assertEqual((folder/'agent_design.py').read_text(),'old=1\n')

    def test_manifest_and_asset_downloads_match_distribution(self):
        import app
        with patch.object(app,'HERE',str(self.root)),patch.dict(app.app.config,TESTING=True):
            client=app.app.test_client()
            data=client.get('/client/manifest').json
            self.assertEqual(data['files'],{})
            self.assertEqual(data['package']['package_type'],'exe')
            self.assertEqual(data['download_url'],'/download/teamagent/windows')
            for route in ('/teamctl.py','/teamagent.py','/agent_studio.py','/client.zip','/teamagent_pkg/x.py'):
                response=client.get(route)
                self.assertEqual(response.status_code,410)
                self.assertIn('/download/teamagent/windows',response.json['error'])
            self.assertEqual(client.get('/config.json').status_code,404)
        ps=app.PS_TEMPLATE
        self.assertTrue(ps.isascii())
        self.assertIn('UTF8Encoding $false',ps)
        self.assertNotIn('Set-Content',ps)
        self.assertLess(ps.index('daemon.pid'),ps.index('Invoke-WebRequest'))
        self.assertIn('teamhub-daemon.vbs',ps)

    def test_agent_cannot_finish_ui_without_evidence(self):
        agent=A.Agent({'max_steps':2},lambda _:None)
        actions=[{'write':[{'path':'web/new.html','content':'<p>未设计</p>'}],'done':True},{'design_brief':BRIEF,'done':True}]
        with patch.object(A,'hub',return_value={'ok':True}),patch.object(agent,'still_assigned',return_value=True),patch.object(agent,'pull'),patch.object(A,'read_context',return_value=('',set())),patch.object(agent,'push',return_value=(1,[],True)),patch.object(agent,'report_done') as done,patch.object(A,'llm_chat',side_effect=[(json.dumps(x,ensure_ascii=False),'stop') for x in actions]):
            agent.work({'dir':str(self.root)},self.task,'')
            done.assert_not_called()
            self.assertFalse((self.root/'web/new.html').exists())

    def test_three_failed_visual_reviews_report_blocked_without_more_model_loops(self):
        self.session.save_brief(BRIEF);self.fake_evidence()
        agent=A.Agent({'max_steps':10},lambda _:None)
        replies=[]
        for _ in range(3):
            replies += [(json.dumps({'design_review':True}),'stop'),('{"invalid":"review"}','stop')]
        with patch.object(D,'DesignSession',return_value=self.session),patch.object(A,'hub',return_value={'ok':True}),patch.object(agent,'still_assigned',return_value=True),patch.object(agent,'pull'),patch.object(A,'read_context',return_value=('',set())),patch.object(agent,'push',return_value=(1,[],True)),patch.object(agent,'report') as report,patch.object(agent,'report_done') as done,patch.object(A,'llm_chat',side_effect=replies) as model:
            agent.work({'dir':str(self.root)},self.task,'')
        self.assertEqual(model.call_count,6)
        self.assertEqual(report.call_args.args[2],'blocked')
        done.assert_not_called()

    @unittest.skipUnless(BROWSER,'opt-in real browser test')
    def test_independent_scenarios_reset_page_state_and_capture_evidence(self):
        (self.root/'web/index.html').write_text('<meta name="viewport" content="width=device-width"><button id="add" onclick="document.querySelector(\'p\').textContent+=\'X\'">Add</button><p>initial</p>')
        self.session.save_brief(BRIEF)
        self.session.capture({'entry':'web/index.html','steps':[{'action':'click','selector':'#add'}],
                              'scenarios':[{'name':'fresh scenario','steps':[{'action':'click','selector':'#add'}]}]},A.is_dangerous,threading.Event())
        evidence=self.session.evidence
        self.assertTrue(evidence['ok'],evidence)
        self.assertEqual(len(evidence['images']),4)
        self.assertIn('initialX',evidence['views'][-1]['text'])
        self.assertNotIn('initialXX',evidence['views'][-1]['text'])

    @unittest.skipUnless(BROWSER,'opt-in real browser test')
    def test_real_browser_dual_view_and_mobile_interaction(self):
        self.session.save_brief(BRIEF)
        self.session.capture({'entry':'web/index.html','steps':[{'action':'click','selector':'button[aria-label="展开导航"]'}]},A.is_dangerous,threading.Event())
        evidence=self.session.evidence
        self.assertTrue(evidence['ok'],evidence)
        self.assertEqual([v['view'] for v in evidence['views']],['desktop','mobile','interaction'])
        self.assertEqual(len(evidence['images']),3)
        for path in evidence['images']:self.assertGreater(Path(path).stat().st_size,10000)
        self.assertTrue(self.session.completion_problems()) # screenshot alone is not a visual verdict

    @unittest.skipUnless(BROWSER,'opt-in real browser test')
    def test_real_render_detects_overflow_and_blocks_review(self):
        (self.root/'web/index.html').write_text('<html><title>溢出样例</title><body><div style="width:2000px">这是用于检查页面溢出的模拟测试内容</div></body></html>',encoding='utf-8')
        self.session.save_brief(BRIEF)
        self.session.capture({'entry':'web/index.html'},A.is_dangerous,threading.Event())
        self.assertFalse(self.session.evidence['ok'])
        self.assertIn('溢出',str(self.session.evidence['issues']))
        with self.assertRaises(ValueError):self.session.review_messages(self.task)

    @unittest.skipUnless(BROWSER,'opt-in real browser test')
    def test_dynamic_preview_stops_service_after_capture(self):
        self.session.save_brief(BRIEF)
        interpreter='py -3.12' if os.name=='nt' else 'python3'
        self.session.capture({'command':interpreter+' -m http.server {port} --bind 127.0.0.1','path':'/web/index.html'},A.is_dangerous,threading.Event())
        self.assertTrue(self.session.evidence['ok'])
        from urllib.parse import urlsplit
        port=urlsplit(self.session.evidence['url']).port
        with self.assertRaises(OSError):socket.create_connection(('127.0.0.1',port),timeout=.3)

    @unittest.skipUnless(BROWSER,'opt-in real browser test')
    def test_agent_loop_stub_model_with_real_browser_and_image_review(self):
        agent=A.Agent({'max_steps':5},lambda _:None)
        replies=[{'design_brief':BRIEF},{'preview':{'entry':'web/index.html'}},{'design_review':True},{'pass':True,'summary':'测试桩审阅，验证工具流程','findings':[]},{'done':True,'say':'工具流程验收完成'}]
        calls=[]
        def model(cfg,messages,**kw):
            calls.append(json.loads(json.dumps(messages)))
            return json.dumps(replies.pop(0),ensure_ascii=False),'stop'
        with patch.object(A,'hub',return_value={'ok':True}),patch.object(agent,'still_assigned',return_value=True),patch.object(agent,'pull'),patch.object(A,'read_context',return_value=('',set())),patch.object(agent,'push',return_value=(1,[],True)),patch.object(agent,'dirty_files',return_value=[]),patch.object(agent,'report_done',return_value=True) as done,patch.object(A,'llm_chat',side_effect=model):
            agent.work({'dir':str(self.root)},self.task,'')
        done.assert_called_once()
        reviewer=[msgs for msgs in calls if msgs[0]['content']==D.REVIEW_SYSTEM][0]
        self.assertEqual(len([x for x in reviewer[1]['content'] if x['type']=='image_url']),2)
        self.assertTrue(any(isinstance(m['content'],list) for msgs in calls if msgs is not reviewer for m in msgs))


if __name__=='__main__':unittest.main()
