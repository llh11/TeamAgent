"""Tests for the 7-area TeamAgent capability upgrade:
1. Local Agent skills/plugins & model-agnostic profiles
2. Universal JSON & XML tool-call resilience (client + hub)
3. Central Decision Hub (plan sanitization, multi-factor scoring, triage)
4. Forge selective gene distillation & pruning
5. DeepSeek default pricing & team balance (gift + actual budget)
6. Gzip compression & static asset caching
"""
import gzip
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'hub'))
sys.path.insert(0, str(ROOT / 'client'))
sys.path.insert(0, str(ROOT / 'shared'))

import agent_skills
import decision_hub
import forge_engine
import llm
import pricing
import teamagent


class UpgradeCapabilitiesTests(unittest.TestCase):
    def test_skills_and_plugins_lifecycle_and_model_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            sid = agent_skills.save_skill(tmp, 'api-check', '验证 REST 接口', '先跑 /health 再测错误码', ['api', 'rest'])
            self.assertEqual(sid, 'api-check')
            items = agent_skills.list_skills(tmp)
            self.assertEqual(len(items), 1)
            self.assertTrue(items[0]['enabled'])
            block, matched = agent_skills.match_skills(tmp, '', '编写 REST API 接口测试')
            self.assertEqual(matched, ['api-check'])
            self.assertIn('先跑 /health', block)
            agent_skills.toggle_skill(tmp, sid, False)
            self.assertEqual(agent_skills.match_skills(tmp, '', 'REST API')[1], [])
            agent_skills.delete_skill(tmp, sid)
            self.assertEqual(agent_skills.list_skills(tmp), [])

            # Plugin execution
            pdir = Path(tmp) / 'plugins' / 'echo-tool'
            pdir.mkdir(parents=True)
            (pdir / 'plugin.json').write_text(json.dumps({
                'id': 'echo-tool', 'name': 'Echo', 'description': 'Echo test',
                'tools': [{'name': 'ping', 'description': 'Ping', 'command': 'python -c "import os; print(os.environ.get(\'TEAMAGENT_PLUGIN_ARG\'))"'}]
            }), encoding='utf-8')
            res = agent_skills.run_plugin_tool(tmp, tmp, 'echo-tool', 'ping', 'hello-plugin')
            self.assertEqual(res['exit'], 0)
            self.assertEqual(res['output'], 'hello-plugin')

            # Model profiles
            self.assertEqual(agent_skills.model_profile('deepseek-reasoner')['tier'], 'reasoning')
            self.assertFalse(agent_skills.model_profile('deepseek-reasoner')['prefer_tools'])
            self.assertEqual(agent_skills.model_profile('qwen2.5-7b-instruct')['tier'], 'compact')
            self.assertTrue(agent_skills.model_profile('qwen2.5-7b-instruct')['single_step_hint'])
            self.assertEqual(agent_skills.model_profile('deepseek-chat')['tier'], 'strong')

    def test_universal_json_and_xml_tool_call_resilience(self):
        # Thinking tags + JS comment + trailing comma + raw newline in string
        messy = '<think>let me check</think>\n```json\n{\n  // step comment\n  "say": "line1\nline2",\n  "ls": ["."],\n}\n```'
        parsed = teamagent.extract_json(messy)
        self.assertEqual(parsed['ls'], ['.'])
        self.assertIn('line1', parsed['say'])

        # XML <tool_call> format emitted by weaker/open-weight models
        xml_reply = '好的，我先读取文件。\n<tool_call>{"name": "read_file", "arguments": {"path": "app.py",}}</tool_call>'
        parsed_xml = teamagent.extract_json(xml_reply)
        self.assertEqual(parsed_xml['read'][0]['path'], 'app.py')

        # Hub LLM extract_json with <think> + trailing comma + comment
        hub_messy = '<think>reasoning...</think>{"tasks": [{"key": "t1", "title": "A",}], // ok\n}'
        self.assertEqual(llm.extract_json(hub_messy)['tasks'][0]['key'], 't1')

    def test_decision_hub_sanitization_and_scoring(self):
        raw = {'tasks': [
            {'key': 't1', 'title': '后端', 'owns': './backend\\api.py', 'deps': ['t1', 'missing']},
            {'key': 't2', 'title': '前端', 'owns': 'frontend/', 'deps': 't1'},
        ]}
        clean = decision_hub.sanitize_plan(raw)
        self.assertEqual(clean['tasks'][0]['owns'], ['backend/api.py'])
        self.assertEqual(clean['tasks'][0]['deps'], [])
        self.assertEqual(clean['tasks'][1]['owns'], ['frontend/'])
        self.assertEqual(clean['tasks'][1]['deps'], ['t1'])

        m1 = {'id': 1, 'skills': 'python flask sql'}
        m2 = {'id': 2, 'skills': 'react css'}
        task = {'title': '编写 Flask SQL 接口', 'skill': 'python'}
        s1 = decision_hub.score_assignee(m1, task, {1: 30, 2: 30})
        s2 = decision_hub.score_assignee(m2, task, {1: 30, 2: 30})
        self.assertLess(s1, s2)

    def test_forge_selective_distillation_and_pruning(self):
        trivial = {'outcome': 'incomplete', 'checks': [], 'signals': []}
        self.assertFalse(forge_engine.distill_value({}, trivial)['valuable'])
        valuable = {
            'outcome': 'checks_passed',
            'checks': [{'command': 'pytest', 'exit': 0}],
            'signals': ['ModuleNotFoundError:yaml'],
            'turning_point': {'step': 3, 'resolved': ['ModuleNotFoundError:yaml'], 'method': 'install pyyaml'},
            'artifacts': '[{"path":"app.py"}]',
        }
        res = forge_engine.distill_value({'guards': ['g1', 'g2']}, valuable)
        self.assertTrue(res['valuable'])
        self.assertGreaterEqual(res['score'], 70)

        with tempfile.TemporaryDirectory() as tmp:
            f = forge_engine.Forge(Path(tmp) / 'forge.sqlite3', 'test')
            for i in range(6):
                st = {'title': f'策略 {i}', 'when': f'条件 {i}', 'preconditions': 'p', 'steps': [f'step {i}'],
                      'validation': 'pytest', 'limits': 'l', 'intent': 'repair', 'platform': 'Windows'}
                ev = {'run_id': f'r{i}', 'task': f't{i}', 'status': 'done', 'outcome': 'checks_passed',
                      'checks': [{'command': 'pytest', 'exit': 0}], 'environment': 'win', 'artifacts': 'a'}
                f.record(st, ev)
            removed = f.prune(max_assets=3, stale_days=0)
            self.assertEqual(removed, 3)
            self.assertEqual(len(f.assets()), 3)

    def test_deepseek_default_pricing_fallback(self):
        ts = time.time()
        r_chat = pricing.resolve_rate('deepseek-chat', {}, ts)
        self.assertTrue(r_chat['enabled'])
        self.assertEqual(r_chat['currency'], 'CNY')
        self.assertEqual(r_chat['input'], 2.0)
        self.assertEqual(r_chat['output'], 8.0)

        r_reason = pricing.resolve_rate('deepseek-reasoner', {}, ts)
        self.assertTrue(r_reason['enabled'])
        self.assertEqual(r_reason['output'], 16.0)

        # User custom override takes precedence
        r_custom = pricing.resolve_rate('deepseek-chat', {'deepseek-chat': {'input': 1.0, 'output': 3.0, 'enabled': True}}, ts)
        self.assertEqual(r_custom['input'], 1.0)
        # Unknown model remains unpriced
        self.assertFalse(pricing.resolve_rate('custom-model', {}, ts)['enabled'])

    def test_placeholder_smart_classification(self):
        import paper_work
        # AI-doable placeholders -> agent
        self.assertEqual(paper_work.classify_placeholder('性别、年龄、学历等群体差异检验的统计量与显著性')[0], 'agent')
        self.assertEqual(paper_work.classify_placeholder('绘制用户分布柱状图与可视化')[0], 'agent')
        self.assertEqual(paper_work.classify_placeholder('补充相关文献检索与综述')[0], 'agent')
        # Real-world / human-only placeholders -> human
        self.assertEqual(paper_work.classify_placeholder('有效样本量')[0], 'human')
        self.assertEqual(paper_work.classify_placeholder('路口摄像头的采集时段')[0], 'human')
        self.assertEqual(paper_work.classify_placeholder('实地问卷发放与回收')[0], 'human')


if __name__ == '__main__':
    unittest.main()
