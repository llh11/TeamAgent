import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "hub"), str(ROOT / "shared")]
from shared.pricing import calculate, normalize_prices, normalize_usage, resolve_rate, zone
from shared.deploycheck import prepare_python_package
from shared.cpclient import CP, make_zip


def ts(value):
    return datetime.fromisoformat(value).replace(tzinfo=zone("Asia/Shanghai")).timestamp()


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.prices = {"model": dict(input=10, output=40, cache_read=1, cache_write=12,
                       currency="CNY", enabled=True, timezone="Asia/Shanghai", periods=[
                           dict(name="谷时", start="22:00", end="08:00", weekdays=[1],
                                effective_from="2026-10-26", effective_to="2026-10-26", input=5)])}

    def test_cache_is_not_double_charged(self):
        tokens = normalize_usage(dict(prompt_tokens=1000000, completion_tokens=100000,
                                     prompt_tokens_details=dict(cached_tokens=400000)))
        self.assertEqual(tokens["input"], 600000)
        bill = calculate(tokens, resolve_rate("model", self.prices, ts("2026-10-26T12:00")))
        self.assertAlmostEqual(bill["cost"], 10.4)

    def test_anthropic_and_responses(self):
        a = normalize_usage(dict(input_tokens=100, output_tokens=20, cache_read_input_tokens=40,
                                 cache_creation_input_tokens=10))
        self.assertEqual(a["total_input"], 150)
        b = normalize_usage(dict(input_tokens=100, output_tokens=20, input_tokens_details=dict(cached_tokens=40)))
        self.assertEqual(b["input"], 60)
        self.assertEqual(b["total_input"], 100)

    def test_overnight_weekday_and_inclusive_dates(self):
        for value in ("2026-10-26T22:00", "2026-10-27T07:59"):
            self.assertEqual(resolve_rate("model", self.prices, ts(value))["input"], 5)
        for value in ("2026-10-26T21:59", "2026-10-27T08:00", "2026-11-02T23:00"):
            self.assertEqual(resolve_rate("model", self.prices, ts(value))["input"], 10)

    def test_longest_model_prefix_and_later_rule(self):
        prices = {"m": dict(input=1, output=1), "model": dict(input=2, output=2, periods=[
            dict(name="全部日期", input=3), dict(name="后来规则", input=4)])}
        rate = resolve_rate("model-2026", prices, ts("2026-10-26T12:00"))
        self.assertEqual((rate["input"], rate["period"]), (4, "后来规则"))

    def test_fx_and_pending(self):
        prices = {"m": dict(input=1, output=2, currency="USD", cny_per_unit=7.2)}
        rate = resolve_rate("m", prices, ts("2026-10-26T12:00"))
        tokens = dict(input=1000000, output=1000000, cache_read=0, cache_write=0)
        self.assertAlmostEqual(calculate(tokens, rate)["cost"], 21.6)
        tokens["cache_read"] = 1
        self.assertEqual(calculate(tokens, rate)["status"], "unpriced")
        self.assertEqual(calculate(None, rate)["status"], "missing_usage")
        self.assertIsNone(normalize_usage({"prompt_tokens": 1}))
        self.assertFalse(normalize_prices({"*": [6,24]})["*"]["enabled"])

    def test_bad_values_rejected(self):
        for raw in (dict(input=-1), dict(input=float('nan')), dict(periods=[dict(start='2:00')]),
                    dict(periods=[dict(weekdays=[0])])):
            with self.assertRaises((ValueError, TypeError)):
                normalize_prices({"m": dict(input=1, output=2, **{k:v for k,v in raw.items() if k not in ('input','output')})} if 'input' not in raw else {"m": dict(output=2, **raw)})
        with self.assertRaises(ValueError):
            normalize_usage(dict(prompt_tokens=5, completion_tokens=1, prompt_tokens_details=dict(cached_tokens=6)))


