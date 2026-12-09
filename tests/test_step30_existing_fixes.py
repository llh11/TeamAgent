"""第 30 步 #23/#24：已在 12-08 修复，补回归测试。"""
from pathlib import Path
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'client')]


def test_23_folder_picker_and_model_gate():
    app = (ROOT / 'client' / 'studio' / 'app.js').read_text(encoding='utf-8')
    assert 'data-action="pick-folder"' in app
    assert "personalModelReady=!!(state.settings?.llm_base&&state.settings?.key_saved)" in app
    assert "button('go-settings','前往配置模型'" in app
    import agent_studio
    s = agent_studio.Studio.__new__(agent_studio.Studio)
    s.acfg = {'llm_base': '', 'llm_key': ''}
    with pytest.raises(ValueError, match='配置模型'):
        s.model_ready()


def test_24_library_no_match_vs_empty():
    src = (ROOT / 'shared' / 'human_views.js').read_text(encoding='utf-8')
    assert '没有符合条件的文件' in src and 'data-lib-clear' in src
    assert '还没有文件' in src
    assert '(S.libQuery || S.libFolder)' in src
