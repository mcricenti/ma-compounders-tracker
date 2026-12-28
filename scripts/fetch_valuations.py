"""
Fetch market multiples and show where today sits in each company's own range.

Metric rules (what the market typically uses):
  - banks: P/TBV, or P/E if there is no tangible book history
  - everyone else: EV/EBITDA, or P/E when it has a longer history

Like for like: today's multiple is the last point of the same series that makes
up the history. The old version compared Yahoo's ready-made ratio (reported EPS,
last year-end book value) with a history built from different figures.

Percentile: 0 = lowest in the range, 100 = highest in the range. `years` is how
much history the range really covers. The arithmetic is in valuation_math.py.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

import valuation_math as vm

ROOT = Path(__file__).resolve().parents[1]
COMPANIES = ROOT / "data" / "companies.json"
OUT = ROOT / "data" / "valuations.json"
HOLDS = ROOT / "data" / "valuation-holds.json"  # companies to leave blank for now, with the reason

YAHOO = {
    "CSU": "CSU.TO",
    "WCN": "WCN",  # US line: same currency as its accounts
    "FSV": "FSV",
    "TFII": "TFII",
    "CIGI": "CIGI",
    "DSG": "DSGX",
    "BYD": "BYD.TO",
    "TOI": "TOI.V",
    "LMN": "LMN.V",
    "DE": "DE.V",
    "AEP": "AEP.V",
    "BRK.B": "BRK-B",
    "BG": "BG.VI",
    "OTP": "OTP.BD",
    "KRX": "KRX.IR",
    "SIKA": "SIKA.SW",
    "IMCD": "IMCD.AS",
    "DSV": "DSV.CO",
    "IP": "IP.MI",
    "MC": "MC.PA",
    "3697": "3697.T",
    "319A": "319A.T",
    "2884": "2884.T",
    "9166": "9166.T",
    "TPG": "TPG0.DE",
    "CCL.B": "CCL-B.TO",
    "NTG": "NTG.CO",
    "MBB": "MBB.DE",
    "CIE": "CIE.MC",
    "BRKN": "BRKN.SW",
    "SOL": "SOL.MI",
    "THEP": "THEP.PA",
    "SGN": "SGN.WA",
    "FAGR": "FAGR.BR",
    "CBF": "CBF.WA",
    "RELAIS": "RELAIS.HE",
    "TXT": "TXT.MI",
    "SES": "SES.MI",
    "SCHP": "SCHP.PA",
    "EQS": "EQS.PA",
    "CHG": "CHG.DE",
    "TEA": "TEA.AX",
    "CUP": "CUP.AX",
    "PFP": "PFP.AX",
    "IPG": "IPG.AX",
    "SRG": "SRG.AX",
    "KPG": "KPG.AX",
}


def _stockholm(t: str) -> str:
    t = t.replace(".B", "-B").replace(".A", "-A")
    return f"{t}.ST" if not t.endswith(".ST") else t


def yahoo_symbol(ticker: str, exchange: str = "", ibkr: str = "") -> str:
    t = (ticker or "").strip()
    if t in YAHOO:
        return YAHOO[t]
    ex = (exchange or "").upper()

    if "STOCKHOLM" in ex:
        return _stockholm(t)
    if "COPENHAGEN" in ex:
        return f"{t}.CO"
    if "HELSINKI" in ex:
        return f"{t}.HE"
    if "SWISS" in ex:
        return f"{t}.SW"
    if "AMSTERDAM" in ex:
        return f"{t}.AS"
    if "PARIS" in ex:
        return f"{t}.PA"
    if "BRUSSELS" in ex:
        return f"{t}.BR"
    if "DUBLIN" in ex:
        return f"{t}.IR"
    if "MADRID" in ex:
        return f"{t}.MC"
    if "ITALIANA" in ex or "MILAN" in ex:
        return f"{t}.MI"
    if "WARSAW" in ex:
        return f"{t}.WA"
    if "VIENNA" in ex:
        return f"{t}.VI"
    if "BUDAPEST" in ex:
        return f"{t}.BD"
    if "TOKYO" in ex:
        return f"{t}.T"
    if "XETRA" in ex or "FRANKFURT" in ex:
        return f"{t}.DE"
    if "ASX" in ex:
        return f"{t}.AX"
    if "LSE" in ex or "AIM" in ex:
        return f"{t}.L"
    if "TSXV" in ex or "VENTURE" in ex:
        return f"{t}.V"
    if "TSX" in ex:
        t2 = t.replace(".B", "-B").replace(".A", "-A")
        return f"{t2}.TO"
    if t.endswith(".B") or t.endswith(".A"):
        return _stockholm(t)
    return t


def choose_metric(company: dict) -> dict:
    segment = company.get("segment") or "acquirers"
    industry = (company.get("industry") or "").lower()
    model = (company.get("model") or "").lower()

    if segment == "banks" or industry == "banks":
        return {
            "id": "p_tbv",
            "label": "P/TBV",
            "why": "Bank consolidators are priced on tangible book value.",
        }
    if any(x in industry for x in ("software", "saas", "vms")) or "vms" in model:
        return {
            "id": "ev_ebitda",
            "label": "EV/EBITDA",
            "why": "Software serial acquirers are compared on EV/EBITDA.",
        }
    return {
        "id": "ev_ebitda",
        "label": "EV/EBITDA",
        "why": "Serial acquirers trade on EV/EBITDA vs private purchase multiples.",
    }


RETRY_WAITS = (15, 30, 45)  # seconds
MAX_DEBT_GAP = 0.15  # as a share of enterprise value
METHOD = 2  # raise this when stored percentages can no longer be compared
MINOR_UNITS = {"GBp": "GBP", "GBX": "GBP", "ILA": "ILS", "ZAc": "ZAR"}


def _day(ts) -> date:
    return pd.Timestamp(ts).date()


def _points(series) -> vm.Series:
    return vm.clean((_day(d), v) for d, v in series.dropna().items())


def _statement(frames: list, keys: list[str]) -> list[vm.Series]:
    """One series per frame, all from the same line item so definitions never mix."""
    frames = [f for f in frames if f is not None and not f.empty]
    if not frames:
        return []
    key = next((k for k in keys if all(k in f.index for f in frames)), None)
    key = key or next((k for k in keys if any(k in f.index for f in frames)), None)
    return [_points(f.loc[key].astype(float)) for f in frames if key in f.index] if key else []


def _merged(frames: list, keys: list[str]) -> vm.Series:
    """Balance-sheet item from quarterly and yearly statements together."""
    return vm.clean(p for s in reversed(_statement(frames, keys)) for p in s)


def _trailing(x: dict, keys: list[str], splits: vm.Series = (), reference: float | None = None) -> vm.Series:
    """Trailing twelve months: full years, interim reports added up, and Yahoo's latest figure."""
    frames = [f for f in (x["a_is"], x["q_is"], x["ttm_is"]) if f is not None and not f.empty]
    key = next((k for k in keys if all(k in f.index for f in frames)), None) if frames else None
    key = key or next((k for k in keys if any(k in f.index for f in frames)), None)
    if not key:
        return []
    yearly, interim, latest = (
        _points(f.loc[key].astype(float)) if f is not None and not f.empty and key in f.index else []
        for f in (x["a_is"], x["q_is"], x["ttm_is"])
    )
    if splits:
        yearly = vm.align_splits(yearly, splits, "per_share")[0]
        interim = vm.align_splits(interim, splits, "per_share")[0]
    return vm.join_trailing(yearly, vm.trailing_12m(interim), latest[-1:], reference)


