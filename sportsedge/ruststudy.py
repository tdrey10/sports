"""Long layoff ("rust"): does a team coming off a long break mid-season play worse (or better)
than its price says? (study of 2026-12-04)

Idea: in the daily sports a team normally plays every 1-3 days. A long gap mid-season (college
hoops exam break, NBA/NHL All-Star or schedule gaps, MLB All-Star break) could mean rust (bet
against it, or the under) or a rested edge the market under-prices (bet it). The opponent must
be in rhythm (played within the last few days), so it is one team's layoff, not a league-wide one.

Days off = days since the team's previous game in the SAME season, from the schedule itself
(the first game of a season never counts). Cuts fixed up front, not tuned:
  long layoff: NBA / NHL 6+ days, college hoops 7+, MLB 4+;
  in rhythm:   NBA / NHL / college hoops played within 3 days, MLB within 1.
Spots for the bet side: off a long layoff vs a team in rhythm; vs a team off a long layoff;
totals (over and under) when one side is off a long layoff, and when both are.
Bets: +100..+220 dog ML, -170..-120 lock-price favorite ML, spread side (NBA / college hoops)
at the real closing price, over / under at the closing price.
Data: data/lines/espn/<sport> closing lines 2016 on. Tune through 2021, blind 2022 on.
Luck control: random tenths of all bets per sport through the same bar.
"""

from __future__ import annotations

import random
from pathlib import Path

from .linestudies import TUNE_LAST, load, verdict
from .nflhist import Record
from .spotlightstudy import bets, totals

STUDY = "62 long layoff (rust) sides and totals"
SPORTS = ("nba", "nhl", "ncaab", "mlb")
LONG = {"nba": 6, "nhl": 6, "ncaab": 7, "mlb": 4}
RHYTHM = {"nba": 3, "nhl": 3, "ncaab": 3, "mlb": 1}


def days_off(games) -> dict:
    """gid -> {side: whole days since that team's previous game this season, or None}."""
    last: dict = {}
    out = {}
    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        feat = {}
        for side, team in (("home", g.home), ("away", g.away)):
            prev = last.get(team)
            feat[side] = (g.start.date() - prev[1].date()).days if prev and prev[0] == g.season else None
        out[g.gid] = feat  # both sides read before this game updates either
        last[g.home] = (g.season, g.start)
        last[g.away] = (g.season, g.start)
    return out


def state(sport: str, days) -> str | None:
    if days is None or days <= 0:
        return None  # first game of the season, or a same-day doubleheader
    if days >= LONG[sport]:
        return "long"
    if days <= RHYTHM[sport]:
        return "rhythm"
    return "mid"


def spots_for(sport: str, g, feat: dict) -> tuple[list, list]:
    st = {s: state(sport, feat.get(s)) for s in ("home", "away")}
    spots, every = [], []
    for side, other in (("home", "away"), ("away", "home")):
        for kind, price, res in bets(g, side):
            every.append((price, res))
            if st[side] == "long" and st[other] == "rhythm":
                spots.append((f"{kind}: off a long layoff vs a team in rhythm", price, res))
            elif st[other] == "long" and st[side] == "rhythm":
                spots.append((f"{kind}: vs a team off a long layoff", price, res))
    one = (st["home"] == "long") != (st["away"] == "long") and "rhythm" in st.values()
    both = st["home"] == st["away"] == "long"
    for kind, price, res in totals(g):
        every.append((price, res))
        if one:
            spots.append((f"{kind}: one team off a long layoff", price, res))
        elif both:
            spots.append((f"{kind}: both off a long layoff", price, res))
    return spots, every


def study(games, sport, recs, control, n_random=100, seed=62) -> None:
    feats = days_off(games)
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, season, price, res):
        arm = "blind" if season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        spots, every = spots_for(sport, g, feats.get(g.gid, {}))
        for k in range(n_random):
            if rng.random() < 0.1:
                for price, res in every:
                    put(control, (sport, k), g.season, price, res)
        for variant, price, res in spots:
            put(recs, (sport, variant), g.season, price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 100) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        study(load(folder, sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}
