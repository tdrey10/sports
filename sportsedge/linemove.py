"""Line-move study: does our own injury tracking beat the DraftKings closing line?

Owner, Dec 19: "be better and figure it out" — Grim's own engine, step 1. When a starter's status
changes (we log every change every 30 minutes), bet the side the news helps at the first DraftKings
moneyline we logged after the news. If the book is slow to price the news, that price beats the
close. Graded only by closing line value: CLV = no-vig closing chance x decimal(entry) - 1, so the
vig counts against us. One bet per game, side and signal. Shadow only: no money, no board changes.

Signals:
  out  - a starter goes to out (was anything else): bet the other team.
  back - a starter goes from out/doubtful to active: bet his team.

Blind check: everything before December is the first look, December on is the blind half.
A signal beats luck when both halves have positive CLV and the blind half's z >= MIN_Z.
"""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from pathlib import Path

from .odds import american_to_decimal, no_vig

MIN_Z = 1.65
BLIND_FROM = "2026-12-01"
SPORTS = ("nba", "nfl", "nhl")


def _rows(folder: Path) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.csv")):
        with open(f, newline="") as fh:
            out.extend(csv.DictReader(fh))
    return out


def load_lines(folder: Path) -> dict[str, dict]:
    """event_id -> {"start", "home", "away", "snaps": {side: [(seen_at, price)]}} (moneyline only)."""
    games: dict[str, dict] = {}
    for r in _rows(folder):
        if r.get("market") != "h2h" or r.get("side") not in ("home", "away") or not r.get("price"):
            continue
        g = games.setdefault(r["event_id"], {"start": r["start"], "home": r["home"], "away": r["away"],
                                             "snaps": {"home": [], "away": []}})
        g["snaps"][r["side"]].append((r["seen_at"], float(r["price"])))
    for g in games.values():
        for s in g["snaps"].values():
            s.sort()
    return games


def close_fair(g: dict) -> dict[str, float] | None:
    """No-vig closing chance per side from the last price logged before the start."""
    last = {}
    for side, snaps in g["snaps"].items():
        pre = [p for t, p in snaps if t < g["start"]]
        if not pre:
            return None
        last[side] = pre[-1]
    return no_vig(last) or None


def entry_price(g: dict, side: str, when: str) -> float | None:
    """The first price for `side` logged at or after `when` and before the start."""
    for t, p in g["snaps"][side]:
        if when <= t < g["start"]:
            return p
    return None


def signals(injuries: list[dict]) -> list[dict]:
    """Starter status changes -> bets: {event_id, side, signal, at}. First news per game/side/signal."""
    seen = set()
    out = []
    for r in sorted(injuries, key=lambda r: r["seen_at"]):
        if r.get("tier") != "Starter" or r.get("side") not in ("home", "away"):
            continue
        was, now = (r.get("was") or "").lower(), (r.get("now") or "").lower()
        if now == "out" and was != "out":
            sig, side = "out", ("away" if r["side"] == "home" else "home")
        elif now == "active" and was in ("out", "doubtful"):
            sig, side = "back", r["side"]
        else:
            continue
        if r["seen_at"] >= r["start"]:
            continue
        key = (r["event_id"], side, sig)
        if key in seen:
            continue
        seen.add(key)
        out.append({"event_id": r["event_id"], "side": side, "signal": sig, "at": r["seen_at"]})
    return out


def bets(lines: dict[str, dict], sigs: list[dict]) -> list[dict]:
    out = []
    for s in sigs:
        g = lines.get(s["event_id"])
        if not g:
            continue
        fair = close_fair(g)
        price = entry_price(g, s["side"], s["at"])
        if not fair or price is None:
            continue
        clv = fair[s["side"]] * american_to_decimal(price) - 1
        out.append({**s, "price": price, "close_fair": round(fair[s["side"]], 4), "clv": clv})
    return out


def summarize(xs: list[dict]) -> dict:
    n = len(xs)
    if not n:
        return {"n": 0, "clv": None, "beat": None, "z": None}
    v = [x["clv"] for x in xs]
    m = sum(v) / n
    sd = math.sqrt(sum((a - m) ** 2 for a in v) / (n - 1)) if n > 1 else 0.0
    z = m / (sd / math.sqrt(n)) if sd > 0 else None
    return {"n": n, "clv": round(m, 4), "beat": round(sum(a > 0 for a in v) / n, 3),
            "z": None if z is None else round(z, 2)}


def study(root: str | Path = "data", sports=SPORTS) -> list[dict]:
    root = Path(root)
    rows = []
    for sport in sports:
        inj, odds = root / "injuries" / sport, root / "odds" / sport
        if not inj.is_dir() or not odds.is_dir():
            continue
        bs = bets(load_lines(odds), signals(_rows(inj)))
        by = defaultdict(list)
        for b in bs:
            by[b["signal"]].append(b)
        for sig, xs in sorted(by.items()):
            first = summarize([x for x in xs if x["at"] < BLIND_FROM])
            blind = summarize([x for x in xs if x["at"] >= BLIND_FROM])
            passed = bool(first["n"] and blind["n"] and first["clv"] > 0 and blind["clv"] > 0
                          and (blind["z"] or 0) >= MIN_Z)
            rows.append({"sport": sport, "signal": sig, "all": summarize(xs), "first": first,
                         "blind": blind, "beats_luck": passed})
    return rows


if __name__ == "__main__":
    for r in study():
        print(r)
