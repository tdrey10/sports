"""Head-to-head ownership: does a team that has owned this opponent lately (across seasons) beat its
price? (study of 2026-11-29)

Idea: the market prices today's teams, but some matchups keep going one way (style, coaching,
travel). The rematch study (Oct 16) only looked at the single last meeting. Here a side's record in
its last H2H_N meetings with the same opponent (any season, earlier games only, both teams' names as
ESPN ids) decides the spot:
  - "owns the matchup": won OWN_MIN+ of the last H2H_N meetings;
  - "owned in the matchup": won at most H2H_N - OWN_MIN of them.
Bets on that side: +100..+220 dog ML, -170..-120 lock-price favorite ML and spread sides (football and
hoops), all at the real closing price. Results from 2016 on feed the history; bets only where a
closing price exists. Seasons up to linestudies.TUNE_LAST tune, later ones are blind.
Luck control: random tenths of every bet through the same bar.
"""

from __future__ import annotations

import random
from collections import defaultdict, deque
from pathlib import Path

from .linestudies import SPORTS, TUNE_LAST, load, verdict
from .nflhist import Record
from .spotlightstudy import bets

STUDY = "59 head-to-head ownership"
H2H_N = 5
VARIANTS = ((5, 4), (5, 5), (3, 3))  # (last N meetings, wins needed to "own")


def _key(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def h2h_tags(games) -> dict:
    """gid -> {(n, k): {side: 'owns' | 'owned' | None}} from EARLIER meetings only."""
    hist: dict = defaultdict(lambda: deque(maxlen=max(n for n, _ in VARIANTS)))
    out = {}
    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        past = list(hist[_key(g.home, g.away)])  # winners' names, oldest first
        tags = {}
        for n, k in VARIANTS:
            last = past[-n:]
            t = {}
            if len(last) == n:
                for side, team in (("home", g.home), ("away", g.away)):
                    w = sum(1 for x in last if x == team)
                    t[side] = "owns" if w >= k else "owned" if w <= n - k else None
            tags[(n, k)] = t
        out[g.gid] = tags
        if g.margin != 0:
            hist[_key(g.home, g.away)].append(g.home if g.margin > 0 else g.away)
    return out


def spots_for(g, tags: dict) -> tuple[list, list]:
    spots, every = [], []
    for side in ("home", "away"):
        for kind, price, res in bets(g, side):
            every.append((price, res))
            for (n, k), t in tags.items():
                if t.get(side):
                    spots.append((f"{kind}: {t[side]} the matchup ({k}+ of last {n})", price, res))
    return spots, every


def study(games, sport, recs, control, n_random=100, seed=59) -> None:
    tags = h2h_tags(games)
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, season, price, res):
        arm = "blind" if season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        spots, every = spots_for(g, tags.get(g.gid, {}))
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
