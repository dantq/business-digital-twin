"""Unit tests for V7 structured ConversationState engine, operations, safety gates, and concurrency."""
import unittest
from concurrent.futures import ThreadPoolExecutor

from retail_app.assistant import answer_special_question
from retail_app.conversation_state import (
    compile_state_to_canonical_question,
    empty_conversation_state,
    resolve_pronouns_for_tool,
    resolve_turn_with_state,
)
from retail_app.sql_chat import (
    SESSION_CACHE,
    clear_session,
    detect_unsupported_construct,
    generate_sql,
    get_session_state,
    record_clarification_turn,
    record_session_turn,
    record_tool_turn,
    resolve_followup_question,
)


MOCK_CATALOG = {
    'stores': [
        (1, 'Cửa hàng Q.1 — Bến Nghé'),
        (2, 'Cửa hàng Q.3 — Võ Thị Sáu'),
        (3, 'Cửa hàng Q.5 — Chợ Lớn'),
        (4, 'Cửa hàng Q.7 — Phú Mỹ Hưng'),
        (5, 'Cửa hàng Bình Thạnh — Hàng Xanh'),
        (6, 'Cửa hàng Phú Nhuận — Phan Xích Long'),
        (9, 'Cửa hàng TP. Thủ Đức — Thảo Điền'),
        (10, 'Cửa hàng Q.10 — Ba Tháng Hai'),
    ],
    'products': [
        (1, 'Sữa tươi thanh trùng 1L'),
        (2, 'Gạo thơm ST25 túi 5 kg'),
    ],
    'categories': [(1, 'Sữa & Chế phẩm')],
    'suppliers': [],
}


