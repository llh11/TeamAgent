import json
import subprocess
import sys

from billing_retry_client import BillingHTTPError, MeteredLLMClient, MissingAppUrlError, RechargeRequiredError
from privacy_vault_lib import compare_param_runs, restore_payload, sanitize_payload


def test_sanitize_restore_shared_entities_and_leak_audit():
    source = "姓名：张三，邮箱 zhangsan@example.com，电话 13800138000，工作于北京大学。"
    result = sanitize_payload(source, [{"负责人": "张三", "机构": "北京大学"}], ["实验室机密", "机密"])
    assert result["ok"] and result["data"]["mode"] == "regex_only"
    data = result["data"]
    assert data["leak_audit"] == {"checked_entities": 4, "leaked_count": 0, "leaked_samples": [], "passed": True}
    assert data["masked_text"].count("<<PER_001>>") == 1
    assert "<<PER_001>>" in json.dumps(data["masked_tables"], ensure_ascii=False)
    restored = restore_payload(data["masked_text"], data["vault"])
    assert restored["ok"] and restored["data"]["restored_text"] == source
    assert restored["data"]["restored_count"] == 4
    assert restored["data"]["unknown_placeholders"] == []


def test_sanitize_custom_long_term_first_and_bad_inputs():
    result = sanitize_payload("机密实验室机密", custom_terms=["机密", "机密实验室"])
    assert result["data"]["masked_text"] == "<<CUSTOM_001>><<CUSTOM_002>>"
    overlap = sanitize_payload("abcdef", custom_terms=["ab", "bcdef"])
    assert overlap["data"]["masked_text"] == "a<<CUSTOM_001>>"
    assert sanitize_payload(None)["warnings"]
    assert sanitize_payload("test", tables=[{"x": None, "nested": ["mail a@b.com"]}])["data"]["leak_audit"]["passed"]


def test_sanitize_repeated_names_table_keys_and_original_placeholder():
    source = "患者：张三，张三的样本编号为 <<PER_001>>，联系邮箱 zhangsan@example.com。"
    result = sanitize_payload(source, [{"张三": "张三", "a@example.com": "张三", "医院名称": "青岛市中心医院"}],
                              custom_terms=["医院名称"])
    data = result["data"]
    assert data["leak_audit"]["passed"] is True
    assert data["leak_audit"]["leaked_count"] == 0
    assert data["masked_text"].count("<<PER_002>>") == 2
    assert "<<PER_001>>" in data["masked_text"]  # pre-existing literal token is reserved
    restored = restore_payload(data["masked_text"], data["vault"])
    assert restored["data"]["restored_text"] == source


def test_email_case_variants_restore_without_loss():
    source = "a.user@example.org and A.USER@example.org"
    result = sanitize_payload(source)
    assert result["data"]["masked_text"] == "<<EMAIL_001>> and <<EMAIL_001>>"
    assert restore_payload(result["data"]["masked_text"], result["data"]["vault"])["data"]["restored_text"] == source


def test_local_llm_entities_are_used(monkeypatch):
    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self):
            return json.dumps({"choices": [{"message": {"content": json.dumps({"entities": [
                {"type": "PERSON", "text": "陈小明"},
                {"type": "ORG", "text": "海滨医学实验室"},
            ]})}}]}).encode()
    monkeypatch.setattr("privacy_vault_lib.core.urllib.request.urlopen", lambda *args, **kwargs: FakeResponse())
    result = sanitize_payload("陈小明加入海滨医学实验室", local_llm_base_url="http://127.0.0.1:11434/v1")
    assert result["data"]["mode"] == "local_llm+regex"
    assert result["data"]["masked_text"] == "<<PER_001>>加入<<ORG_001>>"


def test_sanitize_all_entity_kinds_and_local_fallback():
    text = "邮箱 a.user+1@example.org 手机 13900001111 身份证 11010519491231002X IP 192.168.1.5 上海交通大学 李四医生"
    result = sanitize_payload(text, local_llm_base_url="http://127.0.0.1:1/v1")
    assert result["data"]["mode"] == "regex_only"
    kinds = {key.removeprefix("<<").rsplit("_", 1)[0] for key in result["data"]["vault"]["token_map"]}
    assert {"EMAIL", "PHONE", "ID", "IP", "ORG", "PER"} <= kinds
    assert result["data"]["leak_audit"]["passed"] is True


