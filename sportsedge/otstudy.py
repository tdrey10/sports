"""Overtime hangover, tested blind (study of 2026-12-17).

Idea: a game that goes to overtime means extra minutes on the starters' legs, often the night before
another game in the daily sports (NBA, NHL, college hoops). Betting lore says the team off an OT game
is flat next time out, worse when it is on a back-to-back, and the team that LOST in OT is deflated.
Closing prices may only see the box score (a 1-point or 1-goal game), not the extra period. Never
tested before (the log had rest, back-to-backs, close games and blown leads, but never overtime).

Data: which games went to overtime comes from ESPN's free scoreboard (status.period beyond the
regulation periods; NHL period 5 = shootout), saved to data/ot/<sport>.json as the overtime game ids
plus the months/days checked. Closing lines: data/lines/espn/<sport> 2018+ (tune through TUNE_LAST,
blind after). A side's "last game" = its previous game of the same season, earlier start only.

Rerun: `hambino ot-study --fetch` (watch spots in WATCH; the live board never reads this).

Spots, fixed up front and never tuned, for the bet side:
  side off OT / side off OT on a back-to-back (next calendar day, daily sports only) /
  side lost its last game in OT / side won its last game in OT /
  opponent off OT (side not) / opponent off OT on a back-to-back (side not on one).
Totals: a team off OT / both off OT, over and under.
Bets at the real closing price: +100..+220 dog ML, -170..-120 lock-price favorite ML, spread
(NFL/NBA/NCAAB). Luck control: random tenths of all those bets through the same bar.
"""

from __future__ import annotations

import json
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .formtrendstudy import DOG, LOCK, cover
from .linestudies import TUNE_LAST, G, load, verdict
from .nflhist import Record

STUDY = "76 overtime hangover"
SPORTS = ("nfl", "nba", "nhl", "ncaab")
REG_PERIODS = {"nfl": 4, "nba": 4, "nhl": 3, "ncaab": 2}
DAILY = ("nba", "nhl", "ncaab")
SPREAD = ("nfl", "nba", "ncaab")
PATH = {"nfl": "football/nfl", "nba": "basketball/nba", "nhl": "hockey/nhl",
        "ncaab": "basketball/mens-college-basketball"}
BY_DAY = ("ncaab",)  # ESPN caps a month query at 1,000 games: college hoops is fetched day by day
URL = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard"


# ------------------------------------------------------------------ overtime data

def periods_from(payload: dict) -> dict[str, int]:
    """ESPN scoreboard -> {game id: periods played} for finished games."""
    out = {}
    for e in payload.get("events") or []:
        st = e.get("status") or {}
        if (st.get("type") or {}).get("completed") and st.get("period"):
            out[str(e["id"])] = int(st["period"])
    return out


def keys_for(games: list[G], sport: str) -> list[str]:
    """The ESPN date keys covering the archive's games: YYYYMM, or YYYYMMDD for college hoops."""
    fmt = "%Y%m%d" if sport in BY_DAY else "%Y%m"
    days = set()
    for g in games:  # ESPN dates games on US time: also check the day before the UTC start
        for d in (g.start, g.start - timedelta(hours=10)):
            days.add(d.strftime(fmt))
    return sorted(days)


def key_complete(key: str, now: datetime) -> bool:
    """A date key is done once the whole day/month is a day in the past: games still to come in the
    current month must be fetched again later (marking it checked early would miss their overtimes)."""
    if len(key) == 8:
        end = datetime.strptime(key, "%Y%m%d").replace(tzinfo=timezone.utc) + timedelta(days=1)
    else:
        y, m = int(key[:4]), int(key[4:])
        end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)
    return end + timedelta(days=1) <= now


