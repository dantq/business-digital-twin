import importlib.util
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from retail_app.ml_models import fit, load, predict, save


class MLModelCandidateTests(unittest.TestCase):
    def setUp(self):
        dates = [date(2025, 1, 1) + timedelta(days=index) for index in range(140)]
        values = np.asarray([
            25 + 5 * np.sin(index * 2 * np.pi / 7) + index * 0.02
            for index in range(len(dates))
        ])
        self.dates = dates
        self.values = values

    def _assert_predict_and_round_trip(self, kind, params, suffix):
        bundle = fit(self.values, self.dates, kind, params, seed=42)
        forecast = predict(bundle, self.values[-56:], self.dates[-56:], nonnegative=True)
        self.assertEqual(forecast.shape, (28,))
        self.assertTrue(np.isfinite(forecast).all())
        self.assertTrue((forecast >= 0).all())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / f'{kind}{suffix}'
            save(bundle, path)
            restored = predict(load(path, kind), self.values[-56:], self.dates[-56:], nonnegative=True)
            np.testing.assert_allclose(forecast, restored, rtol=1e-6, atol=0.01)

    def test_extra_trees_predict_and_round_trip(self):
        self._assert_predict_and_round_trip('extra_trees', {
            'n_estimators': 8,
            'max_depth': 3,
            'min_samples_leaf': 2,
        }, '.joblib')

    @unittest.skipUnless(importlib.util.find_spec('torch'), 'PyTorch is an optional dependency')
    def test_gru_predict_and_round_trip(self):
        self._assert_predict_and_round_trip('gru', {
            'hidden': 4,
            'epochs': 1,
            'lr': 0.001,
        }, '.pt')


if __name__ == '__main__':
    unittest.main()
