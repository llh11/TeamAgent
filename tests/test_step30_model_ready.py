"""第 30 步 #21：未接模型时新建任务默认人工执行，Agent 选项置灰并给出配置入口。"""
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]

import tasks  # noqa: E402
import model_account  # noqa: E402


def _view(blocked):
    return {'blocked': blocked, 'state': 'pending' if blocked else 'connected', 'can_connect': True}


def test_brief_blocked_and_ready():
    with patch.object(model_account, 'view', return_value=_view(True)):
        assert tasks._model_account_brief() == {'ready': False, 'state': 'pending', 'can_connect': True}
    with patch.object(model_account, 'view', return_value=_view(False)):
        assert tasks._model_account_brief()['ready'] is True


def test_brief_error_does_not_block_overview():
    with patch.object(model_account, 'view', side_effect=RuntimeError('db down')):
        assert tasks._model_account_brief()['ready'] is True


def test_form_disables_agent_and_links_settings():
    src = (ROOT / 'shared' / 'task_views.js').read_text(encoding='utf-8')
    assert "k === 'agent' && !modelReady ? 'disabled" in src
    assert 'data-tv-connect' in src and '去连接模型账户' in src
    assert "admin && modelReady ? 'agent' : 'human'" in src


def test_studio_passes_model_ready():
    src = (ROOT / 'client' / 'studio' / 'team.js').read_text(encoding='utf-8')
    assert 'modelReady:teamData.overview.model_account' in src
