"""Tennis surface switches and surface specialists: are they priced? (study of 2026-12-09)

Idea: tennis changes surface a few times a year (hard -> clay in spring, clay -> grass in June,
grass -> hard in July). A player's FIRST match on a new surface, right after a tournament on a
different one, may be rusty in a way the price misses, and the opponent who already played on this
surface last time out may be undervalued. Separately, some players win far more (or less) on one
surface than overall; the market may lean on the overall record and misprice the specialist.

Cuts fixed up front, never tuned:
- switched = the player's first match of this tournament, and his previous tournament (within
  SWITCH_DAYS days) was on a different surface; "settled" = his previous tournament was on this
  surface. Spots: own switched vs a settled opponent, opponent switched vs own settled.
- specialist = earlier career win % on this surface minus earlier overall win % >= +GAP, weak = <= -GAP,
  with MIN_SURF+ earlier matches on the surface and MIN_ALL+ overall. Spots: own specialist,
  opponent specialist, own weak, opponent weak.

Each spot is bet at the Pinnacle closing price, -170 to +300 (owner's range), as a dog (+100..+300),
a favorite (-170..-101) and at any price in range, per tour and pooled. Tuning 2012-2019, blind 2021 on
(2020 left out, the COVID tour). Earlier matches only. Luck control: random tenths of all bets through
the same bar. Data: data/lines/tennis/hist_odds.csv.gz (tennis-data.co.uk results with closing odds).
"""

from __future__ import annotations

import csv
import gzip
import random
from collections import defaultdict
from datetime import date
from pathlib import Path

from .nflhist import PROVEN_BETS, Record
from .tennishist import _f, to_american

STUDY = "67 tennis surface switch / specialist"
TUNE = (2012, 2019)
BLIND_FIRST = 2021
LO, HI = 1.588, 4.0  # -170 .. +300 in decimal odds
SWITCH_DAYS = 35
GAP = 0.10
MIN_SURF, MIN_ALL = 20, 40
ROUND_ORDER = {"1st Round": 1, "2nd Round": 2, "3rd Round": 3, "4th Round": 4, "Round Robin": 5,
               "Quarterfinals": 6, "Semifinals": 7, "The Final": 8}
SPOTS = ("own switched surface vs settled opponent", "opponent switched surface vs own settled",
         "own surface specialist", "opponent surface specialist", "own weak on surface", "opponent weak on surface")


def load_rows(path: Path) -> list[dict]:
    """Every match (retirements included, for history) in play order: tournament date, then round."""
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if (r.get("winner") or "").strip() and (r.get("loser") or "").strip()]
    rows.sort(key=lambda r: (r["date"], r["tour"], r.get("tourney", ""), ROUND_ORDER.get(r.get("round", ""), 0)))
    return rows


def event_key(r: dict) -> tuple:
    """One tournament: its name and season. The archive's date is the MATCH date, so (date, name)
    would make every round a new tournament (bug fixed 2026-12-10)."""
    return (r.get("tourney", "").strip(), str(r.get("season", "")).strip())


def surface(r: dict) -> str:
    return (r.get("surface") or "Hard").strip() or "Hard"


class History:
    """Each player's earlier tournaments and win/loss record, overall and by surface."""

    def __init__(self):
        self.last_event: dict[tuple, tuple] = {}  # (tour, player) -> (event key, date, surface) of the latest tournament
        self.rec: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])  # (tour, player, surface|"all") -> [won, played]

    def state(self, tour: str, player: str, event: tuple, surf: str, day: date) -> dict:
        last = self.last_event.get((tour, player))
        switch = None  # None: not his first match here, or no tournament in the last SWITCH_DAYS days
        if last and last[0] != event and (day - last[1]).days <= SWITCH_DAYS:
            switch = "switched" if last[2] != surf else "settled"
        s_w, s_n = self.rec[(tour, player, surf)]
        a_w, a_n = self.rec[(tour, player, "all")]
        gap = (s_w / s_n - a_w / a_n) if s_n >= MIN_SURF and a_n >= MIN_ALL else None
        return {"switch": switch, "gap": gap}

    def add(self, tour: str, player: str, event: tuple, surf: str, day: date, won: bool) -> None:
        last = self.last_event.get((tour, player))
        if not last or last[0] != event:
            self.last_event[(tour, player)] = (event, day, surf)
        for key in (surf, "all"):
            r = self.rec[(tour, player, key)]
            r[0] += won
            r[1] += 1


