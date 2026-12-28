"""Checks the stored valuations: no percentage unless it follows the like-for-like rules."""
import json
import unittest
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"


class StoredValuations(unittest.TestCase):
    def test_every_percentage_adds_up(self):
        rows = json.loads((DATA / "valuations.json").read_text(encoding="utf-8"))["valuations"]
        for cid, r in rows.items():
            with self.subTest(company=cid):
                if r.get("percentile") is None:
                    self.assertTrue(r.get("why"), "say why there is no percentage")
                    continue
                self.assertEqual(r.get("method"), 2)
                self.assertTrue(r["low"] <= r["current"] <= r["high"])
                self.assertIsNotNone(r["years"])
                if r["high"] > r["low"]:
                    expected = (r["current"] - r["low"]) / (r["high"] - r["low"]) * 100
                    self.assertAlmostEqual(r["percentile"], expected, delta=1.5)


if __name__ == "__main__":
    unittest.main()
