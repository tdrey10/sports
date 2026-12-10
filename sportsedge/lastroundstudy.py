"""Tennis last-round hangover: does HOW a player won his previous round mislead the next price?
(study of 2026-12-10)

Idea: inside a tournament every player in round N+1 won round N, but not all wins are alike. A
player who just went the distance (a deciding set) or played a long match may carry tired legs the
price misses; a player who just pulled a big upset may be overbought on the headline (or the market
may be slow to believe him); a player who got through on a retirement or walkover got a free day.

Cuts fixed up front, never tuned (previous match = the player's previous match in THIS tournament):
- distance = the previous match went to a deciding set (3 sets in best of 3, 5 in best of 5);
  "straight" = it finished in straight sets. Spots: own distance vs opponent straight, and reverse.
- long = the previous match had LONG_BO3+ games (best of 3) or LONG_BO5+ (best of 5). Own / opponent.
- upset = the player won the previous match at a Pinnacle closing price of UPSET_DEC+ decimal (+200 or
  longer). Own / opponent.
- free pass = the previous match ended in a retirement or walkover, opponent's previous was completed.
  Own / opponent.

Each spot is bet at the Pinnacle closing price, -170 to +300 (owner's range), as a dog (+100..+300),
a favorite (-170..-101) and at any price in range, per tour and pooled. Tuning 2012-2019, blind 2021 on
(2020 left out, the COVID tour). Earlier matches only. Luck control: random tenths of all bets through
the same bar. Data: data/lines/tennis/hist_odds.csv.gz (tennis-data.co.uk results with closing odds).
"""

from __future__ import annotations

import random
from pathlib import Path

from .surfacestudy import BLIND_FIRST, HI, LO, TUNE, _arm, event_key, load_rows, verdict
from .nflhist import Record
from .tennishist import _f, to_american

STUDY = "68 tennis last-round hangover"
LONG_BO3, LONG_BO5 = 30, 48
UPSET_DEC = 3.0
SPOTS = ("own went the distance vs opponent in straight sets", "opponent went the distance vs own straight sets",
         "own long last match", "opponent long last match",
         "own upset winner last round", "opponent upset winner last round",
         "own free pass (retirement/walkover)", "opponent free pass (retirement/walkover)")


def _int(x) -> int:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def match_info(r: dict) -> dict:
    """What the winner's match looked like, from the winner's side."""
    bo = _int(r.get("bo")) or 3
    sets = _int(r.get("wsets")) + _int(r.get("lsets"))
    games = sum(_int(r.get(f"{s}{i}")) for s in ("w", "l") for i in range(1, 6))
    comment = (r.get("comment") or "").strip()
    completed = comment in ("Completed", "")
    return {"completed": completed,
            "distance": completed and sets == bo,
            "straight": completed and sets == (bo + 1) // 2,
            "long": completed and games >= (LONG_BO5 if bo >= 5 else LONG_BO3),
            "upset": (_f(r.get("psw")) or 0) >= UPSET_DEC,
            "free": not completed}


def spots(own: dict | None, opp: dict | None) -> list[str]:
    """Spots for 'own' given each side's previous match in this tournament (None: first match here)."""
    if own is None or opp is None:
        return []
    out = []
    if own["distance"] and opp["straight"]:
        out.append(SPOTS[0])
    if opp["distance"] and own["straight"]:
        out.append(SPOTS[1])
    if own["long"]:
        out.append(SPOTS[2])
    if opp["long"]:
        out.append(SPOTS[3])
    if own["upset"]:
        out.append(SPOTS[4])
    if opp["upset"]:
        out.append(SPOTS[5])
    if own["free"] and opp["completed"]:
        out.append(SPOTS[6])
    if opp["free"] and own["completed"]:
        out.append(SPOTS[7])
    return out


def run(path: Path, random_n: int = 100, seed: int = 68) -> dict:
    rows = load_rows(path)
    last: dict[tuple, tuple] = {}  # (tour, player) -> (event, match info) of his latest win
    rng = random.Random(seed)
    recs: dict = {}
    control: dict = {}

    def put(book, key, arm, price, res):
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    def prev(tour, p, event):
        x = last.get((tour, p))
        return x[1] if x and x[0] == event else None

    for r in rows:
        tour, w, l = r["tour"], r["winner"].strip(), r["loser"].strip()
        event = event_key(r)
        st = {w: prev(tour, w, event), l: prev(tour, l, event)}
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
        last[(tour, w)] = (event, match_info(r))
        last.pop((tour, l), None)

    out = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(v),
            **{a: v[a].to_dict() for a in v}} for k, v in sorted(recs.items())]
    fakes = [verdict(v) for v in control.values()]
    return {"rows": out, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                     "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    lines = [f"Tennis last-round hangover (Pinnacle close, tuning {TUNE[0]}-{TUNE[1]}, blind {BLIND_FIRST}+)"]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        f = lambda x: "-" if x["flat_roi"] is None else f"{x['flat_roi']:+.1%} (±{(x['se'] or 0):.1%})"
        lines.append(f"  {r['sport']:10s} {r['variant']:62s} tuning {t['bets']:5d} {f(t):18s} | blind {b['bets']:5d} "
                     f"{f(b):18s} {r['verdict']}")
    c = res["control"]
    lines.append(f"  luck control: {c['proven']}/{c['spots']} random spots pass the same bar")
    return "\n".join(lines)