def spots(own: dict, opp: dict) -> list[str]:
    out = []
    if own["switch"] == "switched" and opp["switch"] == "settled":
        out.append(SPOTS[0])
    if opp["switch"] == "switched" and own["switch"] == "settled":
        out.append(SPOTS[1])
    if own["gap"] is not None and own["gap"] >= GAP:
        out.append(SPOTS[2])
    if opp["gap"] is not None and opp["gap"] >= GAP:
        out.append(SPOTS[3])
    if own["gap"] is not None and own["gap"] <= -GAP:
        out.append(SPOTS[4])
    if opp["gap"] is not None and opp["gap"] <= -GAP:
        out.append(SPOTS[5])
    return out


def _arm(season: int) -> str | None:
    if TUNE[0] <= season <= TUNE[1]:
        return "in_sample"
    return "blind" if season >= BLIND_FIRST else None


def verdict(rec: dict) -> str:
    b, t = rec["blind"], rec["in_sample"]
    if not (b.proven and (t.flat_roi or 0) > 0):
        return ""
    return "STRONG" if t.bets >= PROVEN_BETS and t.flat_roi - (t.se or 0) > 0 else "PROVEN"


def run(path: Path, random_n: int = 100, seed: int = 67) -> dict:
    rows = load_rows(path)
    hist = History()
    rng = random.Random(seed)
    recs: dict = {}
    control: dict = {}

    def put(book, key, arm, price, res):
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for r in rows:
        tour, w, l = r["tour"], r["winner"].strip(), r["loser"].strip()
        surf, day = surface(r), date.fromisoformat(r["date"][:10])
        event = event_key(r)
        st = {w: hist.state(tour, w, event, surf, day), l: hist.state(tour, l, event, surf, day)}
        arm = _arm(int(r["season"]))
        pw, pl = _f(r.get("psw")), _f(r.get("psl"))
        if arm and pw and pl and (r.get("comment") or "").strip() in ("Completed", ""):
            draws = [rng.random() < 0.1 for _ in range(random_n)]
            for me, them, dec, won in ((w, l, pw, 1.0), (l, w, pl, 0.0)):
                if not LO <= dec <= HI:
                    continue
                price = to_american(dec)
                band = "dog" if dec >= 2.0 else "fav"
                for k in range(random_n):
                    if draws[k]:
                        put(control, f"random {k}", arm, price, won)
                for s in spots(st[me], st[them]):
                    for t in (tour, "both tours"):
                        for b in (band, "any price"):
                            put(recs, (t, f"{b}: {s}"), arm, price, won)
        for p, won in ((w, True), (l, False)):
            hist.add(tour, p, event, surf, day, won)

    out = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(v),
            **{a: v[a].to_dict() for a in v}} for k, v in sorted(recs.items())]
    fakes = [verdict(v) for v in control.values()]
    return {"rows": out, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                     "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    lines = [f"Tennis surface switch / specialist (Pinnacle close, tuning {TUNE[0]}-{TUNE[1]}, blind {BLIND_FIRST}+)"]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        f = lambda x: "-" if x["flat_roi"] is None else f"{x['flat_roi']:+.1%} (±{(x['se'] or 0):.1%})"
        lines.append(f"  {r['sport']:10s} {r['variant']:55s} tuning {t['bets']:5d} {f(t):18s} | blind {b['bets']:5d} "
                     f"{f(b):18s} {r['verdict']}")
    c = res["control"]
    lines.append(f"  luck control: {c['proven']}/{c['spots']} random spots pass the same bar")
    return "\n".join(lines)