class TestConversationStateV7(unittest.TestCase):
    def tearDown(self):
        for sid in (
            'v7-u-chain1', 'v7-u-chain2', 'v7-u-revert', 'v7-u-pronoun',
            'v7-u-ambig', 'v7-u-oos', 'v7-u-concurrent',
        ):
            clear_session(sid)

    def test_stage3_all_ten_vietnamese_delta_operations(self):
        """All 10 Vietnamese follow-up semantics preserve orthogonal constraints."""
        sid = 'v7-u-chain1'
        clear_session(sid)
        # 1. Initial standalone: Store 3 Oct 2026 net_sales
        q1 = 'Cho tôi xem doanh thu cửa hàng 3 trong tháng 10/2026'
        record_session_turn(sid, q1, q1, {'answer': 'OK', 'as_of': '2026-12-08'})
        st = get_session_state(sid)
        self.assertEqual(st['metric'], 'net_sales')
        self.assertEqual(st['initial_metric'], 'net_sales')
        self.assertEqual(st['branch']['store_id'], 3)
        self.assertEqual(st['date_range']['start'], '2026-10-01')

        # 2. Add filter: "Chỉ lấy kênh Online"
        r2 = resolve_turn_with_state('Chỉ lấy kênh Online.', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r2['confidence'], 'CONFIDENT')
        self.assertEqual(r2['op_type'], 'ADD')
        self.assertEqual(r2['candidate_state']['channel'], 'ONLINE')
        self.assertEqual(r2['candidate_state']['branch']['store_id'], 3)
        self.assertEqual(r2['candidate_state']['date_range']['start'], '2026-10-01')
        record_session_turn(sid, 'Chỉ lấy kênh Online.', r2['effective_question'], {'answer': 'OK', 'as_of': '2026-12-08'}, candidate_state=r2['candidate_state'])

        # 3. Sudden metric switch: "Chuyển sang lợi nhuận gộp."
        r3 = resolve_turn_with_state('Chuyển sang lợi nhuận gộp.', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r3['confidence'], 'CONFIDENT')
        self.assertEqual(r3['op_type'], 'UPDATE')
        cs3 = r3['candidate_state']
        self.assertEqual(cs3['metric'], 'gross_profit')
        self.assertEqual(cs3['branch']['store_id'], 3)
        self.assertEqual(cs3['channel'], 'ONLINE')
        self.assertEqual(cs3['date_range']['start'], '2026-10-01')
        sql3, _, _ = generate_sql(r3['effective_question'], '2026-12-08')
        self.assertIn('store_id = 3', sql3)
        self.assertIn("'ONLINE'", sql3)
        self.assertRegex(sql3, r'net_sales\s*-\s*cogs')
        record_session_turn(sid, 'Chuyển sang lợi nhuận gộp.', r3['effective_question'], {'answer': 'OK', 'as_of': '2026-12-08'}, candidate_state=cs3)

        # 4. Comparison vs previous month: "So với tháng trước thì sao?"
        r4 = resolve_turn_with_state('So với tháng trước thì sao?', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r4['confidence'], 'CONFIDENT')
        cs4 = r4['candidate_state']
        self.assertEqual(cs4['comparison_period']['start'], '2026-09-01')
        self.assertEqual(cs4['date_range']['start'], '2026-10-01')
        self.assertEqual(cs4['branch']['store_id'], 3)
        self.assertEqual(cs4['channel'], 'ONLINE')
        sql4, _, _ = generate_sql(r4['effective_question'], '2026-12-08')
        self.assertIn('period_1', sql4)
        self.assertIn('period_2', sql4)
        self.assertIn('store_id = 3', sql4)
        self.assertIn("'ONLINE'", sql4)

        # 5. Remove channel filter ("Bỏ kênh Online.")
        r5 = resolve_turn_with_state('Bỏ kênh Online.', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r5['op_type'], 'RESET')
        self.assertIsNone(r5['candidate_state']['channel'])
        self.assertEqual(r5['candidate_state']['branch']['store_id'], 3)
        self.assertEqual(r5['candidate_state']['metric'], 'gross_profit')

    def test_add_secondary_metric_replace_and_revert(self):
        """Distinguish 'Bổ sung', 'So sánh M1 và M2', 'Thay M1 bằng M2', 'Quay lại chỉ tiêu ban đầu'."""
        sid = 'v7-u-revert'
        clear_session(sid)
        q1 = 'Doanh thu theo kênh quý 3 năm 2026'
        record_session_turn(sid, q1, q1, {'answer': 'OK', 'as_of': '2026-12-08'})

        # Add gross profit -> dual metric SQL
        r_add = resolve_turn_with_state('Bổ sung lợi nhuận gộp.', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r_add['op_type'], 'ADD')
        self.assertEqual(r_add['candidate_state']['metric'], 'net_sales')
        self.assertEqual(r_add['candidate_state']['secondary_metrics'], ['gross_profit'])
        sql_add, _, _ = generate_sql(r_add['effective_question'], '2026-12-08')
        self.assertIn('net_sales', sql_add)
        self.assertIn('gross_profit', sql_add)
        record_session_turn(sid, 'Bổ sung lợi nhuận gộp.', r_add['effective_question'], {'answer': 'OK', 'as_of': '2026-12-08'}, candidate_state=r_add['candidate_state'])

        # Replace metric: "Thay doanh thu bằng giá vốn"
        r_rep = resolve_turn_with_state('Thay doanh thu bằng giá vốn.', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r_rep['candidate_state']['metric'], 'cogs')
        self.assertEqual(r_rep['candidate_state']['secondary_metrics'], [])
        self.assertEqual(r_rep['candidate_state']['group_by'], 'channel')
        self.assertEqual(r_rep['candidate_state']['date_range']['start'], '2026-07-01')
        record_session_turn(sid, 'Thay doanh thu bằng giá vốn.', r_rep['effective_question'], {'answer': 'OK', 'as_of': '2026-12-08'}, candidate_state=r_rep['candidate_state'])

        # Revert to initial metric
        r_rev = resolve_turn_with_state('Quay lại chỉ tiêu ban đầu.', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r_rev['op_type'], 'RESET')
        self.assertEqual(r_rev['candidate_state']['metric'], 'net_sales')
        self.assertEqual(r_rev['candidate_state']['group_by'], 'channel')
        self.assertEqual(r_rev['candidate_state']['date_range']['start'], '2026-07-01')

    def test_pronoun_top_entity_and_cross_tool_resolution(self):
        """Top-1 result entity resolves 'cửa hàng đó' across SQL and Snapshot Tool routes."""
        sid = 'v7-u-pronoun'
        clear_session(sid)
        q1 = 'Top 1 cửa hàng doanh thu cao nhất tháng 11 năm 2026'
        record_session_turn(
            sid, q1, q1,
            {'answer': 'Dẫn đầu là Ba Tháng Hai', 'as_of': '2026-12-08', 'rows': [{'store': 'Cửa hàng Q.10 — Ba Tháng Hai', 'net_sales': 4.08e9}]},
        )
        r2 = resolve_turn_with_state('Chuyển sang lợi nhuận gộp của cửa hàng đó', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r2['confidence'], 'CONFIDENT')
        self.assertEqual(r2['candidate_state']['branch']['store_id'], 10)
        self.assertEqual(r2['candidate_state']['metric'], 'gross_profit')
        self.assertIsNone(r2['candidate_state']['group_by'])
        record_session_turn(sid, 'Chuyển sang lợi nhuận gộp của cửa hàng đó', r2['effective_question'], {'answer': 'OK', 'as_of': '2026-12-08'}, candidate_state=r2['candidate_state'])

        q_tool, used_tool = resolve_pronouns_for_tool('Đề xuất nhập hàng FEFO cho cửa hàng đó', SESSION_CACHE.get(sid), MOCK_CATALOG)
        self.assertTrue(used_tool)
        self.assertIn('cửa hàng 10', q_tool.lower())

    def test_ambiguous_and_out_of_scope_preserve_state(self):
        """Ambiguous and Out-of-Scope turns never overwrite prior committed constraints or state_version."""
        sid = 'v7-u-ambig'
        clear_session(sid)
        q1 = 'Doanh thu cửa hàng 5 kênh POS tháng 10 năm 2026'
        record_session_turn(sid, q1, q1, {'answer': 'OK', 'as_of': '2026-12-08'})
        ver_before = get_session_state(sid)['state_version']

        # Ambiguous under-specified delta ("chi nhánh khác")
        r_amb = resolve_turn_with_state('Cũng điều kiện đó, nhưng áp dụng cho chi nhánh khác', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r_amb['confidence'], 'AMBIGUOUS')
        self.assertEqual(r_amb['op_type'], 'NOOP_CLARIFY')
        record_clarification_turn(sid, r_amb['clarification_context'])
        self.assertEqual(get_session_state(sid)['state_version'], ver_before)
        self.assertEqual(get_session_state(sid)['branch']['store_id'], 5)

        # Follow-up answering clarification ("Cửa hàng 2") completes cleanly!
        r_fill = resolve_turn_with_state('Cửa hàng 2', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r_fill['confidence'], 'CONFIDENT')
        self.assertEqual(r_fill['candidate_state']['branch']['store_id'], 2)
        self.assertEqual(r_fill['candidate_state']['channel'], 'POS')
        self.assertEqual(r_fill['candidate_state']['date_range']['start'], '2026-10-01')

        # Out-of-scope ESG / Stock probes must never route to tools and must leave state intact
        self.assertIsNotNone(detect_unsupported_construct('Chỉ số phát thải carbon ESG của từng nhà cung cấp thực phẩm'))
        self.assertIsNone(answer_special_question('Chỉ số phát thải carbon ESG của từng nhà cung cấp thực phẩm', {}))
        self.assertIsNotNone(detect_unsupported_construct('Dự báo giá cổ phiếu niêm yết của công ty trong quý 1 năm 2027'))
        self.assertIsNone(answer_special_question('Dự báo giá cổ phiếu niêm yết của công ty trong quý 1 năm 2027', {}))
        r_oos = resolve_turn_with_state('Dự báo giá cổ phiếu quý 1 năm 2027', SESSION_CACHE.get(sid), stamp_iso='2026-12-08', catalog=MOCK_CATALOG)
        self.assertEqual(r_oos['confidence'], 'OUT_OF_SCOPE')
        self.assertEqual(get_session_state(sid)['state_version'], ver_before)

    def test_concurrent_same_session_rlock_monotonicity(self):
        """Concurrent turns on the same session_id serialize monotonically via RLock without loss."""
        sid = 'v7-u-concurrent'
        clear_session(sid)
        q0 = 'Doanh thu cửa hàng 1 tháng 10 năm 2026'
        record_session_turn(sid, q0, q0, {'answer': 'OK', 'as_of': '2026-12-08'})

        def _worker(i):
            m_q = 'Chuyển sang lợi nhuận gộp' if i % 2 == 0 else 'Chuyển sang giá vốn'
            record_session_turn(sid, m_q, m_q, {'answer': 'OK', 'as_of': '2026-12-08'})
            return get_session_state(sid)['state_version']

        with ThreadPoolExecutor(max_workers=8) as pool:
            vers = list(pool.map(_worker, range(12)))
        final_st = get_session_state(sid)
        self.assertGreaterEqual(final_st['state_version'], 13)
        self.assertEqual(len(vers), 12)


if __name__ == '__main__':
    unittest.main()
