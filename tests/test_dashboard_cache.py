import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from retail_app import server

class SnapshotCacheTests(unittest.TestCase):
    def test_complete_snapshot_roundtrip(self):
        data={key:[] for key in server.QUERIES}
        data.update(as_of='2026-11-03T00:00:00+07:00',start_date='2026-01-01',
                    generated_at='2026-11-03T00:01:00',refresh_duration_seconds=123.4,forecast={},customer_groups=[],
                    liquidity=[dict(bank=100,till_cash=0)])
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(server,'SNAPSHOT_FILE',Path(folder)/'snapshot.json'),patch.object(server,'CACHE',{'data':None}):
                server.save_snapshot(data)
                server.restore_snapshot()
                restored=server.CACHE['data']
                self.assertEqual(restored['as_of'],data['as_of'])
                self.assertTrue(restored['forecast']['sales'])
                self.assertEqual(server.CACHE['last_refresh_seconds'],123.4)

    def test_invalid_or_incomplete_cache_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'snapshot.json'
            with patch.object(server,'SNAPSHOT_FILE',path),patch.object(server,'CACHE',{'data':None}):
                for value in ('not json','{}'):
                    path.write_text(value,encoding='utf-8')
                    server.restore_snapshot()
                    self.assertIsNone(server.CACHE['data'])
