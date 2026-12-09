import unittest
from datetime import date

from retail_app.inventory_rl import InventoryEnv


class InventoryEnvironmentTests(unittest.TestCase):
    def make_env(self, **overrides):
        parameters = dict(
            demands=[0, 0, 0],
            history=[0],
            start_date=date(2022, 1, 1),
            unit_cost=10,
            unit_price=20,
            shelf_life_days=30,
            seed=42,
        )
        parameters.update(overrides)
        return InventoryEnv(**parameters)

    def test_shortage_is_measured_and_penalized(self):
        env = self.make_env(demands=[4])
        env.lots[0].quantity = 1
        _, reward, done, info = env.step(0)
        self.assertTrue(done)
        self.assertEqual((info['sold'], info['lost']), (1, 3))
        self.assertLess(reward, 0)
        self.assertEqual(env.metrics()['service_level'], 0.25)

    def test_expired_lots_are_removed_before_serving_demand(self):
        env = self.make_env(
            demands=[0, 0, 0],
            history=[1],
            shelf_life_days=2,
        )
        env.step(0)
        env.step(0)
        _, _, _, info = env.step(0)
        self.assertEqual(info['expired'], 14)
        self.assertEqual(env.metrics()['expired_units'], 14)

    def test_purchase_orders_arrive_after_supplier_lead_time(self):
        env = self.make_env(history=[2], demands=[0, 0, 0, 0, 0])
        _, _, _, info = env.step(3)
        self.assertEqual(info['ordered'], 14)
        self.assertEqual(env.pipeline, 14)
        env.step(0)
        env.step(0)
        self.assertEqual(env.on_hand, 28)
        env.step(0)
        self.assertEqual(env.on_hand, 42)

    def test_purchase_is_limited_by_available_working_capital(self):
        env = self.make_env(history=[2], demands=[0])
        env.cash = 0
        _, _, _, info = env.step(3)
        self.assertEqual(info['ordered'], 0)
        self.assertEqual(env.pipeline, 0)

    def test_rejects_invalid_actions(self):
        env = self.make_env()
        with self.assertRaises(ValueError):
            env.step(4)

    def test_step_units_supports_discrete_carton_multiples(self):
        env = self.make_env(history=[2], demands=[0, 0, 0, 0, 0])
        _, _, _, info = env.step_units(18)
        self.assertEqual(info['ordered'], 18)
        self.assertEqual(env.pipeline, 18)
        with self.assertRaises(ValueError):
            env.step_units(-6)


if __name__ == '__main__':
    unittest.main()
