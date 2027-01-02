"""Proven spots (owner, Oct 25: "go ahead with all four"): only bets that passed a blind test get money.

Every spot that beat the closing line on seasons it never saw (STRONG: tuning and blind both beat zero by
a standard error; PROVEN: blind by a standard error and a tuning profit) is looked for on today's games:
- the game-factor study (factorstudy.py), except a team's own split (too few games per team);
- the "who's due" study (nbastudy.py): luck and slumps;
- the line studies: the windy NFL under, and the college hoops favorite the spread says is cheap;
- efficiency and tempo (effstudy.py): the ratings' projected spread or total far off today's line;
- injury timing (injurytiming.py): the other team when a player is just ruled out, once that passes.
A game in one posts at the spot's price window with units: STRONG 1u, PROVEN 1/2u. Everything else
posts at 0u (tiers.gate). The owner's -150 cap on favorites holds.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .edge import Pick
from .odds import american_to_decimal, no_vig
from .tiers import Card

log = logging.getLogger(__name__)

# Owner, Nov 29: "these prop bets you keep putting are trash", then "they don't need to come off but they need
# to be better". Money only on the clean unders (a starter, no rotation teammate out: propusage.clean_under);
# the rest post at no money, tracked. PROPS_MONEY = False takes every prop off money.
# Owner, Dec 22 (Gui Santos had 10 by half on a 10.5 under): "Wasting my money on stupid ass bets that are wishy
# washy". Money props were 68-56, +1.57u since Nov 24: about 1% on estimated -115 prices, no better than a coin
# flip. Off money, tracked; they come back only if the tracked record proves itself.
# Then: "The player prop would be good if you aren't guessing. Shit like Steph being out you shouldn't miss." Replayed
# with the injury log: the money unders a teammate's news hit before tip went 16-22 (-4.04u); the rest 52-34
# (+5.61u). newscheck.py now pulls those before the game, so the clean unders go back on money.
PROPS_MONEY = True
PROPS_PAUSED = "No money: player props are off money (owner's call, Dec 22). Tracked only."
PROPS_NOT_CLEAN = ("No money: props only bet a starter with no teammate out. A bench guy's minutes swing, and with a "
                   "teammate out he gets more shots, so those unders lost. Tracked only.")
# Bug fix, Dec 12: the proof's "nobody out" comes from the box score (who actually sat), but live a teammate listed
# questionable counted as playing, and several sat at tip-off (Jaquez, Anunoby, Cunningham, Irving). Our live money
# unders on a starter went 24-19 (+1.9u) with no rotation teammate questionable at post time and 4-9 (-5.5u) with
# one. A questionable rotation teammate isn't "nobody out", so no money.
PROPS_QUESTIONABLE = ("No money: a rotation teammate ({who}) is questionable. If he sits, this guy gets more shots "
                      "and the under fights that. The proof only counts games where nobody sat. Tracked only.")

PROPS_PROOF = ("The proof: NBA points lines we've graded since Oct 20, 2026. Starters with nobody out under their line "
               "went {tn} bets {tr} on the first half and {bn} bets {br} on the second half. It's only a few weeks of "
               "lines, so it bets half a unit. ESPN doesn't show prop prices, so the test assumes -115: take it at -115 or better.")


def questionable_teammates(book, ctx, team: str, player: str) -> list[str]:
    """Rotation teammates (propusage.ROTATION_MPG+) of ``player`` listed questionable / day-to-day on ``team``."""
    names = {p for p, _ in (getattr(ctx, "questionable", None) or {}).get(team, [])}
    rotation = book.rotation_shares(team)
    return sorted(p for p in names if p in rotation and p != player)


# Bug fix, Dec 30: prop lines are only graded since Oct 20, 2026, but every no-money prop card said "from 2018 to 2026
# this spot came up 742 times ... so it's not luck" (207 cards since Nov). Same counts and money, true dates.
PROPS_DATES = [
    ("for every $1 bet in this spot since 2018 (", "for every $1 bet in this spot since Oct 20, 2026 ("),
    ("from 2018 to 2026 this spot came up", "since Oct 20, 2026 this spot came up"),
    ("games from 2022 on, which we never used", "newest of those, which we never used"),
    (", so it's not luck.", ", but that's only a few weeks of lines, at an assumed -115."),
]
ONLY_PROVEN = "We only put money on spots that already made money in the past. This one did."


def prop_dates(text: str) -> str:
    """A prop card's record with the dates its lines really cover."""
    for old, new in PROPS_DATES:
        text = text.replace(old, new)
    return text


