"""Three-point reliance as variance: do dogs that live on the three win more than their price
says? (study of 2026-12-03)

Idea: an underdog wants a high-variance game. A team that takes a big share of its shots from
three has wider game-to-game swings, so as a dog it should pull more upsets than its average
strength implies, and as a favorite it should lose more often than a steady team. If the
moneyline prices only strength, three-heavy dogs are underpriced and three-heavy favorites
overpriced.
Three rate = threes tried / field goals tried, averaged over a side's EARLIER boxed games this
season (5+ needed). Cuts: top / bottom 20% of tuning-season values (fixed up front, not tuned).
Spots for the bet side:
  - three-heavy side / three-light side, for +100..+220 dog ML, -170..-120 favorite ML and the
    spread side;
  - three-heavy dog vs a three-light favorite (the biggest variance gap), and the favorite's
    side of that same matchup;
  - totals: both sides three-heavy (over and under) and both three-light.
Data: ESPN box scores (data/boxscores/nba, ncaab: 2024-25 season on) joined by game id to ESPN
closing lines (data/lines/espn). Tune on the 2024 season, blind on 2025 and 2026.
Luck control: random tenths of all bets per sport through the same bar.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path

from .linestudies import load, verdict
from .nflhist import Record
from .spotlightstudy import bets, totals

STUDY = "61 three-point reliance (variance) dogs"
SPORTS = ("nba", "ncaab")
TUNE_SEASON = 2024
MIN_GAMES = 5
CUT = 0.2


def load_box(folder: Path) -> dict:
    box = {}
    for f in sorted(Path(folder).glob("*.json")):
        box.update(json.loads(f.read_text()))
    return {k: v for k, v in box.items()
            if all((v.get(s) or {}).get(x) for s in ("home", "away") for x in ("tpa", "fga"))}


def features(games, box) -> dict:
    """gid -> {side: season-to-date three rate from EARLIER boxed games (None under MIN_GAMES)}."""
    hist: dict = defaultdict(list)
    season_of: dict = {}
    out = {}
    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        feat = {}
        for side, team in (("home", g.home), ("away", g.away)):
            if season_of.get(team) != g.season:
                hist[team] = []
                season_of[team] = g.season
            h = hist[team]
            feat[side] = sum(h) / len(h) if len(h) >= MIN_GAMES else None
        out[g.gid] = feat
        b = box.get(g.gid)
        if b:  # this game's own shots count only for LATER games
            hist[g.home].append(b["home"]["tpa"] / b["home"]["fga"])
            hist[g.away].append(b["away"]["tpa"] / b["away"]["fga"])
    return out


def _q(vals, q):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, max(0, int(q * len(vals))))] if vals else 0.0


def cutoffs(games, feats) -> dict:
    vals = [f[s] for g in games if g.season <= TUNE_SEASON
            for f in [feats.get(g.gid, {})] for s in ("home", "away") if f.get(s) is not None]
    return {"lo": _q(vals, CUT), "hi": _q(vals, 1 - CUT)}


def tag(rate, cut) -> str | None:
    if rate is None:
        return None
    return "three-heavy" if rate >= cut["hi"] else "three-light" if rate <= cut["lo"] else "mid"


def spots_for(g, feat: dict, cut: dict) -> tuple[list, list]:
    spots, every = [], []
    t = {s: tag(feat.get(s), cut) for s in ("home", "away")}
    for side, other in (("home", "away"), ("away", "home")):
        for kind, price, res in bets(g, side):
            every.append((price, res))
            if t[side] in ("three-heavy", "three-light"):
                spots.append((f"{kind}: {t[side]} side", price, res))
            if kind == "dog ML" and t[side] == "three-heavy" and t[other] == "three-light":
                spots.append(("dog ML: three-heavy dog vs three-light fav", price, res))
            if kind == "lock-price fav ML" and t[side] == "three-light" and t[other] == "three-heavy":
                spots.append(("lock-price fav ML: three-light fav vs three-heavy dog", price, res))
            if kind == "lock-price fav ML" and t[side] == "three-heavy" and t[other] == "three-light":
                spots.append(("lock-price fav ML: three-heavy fav vs three-light dog", price, res))
    both = t["home"] if t["home"] == t["away"] and t["home"] in ("three-heavy", "three-light") else None
    for kind, price, res in totals(g):
        every.append((price, res))
        if both:
            spots.append((f"{kind}: both {both}", price, res))
    return spots, every


def study(games, box, sport, recs, control, n_random=100, seed=61) -> None:
    games = [g for g in games if g.season >= TUNE_SEASON]
    feats = features(games, box)
    cut = cutoffs(games, feats)
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, season, price, res):
        arm = "blind" if season > TUNE_SEASON else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        spots, every = spots_for(g, feats.get(g.gid, {}), cut)
        for k in range(n_random):
            if rng.random() < 0.1:
                for price, res in every:
                    put(control, (sport, k), g.season, price, res)
        for variant, price, res in spots:
            put(recs, (sport, variant), g.season, price, res)


def run(lines_dir: Path, box_dir: Path, sports=SPORTS, random_n: int = 100) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        study(load(folder, sport), load_box(Path(box_dir) / sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}
