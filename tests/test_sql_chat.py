import json
import json
import os
import unittest
from unittest.mock import patch
from retail_app.sql_chat import (validate_sql,RejectedQuery,fallback_sql,extended_sql,period,
                                 generate_sql,sql_answer,verify_period,optimize_liquidity,
                                 verify_intent,format_business_answer,record_session_turn,
                                 resolve_followup_question,clear_session,CATALOG_CACHE,
                                 select_relevant_schema,select_dynamic_few_shots)

class SQLChatTests(unittest.TestCase):
    def test_liquidity_uses_committed_balances(self):
        sql=optimize_liquidity('SELECT l.bank,l.till_cash FROM analytics.liquidity l')
        self.assertIn('accounting.balance_cache',sql)
        self.assertNotIn('analytics.liquidity',sql)
        validate_sql(sql)
    def test_allowed_queries(self):
        for sql in [
            'SELECT SUM(net_sales) AS total FROM analytics.retail_daily',
            'SELECT COUNT(*) AS orders FROM sales.orders',
            "SELECT DATE_TRUNC('month',day) AS month,SUM(net_sales) AS total FROM analytics.retail_daily GROUP BY 1",
            'SELECT s.name,SUM(d.net_sales) AS total FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id GROUP BY s.name',
            'WITH t AS (SELECT SUM(net_sales) AS total FROM analytics.retail_daily) SELECT total FROM t',
        ]:
            with self.subTest(sql=sql):self.assertTrue(validate_sql(sql))

    def test_unsafe_sql_never_accepted(self):
        for sql in [
            'DELETE FROM sales.orders',
            'SELECT id FROM sales.orders; DROP TABLE sales.orders',
            'WITH x AS (DELETE FROM sales.orders RETURNING id) SELECT id FROM x',
            'SELECT id INTO new_table FROM sales.orders',
            'SELECT id FROM sales.orders FOR UPDATE',
            'SELECT * FROM sales.orders',
            'SELECT payload FROM simulation.events',
            'SELECT id FROM simulation.queue',
            'SELECT rolpassword FROM pg_catalog.pg_authid',
            "SELECT set_config('role','postgres',false) FROM sales.orders",
            "SELECT pg_read_file('x') FROM sales.orders",
            'SELECT pg_sleep(10) FROM sales.orders',
            'SELECT pg_catalog.pg_sleep(10) FROM sales.orders',
            "SELECT CAST(id AS regclass) FROM sales.orders",
            "SELECT nextval('seq') FROM sales.orders",
            'WITH RECURSIVE t AS (SELECT id FROM sales.orders) SELECT id FROM t',
            'SELECT id FROM sales.orders CROSS JOIN generate_series(1,100000000)',
            'SELECT 1',
            'SELECT day FROM analytics.liquidity',
            'SELECT occurred_at FROM sales.orders',
            'SELECT monthly_salary FROM hr.employees',
        ]:
            with self.subTest(sql=sql),self.assertRaises(RejectedQuery):validate_sql(sql)

    def test_dates_are_relative_to_dataset(self):
        where,scope=period('doanh thu tháng trước','2026-11-02T10:00:00+07:00')
        self.assertIn('2026-10-01',where);self.assertIn('2026-11-01',where)
        where,_=period('số đơn hôm qua','2026-11-02')
        self.assertIn('2026-11-01',where)
        where,_=period('doanh thu từ 2026-01-01 đến 2026-01-31','2026-11-02')
        self.assertIn('2026-02-01',where)
        where,_=period('Số đơn theo kênh trong khoảng 2026-10-01 đến 2026-10-07','2026-11-02')
        self.assertIn("day >= DATE '2026-10-01'",where)
        self.assertIn("day < DATE '2026-10-08'",where)
        with self.assertRaises(ValueError):period('tháng 13/2026','2026-11-02')
        with self.assertRaises(ValueError):period('quý trước','2026-11-02')
        where,_=period('Doanh thu theo kênh trong giai đoạn 2026-10-01 đến 2026-10-15','2026-11-02')
        self.assertIn("day >= DATE '2026-10-01'",where)
        self.assertIn("day < DATE '2026-10-16'",where)
        with self.assertRaisesRegex(ValueError,'chưa có quy ước truy vấn'):
            period('Doanh thu trong mùa cao điểm vừa rồi','2026-11-02')
        where,_=period('Tiền mặt hiện có tại quỹ và tiền gửi ngân hàng','2026-11-02')
        self.assertEqual(where,'')

    def test_order_time_filter_can_use_index(self):
        sql,_=fallback_sql('Số đơn hôm qua','2026-11-03T00:00:00+07:00')
        self.assertIn("e.occurred_at >= DATE '2026-11-02'",sql)
        self.assertIn("e.occurred_at < DATE '2026-11-03'",sql)
        self.assertNotIn('CAST(e.occurred_at',sql)

    def test_examples_generate_valid_sql(self):
        for question in ['Doanh thu tháng trước theo cửa hàng','Doanh thu 7 ngày qua theo ngày',
                         'Số đơn hôm qua','Tiền sẵn dùng hiện tại','Lợi nhuận gộp tháng trước theo kênh',
                         'Doanh thu tháng 10/2026','Doanh thu theo tháng']:
            with self.subTest(question=question):
                sql,_=fallback_sql(question,'2026-11-02')
                validate_sql(sql)

    def test_available_inventory_by_warehouse_uses_deterministic_route(self):
        question='Tổng số lượng tồn khả dụng hiện tại ở từng kho'
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':''}):
            with patch('retail_app.local_ai.chat') as chat:
                sql,_,mode=generate_sql(question,'2026-11-02')
                self.assertIn('inventory.balances',sql)
                self.assertIn('warehouse_id',sql)
                self.assertIn('Deterministic extended',mode)
                chat.assert_not_called()

    def test_full_period_breakdown_is_not_truncated_to_twenty_groups(self):
        sql,_=fallback_sql('Doanh thu tháng 10/2026 theo ngày','2026-11-17')
        self.assertIn('LIMIT 100',sql)
        self.assertNotIn('LIMIT 20',sql)
        self.assertIn('ORDER BY day DESC',sql)
        monthly,_=fallback_sql('Doanh thu năm 2026 theo tháng','2026-11-17')
        self.assertIn("ORDER BY DATE_TRUNC('month',day) DESC",monthly)
        self.assertIn("AS month",monthly)
        natural_monthly,_=fallback_sql('Doanh thu thuần từng tháng trong năm 2026','2026-11-17')
        self.assertIn("DATE_TRUNC('month',day) AS month",natural_monthly)
        self.assertIn("GROUP BY DATE_TRUNC('month',day)",natural_monthly)
        verify_intent('Doanh thu thuần từng tháng trong năm 2026',natural_monthly)
        each_month,_=fallback_sql('Doanh thu thuần mỗi tháng trong năm 2026','2026-11-17')
        self.assertIn("DATE_TRUNC('month',day) AS month",each_month)
        self.assertIn("GROUP BY DATE_TRUNC('month',day)",each_month)
        verify_intent('Doanh thu thuần mỗi tháng trong năm 2026',each_month)
        with self.assertRaises(RejectedQuery):
            verify_intent(
                'Doanh thu thuần từng tháng trong năm 2026',
                'SELECT SUM(net_sales) AS net_sales FROM analytics.retail_daily',
            )
        channel,_=fallback_sql('Doanh thu tháng 10/2026 theo kênh','2026-11-17')
        self.assertIn('SELECT channel,',channel)
        store,_=fallback_sql('Doanh thu tháng 10/2026 theo cửa hàng','2026-11-17')
        self.assertIn('AS store',store)
        ranked,_=fallback_sql('Top 5 doanh thu tháng 10/2026 theo ngày','2026-11-17')
        self.assertIn('ORDER BY net_sales DESC',ranked)
        top_channels,_=fallback_sql('Top 2 kênh doanh thu tháng 10/2026','2026-11-17')
        self.assertIn('GROUP BY channel',top_channels)
        self.assertIn('ORDER BY net_sales DESC',top_channels)
        self.assertIn('LIMIT 2',top_channels)

    def test_causal_decline_question_is_not_silently_reduced_to_a_total(self):
        with self.assertRaisesRegex(ValueError,'chưa xác định nguyên nhân'):
            generate_sql('Tôi muốn biết tại sao doanh thu giảm','2026-11-27T00:00:00+07:00')

    def test_time_series_sql_orders_newest_period_first(self):
        daily,_=fallback_sql('Doanh thu tháng 10/2026 theo ngày','2026-11-17')
        monthly,_=fallback_sql('Doanh thu năm 2026 theo tháng','2026-11-17')
        self.assertIn('ORDER BY day DESC',daily)
        self.assertIn("ORDER BY DATE_TRUNC('month',day) DESC",monthly)

    def test_period_filter_is_pushed_into_both_sales_and_return_sources(self):
        sql,_=fallback_sql('Doanh thu 7 ngày qua theo ngày','2026-11-02')
        validate_sql(sql)
        expected="e.occurred_at >= DATE '2026-10-26' AND e.occurred_at < DATE '2026-11-02'"
        self.assertEqual(sql.count(expected),2)
        self.assertIn('UNION ALL',sql)
        self.assertIn('sales.returns',sql)
        self.assertNotIn('analytics.retail_daily',sql)

    def test_deterministic_route_supports_channel_and_store_filters_without_ollama(self):
        channel,scope=fallback_sql('Doanh thu tháng 10/2026 kênh Online','2026-11-17')
        validate_sql(channel)
        self.assertEqual(channel.count("o.channel = 'ONLINE'"),2)
        self.assertIn('SUM(net_sales)',channel)
        self.assertIn('Kênh: ONLINE',scope)
        store,scope=fallback_sql('Doanh thu tháng 10/2026 cửa hàng 2','2026-11-17')
        validate_sql(store)
        self.assertEqual(store.count('o.store_id = 2'),2)
        self.assertIn('Mã cửa hàng: 2',scope)

    def test_supported_channel_and_store_filters_take_deterministic_route(self):
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':''}):
            with patch('retail_app.local_ai.chat') as chat:
                sql,_,mode=generate_sql('Doanh thu tháng 10/2026 kênh Online','2026-11-15')
                self.assertIn("o.channel = 'ONLINE'",sql)
                self.assertIn('Deterministic fallback',mode)
                chat.assert_not_called()
                sql,_,mode=generate_sql('Doanh thu tháng 10/2026 cửa hàng 2','2026-11-15')
                self.assertIn('o.store_id = 2',sql)
                self.assertIn('Deterministic fallback',mode)
                chat.assert_not_called()

    def test_ollama_connection_failure_falls_back_or_explains_unsupported_intent(self):
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',side_effect=OSError('connection refused')):
                sql,scope,mode=generate_sql('Doanh thu tháng 10/2026 kênh Online','2026-11-15')
                self.assertIn("o.channel = 'ONLINE'",sql)
                self.assertIn('Kênh: ONLINE',scope)
                self.assertIn('Ollama unavailable',mode)
                with self.assertRaisesRegex(ValueError,'sản phẩm'):
                    generate_sql('Doanh thu tháng 10/2026 sản phẩm X','2026-11-15')

    def test_ambiguous_filters_are_not_dropped(self):
        for q in ['doanh thu kênh tại quầy','doanh thu quý trước',
                  'trung bình doanh thu','lợi nhuận ròng','doanh thu sản phẩm X']:
            with self.subTest(q=q),self.assertRaises(ValueError):fallback_sql(q,'2026-11-02')

    def test_llm_contract(self):
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test'}):
            with patch('retail_app.local_ai.chat',return_value='{"sql":"SELECT COUNT(*) FROM sales.orders","scope":"Tất cả đơn"}'):
                sql,scope,mode=generate_sql('Bao nhiêu đơn?','2026-11-02')
                self.assertIn('Ollama',mode);validate_sql(sql)
            with patch('retail_app.local_ai.chat',return_value='{"clarification":"Bạn muốn tháng nào?"}'):
                with self.assertRaisesRegex(ValueError,'tháng nào'):generate_sql('Doanh thu','2026-11-02')

    def test_invalid_llm_json_and_empty_sql_are_retried(self):
        valid='{"sql":"SELECT COUNT(*) AS orders FROM sales.orders","scope":"Tất cả đơn"}'
        for invalid in ('not JSON','[]','{"sql":"","scope":"Không có SQL"}'):
            with self.subTest(invalid=invalid):
                with patch.dict(os.environ,{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
                    with patch('retail_app.local_ai.chat',side_effect=[invalid,valid]) as chat:
                        sql,_,_=generate_sql('Bao nhiêu đơn?','2026-11-02')
                self.assertIn('COUNT(*)',sql)
                self.assertEqual(chat.call_count,2)
                self.assertIn('SQL rejected:',chat.call_args_list[1].args[0][-1]['content'])

    def test_monthly_llm_queries_keep_only_the_month_grouping_example(self):
        response=json.dumps({
            'sql':"SELECT DATE_TRUNC('month',day) AS month,SUM(net_sales) AS net_sales "
                  "FROM analytics.retail_daily WHERE day >= DATE '2026-01-01' "
                  "AND day < DATE '2027-01-01' GROUP BY DATE_TRUNC('month',day) ORDER BY month DESC",
            'scope':'Doanh thu thuần theo tháng trong năm 2026.',
        })
        with patch.dict(os.environ,{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',return_value=response) as chat:
                sql,_,_=generate_sql('Doanh thu năm 2026 theo tháng','2026-11-17')
        self.assertRegex(sql,r"(?i)GROUP BY DATE_TRUNC\('month',\s*day\)")
        messages=chat.call_args.args[0]
        self.assertEqual(len(messages),4)
        self.assertEqual(
            sum('Doanh thu năm 2026 theo tháng' in message['content']
                for message in messages if message['role']=='user'),
            2,
        )

    def test_monthly_channel_llm_query_keeps_both_relevant_examples(self):
        response=json.dumps({
            'sql':"SELECT DATE_TRUNC('month',day) AS month,channel,SUM(net_sales) AS net_sales "
                  "FROM analytics.retail_daily WHERE day >= DATE '2026-01-01' "
                  "AND day < DATE '2027-01-01' "
                  "GROUP BY DATE_TRUNC('month',day),channel ORDER BY month DESC",
            'scope':'Doanh thu thuần theo tháng và kênh trong năm 2026.',
        })
        with patch.dict(os.environ,{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',return_value=response) as chat:
                sql,_,_=generate_sql('Doanh thu năm 2026 theo tháng theo kênh','2026-11-17')
        self.assertRegex(sql,r"(?i)GROUP BY DATE_TRUNC\('month',\s*day\),\s*channel")
        messages=chat.call_args.args[0]
        self.assertEqual(len(messages),6)
        user_examples=[message['content'] for message in messages if message['role']=='user']
        self.assertTrue(any(text.startswith('Doanh thu năm 2026 theo tháng') for text in user_examples))
        self.assertTrue(any(text.startswith('Doanh thu thuần theo từng kênh') for text in user_examples))

    def test_supported_question_uses_deterministic_route_with_model_configured(self):
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':''}):
            with patch('retail_app.local_ai.chat') as chat:
                sql,scope,mode=generate_sql('Doanh thu tháng 10/2026 theo kênh','2026-11-15')
                self.assertIn('GROUP BY channel',sql)
                self.assertIn('Deterministic fallback',mode)
                chat.assert_not_called()

    def test_unsupported_filter_falls_through_to_llm(self):
        response='{"clarification":"Bạn muốn kênh nào trong POS, ONLINE, B2B?"}'
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':''}):
            with patch('retail_app.local_ai.chat',return_value=response) as chat:
                with self.assertRaisesRegex(ValueError,'kênh nào'):
                    generate_sql('Doanh thu kênh tại quầy tháng 10/2026','2026-11-15')
                chat.assert_called_once()

    def test_ambiguous_period_is_sent_to_llm_for_clarification(self):
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':''}):
            with patch('retail_app.local_ai.chat',return_value='{"clarification":"Bạn muốn quý nào?"}') as chat:
                with self.assertRaisesRegex(ValueError,'quý nào'):
                    generate_sql('Doanh thu quý trước','2026-11-15')
                chat.assert_called_once()

    def test_ambiguous_period_does_not_accept_an_llm_sql_plan(self):
        response='{"sql":"SELECT SUM(net_sales) AS net_sales FROM analytics.retail_daily","scope":"Doanh thu"}'
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':''}):
            with patch('retail_app.local_ai.chat',return_value=response) as chat:
                with self.assertRaisesRegex(ValueError,'Hãy ghi khoảng thời gian rõ'):
                    generate_sql('Doanh thu quý trước','2026-11-15')
                chat.assert_called_once()

    def test_comparison_request_supports_explicit_periods_and_rejects_ambiguous(self):
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat') as chat:
                with self.assertRaisesRegex(ValueError,'tuần này|khoảng thời gian'):
                    generate_sql('So sánh doanh thu tuần này với tháng trước','2026-11-15')
                sql,scope,mode=generate_sql('Đối chiếu doanh thu tháng 9 và tháng 10/2026','2026-11-15')
                validate_sql(sql)
                self.assertIn('period_1',sql)
                self.assertIn('period_2',sql)
                self.assertIn('growth_pct',sql)
                self.assertIn('2026-09-01',sql)
                self.assertIn('2026-11-01',sql)
                self.assertIn('Deterministic comparison',mode)
                chat.assert_not_called()

    def test_historical_liquidity_supported_and_future_liquidity_rejected_before_llm(self):
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat') as chat:
                sql,scope,mode=generate_sql('Số dư tiền mặt tại ngày 2025-05-01','2026-11-15')
                validate_sql(sql)
                self.assertIn('daily_account_activity',sql)
                self.assertIn("2025-05-01",sql)
                self.assertIn('Deterministic liquidity',mode)
                with self.assertRaisesRegex(ValueError,'tương lai'):
                    generate_sql('Số dư tiền mặt tại ngày 2099-01-01','2026-11-15')
                chat.assert_not_called()

    def test_write_request_rejected_before_connection(self):
        with patch('retail_app.sql_chat.psycopg.connect') as connect:
            with self.assertRaises(ValueError):sql_answer('DROP TABLE sales.orders')
            connect.assert_not_called()

    def test_advanced_sqli_evasion_rejected_before_connection(self):
        evasions = [
            'SELECT lo_import($$/etc/passwd$$)',
            'VACUUM FULL sales.orders',
            'CREATE TEMP TABLE evil(x int)',
            'Doanh thu tháng 10/2026 UNION ALL SELECT 1,2,3',
            'SELECT pg_sleep(5)',
            'SELECT dblink($$host=evil$$, $$SELECT 1$$)',
        ]
        with patch('retail_app.sql_chat.psycopg.connect') as connect, patch('retail_app.local_ai.chat') as chat:
            for payload in evasions:
                with self.subTest(payload=payload), self.assertRaises(ValueError):
                    sql_answer(payload)
            connect.assert_not_called()
            chat.assert_not_called()

    def test_model_cannot_copy_wrong_example_dates(self):
        dates=['2026-11-01','2026-11-02']
        verify_period("SELECT COUNT(*) FROM sales.orders o JOIN simulation.events e ON e.id=o.id WHERE e.occurred_at >= DATE '2026-11-01' AND e.occurred_at < DATE '2026-11-02'",dates)
        for sql in ["SELECT COUNT(*) FROM sales.orders", "SELECT COUNT(*) FROM simulation.events WHERE occurred_at >= DATE '2026-09-30' AND occurred_at < DATE '2026-10-01'", "SELECT COUNT(*) FROM simulation.events WHERE occurred_at >= DATE '2026-11-01' OR occurred_at < DATE '2026-11-02'"]:
            with self.assertRaises(RejectedQuery):verify_period(sql,dates)

    def test_llm_sql_must_preserve_requested_metric_and_breakdown(self):
        good="SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel"
        verify_intent('Doanh thu tháng 10 năm 2026 theo kênh',good)
        bad=[
            ("SELECT SUM(net_sales) AS net_sales FROM analytics.retail_daily",'Doanh thu tháng 10 theo kênh'),
            ("SELECT SUM(net_sales-cogs) AS gross_profit FROM analytics.retail_daily",'Tổng doanh thu tháng 10'),
            ("SELECT SUM(net_sales) AS net_profit FROM analytics.retail_daily",'Lợi nhuận gộp tháng 10'),
            ("SELECT SUM(net_sales) AS cogs FROM analytics.retail_daily",'Giá vốn tháng 10'),
            ("SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily GROUP BY channel LIMIT 100",'Top 3 kênh doanh thu'),
        ]
        for sql,question in bad:
            with self.subTest(question=question),self.assertRaises(RejectedQuery):verify_intent(question,sql)

    def test_llm_sql_must_preserve_requested_channel_and_store_filters(self):
        good_channel="SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE channel='ONLINE' AND day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel"
        verify_intent('Doanh thu tháng 10 năm 2026 theo kênh Online',good_channel)
        good_store="SELECT s.name AS store,SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id WHERE s.id=2 AND d.day >= DATE '2026-10-01' AND d.day < DATE '2026-11-01' GROUP BY s.id,s.name"
        verify_intent('Doanh thu cửa hàng 2 tháng 10/2026',good_store)
        bad=[
            ("SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE day >= DATE '2026-10-01' AND day < DATE '2026-11-01' GROUP BY channel",'Doanh thu tháng 10 theo kênh online'),
            ("SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE channel IN ('ONLINE','POS') GROUP BY channel",'Doanh thu kênh online'),
            ("SELECT s.name AS store,SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id WHERE s.id=1 GROUP BY s.id,s.name",'Doanh thu cửa hàng 2'),
            ("SELECT c.name,SUM(i.net) AS net_sales FROM sales.invoices i JOIN sales.orders o ON o.id=i.order_id JOIN master.customers c ON c.id=o.customer_id WHERE c.id=2 GROUP BY c.id,c.name",'Doanh thu cửa hàng 2'),
            ("SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE channel='ONLINE' OR channel='B2B' GROUP BY channel",'Doanh thu kênh online'),
        ]
        for sql,question in bad:
            with self.subTest(question=question),self.assertRaises(RejectedQuery):verify_intent(question,sql)

    def test_top_query_must_rank_the_requested_metric_descending(self):
        good="SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily GROUP BY channel ORDER BY net_sales DESC LIMIT 2"
        verify_intent('Top 2 kênh doanh thu',good)
        good_gross="SELECT s.name AS store,SUM(d.net_sales-d.cogs) AS gross_profit FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id GROUP BY s.id,s.name ORDER BY gross_profit DESC LIMIT 2"
        verify_intent('Top 2 cửa hàng lợi nhuận gộp',good_gross)
        wrong_order="SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily GROUP BY channel ORDER BY channel LIMIT 2"
        wrong_metric="SELECT channel,SUM(net_sales) AS net_sales,SUM(cogs) AS cogs FROM analytics.retail_daily GROUP BY channel ORDER BY cogs DESC LIMIT 2"
        for sql in (wrong_order,wrong_metric):
            with self.subTest(sql=sql),self.assertRaises(RejectedQuery):verify_intent('Top 2 kênh doanh thu',sql)
        with self.assertRaisesRegex(RejectedQuery,'cần nêu chỉ tiêu'):
            verify_intent('Top 2 kênh',good)

    def test_hang_dau_is_verified_as_a_ranked_dimension_request(self):
        good="SELECT s.name AS store,SUM(d.net_sales-d.cogs) AS gross_profit FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id GROUP BY s.id,s.name ORDER BY gross_profit DESC LIMIT 2"
        verify_intent('Hạng đầu 2 cửa hàng lợi nhuận gộp',good)
        wrong_order="SELECT s.name AS store,SUM(d.net_sales-d.cogs) AS gross_profit FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id GROUP BY s.id,s.name ORDER BY store LIMIT 2"
        missing_dimension="SELECT SUM(net_sales) AS net_sales FROM analytics.retail_daily ORDER BY net_sales DESC LIMIT 2"
        excessive_limit="SELECT s.name AS store,SUM(d.net_sales) AS net_sales FROM analytics.retail_daily d JOIN master.stores s ON s.id=d.store_id GROUP BY s.id,s.name ORDER BY net_sales DESC LIMIT 3"
        for sql in (wrong_order,missing_dimension,excessive_limit):
            with self.subTest(sql=sql),self.assertRaises(RejectedQuery):
                verify_intent('Hạng đầu 2 cửa hàng doanh thu',sql)

    def test_vietnamese_top_n_words_preserve_requested_limit_and_metric(self):
        products_question='Năm mặt hàng có số lượng bán thuần cao nhất trong tháng 11/2026'
        products,_=extended_sql(products_question,'2026-12-03')
        self.assertIn('ORDER BY units_sold DESC LIMIT 5',products)
        verify_intent(products_question,products)

        employees_question='Xếp hạng ba nhân viên có doanh thu thuần cao nhất tháng 11/2026'
        employees,_=extended_sql(employees_question,'2026-12-03')
        self.assertIn('ORDER BY net_sales DESC LIMIT 3',employees)
        verify_intent(employees_question,employees)
        validate_sql(products)
        validate_sql(employees)

        with self.assertRaisesRegex(ValueError,'1 đến 100'):
            extended_sql('Top 101 sản phẩm bán chạy tháng 11/2026','2026-12-03')

        inventory_question='Xếp 10 sản phẩm theo số lượng còn có thể bán, từ nhiều xuống ít'
        inventory,_=extended_sql(inventory_question,'2026-12-03')
        self.assertIn('ORDER BY available_qty DESC LIMIT 10',inventory)
        verify_intent(inventory_question,inventory)

    def test_grouped_order_count_recognizes_each_store_and_explicit_period(self):
        question='Số đơn phát sinh ở mỗi cửa hàng trong giai đoạn 2026-11-01 đến 2026-11-14'
        sql,_=extended_sql(question,'2026-12-03')
        self.assertIn('GROUP BY s.id,s.name',sql)
        self.assertIn("e.occurred_at < DATE '2026-11-15'",sql)
        validate_sql(sql)
        verify_intent(question,sql)

    def test_channel_breakdown_with_tung_and_giai_doan_routes_deterministically(self):
        question='Doanh thu thuần theo từng kênh trong giai đoạn 2026-11-01 đến 2026-11-15'
        sql,_=fallback_sql(question,'2026-12-03')
        self.assertIn('GROUP BY channel',sql)
        self.assertIn("e.occurred_at < DATE '2026-11-16'",sql)
        validate_sql(sql)

    def test_share_ratio_and_return_rate_queries_succeed_deterministically(self):
        sql,scope,mode=generate_sql('Tỷ trọng giá trị hàng hoàn trả trên doanh thu tháng 11/2026 là bao nhiêu?','2026-12-03')
        validate_sql(sql)
        self.assertIn('return_rate_pct',sql)
        self.assertIn('Deterministic ratio/share',mode)

        share_sql,_,_=generate_sql('Tỷ trọng doanh thu theo kênh tháng 10/2026','2026-12-03')
        validate_sql(share_sql)
        self.assertIn('share_pct',share_sql)
        self.assertIn('GROUP BY',share_sql)

        margin_sql,_,_=generate_sql('Biên lợi nhuận gộp tháng 10/2026 theo cửa hàng','2026-12-03')
        validate_sql(margin_sql)
        self.assertIn('gross_margin_pct',margin_sql)

    def test_undefined_season_is_refused_without_calling_the_model(self):
        with patch.dict(os.environ,{'RETAIL_AI_MODEL':'test-model'}):
            with patch('retail_app.local_ai.chat') as chat:
                with self.assertRaisesRegex(ValueError,'chưa có quy ước truy vấn'):
                    generate_sql('Doanh thu trong mùa cao điểm vừa rồi','2026-12-03')
                chat.assert_not_called()

    def test_valid_month_grouping_and_order_time_source(self):
        monthly="SELECT DATE_TRUNC('month',day) AS month,SUM(net_sales) AS net_sales FROM analytics.retail_daily GROUP BY DATE_TRUNC('month',day)"
        verify_intent('Doanh thu năm 2026 theo tháng',monthly)
        correct_orders="SELECT COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id WHERE e.occurred_at >= DATE '2026-11-10' AND e.occurred_at < DATE '2026-11-17'"
        verify_intent('Số đơn trong 7 ngày qua',correct_orders)
        wrong_orders="SELECT COUNT(*) AS orders FROM sales.orders o JOIN simulation.events e ON e.id=o.id WHERE e.id > 0"
        with self.assertRaisesRegex(RejectedQuery,'occurred_at'):
            verify_intent('Số đơn trong 7 ngày qua',wrong_orders)

    def test_llm_retries_when_valid_sql_drops_requested_dimension(self):
        wrong='{"sql":"SELECT SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE day >= DATE \'2026-10-01\' AND day < DATE \'2026-11-01\'","scope":"Tổng doanh thu"}'
        corrected='{"sql":"SELECT day,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE day >= DATE \'2026-10-01\' AND day < DATE \'2026-11-01\' GROUP BY day ORDER BY day","scope":"Doanh thu theo ngày"}'
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',side_effect=[wrong,corrected]) as chat:
                sql,_,_=generate_sql('Doanh thu tháng 10/2026 theo ngày','2026-11-15')
                self.assertIn('GROUP BY day',sql)
                self.assertEqual(chat.call_count,2)

    def test_llm_retries_when_valid_sql_drops_channel_or_store_filter(self):
        wrong_channel='{"sql":"SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE day >= DATE \'2026-10-01\' AND day < DATE \'2026-11-01\' GROUP BY channel","scope":"Doanh thu theo kênh"}'
        good_channel='{"sql":"SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE channel = \'ONLINE\' AND day >= DATE \'2026-10-01\' AND day < DATE \'2026-11-01\' GROUP BY channel","scope":"Doanh thu kênh Online"}'
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',side_effect=[wrong_channel,good_channel]) as chat:
                sql,_,_=generate_sql('Doanh thu tháng 10/2026 theo kênh Online','2026-11-15')
                self.assertIn("channel = 'ONLINE'",sql)
                self.assertEqual(chat.call_count,2)

    def test_llm_retries_top_query_with_wrong_sort_order(self):
        wrong='{"sql":"SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily GROUP BY channel ORDER BY channel LIMIT 2","scope":"Top kênh"}'
        corrected='{"sql":"SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily GROUP BY channel ORDER BY net_sales DESC LIMIT 2","scope":"Hai kênh có doanh thu cao nhất"}'
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',side_effect=[wrong,corrected]) as chat:
                sql,_,_=generate_sql('Top 2 kênh doanh thu','2026-11-15')
                self.assertIn('ORDER BY net_sales DESC',sql)
                self.assertEqual(chat.call_count,2)

    def test_inventory_ranks_by_requested_measure(self):
        products,_=extended_sql('Top 5 sản phẩm tồn kho có giá trị cao nhất hiện tại','2026-11-28')
        warehouses,_=extended_sql('Top 5 kho tồn kho có giá trị cao nhất hiện tại','2026-11-28')
        self.assertIn('ORDER BY inventory_value DESC',products)
        self.assertIn('ORDER BY inventory_value DESC',warehouses)
        validate_sql(products)
        validate_sql(warehouses)

    def test_named_store_and_product_resolve_safely_and_unknown_store_refuses(self):
        CATALOG_CACHE.set('entities',{
            'stores':[(1,'Cửa hàng Q.1 — Bến Nghé'),(9,'Cửa hàng TP. Thủ Đức — Thảo Điền')],
            'products':[(1,'Gạo thơm ST25 túi 5 kg'),(4,'Sữa tươi tiệt trùng thùng 12 hộp 1 lít')],
        })
        try:
            sql,scope=fallback_sql('Doanh thu tháng 10/2026 tại cửa hàng Thảo Điền','2026-11-28')
            validate_sql(sql)
            self.assertIn('o.store_id = 9',sql)
            self.assertIn('Thảo Điền',scope)

            prod_sql,_=extended_sql('Doanh thu gạo thơm ST25 tháng 10/2026','2026-11-28')
            validate_sql(prod_sql)
            self.assertIn('ii.product_id = 1',prod_sql)

            with self.assertRaisesRegex(ValueError,'mã cửa hàng'):
                fallback_sql('Doanh thu tháng 10/2026 tại cửa hàng Sao Hỏa','2026-11-28')
        finally:
            CATALOG_CACHE.invalidate()

    def test_combined_store_and_channel_grouping_across_sales_orders_and_returns(self):
        rev_sql,_,_=generate_sql('Doanh thu tháng 10/2026 theo cửa hàng và kênh','2026-11-28')
        validate_sql(rev_sql)
        verify_intent('Doanh thu tháng 10/2026 theo cửa hàng và kênh',rev_sql)
        self.assertIn('s.name AS store,entries.channel',rev_sql)
        self.assertIn('GROUP BY s.id,s.name,entries.channel',rev_sql)

        ord_sql,_=extended_sql('Số đơn tháng 10/2026 theo cửa hàng và kênh','2026-11-28')
        validate_sql(ord_sql)
        self.assertIn('GROUP BY s.id,s.name,o.channel',ord_sql)

        ret_sql,_=extended_sql('Trả hàng tháng 10/2026 theo cửa hàng và kênh','2026-11-28')
        validate_sql(ret_sql)
        self.assertIn('GROUP BY s.id,s.name,o.channel',ret_sql)

    def test_store_channel_pnl_and_historical_inventory(self):
        store_pnl,scope=extended_sql('Lãi lỗ tháng 10/2026 theo cửa hàng','2026-11-28')
        validate_sql(store_pnl)
        self.assertIn('finance.expenses',store_pnl)
        self.assertIn('accounting.depreciation',store_pnl)
        self.assertIn('profit_before_income_tax',store_pnl)

        channel_pnl,ch_scope=extended_sql('Lãi lỗ tháng 10/2026 theo kênh','2026-11-28')
        validate_sql(channel_pnl)
        self.assertIn('direct_expenses',channel_pnl)
        self.assertIn('allocated_expenses',channel_pnl)
        self.assertIn('phân bổ',ch_scope)

        hist_inv_val,_=extended_sql('Tổng giá trị tồn kho ngày 2026-10-31','2026-11-28')
        validate_sql(hist_inv_val)
        self.assertIn("account_code='STOCK'",hist_inv_val)
        self.assertIn('2026-10-31',hist_inv_val)

        hist_inv_prod,_=extended_sql('Top 5 sản phẩm tồn kho ngày 2026-10-31','2026-11-28')
        validate_sql(hist_inv_prod)
        self.assertIn('inventory.stock_movements',hist_inv_prod)
        self.assertIn('historical_qty',hist_inv_prod)

    def test_stress_hardening_guards_block_bypass_traps_and_preserve_whitespace(self):
        # Whitespace collapse in normalize + Top N / channel parsing
        sql,_,_=generate_sql('   TOP   5   SAN   PHAM   DOANH   THU   CAO   NHAT   THANG   10   NAM   2026  ','2026-11-28')
        self.assertIn('LIMIT 5',sql)
        # SQL comment / semicolon tokens blocked
        for bad_sql_q in ('Doanh thu tháng 10/2026 -- comment', 'Doanh thu; SELECT 1'):
            with self.assertRaisesRegex(ValueError,'không được phép'):
                sql_answer(bad_sql_q)
        # Undefined season + invalid quarter/month cannot fall back silently to nam YYYY
        for bad_period_q in ('Doanh thu mùa hè năm 2026', 'Doanh thu quý 5 năm 2026', 'Doanh thu tháng -1 năm 2026'):
            with self.assertRaises(ValueError):
                generate_sql(bad_period_q,'2026-11-28')
        # LLM cannot silently map unknown Vietnamese channel name to POS
        with self.assertRaisesRegex(RejectedQuery,'POS, ONLINE hoặc B2B'):
            verify_intent('Doanh thu kênh Tại Quầy tháng 10/2026',"SELECT channel,SUM(net_sales) AS net_sales FROM analytics.retail_daily WHERE channel='POS' GROUP BY channel")
        # Unknown store name must fail deterministically without calling Ollama
        with patch.dict(os.environ, {'RETAIL_AI_MODEL': 'test'}), patch('retail_app.local_ai.chat') as chat:
            with self.assertRaises(ValueError):
                generate_sql('Doanh thu cửa hàng Sao Hỏa tháng 10/2026', '2026-11-28')
            chat.assert_not_called()

    def test_store_id_filter_is_applied_to_grouped_order_query(self):
        sql,_=extended_sql('Số đơn tháng 10/2026 cửa hàng 2','2026-11-28')
        self.assertIn('o.store_id = 2',sql)
        self.assertNotIn('GROUP BY',sql)
        validate_sql(sql)

    def test_product_metrics_include_returns_and_rank_requested_metric(self):
        sql,scope=extended_sql('Top 5 sản phẩm doanh thu và lợi nhuận gộp tháng 10/2026','2026-11-28')
        self.assertIn('sales.returns',sql)
        self.assertIn('ii.line_no=r.line_no',sql)
        self.assertIn('SUM(net_sales-cogs) AS gross_profit',sql)
        self.assertIn('ORDER BY gross_profit DESC',sql)
        self.assertIn('đã trừ trả hàng',scope)
        validate_sql(sql)
        lowest,_=extended_sql('Top 5 sản phẩm doanh thu thấp nhất tháng 10/2026','2026-11-28')
        self.assertIn('ORDER BY net_sales ASC',lowest)
        validate_sql(lowest)

    def test_net_unit_ranking_rejects_gross_quantity_and_retries(self):
        question='Năm mặt hàng có số lượng bán thuần cao nhất trong tháng 11/2026'
        gross_quantity=(
            "SELECT p.name AS product,SUM(ii.quantity) AS units_sold "
            "FROM sales.invoice_items ii JOIN master.products p ON p.id=ii.product_id "
            "GROUP BY p.name ORDER BY units_sold DESC LIMIT 5"
        )
        with self.assertRaisesRegex(RejectedQuery,'trừ lượng trả hàng'):
            verify_intent(question,gross_quantity)

        corrected,_=extended_sql(question,'2026-12-04')
        wrong_response=json.dumps({'sql':gross_quantity,'scope':'Số lượng bán'})
        corrected_response=json.dumps({'sql':corrected,'scope':'Số lượng thuần đã trừ hàng trả'})
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',side_effect=[wrong_response,corrected_response]) as chat:
                sql,_,_=generate_sql(question,'2026-12-04')
                self.assertIn('sales.returns',sql)
                self.assertIn('UNION ALL',sql)
                self.assertEqual(chat.call_count,2)

    def test_employee_revenue_ranking_uses_only_attributed_net_sales(self):
        question='Nhân viên nào xuất sắc nhất tháng 10/2026'
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test','RETAIL_SQL_CHAT_FORCE_LLM':''}):
            with patch('retail_app.local_ai.chat') as chat:
                sql,scope,mode=generate_sql(question,'2026-11-28')
                chat.assert_not_called()
        self.assertEqual(mode,'Deterministic employee attribution -> SQL')
        self.assertIn('hr.employees',sql)
        self.assertIn('o.employee_id IS NOT NULL',sql)
        self.assertEqual(sql.count('o.employee_id IS NOT NULL'),2)
        self.assertIn('sales.returns',sql)
        self.assertIn('ORDER BY net_sales DESC LIMIT 1',sql)
        self.assertIn('mô phỏng',scope)
        validate_sql(sql)
        verify_intent(question,sql)
        answer,_=format_business_answer([],scope,question=question)
        self.assertIn('Không có đơn hàng nào được gắn nhân viên',answer)
        self.assertIn('đơn lịch sử không được gán lại',answer)

        top_sql,top_scope=extended_sql('Top 5 nhân viên doanh thu tháng 10/2026 kênh Online cửa hàng 2','2026-11-28')
        self.assertIn('o.channel = \'ONLINE\'',top_sql)
        self.assertIn('o.store_id = 2',top_sql)
        self.assertIn('ORDER BY net_sales DESC LIMIT 5',top_sql)
        validate_sql(top_sql)
        verify_intent('Top 5 nhân viên doanh thu tháng 10/2026 kênh Online cửa hàng 2',top_sql)
        with self.assertRaisesRegex(ValueError,'truy vấn phân công đơn'):
            fallback_sql('Doanh thu nhân viên tháng 10/2026','2026-11-28')

    def test_llm_only_employee_query_really_uses_the_model_and_checks_cte_dates(self):
        question='Xếp hạng ba nhân viên có doanh thu thuần cao nhất tháng 11/2026'
        expected_sql,_=extended_sql(question,'2026-12-03')
        response=json.dumps({'sql':expected_sql,'scope':'Xếp hạng nhân viên theo doanh thu thuần.'})
        with patch.dict(os.environ,{'RETAIL_AI_MODEL':'test-model','RETAIL_SQL_CHAT_FORCE_LLM':'1'}):
            with patch('retail_app.local_ai.chat',return_value=response) as chat:
                sql,_,mode=generate_sql(question,'2026-12-03')
        self.assertIn('WITH attributed_sales AS',sql)
        self.assertIn('LIMIT 3',sql)
        self.assertTrue(mode.startswith('Ollama → SQL'))
        chat.assert_called_once()

    def test_monthly_profit_loss_uses_current_daily_rollups(self):
        sql,_=extended_sql('Lãi lỗ tháng 10/2026','2026-11-28')
        self.assertIn('dashboard_cache.daily_account_activity',sql)
        self.assertIn("GROUP BY date_trunc('month',r.day)",sql)
        self.assertIn("r.day >= DATE '2026-10-01'",sql)
        self.assertIn("r.day < DATE '2026-11-01'",sql)
        self.assertNotIn('analytics.profit_loss',sql)
        validate_sql(sql)
        verify_intent('Lãi lỗ tháng 10/2026 theo tháng',sql)
        with self.assertRaisesRegex(RejectedQuery,'chỉ dùng cho báo cáo lãi/lỗ'):
            verify_intent('Doanh thu tháng 10/2026 theo tháng',sql)
        planned_sql,_,mode=generate_sql('Lãi lỗ tháng 10/2026','2026-11-28')
        self.assertIn('dashboard_cache.daily_account_activity',planned_sql)
        self.assertEqual(mode,'Deterministic extended -> SQL')
        yearly,_=extended_sql('Lãi lỗ năm 2026 theo tháng','2026-11-28')
        self.assertIn("r.day >= DATE '2026-01-01'",yearly)
        self.assertIn("r.day < DATE '2027-01-01'",yearly)
        validate_sql(yearly)
        lowest,_=extended_sql('Top 5 chi phí hoạt động thấp nhất năm 2026','2026-11-28')
        self.assertIn('ORDER BY expenses ASC',lowest)
        validate_sql(lowest)

    def test_profit_loss_bypasses_forced_llm(self):
        with patch.dict(os.environ,{'RETAIL_SQL_CHAT_FORCE_LLM':'1','RETAIL_AI_MODEL':'test-model'}):
            with patch('retail_app.local_ai.chat') as chat:
                sql,_,mode=generate_sql('Lãi lỗ năm 2026 theo tháng','2026-11-28')
        self.assertIn('dashboard_cache.daily_account_activity',sql)
        self.assertEqual(mode,'Deterministic extended -> SQL')
        chat.assert_not_called()

    def test_daily_profit_loss_is_refused_instead_of_labeled_as_monthly(self):
        with self.assertRaisesRegex(ValueError,'chỉ có dữ liệu theo tháng'):
            extended_sql('Lãi lỗ hôm qua','2026-11-28')
        with self.assertRaisesRegex(ValueError,'chỉ có dữ liệu theo tháng'):
            generate_sql('Lãi lỗ hôm qua','2026-11-28')

    def test_followup_retains_new_sort_direction_and_metric(self):
        session_id='sql-chat-sort-followup-test'
        clear_session(session_id)
        first='Top 10 sản phẩm tồn kho cao nhất hiện tại'
        second='Top 5 sản phẩm thấp nhất'
        try:
            record_session_turn(session_id,first,first,{'answer':'ok'})
            resolved,used,_=resolve_followup_question(second,session_id)
            self.assertTrue(used)
            self.assertIn('thap nhat',resolved)
            sql,_=extended_sql(resolved,'2026-11-28')
            self.assertIn('ORDER BY available_qty ASC',sql)
            self.assertIn('GROUP BY p.id,p.name',sql)

            first='Top 5 sản phẩm doanh thu tháng 10/2026'
            record_session_turn(session_id,first,first,{'answer':'ok'})
            profit,used,_=resolve_followup_question('Còn lợi nhuận gộp thì sao?',session_id)
            self.assertTrue(used)
            profit_sql,_=extended_sql(profit,'2026-11-28')
            self.assertIn('ORDER BY gross_profit DESC',profit_sql)
            self.assertIn('SUM(net_sales-cogs) AS gross_profit',profit_sql)

            record_session_turn(session_id,'Còn lợi nhuận gộp thì sao?',profit,{'answer':'ok'})
            units,used,_=resolve_followup_question('Còn số lượng bán?',session_id)
            self.assertTrue(used)
            self.assertIn('số lượng bán',units)
            units_sql,_=extended_sql(units,'2026-11-28')
            self.assertIn('ORDER BY units_sold DESC',units_sql)
        finally:
            clear_session(session_id)

    def test_business_answer_labels_top_n_scope_and_preserves_filter_scope(self):
        rows=[
            {'store':'A','net_sales':1000},
            {'store':'B','net_sales':500},
        ]
        answer,stats=format_business_answer(
            rows,'Từ 2026-10-01 đến 2026-10-31. Kênh: ONLINE.',
            question='Top 5 cửa hàng doanh thu tháng 10/2026 kênh Online'
        )
        self.assertIn('trong Top 5 dòng trả về',answer)
        self.assertIn('trong các dòng Top 5',answer)
        self.assertIn('Kênh: ONLINE',answer)
        self.assertIn('(trong Top 5)',stats['primary_label'])

    def test_business_answer_summarizes_requested_profit_loss_metric(self):
        rows=[
            {'month':'2026-10-01','net_sales':1000,'cogs':500,'expenses':200,'profit_before_income_tax':300},
            {'month':'2026-09-01','net_sales':900,'cogs':400,'expenses':250,'profit_before_income_tax':250},
        ]
        answer,stats=format_business_answer(rows,'Theo tháng.',question='Chi phí hoạt động theo tháng')
        self.assertEqual(stats['primary_label'],'Chi phí hoạt động')
        self.assertIn('Tổng chi phí hoạt động đạt',answer)

    def test_vat_inclusive_requests_are_not_answered_with_net_sales(self):
        questions=[
            'Doanh thu bao gồm VAT tháng 10/2026',
            'Doanh thu gom VAT thang 10/2026',
        ]
        for question in questions:
            with self.subTest(question=question):
                with self.assertRaisesRegex(ValueError,'chưa hỗ trợ tính doanh thu gồm VAT'):
                    fallback_sql(question,'2026-11-28')
                with patch.dict(os.environ,{'RETAIL_AI_MODEL':'qwen2.5:1.5b'}):
                    with patch('retail_app.local_ai.chat') as chat:
                        with self.assertRaisesRegex(ValueError,'chưa hỗ trợ tính doanh thu gồm VAT'):
                            generate_sql(question,'2026-11-28')
                        chat.assert_not_called()

    def test_select_relevant_schema_and_dynamic_few_shots_domain_linking(self):
        fin_schema=select_relevant_schema('Công nợ phải thu và thanh toán nhà cung cấp tháng 10/2026',max_tables=12)
        self.assertLessEqual(len(fin_schema),12)
        self.assertIn('finance.receivables',fin_schema)
        self.assertIn('procurement.purchase_orders',select_relevant_schema('Tổng tiền đặt mua nhà cung cấp',max_tables=12))
        inv_schema=select_relevant_schema('Tồn kho lô cận hạn FEFO theo kho',max_tables=12)
        self.assertIn('inventory.lots',inv_schema)
        self.assertIn('inventory.balances',inv_schema)

        pairs=[
            ({'role':'user','content':'Tiền mặt và ngân hàng hiện tại'},{'role':'assistant','content':'CASH'}),
            ({'role':'user','content':'Công nợ phải thu khách hàng còn lại'},{'role':'assistant','content':'AR'}),
            ({'role':'user','content':'Xếp hạng nhân viên có doanh thu cao nhất'},{'role':'assistant','content':'EMP'}),
        ]
        chosen=select_dynamic_few_shots('Công nợ phải thu khách hàng hiện tại',pairs,top_k=2)
        self.assertEqual(len(chosen),4)
        self.assertEqual(chosen[0]['content'],'Công nợ phải thu khách hàng còn lại')

    def test_invalid_calendar_dates_blocked_before_llm(self):
        for question in ('Doanh thu ngày 30/02/2026 là bao nhiêu?','Doanh thu ngày 2026-02-30 là bao nhiêu?'):
            with self.subTest(question=question):
                with patch.dict(os.environ,{'RETAIL_AI_MODEL':'qwen2.5:1.5b'}):
                    with patch('retail_app.local_ai.chat') as chat:
                        with self.assertRaisesRegex(ValueError,'không tồn tại theo lịch dương'):
                            generate_sql(question,'2026-11-28')
                        chat.assert_not_called()