def fetch(sport: str, games: list[G], out_dir: Path, now: datetime | None = None, workers: int = 6,
          get=None) -> dict:
    """Fill data/ot/<sport>.json with overtime game ids (periods) for every date key not yet complete.
    Finished keys go in "checked"; a key still in progress goes in "partial" with the fetch time."""
    now = now or datetime.now(timezone.utc)
    path = Path(out_dir) / f"{sport}.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    have.setdefault("checked", [])
    have.setdefault("ot", {})
    have.setdefault("seen", 0)
    have["partial"] = {}
    done = set(have["checked"])
    todo = [k for k in keys_for(games, sport) if k not in done]
    get = get or _get(sport)
    with ThreadPoolExecutor(workers) as pool:
        for key, per in zip(todo, pool.map(get, todo)):
            if per is None:
                continue
            for gid, p in per.items():
                if p > REG_PERIODS[sport]:
                    have["ot"][gid] = p
            if key_complete(key, now):
                have["checked"].append(key)
                have["seen"] += len(per)
            else:
                have["partial"][key] = now.isoformat()
    have["checked"].sort()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(have, separators=(",", ":"), sort_keys=True))
    return have


def _get(sport: str):
    import requests

    def one(key):
        params = {"dates": key, "limit": 1000}
        if sport == "ncaab":
            params["groups"] = 50
        for attempt in range(4):
            try:
                r = requests.get(URL.format(path=PATH[sport]), params=params, timeout=30)
                if r.status_code == 200:
                    return periods_from(r.json())
            except (requests.RequestException, ValueError):
                pass
            time.sleep(1 + attempt * 2)
        return None
    return one


def known_fn(data: dict, sport: str):
    """game start -> True when overtime for that date was checked: a finished key, or a key in progress
    whose fetch came 6+ hours after the start (the game was over by then)."""
    fmt = "%Y%m%d" if sport in BY_DAY else "%Y%m"
    checked = set(data.get("checked", []))
    partial = {k: datetime.fromisoformat(v) for k, v in (data.get("partial") or {}).items()}

    def known(start: datetime) -> bool:
        for d in (start, start - timedelta(hours=10)):
            k = d.strftime(fmt)
            if k in checked or (k in partial and start + timedelta(hours=6) <= partial[k]):
                return True
        return False
    return known


# ------------------------------------------------------------------ the study

def last_games(games: list[G], ot: dict, sport: str, known=None) -> list[dict | None]:
    """Per game, per side: {"ot": bool, "won": bool, "b2b": bool} for that side's previous game this
    season (earlier games only), or None for a side with no earlier game (or one whose date was never
    checked for overtime)."""
    prev: dict = {}
    season = None
    out = []
    for g in games:
        if g.season != season:
            season = g.season
            prev.clear()
        row = {}
        for side, team in (("home", g.home), ("away", g.away)):
            p = prev.get(team)
            if p is None:
                row[side] = None
                continue
            pg, won = p
            if known is not None and not known(pg.start):
                row[side] = None
                continue
            gap = (g.start - pg.start).total_seconds() / 3600
            row[side] = {"ot": pg.gid in ot, "won": won, "b2b": sport in DAILY and gap <= 36}
        out.append(row)
        prev[g.home] = (g, g.margin > 0)
        prev[g.away] = (g, g.margin < 0)
    return out


def spots(row: dict, side: str) -> list[str]:
    me, op = row.get(side), row.get("away" if side == "home" else "home")
    if me is None or op is None:
        return []
    out = []
    if me["ot"]:
        out.append("side off OT")
        if me["b2b"]:
            out.append("side off OT on a back-to-back")
        out.append("side lost its last game in OT" if not me["won"] else "side won its last game in OT")
    if op["ot"] and not me["ot"]:
        out.append("opponent off OT (side not)")
        if op["b2b"] and not me["b2b"]:
            out.append("opponent off OT on a back-to-back (side rested)")
    return out


def total_spots(row: dict) -> list[str]:
    if row.get("home") is None or row.get("away") is None:
        return []
    n = row["home"]["ot"] + row["away"]["ot"]
    return ["a team off OT"] * (n >= 1) + ["both off OT"] * (n == 2)


def bets_for(g: G, sport: str, side: str) -> list[tuple[str, float, float]]:
    out = []
    p = g.ml[side]
    res = 1.0 if (g.margin > 0) == (side == "home") and g.margin != 0 else 0.0 if g.margin != 0 else 0.5
    if p is not None and DOG[0] <= p <= DOG[1]:
        out.append(("dog ML", p, res))
    elif p is not None and LOCK[0] <= p <= LOCK[1]:
        out.append(("lock-price fav ML", p, res))
    if sport in SPREAD and g.spread is not None and g.spread_odds.get(side):
        out.append(("spread", g.spread_odds[side], cover(g, side)))
    return out


