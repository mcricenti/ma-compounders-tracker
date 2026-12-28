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


def _trailing(quarterly, yearly, keys: list[str], splits: vm.Series = ()) -> vm.Series:
    """Trailing twelve months from interim statements, filled in with full years."""
    frames = [f for f in (quarterly, yearly) if f is not None and not f.empty]
    parts = _statement(frames, keys)
    if not parts:
        return []
    if splits:
        parts = [vm.align_splits(p, splits, "per_share")[0] for p in parts]
    if len(parts) == 2:
        return vm.clean([*parts[1], *vm.trailing_12m(parts[0])])
    return parts[0] if frames[0] is yearly else vm.trailing_12m(parts[0])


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


def load_inputs(ticker: yf.Ticker) -> dict:
    info = ticker.info or {}
    quote = info.get("currency") or ""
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
        "q_is": ticker.quarterly_income_stmt, "a_is": ticker.income_stmt,
    }


def _unavailable(metric: str, why: str) -> dict:
    return {**vm.summarise([], metric), "why": why, "basis": None}


def ev_ebitda(x: dict) -> dict:
    if not x["count_fits"]:
        return _unavailable("EV/EBITDA", "The filed share count does not match this share class.")
    if not x["has_ev_ebitda"]:  # Yahoo leaves it out for insurers, brokers and conglomerates
        return _unavailable("EV/EBITDA", "EV/EBITDA does not apply to this company.")
    bs = [x["q_bs"], x["a_bs"]]
    debt = _merged(bs, ["Total Debt"])
    cash = dict(_merged(bs, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"]))
    net_debt = [(d, v - cash[d]) for d, v in debt if d in cash] or _merged(bs, ["Net Debt"])
    ebitda = _trailing(x["q_is"], x["a_is"], ["EBITDA", "Normalized EBITDA"])
    series = vm.ev_ebitda_series(x["prices"], x["shares"], net_debt, ebitda)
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


def p_e(ticker: yf.Ticker, x: dict) -> dict:
    """
    One EPS definition throughout. The earnings calendar (normally adjusted EPS)
    goes back ten years, so it is used where price and accounts share a currency.
    Its currency is not stated, so other names use reported EPS from the accounts.
    """
    reported = _trailing(x["q_is"], x["a_is"], ["Diluted EPS", "Basic EPS"], x["splits"])
    if MINOR_UNITS.get(x["quote"], x["quote"]) == x["accounts"]:
        cal = ticker.get_earnings_dates(limit=80)
        if cal is not None and not cal.empty and "Reported EPS" in cal.columns:
            eps, fixed = vm.align_splits(_points(cal["Reported EPS"].astype(float)), x["splits"], "per_share")
            ttm = vm.trailing_12m(eps)
            factor = 1.0
            if ttm and x["quote"] in MINOR_UNITS:
                factor = vm.pence_factor(ttm[-1][1], reported[-1][1] if reported else None)
            if ttm and factor:
                x["split_fixes"] = sorted({*x["split_fixes"], *fixed})
                series = vm.ratio_series(x["prices"], [(d, v * factor) for d, v in ttm])
                return {**vm.summarise(series, "P/E"),
                        "basis": "EPS as announced each quarter, normally adjusted, now and in the history"}
    series = vm.ratio_series(x["prices"], reported)
    return {**vm.summarise(series, "P/E"), "basis": "Reported EPS from the accounts, now and in the history"}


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
    try:
        t = yf.Ticker(sym)
        x = load_inputs(t)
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
        failed = r["status"] in ("error", "no_data")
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