class DeploymentTests(unittest.TestCase):
    def test_legacy_factory_adapter(self):
        source = b"def create_app():\n    return object()\nif __name__ == '__main__':\n    application=create_app()\n"
        original = dict(**{'app.py': source, 'requirements.txt': b'Flask==3.0.3',
                            'cloudpivot.json': b'{"start":"python app.py","health":"/health"}'})
        files, notes = prepare_python_package(original)
        self.assertEqual(files['app.py'], source)
        self.assertIn('_cloudpivot_entry.py', files)
        self.assertEqual(json.loads(files['cloudpivot.json'])['python']['entrypoint'], '_cloudpivot_entry:app')
        self.assertIn(b'CLOUDPIVOT_STORAGE', files['_cloudpivot_entry.py'])
        self.assertEqual(len(notes), 2)

    def test_bad_explicit_entry_fails_before_upload(self):
        with self.assertRaisesRegex(ValueError, '模块级'):
            prepare_python_package({'app.py': b"if __name__=='__main__':\n app=object()", 'requirements.txt': b'',
                                    'cloudpivot.json': b'{"python":{"entrypoint":"app:app"}}'})

    def test_failed_first_deployment_can_retry_existing_empty_site(self):
        class Fake(CP):
            def __init__(self): self.calls=[]
            def sites(self): return [dict(id=58,name='demo',runtime='python',current_version='')]
            def upload(self,*args,**kwargs):
                self.upload_args=(args,kwargs)
                return dict(code=0,data=dict(upload_id='u',version_id=3))
            def call(self,path,body=None):
                self.calls.append((path,body));return dict(code=0)
            def site_url(self,name):return 'http://example.test'
        cp=Fake()
        class Response:
            status=200
            def __enter__(self):return self
            def __exit__(self,*_):pass
        with patch('shared.cpclient.urllib.request.urlopen',return_value=Response()):
            ok,_=cp.deploy_package('demo',make_zip({'cloudpivot.json':b'{"python":{"health_path":"/health"}}'}),'2','python',lambda _:None)
        self.assertTrue(ok)
        self.assertEqual(cp.calls,[('deploy.php',dict(site_id=58,version_id=3))])
        self.assertNotIn('auto_deploy',cp.upload_args[1])


class LedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        os.environ['CLOUDPIVOT_STORAGE']=cls.tmp.name
        import store
        import app
        cls.store=store
        cls.app=app.app
        cls.storage_patch=patch.object(store,'STORAGE',cls.tmp.name)
        cls.storage_patch.start()
        cls.db_patch=patch.object(store,'DB_PATH',os.path.join(cls.tmp.name,'hub.sqlite3'))
        cls.db_patch.start()
        cls.testing_patch=patch.dict(cls.app.config,TESTING=True)
        cls.testing_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.testing_patch.stop()
        cls.db_patch.stop()
        cls.storage_patch.stop()
        cls.tmp.cleanup()

    def setUp(self):
        self.store.DB_PATH=os.path.join(self.tmp.name,'test-'+self._testMethodName+'.db')
        self.store._ready=False
        self.store.set_cfg('relay_secret','test-secret')
        self.store.set_cfg('prices',{'m':dict(input=10,output=40,cache_read=1,cache_write=12,enabled=True)})
        self.mid=self.store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,spent_cny) VALUES('a','admin','test-token','rk',100,0)")
        self.client=self.app.test_client()
        self.hdr={'X-Relay-Secret':'test-secret'}

    def report(self,**overrides):
        payload=dict(member_id=self.mid,model='m',request_id='request1',usage=dict(prompt_tokens=1000000,completion_tokens=100000,prompt_tokens_details=dict(cached_tokens=400000)))
        payload.update(overrides)
        return self.client.post('/internal/usage',json=payload,headers=self.hdr)

    def test_duplicate_does_not_double_charge_and_snapshot_survives(self):
        self.assertEqual(self.report().status_code,200)
        self.assertTrue(self.report().json['duplicate'])
        self.store.set_cfg('prices',{'m':dict(input=99,output=99,enabled=True)})
        row=self.store.row('SELECT * FROM usage')
        self.assertAlmostEqual(row['cost'],10.4)
        self.assertEqual(json.loads(row['price_snapshot'])['input'],10)
        self.assertAlmostEqual(self.store.row('SELECT spent_cny FROM members')['spent_cny'],10.4)

    def test_missing_usage_and_unpriced_reconciliation(self):
        self.assertEqual(self.report(usage=None).json['billing_status'],'missing_usage')
        self.store.set_cfg('prices',{})
        self.assertEqual(self.report(request_id='request2').json['billing_status'],'unpriced')
        self.store.set_cfg('prices',{'m':dict(input=10,output=40,cache_read=1,enabled=True)})
        r=self.client.post('/api/budget/reconcile',json={},headers={'Authorization':'Bearer test-token'})
        self.assertEqual(r.json['settled'],1)
        self.assertAlmostEqual(r.json['cost'],10.4)
        r=self.client.post('/api/budget/reconcile',json={},headers={'Authorization':'Bearer test-token'})
        self.assertEqual(r.json['settled'],0)
        self.assertEqual(self.store.row("SELECT billing_status FROM usage WHERE request_id='request1'")['billing_status'],'missing_usage')

    def test_invalid_prices_do_not_partially_save_settings(self):
        r=self.client.post('/api/admin/settings',json={'project_name':'should not save','prices':{'m':{'input':-1,'output':1}}},headers={'Authorization':'Bearer test-token'})
        self.assertEqual(r.status_code,400)
        self.assertNotEqual(self.store.conf()['project_name'],'should not save')


if __name__=='__main__':unittest.main()
