"""Starter form: is a hot or cold MLB pitcher / NHL goalie mispriced? (study of 2026-11-30)

The line studies (family 12) looked at one outing (shelled last time, off a shutout) and the Nov 11
study at how a starter got here (rest, layoffs, same lineup again). This one asks about a run of
form: runs (MLB) or goals (NHL) the starter's team allowed in his last FORM_N starts this season
(earlier games only; MLB includes the bullpen's runs, NHL empty-net goals: the archive keeps
final scores, not starter lines).

  - hot starter: last-3 average at or below the tuning seasons' 20th percentile for the sport;
  - cold starter: at or above the 80th percentile.
Cut-offs come from tuning seasons only. Bets on the side WITH that starter and AGAINST it as a
+100..+220 dog ML or a -170..-120 lock-price favorite ML (run and puck lines are always 1.5: left
out, as in the line studies), plus the over and under when both starters are hot, both cold, or
one hot vs one cold. Real closing prices. Seasons up to linestudies.TUNE_LAST tune, later ones
are blind. Luck control: random tenths of every bet through the same bar.
"""

from __future__ import annotations

import random
from collections import defaultdict, deque
from pathlib import Path

from .linestudies import TUNE_LAST, load, verdict
from .nflhist import Record
from .spotlightstudy import bets, totals

STUDY = "60 starter form (last 3 starts)"
SPORTS = ("mlb", "nhl")
FORM_N = 3
HOT_Q, COLD_Q = 0.2, 0.8


def _forms(games) -> dict:
    """gid -> {side: last-FORM_N average allowed by that side's starter, or None}. Earlier games only;
    each starter's run resets every season."""
    hist: dict[tuple, deque] = defaultdict(lambda: deque(maxlen=FORM_N))
    out = {}
    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        f = {}
        for side in ("home", "away"):
            who = (g.starter.get(side) or "").strip()
            h = hist[(g.season, who)] if who else ()
            f[side] = sum(h) / len(h) if who and len(h) == FORM_N else None
        out[g.gid] = f
        for side, allowed in (("home", g.as_), ("away", g.hs)):
            who = (g.starter.get(side) or "").strip()
            if who:
                hist[(g.season, who)].append(allowed)
    return out


def cutoffs(games, forms: dict) -> tuple[float, float] | None:
    vals = sorted(v for g in games if g.season <= TUNE_LAST for v in forms.get(g.gid, {}).values() if v is not None)
    if len(vals) < 50:
        return None
    return vals[int(len(vals) * HOT_Q)], vals[int(len(vals) * COLD_Q)]


def tag_of(v, cut) -> str | None:
    if v is None or cut is None:
        return None
    return "hot" if v <= cut[0] else "cold" if v >= cut[1] else None


def spots_for(g, tags: dict) -> tuple[list, list]:
    """tags: side -> 'hot' | 'cold' | None."""
    spots, every = [], []
    for side in ("home", "away"):
        other = "away" if side == "home" else "home"
        for kind, price, res in bets(g, side):
            every.append((price, res))
            if tags.get(side):
                spots.append((f"{kind}: side WITH a {tags[side]} starter", price, res))
            if tags.get(other):
                spots.append((f"{kind}: side AGAINST a {tags[other]} starter", price, res))
            if tags.get(side) == "hot" and tags.get(other) == "cold":
                spots.append((f"{kind}: hot starter vs a cold one", price, res))
    tot = totals(g)
    every += [(p, r) for _, p, r in tot]
    pair = {tags.get("home"), tags.get("away")}
    name = ("both starters hot" if pair == {"hot"} else "both starters cold" if pair == {"cold"}
            else "one hot, one cold" if pair == {"hot", "cold"} else None)
    if name:
        spots += [(f"{k}: {name}", p, r) for k, p, r in tot]
    return spots, every


def study(games, sport, recs, control, n_random=100, seed=60) -> dict:
    forms = _forms(games)
    cut = cutoffs(games, forms)
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, season, price, res):
        arm = "blind" if season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        f = forms.get(g.gid, {})
        tags = {s: tag_of(f.get(s), cut) for s in ("home", "away")}
        spots, every = spots_for(g, tags)
        for k in range(n_random):
            if rng.random() < 0.1:
                for price, res in every:
                    put(control, (sport, k), g.season, price, res)
        for variant, price, res in spots:
            put(recs, (sport, variant), g.season, price, res)
    return {"hot_at_most": cut[0], "cold_at_least": cut[1]} if cut else {}


def run(lines_dir: Path, sports=SPORTS, random_n: int = 100) -> dict:
    recs: dict = {}
    control: dict = {}
    cuts = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        cuts[sport] = study(load(folder, sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "cutoffs": cuts,
            "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x), "strong": fakes.count("STRONG")}}
