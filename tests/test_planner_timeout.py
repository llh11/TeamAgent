"""规划长思考不被总时长截断；真正无数据时仍超时。"""
import json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import pytest
import llm  # noqa: E402


def sse(delta):
    return ('data: ' + json.dumps({'choices': [{'delta': delta}]}) + '\n').encode()


def test_active_reasoning_gets_grace():
    lines = [sse({'reasoning_content': '想' * 50}) for _ in range(3)] + [sse({'content': '{"ok":1}'}), b'data: [DONE]\n']
    out = llm._read_stream(iter(lines), time.time() - 1)  # 已过总时长，但仍在产出
    assert out == '{"ok":1}'


def test_stale_stream_times_out(monkeypatch):
    monkeypatch.setattr(llm, 'STREAM_ACTIVE_WINDOW', -1)
    def gen():
        yield sse({'reasoning_content': 'x'})
        time.sleep(0.2)   # 超过总时长后才到下一行
        yield sse({'reasoning_content': 'y'})
    with pytest.raises(TimeoutError, match='思考时间过长'):
        llm._read_stream(gen(), time.time() + 0.1)


def test_no_data_plain_timeout(monkeypatch):
    monkeypatch.setattr(llm, 'STREAM_ACTIVE_WINDOW', -1)
    with pytest.raises(TimeoutError, match='模型响应超时'):
        llm._read_stream(iter([b': keepalive' + bytes([10])]), time.time() - 1)


def test_planner_budget():
    assert 'timeout=90, total=600' in (ROOT / 'hub/planner.py').read_text(encoding='utf-8')
