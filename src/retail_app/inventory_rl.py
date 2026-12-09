"""Offline, single-SKU inventory simulation for experimental DQN policies."""
from dataclasses import dataclass
from datetime import date, timedelta
import math
import random

import numpy as np


TARGET_COVER_DAYS = (0, 7, 14, 21)
OBSERVATION_SIZE = 9


@dataclass
class Lot:
    quantity: int
    expires_on: date


class InventoryEnv:
    """Simulate one store/SKU using generated demand and explicit cost assumptions."""

    def __init__(
        self,
        demands,
        history,
        start_date,
        unit_cost,
        unit_price,
        shelf_life_days,
        purchase_multiple=1,
        supplier=1,
        seed=42,
        scenario='baseline',
    ):
        if not demands or not history:
            raise ValueError('Demand and pre-episode history must not be empty')
        if any(value < 0 for value in demands) or any(value < 0 for value in history):
            raise ValueError('Demand values must be nonnegative')
        if unit_cost <= 0 or unit_price < unit_cost:
            raise ValueError('Prices must satisfy 0 < unit_cost <= unit_price')
        if shelf_life_days <= 0 or purchase_multiple <= 0:
            raise ValueError('Shelf life and purchase multiple must be positive')
        if scenario not in {'baseline', 'demand_surge', 'supply_shock'}:
            raise ValueError('Unsupported inventory simulation scenario')

        self.demands = tuple(int(value) for value in demands)
        self.history = tuple(int(value) for value in history[-28:])
        self.start_date = start_date
        self.unit_cost = int(unit_cost)
        self.unit_price = int(unit_price)
        self.shelf_life_days = int(shelf_life_days)
        self.purchase_multiple = int(purchase_multiple)
        self.supplier = int(supplier)
        self.seed = int(seed)
        self.scenario = scenario
        self.reset()

    def reset(self):
        self.rng = random.Random(self.seed)
        self.day_index = 0
        self.lots = []
        self.orders = []
        self.demand_history = list(self.history)
        self.average_demand = max(float(np.mean(self.history)), 0.1)
        initial_units = self._round_order(self.average_demand * 14)
        self.lots.append(Lot(initial_units, self.start_date + timedelta(days=self.shelf_life_days)))
        self.initial_capital = self.unit_cost * max(
            self.purchase_multiple * 10,
            self._round_order(self.average_demand * 21),
        )
        self.cash = float(self.initial_capital)
        self.total_profit = 0.0
        self.total_requested = 0
        self.total_sold = 0
        self.total_lost = 0
        self.total_expired = 0
        self.total_purchased = 0
        self.total_purchase_cost = 0.0
        self.total_holding_cost = 0.0
        self.total_shortage_penalty = 0.0
        self.total_holding_units = 0
        return self.observation()

    @property
    def current_date(self):
        return self.start_date + timedelta(days=self.day_index)

    @property
    def on_hand(self):
        return sum(lot.quantity for lot in self.lots)

    @property
    def pipeline(self):
        return sum(order[1] for order in self.orders)

    @property
    def inventory_position(self):
        return self.on_hand + self.pipeline

    @property
    def demand_rate(self):
        return max(float(np.mean(self.demand_history[-7:])), 0.1)

    def _round_order(self, quantity):
        return int(math.ceil(max(0.0, quantity) / self.purchase_multiple) * self.purchase_multiple)

    def observation(self):
        rate = self.demand_rate
        expiring = sum(
            lot.quantity for lot in self.lots
            if lot.expires_on <= self.current_date + timedelta(days=7)
        )
        trailing_28 = float(np.mean(self.demand_history[-28:]))
        year_angle = 2 * math.pi * self.current_date.timetuple().tm_yday / 365.25
        return np.asarray([
            min(self.on_hand / rate, 60.0) / 20.0,
            min(self.pipeline / rate, 60.0) / 20.0,
            min(expiring / rate, 30.0) / 10.0,
            min(rate, 5.0) / 5.0,
            min(trailing_28 / rate, 3.0) / 3.0,
            min(self.cash / self.initial_capital, 3.0) / 3.0,
            min(self.shelf_life_days, 730) / 730.0,
            math.sin(year_angle),
            math.cos(year_angle),
        ], dtype=np.float32)

    def heuristic_action(self):
        if self.inventory_position < self.demand_rate * 7:
            return TARGET_COVER_DAYS.index(21)
        return 0

    def step(self, action):
        if isinstance(action, bool) or not isinstance(action, (int, np.integer)):
            raise ValueError('Action must be an integer target-coverage index')
        if not 0 <= action < len(TARGET_COVER_DAYS):
            raise ValueError('Action index is outside the supported target-coverage range')
        if self.day_index >= len(self.demands):
            raise RuntimeError('Episode is already complete')

        today = self.current_date
        expired = sum(lot.quantity for lot in self.lots if lot.expires_on <= today)
        self.lots = [lot for lot in self.lots if lot.expires_on > today]

        arrivals = [order for order in self.orders if order[0] <= self.day_index]
        self.orders = [order for order in self.orders if order[0] > self.day_index]
        for _, quantity, _ in arrivals:
            self.lots.append(Lot(quantity, today + timedelta(days=self.shelf_life_days)))

        target_days = TARGET_COVER_DAYS[action]
        target_units = self._round_order(self.demand_rate * target_days)
        requested_order = max(0, target_units - self.inventory_position)
        requested_order = self._round_order(requested_order)
        return self._advance_day_with_order(today, expired, requested_order)

    def step_units(self, requested_order_units):
        """Advance one day with an explicit pack-aligned (or raw) order quantity Q >= 0."""
        if isinstance(requested_order_units, bool) or not isinstance(requested_order_units, (int, np.integer)):
            raise ValueError('Order quantity must be a nonnegative integer')
        if requested_order_units < 0:
            raise ValueError('Order quantity must be nonnegative')
        if self.day_index >= len(self.demands):
            raise RuntimeError('Episode is already complete')

        today = self.current_date
        expired = sum(lot.quantity for lot in self.lots if lot.expires_on <= today)
        self.lots = [lot for lot in self.lots if lot.expires_on > today]

        arrivals = [order for order in self.orders if order[0] <= self.day_index]
        self.orders = [order for order in self.orders if order[0] > self.day_index]
        for _, quantity, _ in arrivals:
            self.lots.append(Lot(quantity, today + timedelta(days=self.shelf_life_days)))

        aligned = (int(requested_order_units) // self.purchase_multiple) * self.purchase_multiple
        return self._advance_day_with_order(today, expired, aligned)

    def _advance_day_with_order(self, today, expired, requested_order):
        affordable = int(self.cash // self.unit_cost)
        order_quantity = min(
            requested_order,
            affordable // self.purchase_multiple * self.purchase_multiple,
        )
        if order_quantity:
            lead_days = 2 + self.supplier % 4
            late_days = self.rng.randint(2, 7) if self.rng.random() < 0.12 else 0
            if self.scenario == 'supply_shock' and today.month in (6, 7):
                late_days += 14
            arrival_day = self.day_index + lead_days + late_days
            order_cost = order_quantity * self.unit_cost
            self.cash -= order_cost
            self.orders.append((arrival_day, order_quantity, order_cost))
            self.total_purchased += order_quantity
            self.total_purchase_cost += order_cost

        requested = self.demands[self.day_index]
        remaining = requested
        sold = 0
        for lot in sorted(self.lots, key=lambda item: item.expires_on):
            quantity = min(lot.quantity, remaining)
            lot.quantity -= quantity
            remaining -= quantity
            sold += quantity
            if remaining == 0:
                break
        self.lots = [lot for lot in self.lots if lot.quantity]
        lost = requested - sold
        self.cash += sold * self.unit_price

        margin = sold * (self.unit_price - self.unit_cost)
        shortage_penalty = lost * (
            self.unit_price - self.unit_cost + self.unit_cost * 0.5
        )
        expiry_cost = expired * self.unit_cost
        holding_cost = self.on_hand * self.unit_cost * 0.20 / 365
        profit = margin - shortage_penalty - expiry_cost - holding_cost

        self.total_profit += profit
        self.total_requested += requested
        self.total_sold += sold
        self.total_lost += lost
        self.total_expired += expired
        self.total_holding_cost += holding_cost
        self.total_shortage_penalty += shortage_penalty
        self.total_holding_units += self.on_hand
        self.demand_history.append(requested)
        self.day_index += 1
        done = self.day_index == len(self.demands)

        if done:
            inventory_value = self.on_hand * self.unit_cost
            pending_cost = sum(order[2] for order in self.orders)
            terminal_adjustment = inventory_value * 0.5 - pending_cost
            profit += terminal_adjustment
            self.total_profit += terminal_adjustment

        info = {
            'requested': requested,
            'sold': sold,
            'lost': lost,
            'expired': expired,
            'ordered': order_quantity,
            'holding_units': self.on_hand,
            'profit': profit,
        }
        return self.observation(), profit / self.unit_cost, done, info

    def metrics(self):
        return {
            'requested_units': self.total_requested,
            'sold_units': self.total_sold,
            'lost_units': self.total_lost,
            'service_level': (
                self.total_sold / self.total_requested if self.total_requested else 1.0
            ),
            'expired_units': self.total_expired,
            'purchased_units': self.total_purchased,
            'purchase_cost': round(self.total_purchase_cost),
            'holding_cost': round(self.total_holding_cost),
            'shortage_penalty': round(self.total_shortage_penalty),
            'average_on_hand': (
                self.total_holding_units / self.day_index if self.day_index else 0.0
            ),
            'ending_inventory_units': self.on_hand,
            'profit': round(self.total_profit),
        }