def _month_end_prices(ticker: yf.Ticker) -> vm.Series:
    """
    Closing prices adjusted for splits but not for dividends. Dividend-adjusted
    prices push old multiples down. Yahoo labels a monthly bar with the first of
    the month, so move it to the day the close belongs to.
    """
    hist = ticker.history(period="10y", interval="1mo", auto_adjust=False)
    if hist is None or hist.empty:
        return []
    today = datetime.now(timezone.utc).date()
    out = []
    for ts, close in hist["Close"].dropna().items():
        first = _day(ts).replace(day=1)
        month_end = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        out.append((min(month_end, today), float(close)))
    return vm.clean(out)


def _price_in(prices: vm.Series, quote: str, target: str) -> vm.Series:
    """Prices in the currency the accounts are kept in."""
    major = MINOR_UNITS.get(quote, quote)
    if major != quote:
        prices = [(d, v / 100) for d, v in prices]
    if major == target:
        return prices
    rates = _month_end_prices(yf.Ticker(f"{major}{target}=X"))
    return vm.convert(prices, rates)


def _ready(symbol: str) -> yf.Ticker:
    """
    A ticker whose summary came through. Yahoo sometimes returns it empty when
    asked too often. Without it the currency is unknown, so wait and ask again.
    """
    for wait in (0, *RETRY_WAITS):
        if wait:
            time.sleep(wait)
        ticker = yf.Ticker(symbol)
        if (ticker.info or {}).get("currency"):
            return ticker
    raise RuntimeError("Yahoo did not send the company summary. Try again later.")


