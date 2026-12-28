"""
Valuation arithmetic with no third-party packages, so it can be tested anywhere.

Series are lists of (date, value) tuples sorted by date. The one rule behind this
file: today's multiple is always the last point of the same series that makes up
the history. Same earnings definition, same share count basis, same currency.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from datetime import date

# A multiple above this says earnings are close to zero, not that a share is dear.
MAX_MEANINGFUL = {"P/E": 100.0, "EV/EBITDA": 100.0, "P/TBV": 25.0}
MIN_POINTS = 12  # months needed before a range means anything
MAX_LEFT_OUT = 0.25  # share of months without a meaningful multiple before the range misleads
SHORT_HISTORY_YEARS = 5.0  # below this the page says "short history"

Series = list[tuple[date, float]]


def clean(points) -> Series:
    """Sort by date, drop blanks, keep the last value given for a date."""
    out = {}
    for d, v in points:
        if v is not None and math.isfinite(float(v)):
            out[d] = float(v)
    return sorted(out.items())


def as_of(series: Series, when: date) -> float | None:
    """Latest value on or before a date."""
    i = bisect_right([d for d, _ in series], when)
    return series[i - 1][1] if i else None


def period_months(earlier: date, later: date) -> int | None:
    """3 for quarterly reports, 6 for half-yearly, 12 for yearly, else None."""
    days = (later - earlier).days
    if 45 <= days <= 135:
        return 3
    if 145 <= days <= 220:
        return 6
    if 330 <= days <= 400:
        return 12
    return None


def trailing_12m(flows: Series) -> Series:
    """
    Turn per-period figures into trailing twelve months.

    Works for quarterly and half-yearly reporters. Adding "the last four reports"
    would count two years of earnings for a company that reports twice a year. A gap
    that breaks the company's usual rhythm is a missing report, so nothing is
    added up across it.
    """
    flows = clean(flows)
    if len(flows) < 2:
        return []
    months = [None] + [period_months(flows[i - 1][0], flows[i][0]) for i in range(1, len(flows))]
    known = [m for m in months if m]
    if not known:
        return []
    usual = max(set(known), key=known.count)
    if usual == 12:  # half-year reports with one missing in between look yearly
        return []
    months = [usual] + [m if m == usual else None for m in months[1:]]
    out = []
    for i in range(len(flows)):
        covered, total, j = 0, 0.0, i
        while j >= 0 and covered < 12:
            covered += usual
            total += flows[j][1]
            if months[j] is None:  # nothing before this report is adjacent to it
                break
            j -= 1
        if covered == 12:
            out.append((flows[i][0], total))
    return out


def far(a: float, b: float, limit: float) -> bool:
    return a <= 0 or b <= 0 or max(a / b, b / a) > limit


def join_trailing(yearly: Series, rolled: Series, latest: Series, reference: float | None = None) -> Series:
    """
    Full years, trailing sums of the interim reports, and the data provider's own
    latest trailing figure, as one series on one basis.

    Some interim reports leave out part of what the yearly accounts include. Then
    the sums do not match the yearly level and are not used. The latest figure is
    dropped if it is far from the last full year and `reference` (a second
    current figure) sides with the full year.
    """
    yearly, rolled, latest = clean(yearly), clean(rolled), clean(latest)
    if yearly and latest and reference and far(latest[-1][1], yearly[-1][1], 1.5) and reference > 0:
        last, year = latest[-1][1], yearly[-1][1]
        if year > 0 and (last <= 0 or abs(math.log(reference / year)) < abs(math.log(reference / last))):
            latest = []
    level = clean([*yearly, *latest])
    for d, v in rolled:
        near = min(level, key=lambda p: abs((p[0] - d).days), default=None)
        if near is None:
            continue
        gap = abs((near[0] - d).days)
        if (gap <= 5 and abs(v - near[1]) > 0.1 * abs(near[1])) or (gap <= 300 and v > 0 and near[1] > 0 and far(v, near[1], 1.5)):
            rolled = []
            break
    return clean([*rolled, *level])


def recent_splits(per_period: Series, splits: Series, reference: float | None) -> tuple[Series, list[str]]:
    """
    Splits inside the last year of reports. Fast growth can hide the jump that
    align_splits looks for, so use trailing EPS on today's share basis as the
    judge: correct the older reports only if that brings the sum closer to it.
    """
    out, fixed = clean(per_period), []
    for when, ratio in sorted(clean(splits), reverse=True):
        total = trailing_12m(out)
        if not total or not reference or reference <= 0 or total[-1][1] <= 0 or ratio <= 0:
            break
        if not (out[-1][0] - when).days < 300 or 0.8 < ratio < 1.25:
            continue
        halved = [(d, v / ratio if d < when else v) for d, v in out]
        after = trailing_12m(halved)[-1][1]
        if after > 0 and abs(math.log(after / reference)) < abs(math.log(total[-1][1] / reference)):
            out = halved
            fixed.append(when.isoformat())
    return out, fixed


def align_splits(series: Series, splits: Series, kind: str) -> tuple[Series, list[str]]:
    """
    Put per-share figures ("per_share") or share counts ("shares") on today's basis.

    Prices are already adjusted for splits. Other series sometimes are and
    sometimes are not, so this looks at the jump across each split and corrects
    only when an uncorrected split explains it better than ordinary growth.
    Returns the series and the dates of the splits it corrected.
    """
    out = clean(series)
    fixed = []
    for when, ratio in sorted(clean(splits), reverse=True):
        if ratio <= 0 or 0.8 < ratio < 1.25:
            continue
        before = [v for d, v in out if d < when and v > 0][-4:]
        after = [v for d, v in out if d >= when and v > 0][:4]
        if not before or not after:
            continue
        jump = math.log((sum(after) / len(after)) / (sum(before) / len(before)))
        expected = math.log(ratio) if kind == "shares" else -math.log(ratio)
        if abs(jump - expected) < abs(jump):
            factor = ratio if kind == "shares" else 1 / ratio
            out = [(d, v * factor if d < when else v) for d, v in out]
            fixed.append(when.isoformat())
    return out, fixed


def price_break(prices: Series) -> bool:
    """
    True if the latest monthly close is wildly out of line with the one before.
    That is usually a share split or consolidation that is only half applied.
    """
    return len(prices) > 1 and far(prices[-1][1], prices[-2][1], 2.5)


def convert(series: Series, rates: Series) -> Series:
    """Multiply by the exchange rate on (or last before) each date."""
    rates = clean(rates)
    out = []
    for d, v in clean(series):
        rate = as_of(rates, d)
        if rate:
            out.append((d, v * rate))
    return out


def pence_factor(eps_ttm: float | None, eps_reference: float | None) -> float | None:
    """
    UK earnings arrive in pence or in pounds. Compare with the income statement,
    which is in pounds: 0.01 if pence, 1 if pounds, None if it is neither.
    """
    if not eps_ttm or not eps_reference or eps_ttm <= 0 or eps_reference <= 0:
        return None
    ratio = eps_ttm / eps_reference
    if 0.1 <= ratio <= 10:
        return 1.0
    if 10 < ratio <= 1000:
        return 0.01
    return None


def ratio_series(prices: Series, denominator: Series, max_age_days: int = 550) -> Series:
    """price / latest known per-share figure. Zero or negative figures give None."""
    out = []
    denominator = clean(denominator)
    dates = [d for d, _ in denominator]
    for d, price in clean(prices):
        i = bisect_right(dates, d)
        if not i or (d - dates[i - 1]).days > max_age_days:
            continue
        base = denominator[i - 1][1]
        out.append((d, price / base if base > 0 and price > 0 else None))
    return out


def ev_ebitda_series(prices: Series, shares: Series, net_debt: Series, ebitda_ttm: Series,
                     max_age_days: int = 550) -> Series:
    """(price x shares + net debt) / trailing EBITDA, all in one currency."""
    shares, net_debt, ebitda_ttm = clean(shares), clean(net_debt), clean(ebitda_ttm)
    ebitda_dates = [d for d, _ in ebitda_ttm]
    out = []
    for d, price in clean(prices):
        i = bisect_right(ebitda_dates, d)
        count, debt = as_of(shares, d), as_of(net_debt, d)
        if not i or count is None or debt is None or (d - ebitda_dates[i - 1]).days > max_age_days:
            continue
        ebitda = ebitda_ttm[i - 1][1]
        ev = price * count + debt
        out.append((d, ev / ebitda if ebitda > 0 and ev > 0 else None))
    return out


def per_share(totals: Series, shares: Series) -> Series:
    """Divide each balance-sheet total by the share count of the same date."""
    by_date = dict(clean(shares))
    return [(d, v / by_date[d]) for d, v in clean(totals) if by_date.get(d, 0) > 0]


def summarise(series, metric: str) -> dict:
    """
    Where today's multiple sits in its own range (0 = lowest, 100 = highest).

    `series` comes from one of the functions above, so its last point is today.
    Months without meaningful earnings are left out of the range. If today itself
    is not meaningful there is no percentage at all.
    """
    cap = MAX_MEANINGFUL[metric]
    good = [(d, v) for d, v in series if v is not None and 0 < v <= cap]
    out = {"metric": metric, "current": None, "low": None, "high": None, "median": None,
           "percentile": None, "years": None, "n": len(good), "status": "no_data", "why": None}
    if not series:
        out["why"] = f"No {metric} history available."
        return out
    last = series[-1][1]
    if last is None or not 0 < last <= cap:
        out["status"] = "not_meaningful"
        out["why"] = f"{metric} is not meaningful right now: the earnings or book value behind it is negative or close to zero."
        return out
    out["current"] = round(last, 2)
    out["years"] = round(len({(d.year, d.month) for d, _ in good}) / 12, 1)  # gaps do not count
    if len(good) < MIN_POINTS:
        out["status"] = "current_only"
        out["why"] = f"Only {len(good)} months of history, too few for a range."
        return out
    if 1 - len(good) / len(series) > MAX_LEFT_OUT:
        out["status"] = "not_meaningful"
        out["why"] = f"{metric} was not meaningful in {len(series) - len(good)} of {len(series)} months, so a range would mislead."
        return out
    values = sorted(v for _, v in good)
    low, high = values[0], values[-1]
    mid = len(values) // 2
    median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
    out.update(
        low=round(low, 2), high=round(high, 2), median=round(median, 2), status="ok",
        percentile=round((last - low) / (high - low) * 100, 1) if high > low else 50.0,
    )
    return out


def pick(candidates: list[dict], prefer_longer: bool = True) -> dict:
    """
    Choose the range to show. The first candidate is the preferred metric. With
    prefer_longer, a later one replaces it if the preferred history is short and
    the other is longer. Everything in the result comes from that one candidate.
    """
    ranged = [c for c in candidates if c["percentile"] is not None]
    if not ranged:
        return next((c for c in candidates if c["current"] is not None), candidates[0])
    best = ranged[0]
    if prefer_longer and best["years"] < SHORT_HISTORY_YEARS:
        best = max(ranged, key=lambda c: c["years"])
    return best
