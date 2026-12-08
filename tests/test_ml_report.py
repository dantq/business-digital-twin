import json
import hashlib
import unittest
import tempfile
from pathlib import Path
from retail_app.ml_report import read_report

class ReportTests(unittest.TestCase):
    def test_missing_invalid_future_and_stale(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'report.json'
            self.assertEqual(read_report(path,'2026-11-02')['status'],'not_trained')
            path.write_text('{',encoding='utf-8')
            self.assertEqual(read_report(path,'2026-11-02')['status'],'invalid')
            data=dict(train_end='2026-11-01',as_of='2026-11-02',run_id='test',targets={})
            path.write_text(json.dumps(data),encoding='utf-8')
            self.assertEqual(read_report(path,'2026-10-31')['status'],'incompatible')
            self.assertFalse(read_report(path,'2026-11-02')['stale'])
            self.assertTrue(read_report(path,'2026-11-03')['stale'])

    def test_stale_report_warns_about_pending_locked_holdout(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); docs=root/'docs'; docs.mkdir()
            report_path=docs/'ml-evaluation.json'
            report=dict(train_end='2026-11-01',as_of='2026-11-02',run_id='test',targets={})
            report_path.write_text(json.dumps(report),encoding='utf-8')
            folder=root/'artifacts/ml/future-test';folder.mkdir(parents=True)
            lock=json.dumps(dict(test_start='2026-11-15',test_end='2026-12-12')).encode()
            (folder/'forecast-lock.json').write_bytes(lock)
            pointer= dict(folder='artifacts/ml/future-test',lock_sha256=hashlib.sha256(lock).hexdigest())
            (root/'artifacts/ml/future-test-current.json').write_text(json.dumps(pointer),encoding='utf-8')
            result=read_report(report_path,'2026-11-18')
            self.assertTrue(result['stale'])
            self.assertEqual(result['holdout'],dict(start='2026-11-15',end='2026-12-12',pending=True))