def load_inputs(ticker: yf.Ticker) -> dict:
    info = ticker.info
    quote = info["currency"]
    accounts = info.get("financialCurrency") or MINOR_UNITS.get(quote, quote)
    raw = _month_end_prices(ticker)
    splits = _points(ticker.splits) if ticker.splits is not None and len(ticker.splits) else []
    q_bs, a_bs = ticker.quarterly_balance_sheet, ticker.balance_sheet
    shares, fixed = vm.align_splits(
        _merged([q_bs, a_bs], ["Ordinary Shares Number", "Share Issued"]), splits, "shares"
    )
    # Dual share classes and depositary receipts: the filed share count may not fit this price.
    major = raw[-1][1] / (100 if quote in MINOR_UNITS else 1) if raw else 0
    cap = info.get("marketCap") or 0
    count_fits = not cap or not shares or 0.5 <= major * shares[-1][1] / cap <= 2
    return {
        "count_fits": count_fits, "has_ev_ebitda": bool(info.get("enterpriseToEbitda")),
        "quote": quote, "accounts": accounts, "splits": splits, "split_fixes": fixed,
        "prices": _price_in(raw, quote, accounts), "shares": shares, "q_bs": q_bs, "a_bs": a_bs,
        "q_is": ticker.quarterly_income_stmt, "a_is": ticker.income_stmt, "ttm_is": ticker.ttm_income_stmt,
        "info": info,
    }


