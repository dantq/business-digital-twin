import unittest
from unittest.mock import patch
from datetime import date,timedelta
from retail_app.forecast import predict,series,build
from retail_app.server import answer

class ForecastTests(unittest.TestCase):
    def test_ai_report_allowlist_and_evidence(self):
        from retail_app.local_ai import report_answer
        with patch.dict('os.environ',{'RETAIL_AI_MODEL':'test-model'}):
            with patch('retail_app.local_ai.chat',side_effect=['{"report":"monthly"}','Dựa trên bằng chứng']):
                result=report_answer('doanh thu',{'as_of':'2022-01-01','monthly':[{'net_sales':100}]},{'monthly':'SELECT 1'},{})
                self.assertEqual(result['rows'],[{'net_sales':100}])
                self.assertEqual(result['sql'],'SELECT 1')
            with patch('retail_app.local_ai.chat',return_value='{"report":"DROP TABLE sales.orders"}'):
                with self.assertRaises(ValueError):report_answer('x',{}, {'monthly':'SELECT 1'}, {})

    def test_weekday_and_no_future_training(self):
        start=date(2022,1,1)
        history=[(start+timedelta(days=i),float((start+timedelta(days=i)).weekday()+1)) for i in range(56)]
        days=[start+timedelta(days=i) for i in range(56,63)]
        self.assertEqual(predict(history,days),[float(d.weekday()+1) for d in days])
        self.assertEqual(series([{'day':'2022-01-01','v':3},{'day':'2022-01-03','v':999}],'v',start,start+timedelta(days=1)),[(start,3.0),(start+timedelta(days=1),0.0)])

    def test_reorder_and_cash_not_double_counted(self):
        data=dict(as_of='2022-03-01T00:00:00+07:00',start_date='2022-01-01',daily=[],cash_daily=[],
            inventory=[dict(store='A',product='P',sold_28d=28,available=3,incoming=2,purchase_multiple=4)],
            liquidity=[dict(bank=100,till_cash=0)],obligations=[dict(due_at='2022-03-02',outstanding=30)])
        result=build(data)
        self.assertEqual(result['replenishment'][0]['suggested_units'],16)
        self.assertEqual(result['cash'][0]['known_balance'],70)
        self.assertEqual(result['cash'][0]['trend_balance'],100)
        self.assertEqual(len(result['cash']),13)
        self.assertEqual(len(result['sales']),28)

    def test_unknown_and_injection_question_does_not_execute_sql(self):
        a=answer('DROP TABLE sales.orders;',dict(as_of='2022-01-01'))
        self.assertEqual(a['rows'],[])
        self.assertEqual(a['sql'],'')

if __name__=='__main__':unittest.main()
