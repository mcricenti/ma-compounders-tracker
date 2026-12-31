# M&A Compounders Tracker

A lightweight website to **screen, rank, and track** serial acquirers / M&A compounders that can be traded on Interactive Brokers.

## What it includes

1. **What we look for** — screening pillars for roll-ups and decentralized serial acquirers (deal machine, multiple arbitrage, 1+1>2, runway, capital allocation, incentives, cash quality).
2. **Rankings** — ordered by weighted score, banks and emerging names included, plus **your own rank** (drag rows or edit rank #). Only the companies you move are saved in your browser, marked "yours", so changes to the data still show up.
3. **Country tabs** — companies grouped by **industry** within each country.
4. **Company detail** — thesis, pillar scores, sources, and a development log you can append over time.

Data lives in `data/companies.json` and `data/framework.json` (no PDFs).

## Sources informing the first ranking

- Books / papers in the Drive *M&A Compounders* folder (Thorndike, Nyland, Mauboussin, Demesne, Serial Acquirers special report, etc.)
- Investor letters and interview notes (CSU orbit, Lifco, etc.)
- Public X discourse (Quartr 75+ list, AcquirerHQ, PrivatEquityGuy, ValueByMarkus, Compounding Quality, Dutch Investors, and others)

This is **not investment advice**. Scores are a starting point for research.

## Run locally

Serve the folder over HTTP (ES modules need a server):

```bash
# Python
python -m http.server 8080

# or Node
npx --yes serve .
```

Open `http://localhost:8080`.

## Edit companies

Add or update names in `data/companies.json`:

- `ticker` / `ibkr` / `exchange` / `country` / `industry`
- `scores` (1–10 per pillar in `framework.json`)
- `rank` (default order; written by `scripts/check_data.py`, don't edit it by hand)
- `handRank` (the older hand-typed order, optional)
- `listing` (optional: `status`, `tradable`, `note`, `source`) for takeovers and delistings
- `ceo`, `added` (optional)
- `segment: "banks"` + `bank` object (banks only)
- `segment: "emerging"` + `emerging` object (emerging acquirers only)
- `thesis`, `sources`, `developments` (each with `date`, `note` and, for new entries, a `source` link)

Then run the check, which also puts `rank` back in step with the scores (no packages needed):

```bash
python scripts/check_data.py --write-ranks
```

Refresh the site. Your own ranks and developments stay in the browser until reset.

### Score order or hand order

`ranking.basis` in `data/framework.json` decides the default order: `"score"` (now) or `"hand"` for the older hand-typed order. Run the command above after changing it.

Tests: `python -m unittest discover tests` and `node --test`.

## Deploy (GitHub Pages)

1. Push this repo to GitHub.
2. Settings → Pages → Deploy from branch `main` / root (or `/docs` if you prefer).
3. Site will be available at `https://<user>.github.io/<repo>/`.

## Top of the ranking by score (2026-12-28)

| Rank | Company | Ticker | Why (short) |
|---:|---|---|---|
| 1 | Constellation Software | CSU | Elite VMS deal machine + capital hurdles |
| 2 | Amphenol | APH | Decentralized interconnect acquirer, Norwitt since 2009 |
| 3 | Lifco | LIFCO.B | Swedish autonomy model reference |
| 4 | First Citizens BancShares | FCNCA | Buys failed banks at a discount, then buys back shares |
| 5 | Waste Connections | WCN | Founder-led waste roll-up in exclusive markets |
| 6 | HEICO | HEI | Niche aero serial acquirer, long compounding |
| 7 | Danaher | DHR | DBS / platform M&A, 1+1>2 operating system |
| 8 | Home BancShares | HOMB | Buys banks only when quickly accretive, ~40% efficiency ratio |
| 9 | FirstService | FSV | Hennick partnership model in property services |
| 10 | Addtech | ADDT.B | Niche technical trading companies, autonomy culture |

## Valuation %

Each company shows where its market multiple sits in its own history:

- **0%** = the lowest in the range (cheaper)
- **100%** = the highest in the range (richer)

Market multiple by type:

- Most serial acquirers / industrials / software → **EV/EBITDA**, or **P/E** when its history is longer
- Banks → **P/TBV**, or P/E if there is no tangible book history

Rules the script follows, so that like is compared with like:

- Today's multiple is the last point of the same series that makes up the history: same EPS definition, share count basis and currency.
- Splits are corrected on both sides, and prices are not adjusted for dividends.
- The page shows how many years of months with a usable multiple the range holds. Yahoo has about four years for EV/EBITDA and P/TBV.
- If earnings are negative or close to zero (a multiple above 100), there is no percentage. The same goes when over a quarter of the past months were like that.
- Figures from Yahoo that do not agree with each other (interim against yearly accounts, announced against reported EPS, debt) are left out. If nothing sound remains, the company stays blank with the reason.
- `data/valuation-holds.json` keeps a company blank until a date, for example after a spin-off or during a rights issue.

Refresh data with:

```bash
python scripts/fetch_valuations.py
```

Writes `data/valuations.json` (Yahoo Finance via `yfinance`). It leaves the file alone if fewer than half the companies come back.

The ranges from the 2026-11-12 run did not follow these rules. They were replaced on 2026-12-28.

Tests: `python -m unittest discover tests` (the fetch tests are skipped without `pandas`).

## Changelog

- **2026-12-31** — Lowered three scores by one. Judges Scientific: 1+1>2 from 8 to 7 (return on total invested capital fell from 22.7% in 2023 to 12.9% at June 2026). Kelly Partners: incentives from 9 to 8 (it depends heavily on its founder, whose company holds about 28%, not half) and multiple arbitrage from 9 to 8 (no company document confirms the 4-5x purchase price). Ranks follow the new scores.
- **2026-12-31** — Updated the Judges Scientific and Kelly Partners entries from company reports, exchange announcements, the SEC filing and news reports, with dated source links. Kelly Partners is marked as moving from the ASX to Nasdaq. Scores and ranks are unchanged.
- **2026-12-31** — Lowered two Fagron scores by one: 1+1>2 from 8 to 7 (North America's margin fell 2.5 points in the first half of 2026, with almost no organic growth) and cash quality from 7 to 6 (free cash flow fell 9.4% in the same half, while net debt rose from 1.2 to 2.1 times adjusted EBITDA). Ranks follow the new score.
- **2026-12-31** — Updated the Fagron and Lifco entries from company reports, press releases and FDA letters, with dated source links. Scores and ranks are unchanged.
- **2026-12-28** — Valuation % refreshed for 131 of 141 companies. The fetch script now waits when Yahoo sends an empty company summary, catches recent splits and half-year figures it used to miss, and leaves companies blank when Yahoo's figures do not agree.
- **2026-12-28** — Score and rank now agree: the default order is the weighted score across all segments, and the older hand-typed order is kept in `handRank`. The browser saves only the ranks you set yourself. Corrected or updated 17 companies with dated source links, and added `listing` for takeovers and delistings. New `scripts/check_data.py` and tests.
- **2026-11-12** — Added valuation % of ~10y range (0=cheap, 100=rich) using market-driven multiples (EV/EBITDA / P/TBV), with refresh script `scripts/fetch_valuations.py`.
- **2026-11-12** — New **Emerging** segment: 50 smaller or newer acquirers across 15 countries in their own tab (group by country, industry or score), with `emergingLens` in `framework.json`. Each has `segment: "emerging"` and an `emerging` object (`sector`, `size`, `prove`).
- **2026-11-12** — New **Banks** segment: 14 bank consolidators (12 US, BAWAG, OTP) in their own tab with a bank-specific lens (`bankLens` in `framework.json`). Each bank has `segment: "banks"` and a `bank` object (`status`, `assets`, `record`, `proof`); status is Proven / Steady / Digesting depending on whether returns improved after its deals. Rankings gained a segment filter.
- **2026-11-11** — Added 38 established acquirers screened for proven CEOs and remaining runway (US, Canada, Sweden, Ireland, Denmark, Switzerland, Netherlands, UK, Australia, Japan). New optional fields in `companies.json`: `ceo` (shown in the detail view, searchable) and `added` (most recent batch gets a "New" badge).
