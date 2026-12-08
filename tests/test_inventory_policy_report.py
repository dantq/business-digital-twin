import unittest
from scripts.evaluate_inventory_policy import summarize_paired_metric


class InventoryPolicyReportTests(unittest.TestCase):
    def test_paired_summary_reports_robustness_and_directional_wins(self):
        pairs=[
            {'difference':{'lost_orders':-5}},
            {'difference':{'lost_orders':0}},
            {'difference':{'lost_orders':3}},
        ]
        result=summarize_paired_metric(pairs,'lost_orders','lower')
        self.assertEqual(result,dict(n=3,median=0,minimum=-5,maximum=3,improved_count=1))
        self.assertIsNone(summarize_paired_metric(pairs,'lost_orders')['improved_count'])

    def test_paired_summary_rejects_empty_or_unknown_direction(self):
        with self.assertRaisesRegex(ValueError,'at least one'):
            summarize_paired_metric([],'lost_orders')
        with self.assertRaisesRegex(ValueError,'direction'):
            summarize_paired_metric([{'difference':{'lost_orders':-1}}],'lost_orders','best')


if __name__=='__main__':
    unittest.main()
