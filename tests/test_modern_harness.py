"""Regression tests for the upgraded modern local Agent harness, Forge graduation, and cloud scheduling/paper fixes."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]
import teamagent
import teamctl
import forge_runtime


class ModernHarnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cfg = {'dir': str(self.root), '_personal': True}
        self.agent = teamagent.Agent(dict(teamagent.DEFAULTS), lambda _: None)

    def test_tool_calls_to_action_converts_native_openai_tools(self):
        tcs = [
            {'function': {'name': 'edit_file', 'arguments': json.dumps({'path': 'src/a.py', 'old_text': 'x = 1', 'new_text': 'x = 2'})}},
            {'function': {'name': 'grep', 'arguments': json.dumps({'pattern': 'def main', 'path': 'src'})}},
            {'function': {'name': 'run_command', 'arguments': json.dumps({'cmd': 'python -m unittest'})}},
            {'function': {'name': 'report_progress', 'arguments': json.dumps({'say': 'fix x', 'progress': 80, 'done': False})}},
        ]
        act = teamagent._tool_calls_to_action(tcs)
        self.assertEqual(act['edit'][0]['path'], 'src/a.py')
        self.assertEqual(act['grep'][0]['pattern'], 'def main')
        self.assertEqual(act['run'], ['python -m unittest'])
        self.assertEqual((act['say'], act['progress']), ('fix x', 80))

    def test_edit_grep_glob_read_lines_and_delete_tools(self):
        (self.root / 'src').mkdir()
        target = self.root / 'src' / 'big.py'
        target.write_text('\n'.join(f'line_{i} = {i}' for i in range(1, 51)) + '\n', encoding='utf-8')
        task = {'id': 1, 'owns': ['src/']}
        seen, partial, notes = set(), {}, []
        # Line-numbered read
        reads = self.agent.do_reads(self.cfg, [{'path': 'src/big.py', 'start_line': 10, 'end_line': 15}], seen, partial)
        self.assertIn('10: line_10 = 10', reads[0])
        self.assertIn('15: line_15 = 15', reads[0])
        # Surgical edit without full-file read
        edited = self.agent.do_edits(self.cfg, task, [{'path': 'src/big.py', 'old_text': 'line_25 = 25', 'new_text': 'line_25 = 999'}], seen, notes)
        self.assertEqual(edited, ['src/big.py'])
        self.assertEqual(notes, [])
        self.assertIn('line_25 = 999', target.read_text(encoding='utf-8'))
        # Grep & Glob
        grepped = self.agent.do_grep(self.cfg, [{'pattern': '999', 'path': 'src'}])
        self.assertIn('src/big.py:25: line_25 = 999', grepped[0])
        globbed = self.agent.do_glob(self.cfg, [{'pattern': '**/*.py', 'path': '.'}])
        self.assertIn('src/big.py', globbed[0])
        # Delete inside owns
        deleted = self.agent.do_deletes(self.cfg, task, ['src/big.py'], notes)
        self.assertEqual(deleted, ['src/big.py'])
        self.assertFalse(target.exists())

    def test_run_cmd_scrubs_secrets_and_retains_head_and_tail(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-super-secret-value', 'TEAM_NORMAL_VAR': 'hello'}):
            out = teamagent.run_cmd('python -c "import os; print(os.environ.get(\'OPENAI_API_KEY\', \'SCRUBBED\'), os.environ.get(\'TEAM_NORMAL_VAR\'))"', str(self.root))
        self.assertIn('SCRUBBED hello', out)
        self.assertNotIn('sk-super-secret-value', out)
        big = teamagent._clip_output('HEAD_MARKER' + ('x' * 12000) + 'TAIL_MARKER')
        self.assertIn('HEAD_MARKER', big)
        self.assertIn('TAIL_MARKER', big)
        self.assertIn('省略中间', big)

    def test_context_compaction_strips_old_images_and_keeps_work_log(self):
        msgs = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'task'},
        ]
        for i in range(8):
            msgs.append({'role': 'assistant', 'content': f'step {i}'})
            msgs.append({'role': 'user', 'content': [{'type': 'text', 'text': f'res {i}'}, {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AAA'}}]})
        compacted = teamagent._compact_messages(msgs, [f'第{i}步: edited file_{i}.py' for i in range(8)], keep_tail=6)
        # Adjacent user messages must be merged, work summary preserved, old images stripped
        for a, b in zip(compacted, compacted[1:]):
            self.assertFalse(a['role'] == 'user' and b['role'] == 'user')
        joined = json.dumps(compacted, ensure_ascii=False)
        self.assertIn('此前步骤工作摘要', joined)
        self.assertIn('前轮 1 张截图已省略', joined)

    def test_still_assigned_survives_transient_none_network_blip(self):
        self.agent._task_owners = {7: 2}
        with patch.object(self.agent, 'call', return_value=None):
            self.assertTrue(self.agent.still_assigned(self.cfg, 7))
        with patch.object(self.agent, 'call', return_value={'ok': True, 'task': {'id': 7, 'assignee': 9, 'status': 'doing'}}):
            self.assertFalse(self.agent.still_assigned(self.cfg, 7))

    def test_oversized_file_is_not_deleted_from_hub_and_pull_preserves_local_edits(self):
        # 1. File > 2 MiB still exists on disk -> must NOT emit delete=True
        big = self.root / 'data.bin'
        big.write_bytes(b'0' * (2 * 1024 * 1024 + 10))
        st = {'rev': 1, 'files': {'data.bin': {'sha': 'abc', 'rev': 1}}}
        teamctl.save_state(self.cfg, st)
        pushed_payloads = []
        with patch.object(self.agent, 'call', side_effect=lambda cfg, path, body=None: pushed_payloads.append(body) or {'ok': True, 'accepted': []}):
            self.agent.push(self.cfg, {'id': 1, 'owns': []}, 'sync')
        self.assertEqual(pushed_payloads, [])

        # 2. Remote delete when local file has unpushed edits -> must preserve local file
        local_f = self.root / 'keep.py'
        local_f.write_text('local unpushed edits', encoding='utf-8')
        st2 = {'rev': 1, 'files': {'keep.py': {'sha': teamctl.sha(b'old synced'), 'rev': 1}}}
        teamctl.save_state(self.cfg, st2)
        with patch.object(teamctl, 'call', side_effect=[{'ok': True, 'rev': 2, 'files': [{'path': 'keep.py', 'rev': 2, 'deleted': True}]}, {'ok': True, 'rev': 2, 'files': []}]):
            teamctl.cmd_pull(type('A', (), {'quiet': True})(), cfg=self.cfg)
        self.assertTrue(local_f.exists())
        self.assertEqual(local_f.read_text(encoding='utf-8'), 'local unpushed edits')

    def test_forge_auto_distilled_strategy_graduates_across_tasks_in_same_signal_family(self):
        home = self.root / 'home'
        work = self.root / 'work'
        home.mkdir(); work.mkdir()
        (work / 'a.py').write_text('x=1\n', encoding='utf-8')
        cfg = {'_personal': True, 'dir': str(work)}
        trace1 = [
            {'step': 1, 'method': 'run pytest', 'observed_checks': [{'command': 'pytest', 'exit': 1, 'output_sha256': '1'*64, 'excerpt': "ModuleNotFoundError: No module named 'foo'"}]},
            {'step': 2, 'method': 'install foo and rerun', 'written': ['a.py'], 'observed_checks': [{'command': 'pytest', 'exit': 0, 'output_sha256': '2'*64, 'excerpt': '1 passed'}]},
        ]
        trace2 = [
            {'step': 1, 'method': 'run test', 'observed_checks': [{'command': 'pytest', 'exit': 1, 'output_sha256': '3'*64, 'excerpt': "ModuleNotFoundError: No module named 'bar'"}]},
            {'step': 2, 'method': 'install bar and rerun', 'written': ['a.py'], 'observed_checks': [{'command': 'pytest', 'exit': 0, 'output_sha256': '4'*64, 'excerpt': '2 passed'}]},
        ]
        aid1 = forge_runtime.finish(self.agent, home, cfg, {'id': 1, 'title': 'Task Alpha', 'accept': 'pass'}, 'run-1', trace1, 'done')
        aid2 = forge_runtime.finish(self.agent, home, cfg, {'id': 2, 'title': 'Task Beta', 'accept': 'pass'}, 'run-2', trace2, 'done')
        self.assertEqual(aid1, aid2)
        assets = forge_runtime.engine(home, cfg).assets()
        self.assertEqual(assets[0]['state'], 'active')
        self.assertEqual(len(assets[0]['evidence']), 2)


if __name__ == '__main__':
    unittest.main()
