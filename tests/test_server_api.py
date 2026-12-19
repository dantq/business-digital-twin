import json
import http.client
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import retail_app.server as server
from retail_app.server import parse_question_payload


class QuestionPayloadTests(unittest.TestCase):
    def test_prepare_routes_forecast_questions_to_local_tool(self):
        data = {
            'as_of': '2026-11-28T14:00:00+07:00',
            'forecast': {
                'sales': [
                    {'day': '2026-11-29', 'forecast': 100, 'forecast_units': 1},
                ],
                'metrics': {},
                'notes': [],
            },
        }
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            with patch('retail_app.sql_chat.prepare_sql_plan') as prepare_sql:
                result = server.prepare_answer('Dự báo doanh thu 1 ngày tới', data)
        self.assertEqual(result['answer_type'], 'tool')
        self.assertEqual(result['source'], 'forecast')
        prepare_sql.assert_not_called()

    def test_ask_routes_forecast_questions_to_local_tool(self):
        data = {
            'as_of': '2026-11-28T14:00:00+07:00',
            'forecast': {'sales': [{'day': '2026-11-29', 'forecast': 100, 'forecast_units': 1}]},
        }
        with patch.dict('os.environ', {'RETAIL_AI_MODEL': ''}):
            with patch('retail_app.sql_chat.sql_answer') as sql_answer:
                result = server.answer('Dự báo doanh thu 1 ngày tới', data)
        self.assertEqual(result['answer_type'], 'tool')
        self.assertEqual(result['source'], 'forecast')
        sql_answer.assert_not_called()

    def test_rollup_read_model_requires_current_version_and_checkpoint(self):
        stamp = object()
        current = (server.ROLLUP_VERSION, 'dataset-v1', stamp)
        self.assertTrue(server._rollups_ready(current, 'dataset-v1', stamp))
        self.assertFalse(server._rollups_ready((1, 'dataset-v1', stamp), 'dataset-v1', stamp))
        self.assertFalse(server._rollups_ready(current, 'dataset-v2', stamp))

    def test_accepts_utf8_question_object(self):
        question = 'Doanh thu tháng 10/2026 theo ngày'
        raw = json.dumps({'question': question}, ensure_ascii=False).encode('utf-8')
        self.assertEqual(parse_question_payload(raw), question)

    def test_rejects_non_object_or_non_string_question(self):
        for raw in (b'[]', b'null', b'{"question":42}', b'{"question":"   "}', b'{}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_question_payload(raw)

    def test_rejects_invalid_utf8_json_and_oversize_question(self):
        for raw in (b'\xff', b'{', json.dumps({'question':'x'*1001}).encode()):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                parse_question_payload(raw)

    def test_failed_refresh_finishes_and_keeps_last_good_snapshot(self):
        previous=dict(server.CACHE)
        old_data={'as_of':'2026-11-26T00:00:00+07:00'}
        try:
            server.CACHE.update(data=old_data,error=None,refreshing=False,
                                last_refresh_seconds=12,source_as_of=old_data['as_of'])
            with patch.object(server,'snapshot',side_effect=RuntimeError('report timeout')):
                server.refresh()
            self.assertFalse(server.CACHE['refreshing'])
            self.assertIs(server.CACHE['data'],old_data)
            self.assertEqual(server.CACHE['error'],'report timeout')
            self.assertIsNone(server.CACHE['refresh_started_at'])
        finally:
            server.CACHE.clear()
            server.CACHE.update(previous)


class FeedbackEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / 'chat_feedback.sqlite3'
        self.database_patch = patch('retail_app.feedback.FEEDBACK_DB', self.database)
        self.database_patch.start()
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.database_patch.stop()
        self.temporary.cleanup()

    def post_feedback(self, payload, origin=None):
        connection = http.client.HTTPConnection(*self.httpd.server_address, timeout=5)
        headers = {'Content-Type': 'application/json'}
        if origin is not None:
            headers['Origin'] = origin
        connection.request('POST', '/api/feedback', json.dumps(payload).encode('utf-8'), headers)
        response = connection.getresponse()
        body = json.loads(response.read().decode('utf-8'))
        connection.close()
        return response.status, body

    def test_stores_explicit_feedback_without_conversation(self):
        status, result = self.post_feedback({'rating': 'helpful', 'comment': 'Rõ ràng.'})
        self.assertEqual(status, 201)
        self.assertTrue(result['ok'])
        from retail_app.feedback import list_pending_feedback
        pending = list_pending_feedback(self.database)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['comment'], 'Rõ ràng.')

    def test_rejects_payload_that_contains_conversation(self):
        status, _ = self.post_feedback({'rating': 'helpful', 'question': 'raw question'})
        self.assertEqual(status, 400)
        self.assertFalse(self.database.exists())

    def test_rejects_foreign_origin(self):
        status, _ = self.post_feedback({'rating': 'helpful'}, 'https://example.invalid')
        self.assertEqual(status, 403)

    def _request_json(self, method, path, payload=None):
        connection = http.client.HTTPConnection(*self.httpd.server_address, timeout=5)
        body = json.dumps(payload).encode('utf-8') if payload is not None else None
        headers = {'Content-Type': 'application/json'} if body is not None else {}
        connection.request(method, path, body, headers)
        resp = connection.getresponse()
        data = json.loads(resp.read().decode('utf-8'))
        connection.close()
        return resp.status, data

    def test_learning_summary_and_synonym_endpoints(self):
        status_add, body_add = self._request_json(
            'POST', '/api/feedback/synonyms',
            {'action': 'add', 'source_phrase': 'doanh số', 'target_phrase': 'doanh thu'},
        )
        self.assertEqual(status_add, 201)
        self.assertTrue(body_add['ok'])

        status_sig, _ = self._request_json(
            'POST', '/api/feedback/signal',
            {'intent_key': 'period_comparison', 'rating': 'helpful'},
        )
        self.assertEqual(status_sig, 201)

        status_sum, summary = self._request_json('GET', '/api/feedback/learning')
        self.assertEqual(status_sum, 200)
        self.assertEqual(summary['active_synonym_count'], 1)
        self.assertEqual(summary['intent_scores'][0]['intent_key'], 'period_comparison')


