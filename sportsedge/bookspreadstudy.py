"""Book disagreement: when the sportsbooks don't agree on a game, who is right? (study of 2026-12-19)

Idea: price shopping (shopstudy) proved that betting AGAINST a lone soft book at its own price
pays in football. Two questions on the same free archive were never asked:
  1. Dispersion: when the books disagree a lot about a game (wide spread of their no-vig win
     chances), is the game more uncertain than the consensus price says, so the dog wins more
     often than its price (or the favorite less)? And when every book agrees, is the price tight?
  2. The lone mover: when ONE book sits 2+ points away from every other book's median, is that
     book leading the market (moving first on news / sharp money) or just slow? Following it means
     betting the side it likes at the OTHER books' median price (the price you could still get);
     fading it means betting the other side at the others' median price. Also asked per book:
     does one particular shop (offshore market makers like BetOnline / LowVig / Bookmaker /
     Circa, or the big US books) lead when it moves alone?
Everything is bet at the median price of the books (or of the other books), never the best one,
so price shopping's own edge is not counted again.

Cuts fixed up front, never tuned: dispersion = standard deviation of the books' no-vig home win
chances; high / low = top / bottom 20% of TUNING-season games (per sport and snapshot hour).
Lone mover = the book furthest from the others' median, 2+ points away (DEV), 5+ books.
Bet kinds by median price: dog +100..+220, lock-price favorite -170..-120; follow / fade any price
from -170 to +300 (owner's limits).

Data: odds_history/americanfootball_{nfl,ncaaf}.jsonl.gz and games/{nfl,ncaaf}/*.csv from the
public archive D503therapper/autonomous-crypto-engine (the shop study's data), snapshots 24h and
6h before kickoff. Seasons through 2022 tune, 2023 on are blind.
Luck control: random sides on a random tenth of games at the median price, 100 per sport and hour,
through the same bar.
"""

from __future__ import annotations

import random
import statistics
from pathlib import Path

from .shopstudy import TUNE_LAST, _dec, _record, games, proven

STUDY = "77 book disagreement and the lone mover"
SPORTS = ("nfl", "ncaaf")
HOURS = (24, 6)
CUT = 0.2
DEV = 0.02
MIN_BOOKS = 5
MIN_BOOK_BETS = 40  # per-book variants need this many tuning bets to be reported at all


def fair(books: dict) -> dict:
    """book -> no-vig home win chance."""
    out = {}
    for b, (ph, pa) in books.items():
        qh, qa = 1 / _dec(ph), 1 / _dec(pa)
        out[b] = qh / (qh + qa)
    return out


def med_price(books: dict, home: bool, skip: str | None = None) -> float | None:
    """Median American price for one side, as decimal-equivalent median (skip one book)."""
    xs = [_dec(v[0] if home else v[1]) for b, v in books.items() if b != skip]
    if not xs:
        return None
    d = statistics.median(xs)
    return round((d - 1) * 100 if d >= 2 else -100 / (d - 1), 2)


def dispersion(books: dict) -> float:
    f = list(fair(books).values())
    return statistics.pstdev(f) if len(f) > 1 else 0.0


def lone_mover(books: dict):
    """(book, home side it likes?, deviation) of the book furthest from the others' median, or None."""
    if len(books) < MIN_BOOKS:
        return None
    f = fair(books)
    best = None
    for b, v in f.items():
        m = statistics.median(x for k, x in f.items() if k != b)
        d = v - m
        if abs(d) >= DEV and (best is None or abs(d) > abs(best[2])):
            best = (b, d > 0, d)
    return best


def _kind(p: float | None) -> str | None:
    if p is None:
        return None
    if 100 <= p <= 220:
        return "dog ML"
    if -170 <= p <= -120:
        return "lock-price fav ML"
    return None


def _res(p: float, won: bool) -> float:
    return _dec(p) - 1 if won else -1.0


