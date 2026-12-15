"""Tennis tiebreak and close-match luck: is a player's lucky run priced as skill? (study of 2026-12-15)

Idea: in tennis, who wins a tiebreak is close to a coin flip once you know who is the better player
(tiebreak records regress hard toward 50%), and a player's match record can run ahead of (or behind)
the share of GAMES he actually won. A player who has been winning tiebreaks or stealing close matches
looks hotter on his record than his tennis says; one losing them looks colder. If prices lean on the
record, back the unlucky player and fade the lucky one. Like hockey PDO (2026-11-28) and the shooting
and finishing luck studies, but tennis was never tested for it.

Per player and tour, from his last WINDOW earlier completed matches (MIN_MATCHES+ needed), earlier only:
- tiebreak record: tiebreaks won / played (a 7-6 set), MIN_TB+ played. Lucky = TB_HI+ won,
  unlucky = TB_LO or less (cuts fixed up front, never tuned).
- record luck: match win % minus the win % his game share predicts. The line win% = a + b * game share
  is fit on tuning seasons only; lucky / unlucky = top / bottom CUT of tuning-season luck values.
Spots for the bet side: own lucky / unlucky and opponent lucky / unlucky for each kind, plus
"luck gap": own unlucky (either kind) vs an opponent lucky (either kind).
Each spot is bet at the Pinnacle closing price, -170 to +300 (owner's range), as a dog (+100..+300),
a favorite (-170..-101) and at any price in range, per tour and pooled. Tuning 2012-2019, blind 2021 on
(2020 left out, the COVID tour). Luck control: random tenths of all bets through the same bar.
Data: data/lines/tennis/hist_odds.csv.gz (tennis-data.co.uk results with closing odds).
"""

from __future__ import annotations

import random
from collections import defaultdict, deque
from pathlib import Path

from .lastroundstudy import _int
from .nflhist import Record
from .surfacestudy import BLIND_FIRST, HI, LO, TUNE, _arm, load_rows, verdict
from .tennishist import _f, to_american

STUDY = "73 tennis tiebreak and record luck"
WINDOW, MIN_MATCHES = 20, 10
MIN_TB = 5
TB_HI, TB_LO = 0.70, 0.30
CUT = 0.2
KINDS = ("tiebreak", "record")
SPOTS = tuple(f"{who} {kind} {how}" for kind in KINDS for who in ("own", "opponent") for how in ("lucky", "unlucky")) \
    + ("luck gap: own unlucky vs opponent lucky",)


def sets_of(r: dict) -> list[tuple[int, int]]:
    """(winner games, loser games) per played set."""
    out = []
    for i in range(1, 6):
        a, b = r.get(f"w{i}"), r.get(f"l{i}")
        if a in (None, "") or b in (None, ""):
            continue
        out.append((_int(a), _int(b)))
    return out


def match_line(r: dict, won: bool) -> dict:
    """One completed match from one player's side: won, tiebreaks won/played, games won/played."""
    tbw = tbp = gw = gp = 0
    for a, b in sets_of(r):
        mine, theirs = (a, b) if won else (b, a)
        gw, gp = gw + mine, gp + mine + theirs
        if {mine, theirs} == {7, 6}:
            tbp += 1
            tbw += mine == 7
    return {"won": 1.0 if won else 0.0, "tbw": tbw, "tbp": tbp, "gw": gw, "gp": gp}


def state(hist: deque) -> dict | None:
    """Window stats before a match; None when too few matches."""
    if len(hist) < MIN_MATCHES:
        return None
    gp = sum(m["gp"] for m in hist)
    tbp = sum(m["tbp"] for m in hist)
    return {"win": sum(m["won"] for m in hist) / len(hist),
            "gs": sum(m["gw"] for m in hist) / gp if gp else None,
            "tb": sum(m["tbw"] for m in hist) / tbp if tbp >= MIN_TB else None}


def fit_line(points: list[tuple[float, float]]) -> tuple[float, float]:
    """Least squares win% = a + b * game share."""
    n = len(points)
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    b = sum((x - mx) * (y - my) for x, y in points) / sxx if sxx else 0.0
    return my - b * mx, b


def quantile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, int(q * len(s))))]


