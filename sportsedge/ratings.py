"""Grim's own engine, step 3: NBA team ratings from who's actually playing.

Owner, Dec 19: "you need to be a kind of your own and develop a better system". Our own number for
every NBA game, built only from our box scores (data/players/nba, back to Oct 2025):
- each player's plus-minus per minute over his last LAST_N games, shrunk toward 0 by SHRINK minutes
  (a guy with 40 minutes of +20 is not a superstar);
- a team's strength = the sum of its players' values times their usual minutes, scaled to 240
  minutes and divided by 5 (five men share the floor);
- margin = home strength - away strength + HOME, scaled by LAMBDA; win chance from a normal curve
  with SIGMA points of spread.
Who plays comes from the box score of that game (on a live board it would come from the injury
report), so this is a little kinder than real life.

Graded the honest way: bet a side when our chance beats the first DraftKings moneyline we logged
for the game by EDGE or more, then score it by closing line value (no-vig close x decimal entry - 1)
and by the result. Before December is the first look; December on is blind. MIN_Z 1.65 on the blind
half's CLV to beat luck. Shadow only: nothing reaches the board or the money from here.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from pathlib import Path

from .linemove import close_fair, load_lines, summarize
from .odds import american_to_decimal
from .propusage import _games

LAST_N = 15
SHRINK = 150.0  # minutes of zero plus-minus added to every player
HOME = 2.0
SIGMA = 12.0
LAMBDAS = (0.5, 0.75, 1.0)
EDGE = 0.03
MIN_Z = 1.65
BLIND_FROM = "2026-12-01"


def win_prob(margin: float) -> float:
    return 0.5 * (1 + math.erf(margin / (SIGMA * math.sqrt(2))))


class Ratings:
    def __init__(self):
        self.hist = defaultdict(lambda: deque(maxlen=LAST_N))  # player -> [(min, pm)]

    def value(self, name: str) -> tuple[float, float]:
        """(plus-minus per minute, shrunk; usual minutes)."""
        h = self.hist[name]
        mins = sum(m for m, _ in h)
        if not h:
            return 0.0, 0.0
        return sum(p for _, p in h) / (mins + SHRINK), mins / len(h)

    def strength(self, names: list[str]) -> float:
        vals = [self.value(n) for n in names]
        total = sum(m for _, m in vals)
        if total <= 0:
            return 0.0
        return sum(v * m for v, m in vals) * (240.0 / total) / 5.0

    def add(self, teams: dict) -> None:
        for rows in teams.values():
            for r in rows:
                self.hist[r["name"]].append((r["min"] or 0.0, r["pm"] or 0.0))


def predictions(root="data") -> list[dict]:
    """Our raw margin (before LAMBDA) and the final margin for every NBA game, in date order."""
    out = []
    rat = Ratings()
    for when, gid, teams in _games(root):
        if len(teams) == 2:
            out.append({"gid": gid, "when": when, "teams": {t: [r["name"] for r in rows] for t, rows in teams.items()},
                        "pts": {t: sum(r["pts"] or 0 for r in rows) for t, rows in teams.items()},
                        "str": {t: rat.strength([r["name"] for r in rows]) for t, rows in teams.items()}})
        rat.add(teams)
    return out


def tune(preds: list[dict], lines: dict, before: str = BLIND_FROM) -> float:
    """LAMBDA with the best log loss on game results before the blind half."""
    best, best_ll = LAMBDAS[0], float("inf")
    for lam in LAMBDAS:
        ll = n = 0
        for p in preds:
            g = lines.get(p["gid"])
            if not g or p["when"].isoformat() >= before:
                continue
            h, a = g["home"], g["away"]
            if h not in p["str"] or a not in p["str"]:
                continue
            q = min(max(win_prob(lam * (p["str"][h] - p["str"][a] + HOME)), 1e-6), 1 - 1e-6)
            won = p["pts"][h] > p["pts"][a]
            ll -= math.log(q if won else 1 - q)
            n += 1
        if n and ll / n < best_ll:
            best, best_ll = lam, ll / n
    return best


def bets(preds: list[dict], lines: dict, lam: float) -> list[dict]:
    out = []
    for p in preds:
        g = lines.get(p["gid"])
        if not g:
            continue
        h, a = g["home"], g["away"]
        if h not in p["str"] or a not in p["str"]:
            continue
        fair = close_fair(g)
        if not fair or not g["snaps"]["home"] or not g["snaps"]["away"]:
            continue
        q = win_prob(lam * (p["str"][h] - p["str"][a] + HOME))
        for side, team, chance in (("home", h, q), ("away", a, 1 - q)):
            t, price = g["snaps"][side][0]
            if t >= g["start"]:
                continue
            dec = american_to_decimal(price)
            if chance * dec - 1 < EDGE:
                continue
            other = a if team == h else h
            won = p["pts"][team] > p["pts"][other]
            out.append({"gid": p["gid"], "at": t, "side": side, "team": team, "price": price, "chance": round(chance, 3),
                        "clv": fair[side] * dec - 1, "profit": dec - 1 if won else -1.0})
    return out


def study(root="data") -> dict:
    lines = load_lines(Path(root) / "odds" / "nba")
    preds = predictions(root)
    lam = tune(preds, lines)
    bs = bets(preds, lines, lam)
    first = [b for b in bs if b["at"] < BLIND_FROM]
    blind = [b for b in bs if b["at"] >= BLIND_FROM]

    def roi(xs):
        return round(sum(x["profit"] for x in xs) / len(xs), 4) if xs else None

    b = summarize(blind)
    f = summarize(first)
    return {"lambda": lam, "first": {**f, "roi": roi(first)}, "blind": {**b, "roi": roi(blind)},
            "beats_luck": bool(f["n"] and b["n"] and f["clv"] > 0 and b["clv"] > 0 and (b["z"] or 0) >= MIN_Z)}


if __name__ == "__main__":
    print(study())
