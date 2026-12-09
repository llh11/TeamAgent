"""第 30 步 #25：全新配置下浮动提醒不遮挡协同区；可拖动且位置记住。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'client')]

import agent_studio as A  # noqa: E402


def test_fresh_config_starts_collapsed():
    s = A.fresh_reminder_defaults({})
    assert s['collapsed'] is True and s['auto_collapsed'] is True


def test_saved_state_untouched():
    saved = {'pos': [10, 20, 330, 200], 'collapsed': False}
    assert A.fresh_reminder_defaults(saved) == saved
    assert A.fresh_reminder_defaults({'collapsed': False}) == {'collapsed': False}


def test_default_position_top_right_not_bottom():
    x, y = A.default_reminder_xy(0, 0, 1920, 1040, 330, 16, 80)
    assert (x, y) == (1574, 80)
    assert y + 40 < 1040 - 200  # 标题条远离底部状态栏


def test_drag_and_toggle_end_auto_collapse():
    src = (ROOT / 'client' / 'agent_studio.py').read_text(encoding='utf-8')
    assert "self.state.pop('auto_collapsed',None);self.state['pos']=" in src
    assert "def toggle(self):self.state.pop('auto_collapsed',None)" in src
    assert "not self.state.get('auto_collapsed'):self.state['collapsed']=False" in src