class DailyBriefingEndpointTests(unittest.TestCase):
    def setUp(self):
        self.previous_data = server.CACHE['data']
        self.snapshot = {
            'as_of': '2026-03-16T00:00:00+07:00',
            'generated_at': '2026-03-16T01:00:00',
            'daily': [],
            'customer_groups': [],
            'forecast': {'replenishment': [], 'cash': []},
        }
        with server.LOCK:
            server.CACHE['data'] = self.snapshot
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        with server.LOCK:
            server.CACHE['data'] = self.previous_data

    def get_briefing(self):
        connection = http.client.HTTPConnection(*self.httpd.server_address, timeout=5)
        connection.request('GET', '/api/briefing')
        response = connection.getresponse()
        body = json.loads(response.read().decode('utf-8'))
        connection.close()
        return response.status, body

    def test_returns_briefing_from_cached_checkpoint(self):
        status, result = self.get_briefing()
        self.assertEqual(status, 200)
        self.assertEqual(result['as_of'], self.snapshot['as_of'])
        self.assertEqual(len(result['items']), 4)

    def test_reports_unavailable_when_no_snapshot_exists(self):
        with server.LOCK:
            server.CACHE['data'] = None
        status, result = self.get_briefing()
        self.assertEqual(status, 503)
        self.assertIn('chưa có snapshot', result['error'])

    def test_gzip_compression_and_sales_breakdown_validation(self):
        import gzip
        with server.LOCK:
            server.CACHE['data'] = {'padding': 'x' * 3000}
        connection = http.client.HTTPConnection(*self.httpd.server_address, timeout=5)
        connection.request('GET', '/api/data', headers={'Accept-Encoding': 'gzip'})
        resp = connection.getresponse()
        raw = resp.read()
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader('Content-Encoding'), 'gzip')
        decoded = json.loads(gzip.decompress(raw).decode('utf-8'))
        self.assertEqual(decoded['data']['padding'], 'x' * 3000)
        connection.request('GET', '/api/sales-breakdown?from=2026-10-31&to=2026-10-01')
        bad_resp = connection.getresponse()
        bad_resp.read()
        self.assertEqual(bad_resp.status, 400)
        connection.close()

    def test_security_headers_and_session_delete_endpoint(self):
        connection = http.client.HTTPConnection(*self.httpd.server_address, timeout=5)
        for path in ('/', '/chat', '/api/briefing'):
            connection.request('GET', path)
            resp = connection.getresponse()
            resp.read()
            self.assertEqual(resp.getheader('X-Content-Type-Options'), 'nosniff')
            self.assertEqual(resp.getheader('X-Frame-Options'), 'DENY')
            self.assertEqual(resp.getheader('Referrer-Policy'), 'no-referrer')
            self.assertIsNotNone(resp.getheader('Content-Security-Policy'))
        connection.request('DELETE', '/api/sessions/test-session', headers={'Origin': 'https://evil.example'})
        evil_resp = connection.getresponse()
        evil_resp.read()
        self.assertEqual(evil_resp.status, 403)
        connection.request('DELETE', '/api/sessions/test-session', headers={'Origin': 'http://127.0.0.1:8765'})
        no_hdr_del = connection.getresponse()
        no_hdr_del.read()
        self.assertEqual(no_hdr_del.status, 403)
        connection.request(
            'DELETE',
            '/api/sessions/test-session',
            headers={'Origin': 'http://127.0.0.1:8765', 'X-Session-Id': 'test-session'},
        )
        ok_resp = connection.getresponse()
        body = json.loads(ok_resp.read().decode('utf-8'))
        self.assertEqual(ok_resp.status, 200)
        self.assertTrue(body['ok'])
        # Cross-session enumeration & unauthenticated session reads must be blocked (403)
        connection.request('GET', '/api/sessions')
        enum_resp = connection.getresponse()
        enum_txt = enum_resp.read().decode('utf-8')
        self.assertEqual(enum_resp.status, 403)
        self.assertNotIn('91/2025', enum_txt)
        self.assertNotIn('356/2025', enum_txt)
        connection.request('GET', '/api/sessions/test-session')
        unauth_resp = connection.getresponse()
        unauth_resp.read()
        self.assertEqual(unauth_resp.status, 403)
        # Invalid/overlong session_id must be rejected with 400
        for bad_sid in (12345, {'a': 1}, 'x' * 300):
            connection.request(
                'POST',
                '/api/prepare',
                body=json.dumps({'question': 'Doanh thu tháng 10/2026', 'session_id': bad_sid}),
                headers={'Content-Type': 'application/json', 'Origin': 'http://127.0.0.1:8765'},
            )
            bad_sid_resp = connection.getresponse()
            bad_sid_resp.read()
            self.assertEqual(bad_sid_resp.status, 400)
        connection.close()


if __name__ == '__main__':
    unittest.main()
