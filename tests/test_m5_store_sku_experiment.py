import csv
import tempfile
import unittest
from pathlib import Path

from scripts.experiment_m5_store_sku import _select_top_series, day_columns, temporal_origins


class M5StoreSkuExperimentTests(unittest.TestCase):
    def test_day_columns_are_sorted_and_must_be_contiguous(self):
        self.assertEqual(day_columns(['item_id', 'd_2', 'd_1']), ['d_1', 'd_2'])
        with self.assertRaisesRegex(ValueError, 'contiguous'):
            day_columns(['item_id', 'd_1', 'd_3'])

    def test_holdout_has_three_disjoint_complete_28_day_origins(self):
        origins = temporal_origins(1913)

        self.assertEqual(origins, [(1829, 1857), (1857, 1885), (1885, 1913)])
        self.assertTrue(all(end - start == 28 for start, end in origins))
        with self.assertRaisesRegex(ValueError, 'longer than'):
            temporal_origins(84)

    def test_series_selection_uses_training_volume_not_holdout_volume(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'sales.csv'
            with path.open('w', encoding='utf-8', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow([
                    'item_id', 'dept_id', 'cat_id', 'store_id', 'state_id',
                    *[f'd_{index}' for index in range(1, 5)],
                ])
                writer.writerow(['holdout_winner', 'd1', 'c1', 'CA_1', 'CA', 1, 1, 1000, 1000])
                writer.writerow(['train_winner', 'd1', 'c1', 'CA_1', 'CA', 10, 10, 0, 0])
                writer.writerow(['second', 'd1', 'c1', 'CA_2', 'CA', 5, 5, 100, 100])
            selected = _select_top_series(path, day_count=4, cutoff_index=2, limit=1)

        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]['item_id'], 'train_winner')


if __name__ == '__main__':
    unittest.main()
