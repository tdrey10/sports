"""Holiday games: do prices go soft around the big holidays? (study of 2026-12-31)

Idea: holiday games are odd ones. The road team is away from family, routines and travel are off, and casual
money floods the big TV slots, so the price could lean the wrong way. Earlier studies split seasons by month,
games played, weekday and playoffs; nobody had looked at the holidays themselves.

Windows, fixed up front and never tuned (Eastern dates):
- Thanksgiving: Wednesday through Sunday. Christmas: Dec 22-27. New Year's: Dec 31-Jan 2.
- Baseball: Memorial Day and Labor Day weekends (Friday-Monday) and July 3-5.
Bets at the closing price: home and road +100..+220 dog ML, home and road -170..-120 favorite ML, over, under.
Seasons through 2021 tune, 2022 on are blind.
Luck control: fake holidays. Each window slides 2 to 13 whole weeks either way (same length, same weekdays),
skipping real holiday dates, through the same bar. Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .linestudies import PROVEN_BETS, SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record
from .rolestudy import is_lock_price, z_blind

STUDY = "88 holiday games"
ET = ZoneInfo("America/New_York")
WINTER = ("Thanksgiving", "Christmas", "New Year's")
SUMMER = ("Memorial Day", "July 4", "Labor Day")
HOLIDAYS = {"nfl": WINTER, "ncaaf": WINTER, "nba": WINTER, "ncaab": WINTER, "nhl": WINTER, "mlb": SUMMER}
SHIFTS = [w * 7 for w in range(-13, 14) if abs(w) >= 2]


def _span(name: str, year: int) -> tuple[date, date]:
    """(first, last) day of the holiday window that starts in ``year``."""
    if name == "Thanksgiving":
        nov1 = date(year, 11, 1)
        thu = nov1 + timedelta(days=(3 - nov1.weekday()) % 7 + 21)
        return thu - timedelta(days=1), thu + timedelta(days=3)
    if name == "Christmas":
        return date(year, 12, 22), date(year, 12, 27)
    if name == "New Year's":
        return date(year, 12, 31), date(year + 1, 1, 2)
    if name == "Memorial Day":
        mon = date(year, 5, 31) - timedelta(days=date(year, 5, 31).weekday())
        return mon - timedelta(days=3), mon
    if name == "July 4":
        return date(year, 7, 3), date(year, 7, 5)
    mon = date(year, 9, 1) + timedelta(days=-date(year, 9, 1).weekday() % 7)  # Labor Day
    return mon - timedelta(days=3), mon


def in_window(name: str, day: date) -> bool:
    return any(a <= day <= b for a, b in (_span(name, y) for y in (day.year - 1, day.year)))


def bets(g: G) -> list[tuple[str, float, float]]:
    """(bet kind, price, result) for everything we would price in this game."""
    out = []
    if not g.neutral:
        for side, who in (("home", "home"), ("away", "road")):
            p = g.ml.get(side)
            if _dog(p, *SMALL_DOG):
                out.append((f"{who} dog ML", p, g.won(side)))
            elif is_lock_price(p):
                out.append((f"{who} lock-price fav ML", p, g.won(side)))
    if g.total is not None:
        d = g.hs + g.as_ - g.total
        for side, m in (("over", d), ("under", -d)):
            if g.total_odds.get(side) is not None:
                out.append((side, g.total_odds[side], 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict) -> None:
    names = HOLIDAYS[sport]
    tags: dict[date, list] = {}  # day -> the real (shift 0) and fake windows it sits in
    for g in games:
        day = g.start.astimezone(ET).date()
        if day not in tags:
            real = [(n, 0) for n in names if in_window(n, day)]
            tags[day] = real or [(n, s) for n in names for s in SHIFTS if in_window(n, day - timedelta(days=s))]
        if not tags[day]:
            continue
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        for kind, price, res in bets(g):
            for name, shift in tags[day]:
                book, key = (control, (sport, name, kind, shift)) if shift else (recs, (sport, f"{kind}: {name}"))
                book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)


def run(lines_dir: Path, sports=tuple(HOLIDAYS)) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
            study(load(folder, sport), sport, recs, control)
    rows = []
    for key, r in sorted(recs.items()):
        z = z_blind(r)
        rows.append({"study": STUDY, "sport": key[0], "variant": key[1], "verdict": verdict(r, key[1]),
                     "z_blind": None if z is None else round(z, 2), **{a: r[a].to_dict() for a in r}})
    # Only spots with enough blind bets to pass count, real and fake alike.
    fakes = [verdict(r) for r in control.values() if r["blind"].bets >= PROVEN_BETS]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    def cell(d: dict) -> str:
        return f"{d['bets']:5} {d['flat_roi'] or 0:+6.1%} (±{d['se'] or 0:.1%})"

    lines = [f"{r['sport']:6}{r['variant']:38} tune {cell(r['in_sample'])}  blind {cell(r['blind'])}  "
             f"z {r['z_blind']} {r['verdict']}" for r in res["rows"]]
    c, big = res["control"], sum(r["blind"]["bets"] >= PROVEN_BETS for r in res["rows"])
    luck = big * c["proven"] / c["spots"] if c["spots"] else 0
    return "\n".join(lines + [f"{sum(bool(r['verdict']) for r in res['rows'])} of {len(res['rows'])} passed ({big} had "
                              f"{PROVEN_BETS}+ blind bets). Fake holidays: {c['proven']}/{c['spots']} pass ({c['strong']} "
                              f"strong), so luck alone gives ~{luck:.1f}"])


if __name__ == "__main__":
    print(report(run(Path("data/lines/espn"))))
