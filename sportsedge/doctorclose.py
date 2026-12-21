"""Closing lines on The Doctor's slips (owner, Dec 21: "Ya" to saving them), so his picks get the same
beat-the-market check as ours.

The close is the last DraftKings price logged before the start (data/odds/<sport>/<YYYY-MM>.csv, every 30
minutes), with the vig taken off. On a spread or total that moved off his number, the chance at his number
is unknown, so only the closing number is kept and the move itself tells whether he beat it.
"""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

from .ledger import Ledger
from .odds import american_to_decimal, no_vig

MARKETS = ("h2h", "spreads", "totals")


def _rows(root: Path, sport: str, start: datetime, event_id: str, market: str) -> list[dict]:
    out = []
    for month in sorted({start.strftime("%Y-%m"), (start - timedelta(days=7)).strftime("%Y-%m")}):
        f = Path(root) / "odds" / sport / f"{month}.csv"
        if not f.exists():
            continue
        with f.open(newline="") as fh:
            out += [r for r in csv.DictReader(fh)
                    if r["event_id"] == event_id and r["market"] == market and r.get("price")]
    return out


def closing(rows: list[dict], start: str) -> dict[str, tuple[float | None, float]] | None:
    """{side: (point, price)} from the last snapshot before `start` that priced both sides."""
    snaps: dict[str, dict] = {}
    for r in rows:
        if r["seen_at"] < start:
            pt = float(r["point"]) if r.get("point") else None
            snaps.setdefault(r["seen_at"], {})[r["side"]] = (pt, float(r["price"]))
    for t in sorted(snaps, reverse=True):
        if len(snaps[t]) == 2:
            return snaps[t]
    return None


def fill(ledger: Ledger, root, now: datetime) -> int:
    """Save the close on every started straight pick that doesn't have one yet. Returns how many were filled."""
    n = 0
    for e in ledger.entries.values():
        if (e.close_point is not None or e.close_fair is not None or e.player or e.market not in MARKETS
                or e.start > now or not e.event_id):
            continue
        c = closing(_rows(Path(root), e.sport, e.start, str(e.event_id), e.market), e.commence_time)
        if not c or e.side not in c:
            continue
        point, price = c[e.side]
        e.close_odds, e.close_point = price, point
        if e.market == "h2h" or point == e.point:
            fair = no_vig({s: p for s, (_, p) in c.items()})
            e.close_fair = fair.get(e.side)
        n += 1
    return n


def beat(e) -> int | None:
    """+1 if the pick got a better deal than the close, 0 the same, -1 worse (None: no close saved). Same number:
    his price vs the closing price. Moved number: the side of the move (more points on a spread or an under,
    fewer on an over, is better)."""
    if e.close_odds is None:
        return None
    if e.market != "h2h" and e.point is not None and e.close_point is not None and e.point != e.close_point:
        if e.side == "over":
            return 1 if e.point < e.close_point else -1
        return 1 if e.point > e.close_point else -1  # spreads (either side) and unders: more points is better
    mine, close = american_to_decimal(e.odds), american_to_decimal(e.close_odds)
    return 0 if abs(mine - close) < 1e-9 else (1 if mine > close else -1)


def summary(entries) -> dict:
    """{picks, better, same, worse, avg_clv} over straight picks with a saved close. avg_clv: his price against
    the no-vig close, same-number picks only (None if none), the same measure Grim's picks use."""
    marks = [(e, beat(e)) for e in entries if e.status != "void" and not e.player]
    marks = [(e, b) for e, b in marks if b is not None]
    clvs = [e.close_fair * american_to_decimal(e.odds) - 1 for e, _ in marks if e.close_fair is not None]
    return {"picks": len(marks), "better": sum(b == 1 for _, b in marks), "same": sum(b == 0 for _, b in marks),
            "worse": sum(b == -1 for _, b in marks),
            "avg_clv": round(sum(clvs) / len(clvs), 4) if clvs else None}


__all__ = ["beat", "closing", "fill", "summary"]
