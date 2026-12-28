"""
Check data/companies.json, and keep `rank` in step with the scores.

  python scripts/check_data.py                 check only
  python scripts/check_data.py --write-ranks   rewrite `rank`, then check

`rank` follows `ranking.basis` in data/framework.json: "score" (the default) or
"hand" (the older hand-typed order in `handRank`). The page works its order out
by itself; `rank` in the file is there for other tools that read this list.
No packages needed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
REQUIRED = ("id", "name", "ticker", "exchange", "ibkr", "country", "industry", "model", "thesis")
SEGMENTS = {None: None, "banks": "bank", "emerging": "emerging"}


def weighted(scores: dict, pillars: list[dict]) -> float:
    """Same rounding as weightedScore in app.js (halves round up)."""
    total = sum(p["weight"] for p in pillars)
    points = sum(scores[p["id"]] * p["weight"] for p in pillars)
    return int(points / (total * 10) * 1000 + 0.5) / 10


def ranked(companies: list[dict], framework: dict) -> dict[str, int]:
    basis = framework.get("ranking", {}).get("basis", "score")
    hand = lambda c: (c.get("handRank", 10**6), c["name"])  # noqa: E731
    key = hand if basis == "hand" else lambda c: (-weighted(c["scores"], framework["pillars"]), *hand(c))
    return {c["id"]: i for i, c in enumerate(sorted(companies, key=key), 1)}


def problems(companies: list[dict], framework: dict) -> list[str]:
    out = []
    pillars = {p["id"] for p in framework["pillars"]}
    if framework.get("ranking", {}).get("basis") not in ("score", "hand"):
        out.append('framework.json: ranking.basis must be "score" or "hand"')
    for field in ("id", "name"):
        seen = [c.get(field) for c in companies]
        out += [f"{x}: {field} is used twice" for x in sorted({x for x in seen if seen.count(x) > 1})]
    listings = [(c.get("ticker"), c.get("exchange")) for c in companies]
    out += [f"{x[0]} on {x[1]}: listed twice" for x in sorted({x for x in listings if listings.count(x) > 1})]
    for c in companies:
        cid = c.get("id", "?")
        out += [f"{cid}: {f} is missing" for f in REQUIRED if not str(c.get(f) or "").strip()]
        scores = c.get("scores") or {}
        if set(scores) != pillars:
            out.append(f"{cid}: scores must cover exactly the {len(pillars)} pillars")
        elif any(not isinstance(v, int) or not 1 <= v <= 10 for v in scores.values()):
            out.append(f"{cid}: every score must be a whole number from 1 to 10")
        if c.get("segment") not in SEGMENTS:
            out.append(f"{cid}: unknown segment {c.get('segment')!r}")
        elif SEGMENTS[c.get("segment")] and not c.get(SEGMENTS[c.get("segment")]):
            out.append(f"{cid}: segment details are missing")
        listing = c.get("listing")
        if listing and not (listing.get("status") and listing.get("note") and isinstance(listing.get("tradable"), bool)):
            out.append(f"{cid}: listing needs status, note and tradable (true or false)")
        entries = [*(c.get("developments") or []), *([listing] if listing else [])]
        for d in entries:
            if d is not listing and not (d.get("date") and d.get("note")):
                out.append(f"{cid}: a development needs a date and a note")
            if "source" in d and not re.fullmatch(r"https://[^\s\"<>]+", d["source"] or ""):
                out.append(f"{cid}: source must be a full https link")
    if not out:
        expected = ranked(companies, framework)
        wrong = [c["id"] for c in companies if c.get("rank") != expected[c["id"]]]
        if wrong:
            out.append(f"rank is out of step for {len(wrong)} companies ({', '.join(wrong[:5])}...). Run with --write-ranks")
    return out


def write_ranks(path: Path, framework: dict) -> None:
    """Change only the rank numbers, so the file keeps its layout."""
    text = path.read_text(encoding="utf-8")
    companies = json.loads(text)["companies"]
    order = iter([ranked(companies, framework)[c["id"]] for c in companies])
    text, count = re.subn(r'(\n      "rank": )\d+', lambda m: f"{m.group(1)}{next(order)}", text)
    if count != len(companies):
        sys.exit("The file layout is not what this script expects, so nothing was changed.")
    path.write_text(text, encoding="utf-8")


def main() -> None:
    framework = json.loads((DATA / "framework.json").read_text(encoding="utf-8"))
    path = DATA / "companies.json"
    if "--write-ranks" in sys.argv:
        write_ranks(path, framework)
    companies = json.loads(path.read_text(encoding="utf-8"))["companies"]
    found = problems(companies, framework)
    if found:
        sys.exit("\n".join(found))
    linked = sum(any("source" in d for d in c["developments"]) for c in companies)
    print(f"{len(companies)} companies are fine. {linked} have at least one entry with a source link.")


if __name__ == "__main__":
    main()
