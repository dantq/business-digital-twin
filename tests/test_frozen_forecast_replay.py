import unittest
from datetime import date, timedelta
from unittest.mock import patch

import numpy as np

from scripts import evaluate_frozen_forecast_replay as replay
from retail_app.ml_models import fit as fit_ml, predict as predict_ml


class FrozenForecastReplayTests(unittest.TestCase):
    def test_origins_cover_sep_oct_with_only_the_final_window_truncated(self):
        dates = [
            date(2026, 1, 1)+timedelta(days=index)
            for index in range((replay.EVALUATION_END-date(2026, 1, 1)).days+1)
        ]
        self.assertEqual(replay._window_lengths(dates), [28, 28, 5])

        with self.assertRaisesRegex(ValueError, 'cover the evaluation period'):
            replay._window_lengths(dates[:-1])

    def test_selection_and_replay_training_history_must_match(self):
        source_rows = [
            {'day': '2026-08-31', 'revenue': 100.0, 'units': 10.0, 'orders': 2.0},
            {'day': '2026-09-01', 'revenue': 110.0, 'units': 11.0, 'orders': 3.0},
        ]
        replay._assert_training_history_matches(source_rows, source_rows)

        changed_history = [dict(row) for row in source_rows]
        changed_history[0]['units'] += 1
        with self.assertRaisesRegex(ValueError, 'differs from'):
            replay._assert_training_history_matches(source_rows, changed_history)

    def test_ml_weights_fit_once_before_sep_and_reused_at_each_origin(self):
        start = date(2026, 3, 1)
        dates = [
            start+timedelta(days=index)
            for index in range((replay.EVALUATION_END-start).days+1)
        ]
        values = np.arange(len(dates), dtype=float)
        bundle = {'model': 'frozen'}
        predicted = np.zeros(replay.HORIZON, dtype=float)

        with (
            patch.object(replay, 'fit', return_value=bundle) as fit,
            patch.object(replay, 'predict', return_value=predicted) as predict,
        ):
            rows = replay.evaluate_model(
                'revenue', 'random_forest', {'n_estimators': 1},
                values, dates, seed=42,
            )

        self.assertEqual(fit.call_count, 1)
        self.assertEqual(fit.call_args.args[1][-1], replay.TRAIN_END)
        self.assertEqual(predict.call_count, 3)
        self.assertTrue(all(call.args[0] is bundle for call in predict.call_args_list))
        self.assertEqual(
            [call.args[2][-1] for call in predict.call_args_list],
            list(replay.ORIGINS),
        )
        self.assertEqual(len(rows), 61)
        self.assertEqual(rows[0]['day'], '2026-09-01')
        self.assertEqual(rows[-1]['day'], '2026-10-31')
        self.assertEqual(
            [sum(row['origin'] == origin.isoformat() for row in rows) for origin in replay.ORIGINS],
            [28, 28, 5],
        )

    def test_later_actual_inputs_do_not_mutate_fitted_forest(self):
        start = date(2026, 3, 1)
        dates = [
            start+timedelta(days=index)
            for index in range((replay.EVALUATION_END-start).days+1)
        ]
        values = np.asarray([
            100 + 7*np.sin(index*2*np.pi/7) + index*0.1
            for index in range(len(dates))
        ])
        train_count = dates.index(replay.TRAIN_END)+1
        bundle = fit_ml(
            values[:train_count], dates[:train_count], 'random_forest',
            {'n_estimators': 3, 'max_depth': 2, 'min_samples_leaf': 2}, seed=42,
        )
        tree_values = [
            tree.tree_.value.copy() for tree in bundle['model'].estimators_
        ]
        scaler = (bundle['center'], bundle['scale'])

        result = predict_ml(bundle, values, dates, nonnegative=True)

        self.assertEqual(len(result), replay.HORIZON)
        self.assertEqual((bundle['center'], bundle['scale']), scaler)
        for before, tree in zip(tree_values, bundle['model'].estimators_):
            np.testing.assert_array_equal(before, tree.tree_.value)


if __name__ == '__main__':
    unittest.main()
