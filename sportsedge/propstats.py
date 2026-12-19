"""Grim's own engine, step 2: the clean-under rule on more NBA stats than points.

Owner, Dec 19: "be better and figure it out". Points unders on a starter with no teammate out are our
proven prop edge (propusage.py). This tests the same rule on rebounds, assists, threes and
points+rebounds+assists, on every graded line we've logged since Oct 20, 2026 (data/props_graded/nba):
- a starter (started half his last 10+) with no rotation teammate out this game;
- his average of that stat over his last 10 games (box scores before this game only);
- that average at least T under the closing line, for a few T per stat -> bet the under at the
  closing under price.
Same bars as every study: first half of the dates tunes, second half blind, 60 blind bets to pass,
and it has to beat luck (linestudies.verdict). Shadow only: nothing goes on money from here.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from .linestudies import verdict
from .nflhist import Record
from .propusage import Book, _games, clean_under

STATS = {  # market -> (how to read it off a box-score row, the gaps tested)
    "player_rebounds": (lambda r: r["reb"], (1, 2, 3)),
    "player_assists": (lambda r: r["ast"], (1, 1.5, 2.5)),
    "player_threes": (lambda r: r["tpm"], (0.5, 1, 1.5)),
    "player_points_rebounds_assists": (lambda r: r["pts"] + r["reb"] + r["ast"], (2, 3.5, 5)),
}


def _graded(root, market: str) -> list[dict]:
    rows = []
    for f in sorted((Path(root) / "props_graded" / "nba").glob("*.csv")):
        with f.open() as fh:
            rows.extend(r for r in csv.DictReader(fh) if r.get("market") == market and r.get("result") in ("over", "under"))
    return sorted(rows, key=lambda r: r["start"])


def average(book: Book, name: str, get) -> float | None:
    rows = list(book.player[name])
    if len(rows) < 5:
        return None
    return sum(get(r) for r in rows) / len(rows)


def run_market(root, market: str, games=None) -> list[dict]:
    get, gaps = STATS[market]
    graded = _graded(root, market)
    games = games if games is not None else _games(root)
    by_gid = {gid: (when, teams) for when, gid, teams in games}
    half = graded[len(graded) // 2]["start"] if graded else ""
    book, gi = Book(), 0
    recs = {t: {"in_sample": Record(), "blind": Record()} for t in gaps}
    for r in graded:
        start = datetime.fromisoformat(r["start"])
        while gi < len(games) and games[gi][0] < start:
            book.add(games[gi][2])
            gi += 1
        game = by_gid.get(r["event_id"])
        team = book.team_of.get(r["player"])
        if not game or not team:
            continue
        played = {p["name"] for p in game[1].get(team, [])}
        if r["player"] not in played:
            continue
        out = {p for p in book.rotation_shares(team) if p not in played}
        if not clean_under(1.0 if out - {r["player"]} else 0, book.starter_rate(r["player"])):
            continue
        avg = average(book, r["player"], get)
        try:
            line, price = float(r["close_line"]), float(r["close_under_price"])
        except (TypeError, ValueError):
            continue
        if avg is None:
            continue
        arm = "in_sample" if r["start"] < half else "blind"
        for t in gaps:
            if line - avg >= t:
                recs[t][arm].add(price, 1.0 if r["result"] == "under" else 0.0)
    rows = []
    for t, rec in recs.items():
        variant = f"clean under: {market.replace('player_', '')} {t:g}+ under the line"
        v = verdict(rec, variant)
        rows.append({"market": market, "variant": variant,
                     "verdict": v or ("collecting" if rec["blind"].bets < 60 else "no edge"),
                     **{a: rec[a].to_dict() for a in rec}})
    return rows


def run(root="data") -> list[dict]:
    games = _games(root)
    return [row for m in STATS for row in run_market(root, m, games)]


def report(rows: list[dict]) -> str:
    f = lambda x: "  -  " if x["flat_roi"] is None else f"{x['flat_roi']:+.1%}"  # noqa: E731
    return "\n".join(f"{r['variant']:<52} tune {r['in_sample']['bets']:>4} {f(r['in_sample'])}  "
                     f"blind {r['blind']['bets']:>4} {f(r['blind'])} {r['verdict']}" for r in rows)


if __name__ == "__main__":
    print(report(run()))
