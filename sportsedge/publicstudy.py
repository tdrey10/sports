"""Public teams: are the most popular brands overpriced? (study of 2026-12-02)

Idea: casual money piles onto a few famous teams (Cowboys, Lakers, Yankees, Duke...). If books
shade those prices, the side AGAINST a public team should beat its price, and a public team as a
favorite should lose more than the vig. The public list is fixed up front from betting lore (ESPN
team ids, the same every season), never tuned on results:
  NFL Cowboys, Packers, Steelers, Chiefs, Patriots, 49ers, Eagles; NBA Lakers, Warriors, Celtics,
  Knicks, Heat; MLB Yankees, Dodgers, Red Sox, Cubs; NHL Maple Leafs, Rangers, Bruins, Canadiens,
  Penguins, Blackhawks; college football Alabama, Notre Dame, Ohio State, Michigan, Texas, USC,
  Georgia; college hoops Duke, Kentucky, North Carolina, Kansas, UConn.
Spots for the bet side: public team (vs a non-public one), against a public team, against a public
team in prime time (7pm+ Eastern), and against a public team whose price moved TOWARD it from the
opener (no-vig win chance up 1.5+ points: the "public money" move). Bets: +100..+220 dog ML,
-170..-120 lock-price favorite ML, spread (football and hoops), over/under with a public team.
Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind; opener spots use
OPEN_TUNE_LAST (openers start 2023, MLB 2019). Luck control: random tenths of all bets, same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from datetime import timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .latestudy import bets_for, total_bets
from .linestudies import OPEN_TUNE_LAST, SPORTS, TUNE_LAST, G, _fair, load, verdict
from .nflhist import Record

STUDY = "61 public teams"
PUBLIC = {
    "nfl": {"6", "9", "23", "12", "17", "25", "21"},
    "nba": {"13", "9", "2", "18", "14"},
    "mlb": {"10", "19", "2", "16"},
    "nhl": {"21", "13", "1", "10", "16", "4"},
    "ncaaf": {"333", "87", "194", "130", "251", "30", "61"},
    "ncaab": {"150", "96", "153", "2305", "41"},
}
MOVE = 0.015  # opener -> close move toward the public team, no-vig win chance
PRIME_HOUR = 19  # Eastern
ET = ZoneInfo("America/New_York")
MOVE_TAG = "line moved toward it"


def _moved_toward(g: G, side: str) -> bool | None:
    """Did the price on `side` shorten by MOVE+ from the opener? None when either line is missing."""
    o, c = _fair(g.open_ml), _fair(g.ml)
    if o is None or c is None:
        return None
    return c[side] - o[side] >= MOVE


def spots(g: G, side: str) -> list[str]:
    pub = PUBLIC.get(g.sport, set())
    op = "away" if side == "home" else "home"
    me_pub, op_pub = getattr(g, side) in pub, getattr(g, op) in pub
    out = []
    if me_pub and not op_pub:
        out.append("public team")
    if op_pub and not me_pub:
        out.append("vs a public team")
        if g.start.astimezone(ET).hour >= PRIME_HOUR:
            out.append("vs a public team in prime time")
        if _moved_toward(g, op):
            out.append(f"vs a public team, {MOVE_TAG}")
    return out


def total_spots(g: G) -> list[str]:
    pub = PUBLIC.get(g.sport, set())
    n = (g.home in pub) + (g.away in pub)
    return ["a public team"] * (n >= 1) + ["two public teams"] * (n == 2)


def _arm(g: G, key: str) -> str:
    last = OPEN_TUNE_LAST if MOVE_TAG in key else TUNE_LAST
    return "blind" if g.season > last else "in_sample"


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 61) -> None:
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[_arm(g, str(key))].add(price, res)

    for i, g in enumerate(games):
        every = []
        for side in ("home", "away"):
            kinds = bets_for(g, sport, side)
            every += kinds
            for s in spots(g, side):
                for kind, price, res in kinds:
                    put(recs, (sport, f"{kind}: {s}"), g, price, res)
        tb = total_bets(g)
        every += tb
        for s in total_spots(g):
            for kind, price, res in tb:
                put(recs, (sport, f"{kind}: {s}"), g, price, res)
        for k in range(n_random):
            if chosen[k][i]:
                for _, price, res in every:
                    put(control, f"random {k}", g, price, res)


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