def no_money(card, why: str = PROPS_PAUSED) -> None:
    """Turn a props money card into a tracked lean."""
    card.units, card.tier, card.best_rank = 0.0, "lean", None
    card.headline = prop_dates(card.headline)
    card.reasons = [why] + [prop_dates(r) for r in card.reasons
                            if not r.startswith("✅ Money play") and r != ONLY_PROVEN]
    if card.evidence and card.evidence.get("text"):
        card.evidence = {**card.evidence, "text": prop_dates(card.evidence["text"])}


UNITS = {"STRONG": 1.0, "PROVEN": 0.5, "CLV": 0.5}  # CLV: beats the close blind (the "or edge" proof)
MAX_FAV = -200  # owner, Dec 23: "If it's not over -200 post it" (was -150; the studies tested to -170)
# Study of Dec 24 (favcapstudy.py): every spot that carries money on a favorite was proven at -170 or better. At -200 to
# -171 those same spots lost in the tuning years (159 bets, -12.9%) and the blind ones (247 bets, -7.2%). The owner's
# call is to post to -200, so they still post at their stake, but the card says its record doesn't cover the price.
TESTED_FAV = -170
PAST_TESTED = ("Heads up: this price is steeper than -170, and the record above only covers -170 or better. At -171 to "
               "-200 the same kind of spots lost about $9 per $100 (406 past games), so the proof doesn't carry over to "
               "this price. In a parlay it's the same story: a parlay doesn't fix a bad price.")
DOG = (100, 300)
SPORTS = ("nfl", "ncaaf", "nba", "ncaab", "nhl", "mlb")
WIND_MPH = 15