def labels(st: dict | None, line: tuple[float, float], cuts: tuple[float, float]) -> dict:
    """{kind: 'lucky' | 'unlucky'} for one side."""
    out = {}
    if st is None:
        return out
    if st["tb"] is not None:
        if st["tb"] >= TB_HI:
            out["tiebreak"] = "lucky"
        elif st["tb"] <= TB_LO:
            out["tiebreak"] = "unlucky"
    if st["gs"] is not None:
        luck = st["win"] - (line[0] + line[1] * st["gs"])
        if luck >= cuts[1]:
            out["record"] = "lucky"
        elif luck <= cuts[0]:
            out["record"] = "unlucky"
    return out


def spots(own: dict, opp: dict) -> list[str]:
    out = []
    for kind in KINDS:
        if kind in own:
            out.append(f"own {kind} {own[kind]}")
        if kind in opp:
            out.append(f"opponent {kind} {opp[kind]}")
    if "unlucky" in own.values() and "lucky" in opp.values():
        out.append(SPOTS[-1])
    return out


def run(path: Path, random_n: int = 100, seed: int = 73) -> dict:
    rows = load_rows(path)
    hist: dict[tuple, deque] = defaultdict(lambda: deque(maxlen=WINDOW))
    pending = []  # (row, winner state, loser state), states taken before the match
    for r in rows:
        tour, w, l = r["tour"], r["winner"].strip(), r["loser"].strip()
        completed = (r.get("comment") or "").strip() in ("Completed", "")
        pending.append((r, state(hist[(tour, w)]), state(hist[(tour, l)]), completed))
        if completed and sets_of(r):
            hist[(tour, w)].append(match_line(r, True))
            hist[(tour, l)].append(match_line(r, False))

    # Fit the record-luck line and its cuts on tuning seasons only.
    pts = [(s["gs"], s["win"]) for r, sw, sl, _ in pending if _arm(int(r["season"])) == "in_sample"
           for s in (sw, sl) if s and s["gs"] is not None]
    line = fit_line(pts)
    lucks = [y - (line[0] + line[1] * x) for x, y in pts]
    cuts = (quantile(lucks, CUT), quantile(lucks, 1 - CUT))

    rng = random.Random(seed)
    recs: dict = {}
    control: dict = {}

    def put(book, key, arm, price, res):
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for r, sw, sl, completed in pending:
        arm = _arm(int(r["season"]))
        pw, pl = _f(r.get("psw")), _f(r.get("psl"))
        if not (arm and pw and pl and completed):
            continue
        tour = r["tour"]
        lw, ll = labels(sw, line, cuts), labels(sl, line, cuts)
        draws = [rng.random() < 0.1 for _ in range(random_n)]
        for own, opp, dec, won in ((lw, ll, pw, 1.0), (ll, lw, pl, 0.0)):
            if not LO <= dec <= HI:
                continue
            price = to_american(dec)
            band = "dog" if dec >= 2.0 else "fav"
            for k in range(random_n):
                if draws[k]:
                    put(control, f"random {k}", arm, price, won)
            for s in spots(own, opp):
                for t in (tour, "both tours"):
                    for b in (band, "any price"):
                        put(recs, (t, f"{b}: {s}"), arm, price, won)

    out = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(v),
            **{a: v[a].to_dict() for a in v}} for k, v in sorted(recs.items())]
    fakes = [verdict(v) for v in control.values()]
    return {"rows": out, "line": {"a": round(line[0], 4), "b": round(line[1], 4)},
            "cuts": [round(c, 4) for c in cuts],
            "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x), "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    lines = [f"Tennis tiebreak and record luck (Pinnacle close, tuning {TUNE[0]}-{TUNE[1]}, blind {BLIND_FIRST}+); "
             f"win% = {res['line']['a']:+.3f} + {res['line']['b']:.3f} x game share, luck cuts {res['cuts']}"]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        f = lambda x: "-" if x["flat_roi"] is None else f"{x['flat_roi']:+.1%} (±{(x['se'] or 0):.1%})"
        lines.append(f"  {r['sport']:10s} {r['variant']:52s} tuning {t['bets']:5d} {f(t):18s} | blind {b['bets']:5d} "
                     f"{f(b):18s} {r['verdict']}")
    c = res["control"]
    lines.append(f"  luck control: {c['proven']}/{c['spots']} random spots pass the same bar")
    return "\n".join(lines)


__all__ = ["run", "report", "match_line", "state", "labels", "spots", "fit_line", "SPOTS"]