def test_restore_unknown_and_direct_vault_forms():
    result = restore_payload("A <<PER_001>> B <<ORG_999>>", {"<<PER_001>>": "张三"})
    assert result["data"]["restored_text"] == "A 张三 B <<ORG_999>>"
    assert result["data"]["restored_count"] == 1
    assert result["data"]["unknown_placeholders"] == ["<<ORG_999>>"]
    assert restore_payload(None, {})["warnings"]


def test_compare_isolation_and_safe_numeric_deltas():
    result = compare_param_runs(
        {"params": {"alpha": 1, "beta": 2}, "metrics": {"score": 10, "zero": 0}},
        {"params": {"alpha": 2, "beta": 2}, "metrics": {"score": 15, "zero": 1}},
    )
    assert result["data"]["isolation_valid"] is True
    assert result["data"]["changed_parameters"] == ["alpha"]
    assert result["data"]["parameter_changes"]["alpha"]["delta"] == 1
    assert result["data"]["metric_changes"]["score"]["pct_change"] == 50.0
    assert result["data"]["metric_changes"]["zero"]["pct_change"] is None
    invalid = compare_param_runs({"parameters": {"a": 1, "b": 2}}, {"parameters": {"a": 2, "b": 3}})
    assert invalid["data"]["isolation_valid"] is False
    assert compare_param_runs(None, {})["warnings"]


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, payload, timeout):
        self.calls.append((method, url, headers, payload, timeout))
        return self.responses.pop(0)


def test_billing_headers_and_one_recharge_retry():
    transport = FakeTransport([{"status_code": 402}, {"status_code": 200, "body": {"ok": True}}])
    recharges = []
    client = MeteredLLMClient(api_key="secret", app_url="https://app.example", base_url="https://api.example/v1",
                              transport=transport, on_recharge_required=lambda: recharges.append(True) or True)
    response = client.post("/chat/completions", json={"x": 1}, headers={
        "X-App-Url": "evil", "x-app-url": "evil-lower", "http-referer": "evil-ref",
        "Authorization": "bad", "authorization": "bad-lower"})
    assert response["status_code"] == 200 and len(transport.calls) == 2 and len(recharges) == 1
    for _, _, headers, _, _ in transport.calls:
        assert headers["X-App-Url"] == "https://app.example"
        assert headers["HTTP-Referer"] == "https://app.example"
        assert headers["Authorization"] == "Bearer secret"
        assert {key.casefold() for key in headers}.intersection({"x-app-url", "http-referer", "authorization"}) == {
            "x-app-url", "http-referer", "authorization"}
        assert sum(key.casefold() == "x-app-url" for key in headers) == 1
        assert sum(key.casefold() == "http-referer" for key in headers) == 1
        assert sum(key.casefold() == "authorization" for key in headers) == 1


def test_billing_missing_app_url_and_402_failures():
    try:
        MeteredLLMClient(api_key="x", app_url="")
    except MissingAppUrlError:
        pass
    else:
        raise AssertionError("missing app_url was accepted")
    for callback in (None, lambda: False, lambda: (_ for _ in ()).throw(RuntimeError("no"))):
        client = MeteredLLMClient(app_url="https://app", transport=FakeTransport([{"status": 402}]),
                                  on_recharge_required=callback)
        try:
            client.post("/x", json={})
        except RechargeRequiredError as exc:
            assert exc.status_code == 402
        else:
            raise AssertionError("402 was not retained")


def test_billing_chat_completion_and_http_errors():
    transport = FakeTransport([{"status_code": 200, "body": {"id": "ok"}}])
    client = MeteredLLMClient(app_url="https://app", oauth_api_key="oauth", transport=transport)
    assert client.chat_completions([{"role": "user", "content": "hi"}], "local")['body']['id'] == 'ok'
    error_client = MeteredLLMClient(app_url="https://app", transport=FakeTransport([{"status_code": 500}]))
    try:
        error_client.post("/x")
    except BillingHTTPError as exc:
        assert exc.status_code == 500
    else:
        raise AssertionError("500 was not raised")


def test_privacy_cli_round_trip(tmp_path):
    source = tmp_path / "input.json"
    output = tmp_path / "output.json"
    source.write_text(json.dumps({"text": "姓名：张三", "tables": []}, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run([sys.executable, "-m", "privacy_vault_lib", "sanitize", "--input", str(source), "--out", str(output)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["data"]["leak_audit"]["passed"] is True
