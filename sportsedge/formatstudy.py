"""Tennis match format and stage: does the market under-rate how much best of 5 helps the favorite?
(study of 2026-12-11)

Idea: the longer the match, the less room for a fluke, so the better player wins more often in best
of 5 (men's Grand Slams) than in best of 3. Books know this, but do they price it fully? And do the
big stages (Slams, Masters/1000s) price differently from the small 250/500 events, where lines get
less attention? The women's Slams are best of 3 on the same big stage, so they split the FORMAT
effect (ATP Slams) from the STAGE effect (WTA Slams).

Cuts fixed up front, never tuned:
- level: "Slam" (Grand Slam), "1000" (ATP Masters 1000, WTA1000), "small" (ATP250/500, WTA
  International/Premier/250/500). Tour finals left out (round robin, eight players).
- round: early (1st and 2nd round, where the top seeds meet qualifiers and the field is deep) or
  late (3rd round on), and all rounds.
- format: best of 5 vs best of 3 comes with the level (only ATP Slams are best of 5).
- price: a dog (+100..+300) or a favorite (-170..-101) at the Pinnacle closing price, the owner's range.

Bets at the Pinnacle closing price, completed matches only. Tuning 2012-2019, blind 2021 on (2020 left
out, the COVID tour). Luck control: random tenths of all bets through the same bar.
Data: data/lines/tennis/hist_odds.csv.gz (tennis-data.co.uk results with closing odds).
"""

from __future__ import annotations

import random
from pathlib import Path

from .nflhist import Record
from .surfacestudy import BLIND_FIRST, HI, LO, TUNE, _arm, load_rows, verdict
from .tennishist import _f, to_american

STUDY = "69 tennis format and stage"
EARLY_ROUNDS = ("1st Round", "2nd Round")
SLAM = ("Grand Slam",)
THOUSAND = ("Masters 1000", "WTA1000")
SKIP = ("Masters Cup", "Tour Championships")


def level(series: str) -> str | None:
    s = (series or "").strip()
    if s in SKIP or not s:
        return None
    if s in SLAM:
        return "Slam"
    return "1000" if s in THOUSAND else "small"


def spots(r: dict) -> list[str]:
    """The (level, round) cells one match falls in, e.g. 'Slam early', 'Slam all rounds'."""
    lv = level(r.get("series", ""))
    if lv is None:
        return []
    rd = "early" if (r.get("round") or "").strip() in EARLY_ROUNDS else "late"
    bo = "bo5" if str(r.get("bo", "")).strip() == "5" else "bo3"
    return [f"{lv} {bo} {rd}", f"{lv} {bo} all rounds"]


def run(path: Path, random_n: int = 100, seed: int = 69) -> dict:
    rows = load_rows(path)
    rng = random.Random(seed)
    recs: dict = {}
    control: dict = {}

    def put(book, key, arm, price, res):
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for r in rows:
        arm = _arm(int(r["season"]))
        pw, pl = _f(r.get("psw")), _f(r.get("psl"))
        if not (arm and pw and pl) or (r.get("comment") or "").strip() not in ("Completed", ""):
            continue
        cells = spots(r)
        if not cells:
            continue
        draws = [rng.random() < 0.1 for _ in range(random_n)]
        for dec, won in ((pw, 1.0), (pl, 0.0)):
            if not LO <= dec <= HI:
                continue
            price = to_american(dec)
            band = "dog" if dec >= 2.0 else "fav"
            for k in range(random_n):
                if draws[k]:
                    put(control, f"random {k}", arm, price, won)
            for c in cells:
                put(recs, (r["tour"], f"{band}: {c}"), arm, price, won)

    out = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(v),
            **{a: v[a].to_dict() for a in v}} for k, v in sorted(recs.items())]
    fakes = [verdict(v) for v in control.values()]
    return {"rows": out, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                     "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    lines = [f"Tennis format and stage (Pinnacle close, tuning {TUNE[0]}-{TUNE[1]}, blind {BLIND_FIRST}+)"]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        f = lambda x: "-" if x["flat_roi"] is None else f"{x['flat_roi']:+.1%} (±{(x['se'] or 0):.1%})"
        lines.append(f"  {r['sport']:5s} {r['variant']:32s} tuning {t['bets']:5d} {f(t):18s} | blind {b['bets']:5d} "
                     f"{f(b):18s} {r['verdict']}")
    c = res["control"]
    lines.append(f"  {sum(1 for r in res['rows'] if r['verdict'])} of {len(res['rows'])} passed; "
                 f"luck control: {c['proven']}/{c['spots']} random spots pass the same bar")
    return "\n".join(lines)
