"""Late-season motivation: are teams that are out of it mispriced down the stretch? (study of 2026-12-01)

Idea: in the last quarter of the regular season, a team with a bad record has nothing to play for
(rests vets, plays kids, some tank for the draft) while a winning team is chasing a seed. Does the
closing price already know that? Tested for +100..+220 moneyline dogs, -170..-120 moneyline
favorites, spread bets (not MLB/NHL) and totals, by whether the bet side or its opponent is "out of
it" (season win % at or under OUT_OF_IT before the game, earlier games only) late in the season
(the side's games so far at or past LATE of that season's regular-season length).
Regular season only (postseason games are skipped). Closing lines 2018+: seasons through TUNE_LAST
tune, later ones are blind. Luck control: random tenths of all bets through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from collections import Counter
from pathlib import Path

from .atsstudy import cover_margin
from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record

STUDY = "60 late-season motivation"
SPORTS = ("nfl", "nba", "nhl", "mlb")
OUT_OF_IT = 0.40
CONTENDER = 0.55
LATE = 0.75
MIN_GAMES = {"nfl": 8, "nba": 40, "nhl": 40, "mlb": 80}


def late_records(games: list[G], sport: str) -> list[dict | None]:
    """Each game -> {side: win % before the game} when it is a late regular-season game (either side
    past LATE of its season's length, both with MIN_GAMES earlier games), else None. Season length =
    the most regular-season games any team played that season (the schedule, known in advance)."""
    reg = [g.stype != "3" for g in games]
    length: dict[int, int] = {}
    for season in {g.season for g in games}:
        n = Counter()
        for g, r in zip(games, reg):
            if r and g.season == season:
                n[g.home] += 1
                n[g.away] += 1
        length[season] = max(n.values()) if n else 0
    rec: dict[str, list[float]] = {}
    season = None
    out: list[dict | None] = []
    for g, r in zip(games, reg):
        if g.season != season:
            season = g.season
            rec.clear()
        if not r:
            out.append(None)
            continue
        w = {t: rec.get(t, [0.0, 0]) for t in (g.home, g.away)}
        played = max(w[g.home][1], w[g.away][1])
        ok = min(w[g.home][1], w[g.away][1]) >= MIN_GAMES[sport] and played >= LATE * length[g.season]
        out.append({"home": w[g.home][0] / w[g.home][1], "away": w[g.away][0] / w[g.away][1]} if ok else None)
        m = g.margin
        for team, mm in ((g.home, m), (g.away, -m)):
            a = rec.setdefault(team, [0.0, 0])
            a[0] += 1.0 if mm > 0 else 0.5 if mm == 0 else 0.0
            a[1] += 1
    return out


def spots(prior: dict | None, side: str) -> list[str]:
    """Motivation spots for the bet side late in the season."""
    if prior is None:
        return []
    me, op = prior[side], prior["away" if side == "home" else "home"]
    out_me, out_op = me <= OUT_OF_IT, op <= OUT_OF_IT
    out = []
    if out_op and not out_me:
        out.append("vs a team out of it")
    if out_me and not out_op:
        out.append("side out of it")
    if out_me and op >= CONTENDER:
        out.append("side out of it vs a contender")
    if me >= CONTENDER and out_op:
        out.append("contender vs a team out of it")
    if out_me and out_op:
        out.append("both out of it")
    return out


def total_spots(prior: dict | None) -> list[str]:
    if prior is None:
        return []
    n = sum(1 for s in ("home", "away") if prior[s] <= OUT_OF_IT)
    return ["a team out of it"] * (n >= 1) + ["both out of it"] * (n == 2)


def bets_for(g: G, sport: str, side: str) -> list[tuple[str, float, float]]:
    kinds = []
    p = g.ml[side]
    if _dog(p, *SMALL_DOG):
        kinds.append(("dog ML", p, g.won(side)))
    elif p is not None and -170 <= p <= -120:
        kinds.append(("lock-price fav ML", p, g.won(side)))
    sp = g.spread_odds[side] if g.spread is not None and sport not in ("mlb", "nhl") else None
    if sp:
        m = cover_margin(g, side)
        kinds.append(("spread", sp, 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
    return kinds


def total_bets(g: G) -> list[tuple[str, float, float]]:
    if g.total is None:
        return []
    pts = g.hs + g.as_
    res = 1.0 if pts > g.total else 0.0 if pts < g.total else 0.5
    out = []
    for kind, r in (("over", res), ("under", 1.0 - res if res != 0.5 else 0.5)):
        if g.total_odds.get(kind):
            out.append((kind, g.total_odds[kind], r))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 60) -> None:
    priors = late_records(games, sport)
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for i, g in enumerate(games):
        if g.stype == "3":
            continue
        every = []
        for side in ("home", "away"):
            kinds = bets_for(g, sport, side)
            every += kinds
            for s in spots(priors[i], side):
                for kind, price, res in kinds:
                    put(recs, (sport, f"{kind}: {s}"), g, price, res)
        tb = total_bets(g)
        every += tb
        for s in total_spots(priors[i]):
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
