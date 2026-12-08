import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from retail_app.feedback import (
    add_synonym_rule,
    apply_learned_synonyms,
    delete_synonym_rule,
    get_learning_summary,
    list_pending_feedback,
    list_synonym_rules,
    mark_feedback_reviewed,
    record_intent_signal,
    submit_feedback,
    toggle_synonym_rule,
    validate_feedback,
)


class FeedbackStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / 'feedback.sqlite3'

    def tearDown(self):
        self.temporary.cleanup()

    def test_stores_only_rating_and_optional_comment(self):
        feedback_id = submit_feedback(
            {'rating': 'needs_improvement', 'comment': 'Thiếu trích dẫn nguồn.'},
            self.database,
        )
        pending = list_pending_feedback(self.database)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['feedback_id'], feedback_id)
        self.assertEqual(pending[0]['rating'], 'needs_improvement')
        self.assertEqual(pending[0]['comment'], 'Thiếu trích dẫn nguồn.')
        connection = sqlite3.connect(self.database)
        try:
            columns = {row[1] for row in connection.execute('PRAGMA table_info(chat_feedback)')}
        finally:
            connection.close()
        self.assertEqual(
            columns,
            {'feedback_id', 'created_at', 'rating', 'comment', 'status', 'reviewed_at'},
        )

    def test_rejects_conversation_fields_and_invalid_values(self):
        invalid_payloads = (
            {'rating': 'helpful', 'question': 'raw question'},
            {'rating': 'helpful', 'answer': 'raw answer'},
            {'rating': 'neutral'},
            {'rating': 'helpful', 'comment': 'x' * 501},
            {'rating': 'helpful', 'comment': None},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_feedback(payload)

    def test_review_marks_item_without_changing_its_feedback(self):
        feedback_id = submit_feedback({'rating': 'helpful'}, self.database)
        mark_feedback_reviewed(feedback_id, self.database)
        self.assertEqual(list_pending_feedback(self.database), [])
        connection = sqlite3.connect(self.database)
        try:
            row = connection.execute(
                'SELECT rating, comment, status, reviewed_at FROM chat_feedback WHERE feedback_id=?',
                (feedback_id,),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(row[:3], ('helpful', '', 'reviewed'))
        self.assertTrue(row[3])

    def test_rejects_invalid_review_ids(self):
        with self.assertRaises(ValueError):
            mark_feedback_reviewed('not-an-id', self.database)

    def test_expired_feedback_is_removed_when_review_inbox_is_opened(self):
        feedback_id = submit_feedback({'rating': 'helpful'}, self.database)
        old_timestamp = (datetime.now(timezone.utc) - timedelta(days=91)).isoformat()
        connection = sqlite3.connect(self.database)
        try:
            connection.execute(
                'UPDATE chat_feedback SET created_at=? WHERE feedback_id=?',
                (old_timestamp, feedback_id),
            )
            connection.commit()
        finally:
            connection.close()
        self.assertEqual(list_pending_feedback(self.database), [])

    def test_governed_synonym_learning_and_intent_signals(self):
        fb_id = submit_feedback({'rating': 'needs_improvement', 'comment': 'Thêm từ doanh số'}, self.database)
        rule = add_synonym_rule('doanh số', 'doanh thu', source_feedback_id=fb_id, db_path=self.database)
        self.assertTrue(rule['enabled'])
        # Linked pending feedback is marked reviewed automatically
        self.assertEqual(list_pending_feedback(self.database), [])

        rewritten, applied = apply_learned_synonyms('Doanh số tháng 10/2026 theo kênh', db_path=self.database)
        self.assertEqual(rewritten, 'doanh thu thang 10/2026 theo kenh')
        self.assertEqual(len(applied), 1)

        toggle_synonym_rule(rule['rule_id'], False, db_path=self.database)
        unchanged, applied_off = apply_learned_synonyms('Doanh số tháng 10/2026', db_path=self.database)
        self.assertEqual(unchanged, 'Doanh số tháng 10/2026')
        self.assertEqual(applied_off, [])

        record_intent_signal('pnl_by_store', 'helpful', db_path=self.database)
        record_intent_signal('pnl_by_store', 'needs_improvement', db_path=self.database)
        summary = get_learning_summary(db_path=self.database)
        self.assertEqual(summary['total_helpful'], 0)
        self.assertEqual(summary['total_needs_improvement'], 1)
        self.assertEqual(summary['intent_scores'][0]['intent_key'], 'pnl_by_store')
        self.assertEqual(summary['intent_scores'][0]['helpful_rate_pct'], 50.0)

        delete_synonym_rule(rule['rule_id'], db_path=self.database)
        self.assertEqual(list_synonym_rules(db_path=self.database), [])

    def test_synonym_rule_rejects_sql_injection_keywords(self):
        for bad in ('drop table', 'doanh thu; delete', 'pg_catalog'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                add_synonym_rule(bad, 'doanh thu', db_path=self.database)


if __name__ == '__main__':
    unittest.main()
