"""NBA player props by game situation, tested blind (study of 2026-12-28).

Idea: most of our money bets are NBA points unders, and the only question ever asked of props is the
player's own average against his line (propusage.py, propstats.py). Does the GAME he is in matter? Blowouts sit
starters, back-to-backs tire legs, and a line that moved says where the money went. Fixed up front, nothing
re-cut, for all five prop markets, over and under, at the last line we logged:
- his team is favored by 8+ / getting 8+ / the spread is 3 or less;
- the posted game total is in the top / bottom quarter (cuts from the tuning half);
- his team played yesterday (back-to-back);
- his line is in the top / bottom quarter for that market (cuts from the tuning half);
- his line went up / down between our first look and the last one.

Graded lines only start in October 2026, so the split is by date like propusage: the first half of the dates
tunes, the second half is blind. Props in one game win and lose together, so the error is worked out by GAME, not
by prop (ClusterRecord), and the luck control draws random tenths of the GAMES, through the same bar.
PRICES ARE ASSUMED: the feed gives no prop prices, so every bet is graded at -115 both ways. A pass here says the
number is off, not that a book is really dealing -115 on it. That matters most after a move: a book takes assists
from 4.5 to 5.5 because the over 4.5 got too expensive, so -115 on the under 5.5 is a price nobody deals. The
line-move spots are therefore graded at both numbers (moves()) and marked UNPRICED: they can never pass for money.
Data: data/props_graded/nba, data/players/nba (who played for whom), data/lines/espn/nba (spread, total, rest).
"""

from __future__ import annotations

import csv
import json
import random
from collections import defaultdict
from pathlib import Path

from .linestudies import load, verdict
from .nflhist import Record
from .propusage import COLS

STUDY = "85 NBA props by game situation"
MARKETS = ("player_points", "player_rebounds", "player_assists", "player_threes", "player_points_rebounds_assists")
BIG_SPREAD, CLOSE_SPREAD = 8.0, 3.0
QUARTER = 0.25
MOVE_SPOTS = ("line went up", "line went down")
UNPRICED = "UNPRICED"  # cleared the bar only at an assumed price that the move itself says is wrong


class ClusterRecord(Record):
    """A Record whose standard error treats each game as one draw."""

    def __init__(self):
        super().__init__()
        self.by_game: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])

    def put(self, gid: str, price: float, result: float) -> None:
        self.add(price, result)
        won = price / 100 if price > 0 else 100 / -price
        cell = self.by_game[gid]
        cell[0] += won if result == 1.0 else -1.0 if result == 0.0 else 0.0
        cell[1] += 1

    @property
    def se(self) -> float | None:
        n, k = sum(c[1] for c in self.by_game.values()), len(self.by_game)
        if k < 2:
            return None
        mean = sum(c[0] for c in self.by_game.values()) / n
        return (k / (k - 1) * sum((c[0] - mean * c[1]) ** 2 for c in self.by_game.values())) ** 0.5 / n


def read(root) -> list[dict]:
    """Every graded prop with its game's spread, total and rest, oldest first. Skips a prop whose player isn't in
    the box score or whose game has no line."""
    root = Path(root)
    team_of: dict[tuple[str, str], str] = {}
    for f in sorted((root / "players" / "nba").glob("*.json")):
        for gid, g in json.loads(f.read_text()).items():
            for r in g.get("players", []):
                row = dict(zip(COLS, r))
                team_of[(gid, row["name"])] = row["team"]
    games = {g.gid: g for g in load(root / "lines" / "espn" / "nba", "nba")}
    out = []
    for f in sorted((root / "props_graded" / "nba").glob("*.csv")):
        with f.open() as fh:
            for r in csv.DictReader(fh):
                g, team = games.get(r["event_id"]), team_of.get((r["event_id"], r["player"]))
                if g is None or r["market"] not in MARKETS or r["result"] not in ("over", "under", "push"):
                    continue
                if team not in (r["home"], r["away"]):
                    continue
                try:
                    opened, line = float(r["open_line"]), float(r["close_line"])
                    price = {"over": float(r["close_over_price"]), "under": float(r["close_under_price"])}
                except (TypeError, ValueError):
                    continue
                side = "home" if team == r["home"] else "away"
                out.append({"gid": g.gid, "start": r["start"], "market": r["market"], "line": line,
                            "open": opened, "move": line - opened, "actual": float(r["actual"]), "price": price, "result": r["result"], "total": g.total,
                            "rest": g.rest[side],
                            "spread": None if g.spread is None else g.spread if side == "home" else -g.spread})
    return sorted(out, key=lambda r: (r["start"], r["gid"]))


