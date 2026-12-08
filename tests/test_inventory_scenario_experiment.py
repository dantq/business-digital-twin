import random
import unittest
from datetime import date, timedelta

from scripts.experiment_forecast_inventory_scenarios import generate_demand_scenario, holm_adjust


class InventoryScenarioExperimentTests(unittest.TestCase):
    def test_holm_adjustment_controls_familywise_error(self):
        adjusted = holm_adjust({'yoy': 0.01, 'conformal': 0.04, 'naive': 0.5})

        self.assertAlmostEqual(adjusted['yoy'], 0.03)
        self.assertAlmostEqual(adjusted['conformal'], 0.08)
        self.assertAlmostEqual(adjusted['naive'], 0.5)

    def test_seed_reproduces_its_scenario_and_demand_path(self):
        start = date(2026, 9, 1)
        history = [
            (start - timedelta(days=56 - index), 100 + (index % 7) * 10)
            for index in range(56)
        ]
        days = [start + timedelta(days=index) for index in range(61)]

        first = generate_demand_scenario(history, days, 0.1, random.Random(123))
        repeat = generate_demand_scenario(history, days, 0.1, random.Random(123))
        other_seed = generate_demand_scenario(history, days, 0.1, random.Random(124))

        self.assertEqual(first, repeat)
        self.assertNotEqual(first, other_seed)
        self.assertEqual(len(first[0]), 61)
        self.assertTrue(all(value >= 0 for value in first[0]))


if __name__ == '__main__':
    unittest.main()