def _net_debt(x: dict) -> vm.Series:
    """
    Debt less cash. Some interim balance sheets carry only part of the debt. If
    the latest figure is far from Yahoo's current one, use the yearly accounts,
    and if those are far off too, use nothing.
    """
    info = x["info"]
    now, value = (info.get("totalDebt") or 0) - (info.get("totalCash") or 0), info.get("enterpriseValue") or 0
    known = info.get("totalDebt") is not None and info.get("totalCash") is not None and value > 0
    for sheets in ([x["q_bs"], x["a_bs"]], [x["a_bs"]]):
        debt = _merged(sheets, ["Total Debt"])
        cash = dict(_merged(sheets, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"]))
        series = [(d, v - cash[d]) for d, v in debt if d in cash] or _merged(sheets, ["Net Debt"])
        if series and (not known or abs(series[-1][1] - now) <= MAX_DEBT_GAP * value):
            return series
    return []


def _unavailable(metric: str, why: str) -> dict:
    return {**vm.summarise([], metric), "why": why, "basis": None}


def ev_ebitda(x: dict) -> dict:
    if not x["count_fits"]:
        return _unavailable("EV/EBITDA", "The filed share count does not match this share class.")
    if not x["has_ev_ebitda"]:  # Yahoo leaves it out for insurers, brokers and conglomerates
        return _unavailable("EV/EBITDA", "Yahoo gives no EV/EBITDA for this company.")
    net_debt = _net_debt(x)
    if not net_debt:
        return _unavailable("EV/EBITDA", "Yahoo's debt figures for this company do not agree with each other.")
    ebitda = _trailing(x, ["EBITDA", "Normalized EBITDA"], reference=x["info"].get("ebitda"))
    series = vm.ev_ebitda_series(x["prices"], x["shares"], net_debt, ebitda)
    info, latest = x["info"].get("ebitda"), x["ttm_is"]
    if ebitda and info and latest is not None and len(latest.columns):
        behind = (max(_day(d) for d in latest.columns) - ebitda[-1][0]).days
        if behind > 150 and vm.far(ebitda[-1][1], info, 1.6):
            return _unavailable("EV/EBITDA", "Newer results are out, but Yahoo does not have their EBITDA yet.")
    return {**vm.summarise(series, "EV/EBITDA"), "basis": "Trailing 12-month EBITDA, latest net debt and share count"}


def p_tbv(x: dict) -> dict:
    if not x["count_fits"]:
        return _unavailable("P/TBV", "The filed share count does not match this share class.")
    bs = [x["q_bs"], x["a_bs"]]
    book = _merged(bs, ["Tangible Book Value"])
    if not book:
        preferred = dict(_merged(bs, ["Preferred Stock Equity", "Preferred Stock"]))
        book = [(d, v - preferred.get(d, 0.0)) for d, v in _merged(bs, ["Net Tangible Assets"])]
    series = vm.ratio_series(x["prices"], vm.per_share(book, x["shares"]))
    return {**vm.summarise(series, "P/TBV"), "basis": "Tangible book and share count from the same balance sheet"}


def _announced_eps(ticker: yf.Ticker, x: dict, reported: vm.Series) -> vm.Series:
    """
    Trailing EPS from the earnings calendar, or nothing if it cannot be trusted:
    reports missing, last year not complete, far below reported EPS, or far above
    both reported EPS and what analysts expect next year.
    """
    cal = ticker.get_earnings_dates(limit=80)
    if cal is None or cal.empty or "Reported EPS" not in cal.columns:
        return []
    check = reported[-1][1] if reported else None
    eps = _points(cal["Reported EPS"].astype(float))
    raw = vm.trailing_12m(eps)
    factor = vm.pence_factor(raw[-1][1], check) if raw and x["quote"] in MINOR_UNITS else 1.0
    if not raw or not factor:
        return []
    eps = [(d, v * factor) for d, v in eps]
    eps, late = vm.recent_splits(eps, x["splits"], check)
    seen = set(late)
    eps, fixed = vm.align_splits(eps, [s for s in x["splits"] if s[0] < eps[-1][0] - timedelta(days=300)], "per_share")
    ttm = vm.trailing_12m(eps)
    stale = (datetime.now(timezone.utc).date() - ttm[-1][0]).days > 200
    ahead = x["info"].get("forwardEps")
    if ahead and x["quote"] in MINOR_UNITS:
        ahead = None  # pence or pounds, not stated
    low = check and check > 0 and ttm[-1][1] < 0.6 * check
    high = check and ahead and ahead > 0 and ttm[-1][1] > 1.4 * max(check, ahead)
    if stale or low or high:
        return []
    x["split_fixes"] = sorted({*x["split_fixes"], *seen, *fixed})
    return ttm


def p_e(ticker: yf.Ticker, x: dict) -> dict:
    """
    One EPS definition throughout. The earnings calendar (normally adjusted EPS)
    goes back ten years, so it is used where price and accounts share a currency.
    Its currency is not stated, so other names use reported EPS from the accounts,
    and so do companies whose calendar has holes or does not fit the accounts.
    """
    reported = _trailing(x, ["Diluted EPS", "Basic EPS"], x["splits"])
    if MINOR_UNITS.get(x["quote"], x["quote"]) == x["accounts"]:
        announced = _announced_eps(ticker, x, reported)
        if announced:
            return {**vm.summarise(vm.ratio_series(x["prices"], announced), "P/E"),
                    "basis": "EPS as announced each quarter, normally adjusted, now and in the history"}
    series = vm.ratio_series(x["prices"], reported)
    return {**vm.summarise(series, "P/E"), "basis": "Reported EPS from the accounts, now and in the history"}


def holds() -> dict:
    return json.loads(HOLDS.read_text(encoding="utf-8"))["holds"] if HOLDS.exists() else {}


def fetch_one(company: dict) -> dict:
    metric = choose_metric(company)
    sym = yahoo_symbol(company.get("ticker", ""), company.get("exchange", ""), company.get("ibkr", ""))
    row = {
        "id": company["id"], "symbol": sym, "method": METHOD,
        "metric": metric["id"], "metricLabel": metric["label"], "metricWhy": metric["why"],
        "spot": None, "spotLabel": metric["label"], "asOf": datetime.now(timezone.utc).date().isoformat(),
    }
    if (company.get("listing") or {}).get("tradable") is False:
        return {**row, "status": "not_traded", "why": "No longer listed.", "percentile": None}
    hold = holds().get(company["id"])
    if hold and hold["until"] >= row["asOf"]:
        return {**row, "status": "on_hold", "why": hold["why"], "percentile": None}
    try:
        t = _ready(sym)
        x = load_inputs(t)
        if t.info.get("regularMarketTime"):  # the day of the last price, not of the run
            row["asOf"] = datetime.fromtimestamp(t.info["regularMarketTime"], timezone.utc).date().isoformat()
        if vm.price_break(x["prices"]):
            return {**row, "status": "on_hold", "percentile": None,
                    "why": "The last price does not fit the ones before it. A split or share consolidation may be only half applied."}
        main = p_tbv(x) if metric["id"] == "p_tbv" else ev_ebitda(x)
        choice = vm.pick([main, p_e(t, x)], prefer_longer=metric["id"] != "p_tbv")
        shown = main if main["current"] is not None else choice
        row.update({k: choice[k] for k in ("current", "low", "high", "median", "percentile", "years", "n", "status", "why", "basis")})
        row.update(spot=shown["current"], spotLabel=shown["metric"], rangeMetric=choice["metric"],
                   splitFixes=x["split_fixes"])
        if x["quote"] and MINOR_UNITS.get(x["quote"], x["quote"]) != x["accounts"]:
            row["currency"] = f"price converted from {x['quote']} to {x['accounts']}"
    except Exception as e:
        row.update(status="error", why=f"{type(e).__name__}: {e}", percentile=None)
    return row


def merge(new: list[dict], old: dict) -> dict:
    """If a company fails today, keep its last good row from this same method."""
    out = {}
    for r in new:
        prev = old.get(r["id"]) or {}
        failed = r["status"] in ("error", "no_data")  # a hold is a decision, not a failure
        out[r["id"]] = prev if failed and prev.get("method") == METHOD and prev.get("percentile") is not None else r
    return out


def main():
    companies = json.loads(COMPANIES.read_text(encoding="utf-8"))["companies"]
    old = json.loads(OUT.read_text(encoding="utf-8")).get("valuations", {}) if OUT.exists() else {}
    rows = []
    for i, c in enumerate(companies, 1):
        print(f"[{i}/{len(companies)}] {c['id']} ({c.get('ticker')}) …", flush=True)
        rows.append(fetch_one(c))
        time.sleep(0.25)

    got = sum(1 for r in rows if r.get("percentile") is not None)
    if got < len(rows) / 2:
        sys.exit(f"Only {got}/{len(rows)} companies came back, so {OUT.name} was left as it was. Try again later.")
    payload = {
        "updated": datetime.now(timezone.utc).date().isoformat(),
        "method": METHOD,
        "notes": (
            "Valuation % is where today's multiple sits in its own range (0% = lowest, 100% = highest). "
            "Today and the history use the same earnings definition, share count basis and currency. "
            "`years` is how much history the range covers, often under five for EV/EBITDA and P/TBV."
        ),
        "valuations": merge(rows, old),
    }
    OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT}: {got}/{len(rows)} with a percentage")
    for r in rows:
        if r.get("percentile") is None:
            print(f"  no percentage: {r['id']:8} {r['status']}: {r.get('why')}")


if __name__ == "__main__":
    main()
