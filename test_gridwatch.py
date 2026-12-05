import copy
import json
import sqlite3
import unittest
from pathlib import Path
import gridwatch as g

class GridWatchTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = json.loads((Path(__file__).parent / "data" / "worldbank-india.json").read_text())

    def test_real_baseline(self):
        rows, missing = g.validate_snapshot(self.snapshot)
        self.assertEqual(len(rows), 24)
        self.assertEqual(rows[0], (2000, 60.3, 49.2, 89.4, 40.2))
        self.assertEqual(rows[-1], (2023, 99.5, 99.2, 100, 0.8))
        self.assertEqual(sum(missing.values()), 0)

    def test_null_gap_not_imputed(self):
        self.snapshot["series"]["EG.ELC.ACCS.RU.ZS"]["values"]["2010"] = None
        rows, missing = g.validate_snapshot(self.snapshot)
        self.assertEqual(rows[10], (2010, 76.3, None, 94, None))
        self.assertEqual(missing["rural"], 1)
        self.assertIn("2010,76.3,,94,", g.csv_report(rows))
        self.assertIn("Not reported", g.render(rows, self.snapshot, missing))

    def test_reject_bad_measurements(self):
        for bad in ("88", True, -0.2, 101, float("nan"), float("inf")):
            with self.subTest(bad=bad):
                snapshot = copy.deepcopy(self.snapshot)
                snapshot["series"]["EG.ELC.ACCS.RU.ZS"]["values"]["2023"] = bad
                with self.assertRaisesRegex(ValueError, "invalid percent"):
                    g.validate_snapshot(snapshot)

    def test_reject_incomplete_snapshot(self):
        del self.snapshot["series"]["EG.ELC.ACCS.ZS"]["values"]["2000"]
        with self.assertRaisesRegex(ValueError, "year coverage"):
            g.validate_snapshot(self.snapshot)

    def test_sqlite_idempotent_and_rollback(self):
        rows, _ = g.validate_snapshot(self.snapshot)
        with sqlite3.connect(":memory:") as db:
            expected = g.store_rows(db, rows)
            self.assertEqual(g.store_rows(db, rows), expected)
            with self.assertRaises(sqlite3.IntegrityError):
                g.store_rows(db, [(2000, 102, 0, 0, 0)])
            self.assertEqual(db.execute("SELECT * FROM electricity ORDER BY year").fetchall(), expected)

    def test_api_validation(self):
        code = "EG.ELC.ACCS.ZS"
        metadata = {"pages": 1, "sourceid": "2", "total": 1, "lastupdated": "2026-11-11"}
        row = {"countryiso3code": "IND", "indicator": {"id": code}, "date": "2023", "value": 99.5}
        self.assertEqual(g.normalize_payload(code, [metadata, [row]])["values"], {"2023": 99.5})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            g.normalize_payload(code, [{**metadata, "total": 2}, [row, row]])
        with self.assertRaisesRegex(ValueError, "series or country"):
            g.normalize_payload(code, [metadata, [{**row, "countryiso3code": "USA"}]])
        with self.assertRaisesRegex(ValueError, "single WDI page"):
            g.normalize_payload(code, [{**metadata, "pages": 2}, [row]])

    def test_report_and_csv(self):
        rows, missing = g.validate_snapshot(self.snapshot)
        html = g.render(rows, self.snapshot, missing)
        self.assertIn("0.8 pp", html)
        self.assertIn("40.2 pp", html)
        self.assertIn("electricity.csv", html)
        self.assertIn("<svg", html)
        self.assertEqual(g.csv_report(rows).splitlines()[0], ",".join(g.FIELDS))

if __name__ == "__main__":
    unittest.main()
