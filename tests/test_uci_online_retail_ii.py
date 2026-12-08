import importlib.util
import io
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
import zipfile

from scripts.experiment_uci_online_retail_ii import (
    _as_day, _column_index, load_transactions, temporal_split,
)


class UciOnlineRetailEvaluationTests(unittest.TestCase):
    def test_temporal_split_has_disjoint_training_and_three_complete_origins(self):
        first = date(2010, 1, 1)
        last = date(2011, 12, 9)

        dates, training, holdout, training_end, holdout_start = temporal_split(first, last)

        self.assertEqual(len(holdout), 84)
        self.assertEqual(len(holdout) // 28, 3)
        self.assertEqual(training[-1], training_end)
        self.assertEqual(holdout[0], holdout_start)
        self.assertEqual(training[-1] + timedelta(days=1), holdout[0])
        self.assertEqual(dates, training + holdout)

    def test_temporal_split_rejects_partial_horizon(self):
        with self.assertRaisesRegex(ValueError, 'complete 28-day origins'):
            temporal_split(date(2020, 1, 1), date(2020, 4, 9), holdout_days=85)

    def test_header_aliases_are_supported_and_missing_columns_are_explicit(self):
        self.assertEqual(_column_index(('Invoice', 'StockCode'), 'InvoiceNo', 'Invoice'), 0)
        with self.assertRaisesRegex(ValueError, 'Missing expected'):
            _column_index(('Invoice',), 'StockCode')

    def test_excel_datetime_is_normalized_to_calendar_day(self):
        self.assertEqual(_as_day(datetime(2011, 12, 9, 23, 59)), date(2011, 12, 9))
        with self.assertRaisesRegex(ValueError, 'Unexpected invoice date'):
            _as_day('2011-12-09')

    @unittest.skipUnless(importlib.util.find_spec('openpyxl'), 'openpyxl is installed in .venv-ml')
    def test_transaction_loader_combines_all_workbook_sheets(self):
        from openpyxl import Workbook

        workbook = Workbook()
        first = workbook.active
        first.title = 'Year 2009-2010'
        second = workbook.create_sheet('Year 2010-2011')
        headers = ('Invoice', 'StockCode', 'Quantity', 'InvoiceDate', 'Price')
        first.append(headers)
        first.append(('100001', 'A1', 2, datetime(2009, 12, 1), 3.0))
        second.append(headers)
        second.append(('100002', 'A1', 4, datetime(2010, 12, 1), 3.0))
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()

        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / 'fixture.zip'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                archive.writestr('online_retail_II.xlsx', buffer.getvalue())
            daily, first_day, last_day, positive_rows, excluded_rows = load_transactions(archive_path)

        self.assertEqual(first_day, date(2009, 12, 1))
        self.assertEqual(last_day, date(2010, 12, 1))
        self.assertEqual(daily[('A1', date(2009, 12, 1))], 2)
        self.assertEqual(daily[('A1', date(2010, 12, 1))], 4)
        self.assertEqual((positive_rows, excluded_rows), (2, 0))


if __name__ == '__main__':
    unittest.main()
