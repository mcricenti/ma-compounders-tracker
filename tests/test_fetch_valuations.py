"""
Runs the fetch script against made-up Yahoo data. Needs pandas, not yfinance or a
network. Skipped if pandas is missing.
"""
import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import pandas as pd
except ImportError:
    pd = None


class FakeTicker:
    """Numbers chosen so the right answer is easy to work out by hand."""
    empty_summaries = 0  # how many times Yahoo answers with an empty summary first
    changes = {}

    def __init__(self, symbol):
        self.symbol = symbol
        now = pd.Timestamp(datetime.now(timezone.utc).date())
        starts = pd.date_range(end=now.replace(day=1), periods=120, freq="MS")
        q_ends = pd.date_range(end=now - pd.Timedelta(days=30), periods=40, freq="QE")
        self.splits = pd.Series(dtype=float)
        self.info = {"currency": "USD", "financialCurrency": "USD", "enterpriseToEbitda": 99.0, "marketCap": 100_000,
                     "totalDebt": 30_000, "totalCash": 10_000, "enterpriseValue": 120_000, "ebitda": 10_000, "forwardEps": 5.0,
                     **FakeTicker.changes}
        price = pd.Series([50 + i * 50 / 119 for i in range(120)], index=starts)  # ends at 100
        if symbol.endswith("=X"):
            price[:] = 0.5
        if symbol == "3697.T":  # quoted in yen, accounts in dollars at 0.5
            self.info |= {"currency": "JPY", "marketCap": 100_000}
        self._price = price
        recent = q_ends[-6:]
        self.quarterly_income_stmt = pd.DataFrame({d: {"EBITDA": 2500.0, "Diluted EPS": 1.0} for d in recent})
        self.income_stmt = pd.DataFrame({d: {"EBITDA": 10_000.0, "Diluted EPS": 4.0} for d in q_ends[-18:-6:4]})
        self.ttm_income_stmt = pd.DataFrame({q_ends[-1]: {"EBITDA": 10_000.0, "Diluted EPS": 4.0}})
        if FakeTicker.empty_summaries:
            FakeTicker.empty_summaries -= 1
            self.info = {}
        sheet = {"Ordinary Shares Number": 1000.0, "Total Debt": 30_000.0, "Cash And Cash Equivalents": 10_000.0,
                 "Tangible Book Value": 50_000.0}
        self.quarterly_balance_sheet = pd.DataFrame({d: sheet for d in recent})
        self.balance_sheet = pd.DataFrame({d: sheet for d in q_ends[-18:-6:4]})
        self._eps = pd.DataFrame({"Reported EPS": [1.25] * 40}, index=(q_ends + pd.Timedelta(days=25)).tz_localize("America/New_York"))

    def history(self, auto_adjust, **_):
        assert auto_adjust is False, "dividend-adjusted prices distort old multiples"
        return pd.DataFrame({"Close": self._price})

    def get_earnings_dates(self, limit):
        return self._eps


@unittest.skipIf(pd is None, "pandas is not installed")
class FetchOne(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.modules["yfinance"] = types.SimpleNamespace(Ticker=FakeTicker)
        import fetch_valuations
        cls.fv = fetch_valuations
        cls.fv.time = types.SimpleNamespace(sleep=lambda _: None)

    def setUp(self):
        FakeTicker.empty_summaries, FakeTicker.changes = 0, {}

    def row(self, **company):
        return self.fv.fetch_one({"id": "x", "ticker": "AAA", "exchange": "NYSE", "industry": "Software", **company})

    def test_acquirer(self):
        r = self.row()
        self.assertEqual((r["status"], r["rangeMetric"], r["spotLabel"]), ("ok", "P/E", "EV/EBITDA"))
        self.assertEqual(r["spot"], 12.0)     # (100 x 1000 + 20,000) / 10,000, not Yahoo's 99
        self.assertEqual(r["current"], 20.0)  # 100 / (4 x 1.25), the same EPS as the history
        self.assertGreater(r["years"], 8.5)

    def test_bank(self):
        r = self.row(segment="banks", industry="Banks")
        self.assertEqual((r["rangeMetric"], r["current"]), ("P/TBV", 2.0))
        self.assertLess(r["years"], 6)

    def test_other_currency(self):
        r = self.row(ticker="3697", exchange="Tokyo Stock Exchange")
        self.assertEqual(r["currency"], "price converted from JPY to USD")
        self.assertEqual(r["spot"], 7.0)      # (100 x 0.5 x 1000 + 20,000) / 10,000
        self.assertEqual((r["rangeMetric"], r["basis"][:12]), ("EV/EBITDA", "Trailing 12-"))

    def test_empty_summary_is_asked_for_again(self):
        FakeTicker.empty_summaries = 2
        self.assertEqual(self.row()["status"], "ok")
        FakeTicker.empty_summaries = 9
        r = self.row()
        self.assertEqual((r["status"], r["percentile"]), ("error", None))

    def test_debt_that_does_not_fit(self):
        FakeTicker.changes = {"totalDebt": 90_000, "enterpriseValue": 180_000}
        r = self.row()
        self.assertEqual((r["rangeMetric"], r["spotLabel"]), ("P/E", "P/E"))

    def test_calendar_eps_far_above_everything_else(self):
        FakeTicker.changes = {"forwardEps": 3.0}
        self.assertIn("as announced", self.row()["basis"])  # 5 is within 1.4 x reported 4
        self.assertNotIn("as announced", self.fv.p_e(*self.inputs(1.6))["basis"])

    def inputs(self, eps):
        t = FakeTicker("AAA")
        t._eps["Reported EPS"] = eps
        return t, self.fv.load_inputs(t)

    def test_hold(self):
        keep = self.fv.holds
        self.addCleanup(setattr, self.fv, "holds", keep)
        self.fv.holds = lambda: {"x": {"why": "Spin-off.", "until": "2999-01-01"}}
        self.assertEqual((self.row()["status"], self.row()["why"]), ("on_hold", "Spin-off."))
        self.fv.holds = lambda: {"x": {"why": "Spin-off.", "until": "2020-01-01"}}
        self.assertEqual(self.row()["status"], "ok")

    def test_delisted_is_skipped(self):
        self.assertEqual(self.row(listing={"tradable": False})["status"], "not_traded")

    def test_failed_fetch_keeps_last_good_row(self):
        good = {"id": "x", "method": self.fv.METHOD, "percentile": 40}
        bad = {"id": "x", "status": "error", "percentile": None}
        self.assertEqual(self.fv.merge([bad], {"x": good})["x"], good)
        self.assertEqual(self.fv.merge([bad], {"x": {**good, "method": 1}})["x"], bad)


if __name__ == "__main__":
    unittest.main()
