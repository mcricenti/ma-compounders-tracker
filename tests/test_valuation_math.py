"""Run with: python -m unittest discover tests   (no packages needed)"""
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import valuation_math as vm  # noqa: E402


def quarters(start_year, values):
    """Quarter-end figures: Mar, Jun, Sep, Dec."""
    ends = [(3, 31), (6, 30), (9, 30), (12, 31)]
    return [(date(start_year + i // 4, *ends[i % 4]), v) for i, v in enumerate(values)]


def months(start_year, values):
    out = []
    for i, v in enumerate(values):
        y, m = start_year + i // 12, i % 12
        nxt = date(y + (m == 11), (m + 1) % 12 + 1, 1)
        out.append((nxt - timedelta(days=1), v))
    return out


class TrailingTwelveMonths(unittest.TestCase):
    def test_quarterly_adds_four(self):
        self.assertEqual(vm.trailing_12m(quarters(2024, [1, 2, 3, 4, 5])),
                         [(date(2024, 12, 31), 10), (date(2025, 3, 31), 14)])

    def test_half_yearly_adds_two_not_four(self):
        half = [(date(2024, 6, 30), 10), (date(2024, 12, 31), 12), (date(2025, 6, 30), 11), (date(2025, 12, 31), 15)]
        self.assertEqual([v for _, v in vm.trailing_12m(half)], [22, 23, 26])

    def test_missing_quarter_is_not_bridged(self):
        q = quarters(2024, [1, 1, 1, 1, 1, 1])
        del q[1]
        self.assertEqual([d for d, _ in vm.trailing_12m(q)], [date(2025, 6, 30)])


class LikeForLike(unittest.TestCase):
    def test_today_uses_the_same_eps_as_the_history(self):
        """Adjusted EPS of 12.70 at $277 is 21.8x. Reported EPS would have shown about 42x."""
        prices = months(2025, [330 - i for i in range(23)] + [277])
        eps = quarters(2024, [3.0] * 8 + [3.0, 3.1, 3.2, 3.4])
        r = vm.summarise(vm.ratio_series(prices, vm.trailing_12m(eps)), "P/E")
        self.assertEqual(r["current"], 21.81)
        self.assertLess(r["percentile"], 100)

    def test_bank_that_issued_shares(self):
        """Book and share count come from one balance sheet, so new shares don't inflate P/TBV."""
        book = [(date(2025, 12, 31), 1000.0), (date(2026, 9, 30), 2000.0)]
        shares = [(date(2025, 12, 31), 20.0), (date(2026, 9, 30), 32.0)]
        series = vm.ratio_series([(date(2026, 11, 12), 174.0)], vm.per_share(book, shares))
        self.assertAlmostEqual(series[-1][1], 174 / 62.5)

    def test_percentage_and_multiple_come_from_one_metric(self):
        """A P/E is never placed on an EV/EBITDA range."""
        ev = vm.summarise(months(2023, [3 + i / 50 for i in range(47)] + [None]), "EV/EBITDA")
        pe = vm.summarise(months(2023, [20.0] * 47 + [155.8]), "P/E")
        chosen = vm.pick([ev, pe])
        self.assertIsNone(chosen["percentile"])
        self.assertEqual((ev["status"], pe["status"]), ("not_meaningful", "not_meaningful"))

    def test_ev_ebitda(self):
        d = date(2026, 6, 30)
        s = vm.ev_ebitda_series([(date(2026, 7, 31), 10.0)], [(d, 100.0)], [(d, 500.0)], [(d, 150.0)])
        self.assertEqual(s[0][1], 10.0)


class Splits(unittest.TestCase):
    split = [(date(2025, 6, 12), 2.0)]

    def test_unadjusted_eps_is_halved_before_the_split(self):
        eps, fixed = vm.align_splits(quarters(2024, [1.0, 1.0, 1.0, 1.0, 1.0, .55, .55, .6]), self.split, "per_share")
        self.assertEqual([v for _, v in eps][:5], [.5] * 5)
        self.assertEqual(fixed, ["2025-06-12"])

    def test_adjusted_eps_is_left_alone(self):
        q = quarters(2024, [.5, .5, .5, .5, .52, .55, .55, .6])
        self.assertEqual(vm.align_splits(q, self.split, "per_share"), (q, []))

    def test_share_count(self):
        counts, _ = vm.align_splits(quarters(2024, [100, 100, 101, 101, 101, 202, 203]), self.split, "shares")
        self.assertEqual([v for _, v in counts][:2], [200, 200])


class Currency(unittest.TestCase):
    def test_price_is_converted_at_each_date(self):
        fx = [(date(2025, 1, 31), .70), (date(2025, 2, 28), .75)]
        self.assertEqual(vm.convert([(date(2025, 1, 31), 100), (date(2025, 3, 5), 100)], fx),
                         [(date(2025, 1, 31), 70), (date(2025, 3, 5), 75)])

    def test_pence_or_pounds(self):
        self.assertEqual(vm.pence_factor(141.4, 1.20), .01)
        self.assertEqual(vm.pence_factor(1.41, 1.20), 1.0)
        self.assertIsNone(vm.pence_factor(1.41, None))


class Trailing(unittest.TestCase):
    def test_half_years_a_year_apart_are_not_full_years(self):
        self.assertEqual(vm.trailing_12m([(date(2025, 6, 30), 109.0), (date(2026, 6, 30), 124.0)]), [])

    def test_interim_reports_on_another_basis_are_dropped(self):
        yearly = [(date(2024, 12, 31), 926.0), (date(2025, 12, 31), 987.0)]
        rolled, latest = [(date(2026, 9, 30), 652.0)], [(date(2026, 9, 30), 943.0)]
        self.assertEqual(vm.join_trailing(yearly, rolled, latest), yearly + latest)
        self.assertEqual(vm.join_trailing(yearly, [(date(2026, 9, 30), 950.0)], latest)[-1][1], 943.0)

    def test_latest_figure_needs_support_when_far_off(self):
        yearly, latest = [(date(2025, 12, 31), 1600.0)], [(date(2026, 9, 30), 900.0)]
        self.assertEqual(vm.join_trailing(yearly, [], latest, reference=1540.0), yearly)
        self.assertEqual(vm.join_trailing(yearly, [], latest, reference=880.0), yearly + latest)

    def test_recent_split_hidden_by_growth(self):
        eps = quarters(2025, [.63, .81, .93, .97, 1.06, 1.35, .80])
        fixed, when = vm.recent_splits(eps, [(date(2026, 8, 1), 2.0)], 2.3)
        self.assertEqual(when, ["2026-08-01"])
        self.assertAlmostEqual(vm.trailing_12m(fixed)[-1][1], .97 / 2 + 1.06 / 2 + 1.35 / 2 + .80)
        self.assertEqual(vm.recent_splits(eps, [(date(2026, 8, 1), 2.0)], 4.1)[1], [])


class Summary(unittest.TestCase):
    def test_near_zero_earnings_have_no_percentage(self):
        prices = months(2024, [100.0] * 36)
        eps = quarters(2023, [1.0] * 14 + [.01, .01])
        r = vm.summarise(vm.ratio_series(prices, [(d, v if i < 10 else .02) for i, (d, v) in enumerate(vm.trailing_12m(eps))]), "P/E")
        self.assertEqual(r["status"], "not_meaningful")
        self.assertIsNone(r["percentile"])

    def test_years_counts_months_with_a_multiple(self):
        r = vm.summarise(months(2023, [10 + i % 5 for i in range(46)]), "EV/EBITDA")
        self.assertEqual(r["years"], 3.8)
        gappy = months(2017, [10 + i % 5 for i in range(120)])
        r = vm.summarise(gappy[:12] + gappy[-15:], "P/E")
        self.assertEqual(r["years"], 2.2)

    def test_range_that_leaves_out_many_months(self):
        r = vm.summarise(months(2023, [None] * 14 + [30.0 + i for i in range(35)]), "P/E")
        self.assertEqual((r["status"], r["percentile"], r["current"]), ("not_meaningful", None, 64.0))

    def test_price_break(self):
        self.assertTrue(vm.price_break(months(2026, [12.5, 12.9, 3.84])))  # 1-for-3 consolidation half applied
        self.assertFalse(vm.price_break(months(2020, [100.0, 55.0])))

    def test_too_few_months(self):
        r = vm.summarise(months(2026, [10.0] * 6), "P/E")
        self.assertEqual((r["status"], r["percentile"], r["current"]), ("current_only", None, 10.0))

    def test_no_data(self):
        self.assertEqual(vm.summarise([], "P/E")["status"], "no_data")

    def test_longer_history_wins_only_when_preferred_is_short(self):
        short = {"metric": "EV/EBITDA", "percentile": 40, "years": 3.8, "current": 12}
        long = {"metric": "P/E", "percentile": 60, "years": 9.9, "current": 22}
        self.assertIs(vm.pick([short, long]), long)
        self.assertIs(vm.pick([{**short, "years": 6}, long])["metric"], "EV/EBITDA")
        self.assertIs(vm.pick([short, long], prefer_longer=False), short)


if __name__ == "__main__":
    unittest.main()
