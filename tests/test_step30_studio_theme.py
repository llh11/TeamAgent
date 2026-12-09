"""第 30 步 #22：Studio 冷启动首帧即应用本机保存的主题（端口随机，localStorage 不可靠）。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'client')]

import agent_studio  # noqa: E402

HTML = b'<!doctype html>\n<html lang="zh-CN"><head></head></html>'


def test_dark_injected_before_first_paint():
    out = agent_studio.inject_theme(HTML, 'dark')
    assert b'data-theme-pref="dark"' in out and b'data-theme="dark"' in out


def test_light_pref_overrides_system_dark():
    out = agent_studio.inject_theme(HTML, 'light')
    assert b'data-theme-pref="light"' in out and b'data-theme="dark"' not in out
    js = (ROOT / 'client' / 'studio' / 'theme-init.js').read_text(encoding='utf-8')
    assert 'themePref' in js


def test_unknown_or_missing_theme_untouched():
    for v in (None, '', 'blue', '"><script>'):
        assert agent_studio.inject_theme(HTML, v) == HTML


def test_real_index_has_injectable_tag():
    html = (ROOT / 'client' / 'studio' / 'index.html').read_bytes()
    assert b'data-theme-pref="dark"' in agent_studio.inject_theme(html, 'dark')