def _load(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


# Study of Dec 29 (softopenstudy.py): the archive's NFL "openers" are preseason lookahead lines. They sit 4 points of win
# chance from the close in week 1 and 16-18 by the last two weeks. College football's widens a bit (mostly bowls); the daily sports' stays flat.
PRESEASON_OPENERS = ("nfl",)


def _timing(root) -> dict:
    """(sport, market, spot) -> a 'bet it early' line, where the spot paid more at the opening price than at the
    close (spotstudy.py; owner, Oct 31: "be better, more efficient")."""
    out = {}
    for sport, res in _load(Path(root) / "spot_study.json").items():
        if sport in PRESEASON_OPENERS:
            continue  # nobody could bet the summer price on a spot that only showed up in November
        for t in res.get("timing", []):
            o, c = (t.get("open") or {}).get("roi"), (t.get("close") or {}).get("roi")
            if t.get("bets", 0) >= 80 and o is not None and c is not None and o - c >= 0.03:
                out[(sport, t["market"], t["spot"])] = (
                    f"⏰ Bet it early: in {t['bets']} past games this spot made about ${o * 100:.0f} per $100 at the "
                    f"opening odds vs ${c * 100:.0f} at the final odds. The price usually gets worse closer to game time.")
    return out


def passed(root="data") -> list[dict]:
    """Every STRONG / PROVEN row from the studies the live board can spot."""
    root = Path(root)
    out = []
    early = _timing(root)
    for sport, res in _load(root / "factor_study.json").items():
        for r in res.get("rows", []):
            if r.get("verdict") and "its own history" not in r["variant"]:
                out.append({**r, "kind": "factor", "sport": sport, "bet_early": early.get((sport, r["market"], r["variant"]))})
    for sport, res in _load(root / "due_study.json").items():
        for r in res.get("rows", []):
            if r.get("verdict"):
                out.append({**r, "kind": "due", "sport": sport})
    for sport, res in _load(root / "eff_study.json").items():
        for r in res.get("rows", []):
            if r.get("verdict"):
                out.append({**r, "kind": "eff", "sport": sport})
    for r in _load(root / "prop_usage.json").get("rows", []):
        if r.get("verdict") in UNITS:
            out.append({**r, "kind": "props"})
    for r in _load(root / "line_studies.json").get("rows", []):
        key = (r.get("study"), r.get("variant"))
        if r.get("verdict") and key in LINE_SPOTS:
            out.append({**r, "kind": "line", "market": LINE_SPOTS[key]})
    return [r for r in out if beats_luck(r)] + [{**r, "watch": True} for r in out if on_watch(r)]


# Owner, Oct 31 (1-5 on college football dogs: "these picks are terrible, it needs to be better"). Each sport
# tests a few hundred spots and a random one passes about 1 time in 100, so college football's 2 "proven" spots
# out of 269 were what luck alone would give. A spot now gets money only when its blind profit is big enough
# that luck would hand it out less than 1 time in 20 (profit at least 1.65 standard errors above zero).
MIN_Z = 1.65


def beats_luck(row: dict) -> bool:
    b = row.get("blind") or {}
    roi, se = b.get("flat_roi"), b.get("se")
    return bool(roi is not None and se and roi / se >= MIN_Z)


# Owner, Dec 22 ("Everything you think is worth putting money on put units behind it"): a spot that made money on
# the years it was tuned on AND on the blind years, 100+ blind bets, but not by enough to rule out luck yet (1.0 to
# 1.65 standard errors), posts as a B: a quarter unit. Small, because some of these will turn out to be luck.
WATCH_Z = 1.0
WATCH_MIN_BETS = 100
WATCH_UNITS = 0.25


# Owner, Jan 2: "you can't just pick a college team because they are hot. It needs to be backed by more than
# that." The hot-team near miss went 0-7 live (Dec 29-31) and never beat luck in testing; it's off the board.
NOT_ENOUGH_ALONE = ("ride: hot",)


def on_watch(row: dict) -> bool:
    if str(row.get("variant", "")).startswith(NOT_ENOUGH_ALONE):
        return False
    b, t = row.get("blind") or {}, row.get("in_sample") or {}
    roi, se = b.get("flat_roi"), b.get("se")
    return bool(row.get("verdict") in ("STRONG", "PROVEN") and roi is not None and se
                and WATCH_Z <= roi / se < MIN_Z and (b.get("bets") or 0) >= WATCH_MIN_BETS
                and (t.get("flat_roi") or 0) > 0)


LINE_SPOTS = {
    ("06 weather totals", "under, wind 15+ mph"): "under",
    ("02 spread-vs-ML value", "fav, spread says 4%+ more"): "moneyline favorite",
    # Upset hangover (upsetstudy.py, Nov 12): a +100..+220 dog whose last game was a loss as a big favorite.
    ("40 upset hangover", "dog ML: own last game was a shock loss"): "moneyline dog",
}


def _prices(scan) -> dict[str, dict]:
    """event -> {("h2h", side): Pick, ("spreads", side): Pick, ("totals", "under"): Pick}, best price each."""
    out: dict[str, dict] = {}
    for p in scan.picks:
        if p.player or p.market not in ("h2h", "spreads", "totals"):
            continue
        key = (p.market, p.side)
        cur = out.setdefault(p.event_id, {}).get(key)
        if cur is None or p.american > cur.american:
            out[p.event_id][key] = p
    return out


def _fits(market: str, pick: Pick | None) -> bool:
    if pick is None:
        return False
    if market == "moneyline favorite":
        return MAX_FAV <= pick.american <= -101
    if market == "moneyline dog":
        return DOG[0] <= pick.american <= DOG[1]
    return market in ("spread", "under", "over")


def _card(sport_name: str, ctx, pick: Pick, row: dict, label: str) -> Card:
    """A proven-spot card: its win chance is the price's break-even plus the edge the blind test kept
    after one standard error (so the ledger's break-even rule reads the test, not the old model)."""
    if row["verdict"] == "CLV":
        return _clv_card(sport_name, ctx, pick, row, label)
    b, t = row["blind"], row["in_sample"]
    keep = max((b.get("flat_roi") or 0) - (b.get("se") or 0), 0.01)
    dec = american_to_decimal(pick.american)
    p = min((1 + keep) / dec, 0.97)
    pick = replace(pick, win_prob=p, model_prob=p, ev=p * dec - 1)
    units = WATCH_UNITS if row.get("watch") else UNITS[row["verdict"]]
    word = "WATCH" if row.get("watch") else "STRONG" if row["verdict"] == "STRONG" else "PROVEN"
    reasons = [
        f"✅ Money play · {units:g}u: {label}.",
        _track_record(b, t, word),
        ("Small bet: this spot made money on old games and on games the system never saw, but not by enough yet to "
         "rule out luck." if row.get("watch") else
         ONLY_PROVEN),
    ] + ([row["bet_early"]] if row.get("bet_early") else [])
    if pick.market == "h2h" and pick.american < TESTED_FAV:
        reasons[2:3] = [PAST_TESTED]  # not "this one made money": it never has at this price
    n, roi = full_record(b, t)
    head = f"{pick.selection} at {pick.american:+.0f}: {label}. {_cents(roi)} for every $1 bet in this spot since 2018 ({n} bets)."
    return Card(tier="value", units=units, headline=head, reasons=reasons, sport=pick.sport, sport_name=sport_name,
                pick=pick, home=ctx.home, away=ctx.away, proven=f"{word}: {row.get('study', '')} · {row['variant']}",
                evidence={"kind": word, "blind_bets": b["bets"], "blind_roi": b["flat_roi"], "blind_se": b.get("se"),
                          "tune_bets": t["bets"], "tune_roi": t["flat_roi"],
                          "text": _track_record(b, t, word)})


def _props_proof(card, row: dict, clean: dict | None) -> None:
    """Props: graded lines start Oct 20, 2026, so the plain words say that (not 2018), at 1/2u at most."""
    card.units = min(card.units, 0.5)
    rec = clean or row
    t, b = rec["in_sample"], rec["blind"]
    pct = lambda x: f"{(x.get('flat_roi') or 0) * 100:+.0f}%"  # noqa: E731
    proof = PROPS_PROOF.format(tn=t["bets"], tr=pct(t), bn=b["bets"], br=pct(b))
    card.reasons = [f"✅ Money play · {card.units:g}u: {card.reasons[0].split(': ', 1)[-1]}", proof] + card.reasons[2:]
    card.headline = card.headline.split(" Made ")[0].split(" Lost ")[0] + f" Starter, no teammate out ({t['bets'] + b['bets']} graded lines)."
    if card.evidence:
        card.evidence["text"] = proof


def _cents(roi: float) -> str:
    return f"Made {roi * 100:.0f}¢" if roi >= 0 else f"Lost {abs(roi) * 100:.0f}¢"


def full_record(b: dict, t: dict) -> tuple[int, float]:
    """(bets, return per $1) over every season tested, 2018-2026: the tuning and blind seasons together."""
    n = (b.get("bets") or 0) + (t.get("bets") or 0)
    if not n:
        return 0, 0.0
    return n, ((b.get("flat_roi") or 0) * (b.get("bets") or 0) + (t.get("flat_roi") or 0) * (t.get("bets") or 0)) / n


def _track_record(b: dict, t: dict, word: str) -> str:
    """The test in plain words (owner, Oct 29: 'how you would talk to your homies'; 'can we do it from
    2018-2026?' - the whole record, then the part that proves it isn't luck)."""
    n, roi = full_record(b, t)
    return (f"The proof: from 2018 to 2026 this spot came up {n} times and {'made' if roi >= 0 else 'lost'} about "
            f"${abs(roi) * 100:.0f} for every $100 bet. And on the {b['bets']} games from 2022 on, which we never used "
            f"to build it, it {'made' if b['flat_roi'] >= 0 else 'lost'} ${abs(b['flat_roi']) * 100:.0f} per $100" + (", but not by enough yet to rule out luck." if word == "WATCH" else ", so it's not luck."))


def _clv_card(sport_name: str, ctx, pick: Pick, row: dict, label: str) -> Card:
    """A spot proven by beating the closing line (its win-loss record still too short): 1/2u, grade B. Its
    win chance is the price's break-even plus the average amount it beat the close by."""
    b, t = row["clv_blind"], row["clv_in_sample"]
    dec = american_to_decimal(pick.american)
    p = min(1 / dec + max(b["avg_clv"], 0.005), 0.97)
    pick = replace(pick, win_prob=p, model_prob=p, ev=p * dec - 1)
    units = UNITS["CLV"]
    why = (f"The proof: {b['beat_close']:.0%} of the time ({b['bets']} past bets), we got a better price than the odds "
           f"ended up at right before the game. That means the books moved our way after we bet: the sharp money agreed. "
           f"Not enough wins and losses yet to judge it on those.")
    reasons = [f"✅ Money play · {units:g}u: {label}.", why,
               "When the odds keep moving your way after you bet, you're getting good prices. That's how you win long term."]
    head = f"{pick.selection} at {pick.american:+.0f}: {label}. We beat the final odds on this spot {b['beat_close']:.0%} of the time."
    return Card(tier="value", units=units, headline=head, reasons=reasons, sport=pick.sport, sport_name=sport_name,
                pick=pick, home=ctx.home, away=ctx.away, proven=f"CLV: {row.get('study', '')} · {row['variant']}",
                evidence={"kind": "CLV", "why": why, "text": f"{row.get('study', '')}: {row['variant']}. {why}",
                          "risk": "Proven on price (beating the close), not yet on wins and losses."})


def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def find(scans, now: datetime, root="data") -> list[Card]:
    """Today's games in a proven spot, one card per game (the strongest spot)."""
    from . import factorstudy, nbastudy

    rows = passed(root)
    out: dict[str, Card] = {}
    for scan in scans:
        sport = scan.sport.key
        mine = [r for r in rows if r["sport"] == sport]
        timing = _load(Path(root) / "injury_timing.json").get(sport)
        if sport not in SPORTS or not (mine or timing) or not scan.contexts:
            continue
        prices = _prices(scan)
        games = {}
        for eid, ctx in scan.contexts.items():
            if ctx.event.commence_time <= now:
                continue
            pr = prices.get(eid, {})
            h, a = pr.get(("h2h", "home")), pr.get(("h2h", "away"))
            sp = pr.get(("spreads", "home"))
            games[eid] = {"home": ctx.home, "away": ctx.away, "start": ctx.event.commence_time.isoformat(),
                          "home_ml": h.american if h else None, "away_ml": a.american if a else None,
                          "spread": sp.point if sp else None, "neutral": ctx.neutral}
        found: list[tuple[str, Card]] = []

        def add(eid, market, side, row, label, scan=scan, prices=prices, found=found):
            ctx = scan.contexts[eid]
            key = {"moneyline favorite": "h2h", "moneyline dog": "h2h", "spread": "spreads", "under": "totals",
                   "over": "totals"}[market]
            pick = prices.get(eid, {}).get((key, side))
            if _fits(market, pick) and not ctx.injuries_unknown:
                found.append((eid, _card(scan.sport.name, ctx, pick, row, label)))

        # 1. Game factors.
        facts = [r for r in mine if r["kind"] == "factor"]
        if facts:
            try:
                study = factorstudy.game_study(sport, list(games.values()), root,
                                               results={sport: {(r["market"], r["variant"]): r for r in facts}}, now=now)
            except Exception as exc:  # a study failing never stops the board
                log.warning("proven factors %s: %s", sport, exc)
                study = {}
            for eid, g in games.items():
                for r in study.get(f"{g['away']} @ {g['home']}", []):
                    for x in r["markets"]:
                        if x["tag"] not in ("edge", "lean"):
                            continue
                        team_side = r["side"]
                        side = team_side if x["bet"] == "back" else ("away" if team_side == "home" else "home")
                        row = next(f for f in facts if (f["market"], f["variant"]) == (x["market"], f"{x['bet']}: {r['factor']}"))
                        who = g[side]
                        # Owner, Oct 31 ("UL Monroe is trash, how is this the best bet?"): say plainly it's a bet AGAINST
                        # the team in the spot, not a bet that our team is good.
                        label = (f"{who}: betting against {r['team']}, who are {r['factor']}" if x["bet"] == "fade"
                                 else f"{who} {r['factor']}")
                        add(eid, x["market"], side, row, label)
                # Over/unders: the game's spots, by home or road team (as factorstudy tested them).
                spots = {(r["factor"] if r["factor"] in factorstudy.GAME_WIDE
                          else f"{'home team' if r['side'] == 'home' else 'road team'} {r['factor']}")
                         for r in study.get(f"{g['away']} @ {g['home']}", [])}
                for f in facts:
                    if f["market"] in ("over", "under") and f["variant"] in spots:
                        add(eid, f["market"], f["market"], f, f"{g['away']} @ {g['home']}: {f['variant']}")
        # 2. Who's due.
        due = [r for r in mine if r["kind"] == "due"]
        if due and sport in nbastudy.PARAMS:
            p = nbastudy.PARAMS[sport]
            hist, names = factorstudy.history(sport, root)
            season = hist[-1].season if hist else None
            teams: dict[str, nbastudy.Team] = {}
            for g in hist:
                if g.season == season:
                    for t, pf, pa in ((g.home, g.hs, g.as_), (g.away, g.as_, g.hs)):
                        teams.setdefault(t, nbastudy.Team(p)).add(pf, pa, False)
            rules = nbastudy.rules(p)
            for eid, g in games.items():
                ids = {s: names.get(g[s]) for s in ("home", "away")}
                ts = {s: teams.get(i) for s, i in ids.items()}
                if any(t is None or t.games < p.min_games for t in ts.values()):
                    continue
                f = {s: {"luck": t.luck(), "close": t.close, "slump": t.slump()} for s, t in ts.items()}
                for side in ("home", "away"):
                    other = "away" if side == "home" else "home"
                    for r in due:
                        test = rules.get(r["variant"])
                        if test and test(f[side], f[other]):
                            add(eid, r["market"], side, r, f"{g[side]}: {r['variant']}")
        # 3. Line studies.
        for r in (x for x in mine if x["kind"] == "line"):
            for eid, g in games.items():
                ctx = scan.contexts[eid]
                if r["market"] == "under" and sport == "nfl" and (ctx.wind_mph or 0) >= WIND_MPH:
                    add(eid, "under", "under", r, f"wind {ctx.wind_mph:.0f} mph at kickoff: under")
                if r["market"] == "moneyline favorite" and sport == "ncaab" and g["spread"] is not None \
                        and g["home_ml"] and g["away_ml"]:
                    fair = no_vig({"home": g["home_ml"], "away": g["away_ml"]})
                    p_home = _phi(-g["spread"] / NCAAB_SD)
                    for side, ps in (("home", p_home), ("away", 1 - p_home)):
                        if ps - fair[side] >= 0.04:
                            add(eid, "moneyline favorite", side, r,
                                f"{g[side]} moneyline is cheaper than the spread says ({ps:.0%} vs {fair[side]:.0%})")
            if r.get("study") == "40 upset hangover" and r["market"] == "moneyline dog":
                from . import upsetstudy

                try:
                    hist, names = factorstudy.history(sport, root)
                    shock = upsetstudy.current(hist, sport, now) if sport in upsetstudy.BIG else {}
                except Exception as exc:  # a study failing never stops the board
                    log.warning("proven upsets %s: %s", sport, exc)
                    shock = {}
                for eid, g in (games.items() if shock else ()):
                    for side in ("home", "away"):
                        price = g[f"{side}_ml"]
                        # tested on +100..+220 dogs only (the board's dog range runs to +300)
                        if shock.get(names.get(g[side])) == "shock loss" and price is not None \
                                and upsetstudy.SMALL_DOG[0] <= price <= upsetstudy.SMALL_DOG[1]:
                            add(eid, "moneyline dog", side, r,
                                f"{g[side]} got upset as a big favorite last game, and dogs coming off a shock loss "
                                "have been cashing more than their price says")
        # 4. Efficiency and tempo (effstudy.py): the ratings' projection against today's line.
        eff = [r for r in mine if r["kind"] == "eff"]
        if eff:
            from . import effstudy

            try:
                rt, pc, names = effstudy.current(sport, root)
            except Exception as exc:  # a study failing never stops the board
                log.warning("proven efficiency %s: %s", sport, exc)
                rt = None
            for eid, g in (games.items() if rt else ()):
                ids = {s: names.get(g[s]) for s in ("home", "away")}
                if not all(ids.values()):
                    continue
                over = prices.get(eid, {}).get(("totals", "over"))
                total = over.point if over else None
                hits = []
                if rt.ready(ids["home"], ids["away"]):
                    ph, pa = rt.project(ids["home"], ids["away"], g["neutral"])
                    hits += effstudy.edges(sport, ph, pa, g["spread"], total)
                if pc.ready(ids["home"], ids["away"]):
                    hits += effstudy.pace_edges(sport, pc.total(ids["home"], ids["away"]), total)
                for market, side, variant in hits:
                    row = next((r for r in eff if (r["market"], r["variant"]) == (market, variant)), None)
                    if row:
                        add(eid, market, side, row, f"{g['away']} @ {g['home']}: {variant}")
        # 5. NBA usage on points props (propusage.py): his scoring with the shots of teammates ruled out.
        usage = [r for r in mine if r["kind"] == "props"]
        if usage:
            from . import propusage

            try:
                book = propusage.current(root)
            except Exception as exc:
                log.warning("proven props: %s", exc)
                book = None
            for p in (scan.picks if book else ()):
                if p.market != propusage.MARKET or not p.player or p.event_id not in games or p.american < MAX_FAV:
                    continue
                ctx = scan.contexts[p.event_id]
                if ctx.injuries_unknown:
                    continue
                team = book.team_of.get(p.player)
                got = book.project(p.player, set(ctx.injuries.get(team, []))) if team else None
                if got is None or p.point is None:
                    continue
                for side, variant in propusage.variants(got[0], p.point, got[1]):
                    row = next((r for r in usage if (r["market"], r["variant"]) == (side, variant)), None)
                    if row and p.side == side:
                        label = f"{p.player} projects {got[0]:.1f} points vs a {p.point:g} line"
                        card = _card(scan.sport.name, ctx, p, row, label)
                        clean = next((r for r in usage if r["variant"] == propusage.CLEAN_UNDER), None)
                        if not PROPS_MONEY:
                            no_money(card)
                        elif not propusage.clean_under(got[1], book.starter_rate(p.player)):
                            no_money(card, PROPS_NOT_CLEAN)
                        elif q := questionable_teammates(book, ctx, team, p.player):
                            no_money(card, PROPS_QUESTIONABLE.format(who=", ".join(q)))
                        else:
                            _props_proof(card, row, clean)
                        found.append((f"{p.event_id}:{p.player}", card))
        # 6. Injury timing: a player just ruled out, if betting the other team on fresh news passed blind.
        if timing:
            from . import injurytiming

            for news in injurytiming.recent(sport, now, root):
                eid, hit = news["event_id"], injurytiming.spot(timing, news)
                if eid not in games or hit is None:
                    continue
                side = "away" if news["side"] == "home" else "home"
                pick = prices.get(eid, {}).get(("h2h", side))
                market = "moneyline favorite" if pick and pick.american < 0 else "moneyline dog"
                add(eid, market, side, hit[0], f"{games[eid][side]}: {news['team']} just ruled out {news['player']}")
        for eid, card in found:
            cur = out.get(eid)
            if cur is None or (card.units, card.pick.ev) > (cur.units, cur.pick.ev):
                out[eid] = card
    return sorted(out.values(), key=lambda c: (c.units, c.pick.ev), reverse=True)


NCAAB_SD = 11.2  # college hoops margin around the closing spread (linestudies.margin_sd on 2018-2021)

__all__ = ["UNITS", "find", "passed"]
