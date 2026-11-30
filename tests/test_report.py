"""Verify the generated user-facing artifact, not merely a successful process exit."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from scripts.price_report import generate


class ReportIntegration(unittest.TestCase):
    def test_artifacts_and_payment_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            rows = generate(directory)
            self.assertEqual(len(rows), 60)
            output = Path(directory)
            document = json.loads((output / "prices.json").read_text())
            self.assertEqual(document["scenarios"], rows)
            with (output / "prices.csv").open(newline="") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 60)
            self.assertIn("<table>", (output / "index.html").read_text())
            for row in rows:
                with self.subTest(row=row):
                    self.assertAlmostEqual(row["debit_rub"] + row["external_payment_rub"], row["price_rub"], places=2)
                    self.assertLessEqual(row["debit_rub"], row["balance_rub"])
                    self.assertGreater(row["price_rub"], 0)
                    self.assertGreaterEqual(row["external_payment_rub"], 0)
            standard = next(r for r in rows if r["stars"] == 300 and r["discount_percent"] == 0 and r["balance_rub"] == 0)
            discounted = next(r for r in rows if r["stars"] == 300 and r["discount_percent"] == 10 and r["balance_rub"] == 0)
            self.assertEqual(standard["price_rub"], 600)
            self.assertEqual(discounted["price_rub"], 540)
