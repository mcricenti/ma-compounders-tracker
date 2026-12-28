"""Run with: python -m unittest discover tests   (no packages needed)"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_data as cd  # noqa: E402

FRAMEWORK = json.loads((ROOT / "data" / "framework.json").read_text(encoding="utf-8"))
COMPANIES = json.loads((ROOT / "data" / "companies.json").read_text(encoding="utf-8"))["companies"]


class CompanyData(unittest.TestCase):
    def setUp(self):
        self.companies = copy.deepcopy(COMPANIES)
        self.framework = copy.deepcopy(FRAMEWORK)

    def test_the_real_file_is_clean(self):
        self.assertEqual(cd.problems(self.companies, self.framework), [])

    def test_a_score_change_puts_rank_out_of_step(self):
        self.companies[0]["scores"] = {k: 1 for k in self.companies[0]["scores"]}
        self.assertIn("out of step", cd.problems(self.companies, self.framework)[0])

    def test_switching_to_the_hand_order(self):
        self.framework["ranking"]["basis"] = "hand"
        order = cd.ranked(self.companies, self.framework)
        self.assertEqual(order, {c["id"]: c["handRank"] for c in self.companies})

    def test_bad_entries_are_named(self):
        self.companies[3]["developments"].append({"date": "2026", "note": "x", "source": "www.example.com"})
        self.companies[4]["scores"]["runway"] = 11
        self.companies[5]["ticker"] = ""
        self.assertEqual(len(cd.problems(self.companies, self.framework)), 3)


if __name__ == "__main__":
    unittest.main()
