"""Pace (tempo) in basketball: do slow dogs pull more upsets than their price says, and does the
slow team set the tempo in a fast-vs-slow game? (study of 2026-12-13)

Idea: fewer possessions means less time for the better team's edge to add up, so a dog that
plays slow should win more often than its average strength implies (and a favorite that plays
fast less often than its price says). For totals, betting lore says the slow team controls the
tempo when a fast team meets a slow one, so mismatches should go under. If the market prices
strength and the average pace but not these, the spots beat the closing price.
Possessions per team game = field goals tried - offensive rebounds + turnovers + 0.44 * free
throws tried; game pace = the two teams' average. A side's pace = average game pace over its
EARLIER boxed games this season (5+ needed). Cuts: top / bottom 20% of tuning-season values
(fixed up front, never tuned).
Spots for the bet side:
  - fast side / slow side, for +100..+220 dog ML, -170..-120 favorite ML and the spread side;
  - slow dog vs a fast favorite (the tempo theory's best case), and that fast favorite's side;
  - totals: both fast, both slow, fast-vs-slow mismatch (over and under each).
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

STUDY = "71 basketball pace (tempo) dogs and totals"
SPORTS = ("nba", "ncaab")
TUNE_SEASON = 2024
MIN_GAMES = 5
CUT = 0.2
_NEED = ("fga", "oreb", "tov", "fta")


def possessions(team: dict) -> float:
    return team["fga"] - team["oreb"] + team["tov"] + 0.44 * team["fta"]


def load_box(folder: Path) -> dict:
    box = {}
    for f in sorted(Path(folder).glob("*.json")):
        box.update(json.loads(f.read_text()))
    # Every possession input must be there (0 offensive rebounds is fine; a missing field isn't),
    # and the game must have a real number of possessions.
    return {k: v for k, v in box.items()
            if all(isinstance((v.get(s) or {}).get(x), (int, float)) for s in ("home", "away") for x in _NEED)
            and all(possessions(v[s]) > 20 for s in ("home", "away"))}


def features(games, box) -> dict:
    """gid -> {side: season-to-date pace from EARLIER boxed games (None under MIN_GAMES)}."""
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
        if b:  # this game's own pace counts only for LATER games
            pace = (possessions(b["home"]) + possessions(b["away"])) / 2
            hist[g.home].append(pace)
            hist[g.away].append(pace)
    return out


def _q(vals, q):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, max(0, int(q * len(vals))))] if vals else 0.0


def cutoffs(games, feats) -> dict:
    vals = [f[s] for g in games if g.season <= TUNE_SEASON
            for f in [feats.get(g.gid, {})] for s in ("home", "away") if f.get(s) is not None]
    return {"lo": _q(vals, CUT), "hi": _q(vals, 1 - CUT)}


def tag(pace, cut) -> str | None:
    if pace is None:
        return None
    return "fast" if pace >= cut["hi"] else "slow" if pace <= cut["lo"] else "mid"


def spots_for(g, feat: dict, cut: dict) -> tuple[list, list]:
    spots, every = [], []
    t = {s: tag(feat.get(s), cut) for s in ("home", "away")}
    for side, other in (("home", "away"), ("away", "home")):
        for kind, price, res in bets(g, side):
            every.append((price, res))
            if t[side] in ("fast", "slow"):
                spots.append((f"{kind}: {t[side]} side", price, res))
            if kind == "dog ML" and t[side] == "slow" and t[other] == "fast":
                spots.append(("dog ML: slow dog vs fast fav", price, res))
            if kind == "lock-price fav ML" and t[side] == "fast" and t[other] == "slow":
                spots.append(("lock-price fav ML: fast fav vs slow dog", price, res))
    pair = sorted([t["home"], t["away"]], key=str)
    shape = ("both fast" if pair == ["fast", "fast"] else "both slow" if pair == ["slow", "slow"]
             else "fast vs slow" if pair == ["fast", "slow"] else None)
    for kind, price, res in totals(g):
        every.append((price, res))
        if shape:
            spots.append((f"{kind}: {shape}", price, res))
    return spots, every


def study(games, box, sport, recs, control, n_random=100, seed=71) -> None:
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