def spots_for(g: dict, cut: dict) -> tuple[list, list]:
    """-> (spot bets [(variant, profit)], every side bet [profit]) for one game snapshot."""
    books = g["books"]
    spots, every = [], []
    disp = dispersion(books)
    for home in (True, False):
        p = med_price(books, home)
        k = _kind(p)
        won = g["home_won"] == home
        if p is not None and -170 <= p <= 300:
            every.append(_res(p, won))
        if k:
            if disp >= cut["hi"]:
                spots.append((f"{k}: books disagree (top 20%)", _res(p, won)))
            elif disp <= cut["lo"]:
                spots.append((f"{k}: books agree (bottom 20%)", _res(p, won)))
    lm = lone_mover(books)
    if lm:
        b, likes_home, _ = lm
        for tag, home in (("follow", likes_home), ("fade", not likes_home)):
            p = med_price(books, home, skip=b)
            if p is None or not -170 <= p <= 300:
                continue
            r = _res(p, g["home_won"] == home)
            spots.append((f"{tag} the lone mover", r))
            k = _kind(p)
            if k:
                spots.append((f"{tag} the lone mover: {k}", r))
            spots.append((f"{tag} {b} when it moves alone", r))
    return spots, every


def cutoffs(gs: list[dict]) -> dict:
    vals = sorted(dispersion(g["books"]) for g in gs if g["season"] <= TUNE_LAST)
    if not vals:
        return {"lo": 0.0, "hi": 1.0}
    q = lambda x: vals[min(len(vals) - 1, max(0, int(x * len(vals))))]  # noqa: E731
    return {"lo": q(CUT), "hi": q(1 - CUT)}


def study(gs: list[dict], sport: str, hours: int, recs: dict, control: list, rng: random.Random,
          n_random: int = 100) -> None:
    gs = [g for g in gs if len(g["books"]) >= MIN_BOOKS]
    cut = cutoffs(gs)
    ctl = [{"tune": [], "blind": []} for _ in range(n_random)]
    for g in gs:
        arm = "tune" if g["season"] <= TUNE_LAST else "blind"
        spots, every = spots_for(g, cut)
        for v, r in spots:
            for key in ((sport, hours, v), ("football", hours, v)):
                recs.setdefault(key, {"tune": [], "blind": []})[arm].append(r)
        for c in ctl:
            if every and rng.random() < 0.1:
                c[arm].append(rng.choice(every))
    control.extend(ctl)


def run(folder: Path, sports=SPORTS, hours=HOURS, random_n: int = 100, seed: int = 77) -> dict:
    recs: dict = {}
    control: list = []
    rng = random.Random(seed)
    for sport in sports:
        for h in hours:
            study(games(folder, sport, h), sport, h, recs, control, rng, random_n)
    rows = []
    for (sport, h, v), r in sorted(recs.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        t, b = _record(r["tune"]), _record(r["blind"])
        per_book = v.endswith("when it moves alone")
        if per_book and (sport != "football" or t["bets"] < MIN_BOOK_BETS):
            continue  # per-book variants: pooled football only, and only books seen enough
        rows.append({"study": STUDY, "sport": sport, "hours": h, "variant": v,
                     "in_sample": t, "blind": b, "proven": proven(t, b)})
    fakes = [proven(_record(c["tune"]), _record(c["blind"])) for c in control]
    return {"rows": rows, "control": {"spots": len(fakes), "passed": sum(fakes)}}


def report(res: dict) -> str:
    def f(r):
        return f"{r['bets']} {r['roi']:+.1%} (±{r['se']:.1%})" if r["roi"] is not None else f"{r['bets']}"

    out = ["Book disagreement and the lone mover (NFL / college football moneylines, median price)"]
    for r in res["rows"]:
        out.append(f"  {r['sport']:8} {r['hours']:>2}h {r['variant'][:48]:48} tune {f(r['in_sample']):24} "
                   f"blind {f(r['blind'])}" + ("  PROVEN" if r["proven"] else ""))
    c = res["control"]
    out.append(f"  {sum(r['proven'] for r in res['rows'])} of {len(res['rows'])} passed; "
               f"luck control: {c['passed']}/{c['spots']} random spots pass the same bar")
    return "\n".join(out)


__all__ = ["run", "report", "fair", "dispersion", "lone_mover", "med_price", "spots_for"]
