"""League games vs non-league games in college sports, tested blind (study of 2026-12-23).

Idea: college teams spend November and December against strangers, then settle into their own
league, where coaches know each other cold. Does the market price that switch right? Home court in
league play, the first league game of the season, and non-league games between a strong league and
a weak one. Never tested before: earlier studies had NFL divisions, rematches, strength of schedule
and the time of season, never who is in whose league.

The archive has no conference column, so leagues come from LAST season's schedule only: two teams
are in the same league when they met in last season's league window (college hoops January-February,
college football October-November) or shared SHARED or more opponents in it. A team with no such history is
skipped. Teams that just changed leagues are mislabeled for one season; that adds noise, no peeking.
League strength = last season's average margin in non-league games over a team's league mates and
itself. The gap cuts are the tuning seasons' top quarter.

Side spots (regular season, true home games; bets: +100..+220 dog ML, -170..-120 favorite ML, spread
at the real closing price): league home, league road, league opener home / road (that side's first
league game this season), non-league home / road, side from the much stronger league, side from the
much weaker league. Totals: over and under in league games, league openers and non-league games.
Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind.
Luck control: random tenths of the same bets through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from collections import defaultdict
from pathlib import Path

from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record
from .rolestudy import _pct, is_lock_price, z_blind

STUDY = "80 league vs non-league games (college)"
SPORTS = ("ncaab", "ncaaf")
WINDOW = {"ncaab": (1, 2), "ncaaf": (10, 11)}  # months when nearly every game is a league game
SHARED = {"ncaab": 5, "ncaaf": 3}
CAP = {"ncaab": 25.0, "ncaaf": 35.0}  # one 60-point rout shouldn't set a league's strength


def league_map(games: list[G], sport: str) -> dict[str, set]:
    """team -> its league mates, from one season's games (call it with LAST season's)."""
    met: dict[str, set] = defaultdict(set)
    for g in games:
        if g.stype == "2" and g.start.month in WINDOW[sport]:
            met[g.home].add(g.away)
            met[g.away].add(g.home)
    # Two teams that share opponents; walking opponents of opponents keeps it fast.
    out: dict[str, set] = {}
    for t, opps in met.items():
        near = set().union(*(met[o] for o in opps)) - {t}
        out[t] = {u for u in near if len(opps & met[u]) >= SHARED[sport]} | opps
    return out


def strengths(games: list[G], mates: dict[str, set], sport: str) -> dict[str, float]:
    """team -> average capped margin of its whole league (itself included) in non-league games."""
    own: dict[str, list[float]] = defaultdict(list)
    cap = CAP[sport]
    for g in games:
        if g.stype != "2" or g.away in mates.get(g.home, ()):
            continue
        m = max(-cap, min(cap, g.margin))
        own[g.home].append(m)
        own[g.away].append(-m)
    out = {}
    for t, league in mates.items():
        xs = [x for u in league | {t} for x in own.get(u, ())]
        if league and xs:
            out[t] = sum(xs) / len(xs)
    return out


def features(games: list[G], sport: str) -> list[dict | None]:
    """Per game: {league, opener: {side}, gap: home league strength minus away's}, from last season's
    leagues and this season's earlier games. None when a team's league isn't known."""
    by_season: dict[int, list[G]] = defaultdict(list)
    for g in games:
        by_season[g.season].append(g)
    maps = {s: league_map(gs, sport) for s, gs in by_season.items()}
    power = {s: strengths(gs, maps[s], sport) for s, gs in by_season.items()}
    started: set[tuple] = set()
    out: list[dict | None] = []
    for g in games:
        mates, strong = maps.get(g.season - 1, {}), power.get(g.season - 1, {})
        if g.stype != "2" or not mates.get(g.home) or not mates.get(g.away):
            out.append(None)
            continue
        league = g.away in mates[g.home]
        opener = {s: league and (g.season, t) not in started for s, t in (("home", g.home), ("away", g.away))}
        gap = strong[g.home] - strong[g.away] if g.home in strong and g.away in strong else None
        out.append({"league": league, "opener": opener, "gap": gap})
        if league:
            started |= {(g.season, g.home), (g.season, g.away)}
    return out


def cutoff(games: list[G], feats: list[dict | None]) -> float | None:
    """Top quarter of the tuning seasons' league-strength gaps in non-league games."""
    xs = sorted(abs(f["gap"]) for g, f in zip(games, feats)
                if f and not f["league"] and f["gap"] is not None and g.season <= TUNE_LAST)
    return xs[3 * len(xs) // 4] if len(xs) >= 80 else None


def side_spots(g: G, f: dict, side: str, cut: float | None) -> list[str]:
    out = []
    kind = "league" if f["league"] else "non-league"
    if not g.neutral:
        out.append(f"{kind} {'home' if side == 'home' else 'road'}")
        if f["opener"][side]:
            out.append(f"league opener {'home' if side == 'home' else 'road'}")
    if not f["league"] and cut is not None and f["gap"] is not None and abs(f["gap"]) >= cut:
        mine = f["gap"] if side == "home" else -f["gap"]
        out.append("side from the much stronger league" if mine > 0 else "side from the much weaker league")
    return out


def total_spots(f: dict) -> list[str]:
    if not f["league"]:
        return ["non-league"]
    return ["league"] + (["league opener"] if any(f["opener"].values()) else [])


def side_bets(g: G, side: str) -> list[tuple[str, float, float]]:
    """(bet kind, closing price, result) for this side."""
    out = []
    p = g.ml.get(side)
    if _dog(p, *SMALL_DOG):
        out.append(("dog ML", p, g.won(side)))
    elif is_lock_price(p):
        out.append(("lock-price fav ML", p, g.won(side)))
    p = g.spread_odds.get(side)
    if g.spread is not None and p is not None and p >= -170:
        c = g.margin + g.spread
        c = c if side == "home" else -c
        out.append(("spread", p, 1.0 if c > 0 else 0.0 if c < 0 else 0.5))
    return out


def total_bets(g: G) -> list[tuple[str, float, float]]:
    out = []
    if g.total is not None:
        d = g.hs + g.as_ - g.total
        for kind, m in (("over", d), ("under", -d)):
            p = g.total_odds.get(kind)
            if p is not None and p >= -170:
                out.append((kind, p, 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 50, seed: int = 80) -> None:
    feats = features(games, sport)
    cut = cutoff(games, feats)
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g, f in zip(games, feats):
        if f is None:
            continue
        todo = [(side_bets(g, s), side_spots(g, f, s, cut)) for s in ("home", "away")] + [(total_bets(g), total_spots(f))]
        for made, labels in todo:
            for kind, price, res in made:
                for i in range(n_random):
                    if rng.random() < 0.1:
                        put(control, (sport, kind, i), g, price, res)
                for label in labels:
                    put(recs, (sport, f"{kind}: {label}"), g, price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 50) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
            study(load(folder, sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             "z_blind": None if z_blind(r) is None else round(z_blind(r), 2),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    lines = [STUDY]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        lines.append(f"{r['sport']:6} {r['variant'][:55]:55} tune {t['bets']:5} {_pct(t):>7}  "
                     f"blind {b['bets']:5} {_pct(b):>7} z {r['z_blind']}  {r['verdict']}")
    c = res["control"]
    lines.append(f"luck control: {c['proven']} of {c['spots']} random spots passed ({c['strong']} strong)")
    return "\n".join(lines)