def total_bets(g: G) -> list[tuple[str, float, float]]:
    if g.total is None:
        return []
    pts = g.hs + g.as_
    res = 1.0 if pts > g.total else 0.0 if pts < g.total else 0.5
    return [(k, g.total_odds[k], r) for k, r in (("over", res), ("under", 1.0 - res if res != 0.5 else 0.5))
            if g.total_odds.get(k)]


def study(games: list[G], sport: str, ot: dict, recs: dict, control: dict, known=None,
          n_random: int = 100, seed: int = 76) -> None:
    rows = last_games(games, ot, sport, known)
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for i, g in enumerate(games):
        if g.season < 2018:
            continue
        every = []
        for side in ("home", "away"):
            kinds = bets_for(g, sport, side)
            every += kinds
            for s in spots(rows[i], side):
                for kind, price, res in kinds:
                    put(recs, (sport, f"{kind}: {s}"), g, price, res)
        tb = total_bets(g)
        every += tb
        for s in total_spots(rows[i]):
            for kind, price, res in tb:
                put(recs, (sport, f"{kind}: {s}"), g, price, res)
        for k in range(n_random):
            if chosen[k][i]:
                for _, price, res in every:
                    put(control, f"random {sport} {k}", g, price, res)


def run(lines_dir: Path, ot_dir: Path, sports=SPORTS, random_n: int = 100, refresh: bool = False) -> dict:
    recs: dict = {}
    control: dict = {}
    coverage = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        games = [g for g in load(folder, sport) if g.season >= 2017]
        path = Path(ot_dir) / f"{sport}.json"
        data = fetch(sport, games, ot_dir) if refresh or not path.exists() else json.loads(path.read_text())
        study(games, sport, data["ot"], recs, control, known_fn(data, sport), random_n)
        coverage[sport] = {"games": len(games), "ot_games": len(data["ot"]),
                           "ot_rate": round(len(data["ot"]) / max(1, data.get("seen", 0)), 3)}
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "coverage": coverage,
            "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x), "strong": fakes.count("STRONG")}}


# The two variants that cleared the bar on 2026-12-17 (2 of 76, blind z ~1.3 each: under the luck guard).
# Re-tested blind every morning as new games come in, never tuned; the live board never reads this.
WATCH = (("nba", "dog ML: opponent off OT (side not)"), ("nfl", "under: a team off OT"))


def watch(res: dict) -> list[dict]:
    """Each watch spot's row plus its blind z and whether it would clear the luck guard."""
    from .proven import MIN_Z

    out = []
    for r in res.get("rows", []):
        if (r["sport"], r["variant"]) in WATCH:
            b = r["blind"]
            z = b["flat_roi"] / b["se"] if b.get("flat_roi") is not None and b.get("se") else None
            out.append({**r, "blind_z": z, "clears_luck_guard": bool(r["verdict"] and z is not None and z >= MIN_Z)})
    return out


def report(res: dict) -> str:
    lines = [f"Overtime hangover: {len(res['rows'])} variants; coverage {res['coverage']}"]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        lines.append(f"{r['sport']:6} {r['variant']:58} tune {t['bets']:5} {t.get('flat_roi') or 0:+.3f}  "
                     f"blind {b['bets']:5} {b.get('flat_roi') or 0:+.3f} se {b.get('se') or 0:.3f} {r['verdict']}")
    c = res["control"]
    lines.append(f"luck control: {c['proven']} of {c['spots']} random spots passed ({c['strong']} strong)")
    for w in res.get("watch") or []:
        lines.append(f"Watch: {w['sport']} {w['variant']} blind z {w['blind_z'] or 0:.2f}"
                     + (" -> clears the luck guard, candidate money spot (needs a human look)"
                        if w["clears_luck_guard"] else " (under the luck guard, no units)"))
    return "\n".join(lines)


if __name__ == "__main__":  # python -m sportsedge.otstudy [--refresh]  (daily: hambino ot-study --fetch)
    import sys

    res = run(Path("data/lines/espn"), Path("data/ot"), refresh="--refresh" in sys.argv)
    res["watch"] = watch(res)
    print(report(res))
    print(Counter(r["verdict"] for r in res["rows"]))