def quarters(xs: list[float]) -> tuple[float, float] | None:
    xs = sorted(xs)
    return (xs[int(len(xs) * QUARTER)], xs[int(len(xs) * (1 - QUARTER))]) if len(xs) >= 40 else None


def spots(r: dict, total_cut, line_cut) -> list[str]:
    out = []
    if r["spread"] is not None:
        if r["spread"] <= -BIG_SPREAD:
            out.append("team favored by 8+")
        if r["spread"] >= BIG_SPREAD:
            out.append("team getting 8+")
        if abs(r["spread"]) <= CLOSE_SPREAD:
            out.append("spread 3 or less")
    if r["total"] is not None and total_cut:
        if r["total"] >= total_cut[1]:
            out.append("high game total")
        elif r["total"] <= total_cut[0]:
            out.append("low game total")
    if r["rest"] == 1:
        out.append("back-to-back")
    if line_cut:
        if r["line"] >= line_cut[1]:
            out.append("big line for the market")
        elif r["line"] <= line_cut[0]:
            out.append("small line for the market")
    if r["move"]:
        out.append("line went up" if r["move"] > 0 else "line went down")
    return out


def moves(props: list[dict]) -> dict[str, dict]:
    """How often the over hit after a line moved, at the first number and at the last one. Over half at one and under
    half at the other means the fair number sits in between: the move went into the price, which we can't see."""
    out = {}
    for m in MARKETS:
        for name, sign in (("up", 1), ("down", -1)):
            xs = [r for r in props if r["market"] == m and r["move"] * sign > 0]
            if xs:
                out[f"{m} {name}"] = {"props": len(xs), **{
                    f"over_at_{k}": round(sum(r["actual"] > r[f] for r in xs) / len(xs), 3)
                    for k, f in (("first", "open"), ("last", "line"))}}
    return out


def run(root="data", random_n: int = 40, seed: int = 85) -> dict:
    props = read(root)
    dates = sorted({r["start"] for r in props})
    split = dates[len(dates) // 2] if dates else ""
    tune = [r for r in props if r["start"] < split]
    totals = quarters(list({r["gid"]: r["total"] for r in tune if r["total"] is not None}.values()))
    lines = {m: quarters([r["line"] for r in tune if r["market"] == m]) for m in MARKETS}
    rng = random.Random(seed)
    lucky = {g: [k for k in range(random_n) if rng.random() < 0.1] for g in sorted({r["gid"] for r in props})}
    recs: dict = {}
    control: dict = {}
    base: dict = {}

    def put(book, key, r, side):
        arm = "in_sample" if r["start"] < split else "blind"
        res = 0.5 if r["result"] == "push" else 1.0 if r["result"] == side else 0.0
        book.setdefault(key, {"in_sample": ClusterRecord(), "blind": ClusterRecord()})[arm].put(
            r["gid"], r["price"][side], res)

    for r in props:
        where = spots(r, totals, lines[r["market"]])
        for side in ("over", "under"):
            put(base, (r["market"], side), r, side)
            for s in where:
                put(recs, (r["market"], side, s), r, side)
            for k in lucky[r["gid"]]:
                put(control, (r["market"], side, k), r, side)

    def row(key, rec, name):
        b, v = rec["blind"], verdict(rec, name)
        return {"study": STUDY, "sport": "nba", "market": key[0], "side": key[1], "variant": name,
                "verdict": UNPRICED if v and name in MOVE_SPOTS else v,
                "z_blind": round(b.flat_roi / b.se, 2) if b.se and b.flat_roi is not None else None,
                **{a: rec[a].to_dict() for a in rec}}

    fakes = [verdict(x) for x in control.values()]
    return {"props": len(props), "games": len(lucky), "split": split, "moves": moves(props),
            "rows": [row(k, x, k[2]) for k, x in sorted(recs.items())],
            "baseline": [row(k, x, "every prop") for k, x in sorted(base.items())],
            "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x), "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    f = lambda d: "-" if d["flat_roi"] is None else f"{d['flat_roi']:+.1%}"  # noqa: E731
    out = [f"{STUDY}: {res['props']} props, {res['games']} games, blind from {res['split'][:10]}"]
    for r in res["baseline"] + res["rows"]:
        t, b = r["in_sample"], r["blind"]
        out.append(f"{r['market'][7:]:24}{r['side']:6}{r['variant']:27}tune {t['bets']:5} {f(t):>7}  "
                   f"blind {b['bets']:5} {f(b):>7} se {b['se'] or 0:.3f} z {r['z_blind']} {r['verdict']}")
    c = res["control"]
    out.append(f"luck control: {c['proven']} of {c['spots']} random spots passed ({c['strong']} strong)")
    out += [f"moved: {k} {v}" for k, v in res["moves"].items()]
    return "\n".join(out)
