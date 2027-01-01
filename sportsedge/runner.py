"""One engine cycle: scan -> cards -> ledger -> grade -> dashboard data."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

from .brain import BrainReport
from .edge import Settings
from .engine import Engine, SportScan
from .ledger import Ledger
from .sports import SPORTS, SportConfig
from .tiers import (BEST_BETS, DOG_FLOOR_WIN, DOG_MAX_ODDS, DOG_MIN_ODDS, LOCK_MAX_ODDS, LOCK_MIN_ODDS, build_cards,
                    gate, is_lock_price, past_dog_cap)

log = logging.getLogger(__name__)


@dataclass
class CycleResult:
    scans: list[SportScan] = field(default_factory=list)
    published: int = 0
    graded: int = 0
    brains: dict[str, BrainReport] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=dict)
    injury_changes: int = 0


def refresh_scores(provider, ledger: Ledger, now: datetime) -> int:
    """Live scores + grading only. Uses ESPN only, so it is free to run often."""
    from . import forecasts

    results_for = lambda sport, start, end: provider.game_results(SPORTS[sport], start, end)  # noqa: E731
    graded = ledger.refresh(results_for, lambda sport, game: provider.box_score(SPORTS[sport], game), now)
    forecasts.grade(ledger.forecasts, results_for, now)
    from . import teasers

    teasers.grade(ledger.teasers, results_for, now)
    return graded


def run_cycle(
    provider,
    sports: list[SportConfig],
    ledger: Ledger,
    settings: Settings,
    now: datetime,
    props: bool = False,
    prop_markets: list[str] | None = None,
    hours_ahead: float | None = None,
    learn: bool = True,
    props_sports: set[str] | None = None,
    props_hours: float | None = None,
    weather=None,
    first_seen=None,
    teaser_study: dict | None = None,
    forecast_study: dict | None = None,
    d5_models: dict | None = None,
    d5_models_path: str = "data/d5_models.json",
    d5_root: str = "data",
    injury_dir: str | None = None,
) -> CycleResult:
    """``props_sports`` limits player props to those sport keys (None = every sport)."""
    out = CycleResult()
    if learn:
        # Weights the studies chose come in through settings; the engine's own graded
        # picks take over once a sport has enough of them to be the better sample.
        min_picks = 200 if settings.weight_overrides else 60
        settings = replace(settings, weight_overrides={**settings.weight_overrides, **ledger.learn_weights(min_picks)})
    out.weights = settings.weight_overrides
    settings = replace(settings, clv_trust={k: v["factor"] for k, v in ledger.clv_trust(now).items()})
    engine = Engine(provider, settings, now=now, calibrate=True, weather=weather, first_seen=first_seen)
    for cfg in sports:
        try:
            want_props = props and (props_sports is None or cfg.key in props_sports)
            scan = engine.scan(
                cfg, props=want_props, prop_markets=prop_markets,
                hours_ahead=hours_ahead, props_hours=props_hours,
            )
        except Exception as exc:  # one sport failing should not stop the others
            log.warning("%s scan failed: %s", cfg.key, exc, exc_info=log.isEnabledFor(logging.DEBUG))
            out.warnings.append(f"{cfg.name}: {exc}")
            continue
        out.scans.append(scan)
        out.warnings.extend(scan.warnings)
        if scan.brain:
            out.brains[cfg.key] = scan.brain
    _funnel(out.scans, settings)
    _attach_projections(out.scans, settings, now, forecast_study)
    if injury_dir:
        # Owner, Oct 28: every injury status change, logged with the time we saw it (the injury-timing study),
        # before the proven finder so a proven "just ruled out" spot can post on this same run.
        from . import injurytiming

        try:
            out.injury_changes = injurytiming.log(Path(injury_dir), out.scans, now, root=d5_root)
        except Exception as exc:  # logging never stops the board
            log.warning("injury log failed: %s", exc)
    try:  # soccer cards: shots on target from the saved box scores (a fact only, never moves a pick)
        from .advanced import attach_shot_form

        attach_shot_form(out.scans, Path(d5_root) / "boxscores")
    except Exception as exc:  # a card fact never stops the board
        log.warning("soccer shot form failed: %s", exc)
    held = settings.board_hour is not None and now.astimezone(ledger.tz).hour < settings.board_hour
    # Owner, Oct 24: the D503 formula runs the board for its six sports; the old board keeps the rest
    # (soccer, UFC). The D503 Lock / Dog go first, so the old board never posts a second one.
    d503 = settings.engine == "d503"
    d5_cards: list = []
    legacy_scans = out.scans
    if d503:
        from .d5 import board as d5board
        from .d5.model import load_models

        legacy_scans = [s for s in out.scans if s.sport.key not in d5board.D5_SPORTS]
        if not held:
            models = d5_models if d5_models is not None else load_models(d5_models_path)
            d5_cards = d5board.build(out.scans, now, models, taken=set(ledger.taken_today(now)),
                                     posted_events=set(ledger.open_events(now)), root=d5_root)
    # Owner, Oct 25: only bets that passed a blind test get money. Every card without one goes to 0u
    # (a Lock or Dog without one is a lean); the proven spots on today's games carry the units.
    d5_cards = [gate(c) for c in d5_cards]
    off_slot(d5_cards)  # the D503 Lock runs -150 to +125: outside the owner's Lock range it isn't the Lock
    proven_cards: list = []
    if not held:
        from . import proven

        try:
            proven_cards = proven.find(out.scans, now, d5_root)
        except Exception as exc:  # the proven finder never stops the board
            log.warning("proven spots failed: %s", exc, exc_info=True)
    _hold_questionable(proven_cards + d5_cards, out.scans, d5_root)
    _pause_losing_spots(proven_cards + d5_cards, ledger.spot_clv(now))
    if not held:
        _pull_neutral_altitude(ledger, out.scans, now)
        _pause_props(ledger, now)
    taken = set(ledger.taken_today(now)) | {c.tier for c in d5_cards if c.tier in ("lock", "dog") and c.units > 0}
    # The Lock and Dog come from proven bets only: the best proven favorite and the best proven dog.
    for tier in ("lock", "dog"):
        is_it = lambda c, t=tier: slot_ok(t, c.pick)  # noqa: E731  (the owner's Lock / Dog ranges, Dec 11 fix)
        if tier not in taken:
            # Owner, Oct 29: the Lock / Dog of the Day is a game played today (a later one is a future lock).
            pick = next((c for c in proven_cards if is_it(c) and c.units > 0
                         and ledger.day_of(c.pick.commence_time) == ledger.day_of(now)), None)
            if pick:
                pick.tier = tier
                taken.add(tier)
    taken |= {"lock", "dog"}  # no unproven Lock or Dog from the old board either
    best_taken = ledger.best_taken(now)
    money = sorted((c for c in proven_cards + d5_cards if c.units > 0 and c.tier != "early"),  # early: own section
                   key=lambda c: (c.units, c.pick.ev), reverse=True)
    for c in money[:max(BEST_BETS - best_taken, 0)]:
        best_taken += 1
        c.best_rank = best_taken
    proven_events = {c.pick.event_id for c in proven_cards}
    cards = [] if held else proven_cards + [c for c in d5_cards if not (c.units == 0 and c.pick.event_id in proven_events)] + [
        gate(c) for c in build_cards(
            legacy_scans, settings, now, taken_today=taken, best_taken=best_taken,
            posted_today=ledger.posted_today(now) + _new_today(ledger, proven_cards + d5_cards, now),
            posted_events=ledger.open_events(now) | {c.pick.event_id for c in proven_cards + d5_cards},
            live_dog=_live_dog_wanted(ledger, now),
            card_scans=[s for s in out.scans if not any(s is k for k in legacy_scans)],
        )]
    if not held:
        # Owner, Oct 25: shop every new money moneyline across the US books before it posts.
        from . import shop
        from .ledger import entry_id

        shop.shop(cards, is_new=lambda c: entry_id(c.pick) not in ledger.entries)
    # Owner, Oct 23/25: a Lock or Dog always carries units; one the old board would post at 0u
    # ("Lean Dog", "best live dog... no units") is not posted at all. Leans stay leans.
    cards = [c for c in cards if not (c.tier in ("lock", "dog") and c.units <= 0)]
    # Bug fix, Jan 1: the slot was only checked at the board's price. Price shopping then moved Memphis from -123 to
    # -117 (Dec 27), past the Lock's -120. Checked again at the price we post: same stake, only the label goes.
    off_slot(cards)
    # Owner's rule on every board: no pregame dog above +300 (the D503 board's own caps run to +350).
    cards = [c for c in cards if not past_dog_cap(c.pick.market, c.pick.american, c.tier)]
    out.published = len(ledger.publish(cards, now))
    if not held:
        daily_lock_dog(ledger, now, d5_root)
        for t in ("lock", "dog"):
            try:  # a log line only: it never stops the board
                if f := lock_funnel(ledger, now, t):
                    print(lock_funnel_line(f))
            except Exception as exc:
                log.warning("lock funnel failed: %s", exc)
    if d503 and not held:
        _audit(ledger, now, d5_root)
    ledger.withdraw(settings, now)
    try:  # owner, Dec 22: injury news after a money play posts pulls it before the game (newscheck.py)
        from . import newscheck

        newscheck.pull(ledger, d5_root, now)
    except Exception as exc:  # the news check never stops the board
        log.warning("news check failed: %s", exc)
    if not held:
        ledger.post_parlays(now)
    ledger.update_prices(out.scans, now)
    if not held:
        from . import watch

        try:  # Owner, Nov 10: college O/U angles we're watching, no money, own record (watch.py)
            watch.update(out.scans, now, d5_root)
        except Exception as exc:  # the watch list never stops the board
            log.warning("watch list failed: %s", exc)
    from . import forecasts

    forecasts.merge(ledger.forecasts, forecasts.build(out.scans, settings, now, forecast_study), now)
    if not held:
        from . import teasers

        ledger.teasers.extend(teasers.build(out.scans, ledger.teasers, teaser_study, now, ledger.day_of(now)))
        keep_after = now - timedelta(days=30)
        ledger.teasers = [t for t in ledger.teasers
                          if t.status in ("pending", "live") or datetime.fromisoformat(t.created_at) >= keep_after]
    out.graded = refresh_scores(provider, ledger, now)
    return out


def _attach_projections(scans: list, settings: Settings, now: datetime, study: dict | None) -> None:
    """Every card's projected score is the prediction (the Vegas line moved toward our ratings by the
    weight they earned), the same number as the Predictions tab, not the ratings alone (Dec 2 fix)."""
    from . import forecasts

    try:
        by_sport = {s.sport.key: s for s in scans}
        for f in forecasts.build(scans, settings, now, study):
            scan = by_sport.get(f.sport)
            if scan is not None:
                scan.projected[f.event_id] = (f.home_score, f.away_score)
    except Exception as exc:  # a card fact never stops the board; cards fall back to the ratings
        log.warning("projected scores failed: %s", exc)


SPOT_PAUSED = ("No money: this proven spot's own picks keep losing to the closing line (we got worse prices than "
               "the final odds), so it's paused until its numbers come back. Tracked only.")


def _pause_losing_spots(cards: list, spot_clv: dict[str, dict]) -> list:
    """A proven spot whose own money picks keep losing to the close (Ledger.spot_clv factor 0: 40+ picks, shrunk
    CLV -2.5% or worse) posts with no money, like clv_trust pauses a model bet type. Only ever takes money off."""
    from .ledger import spot_key

    paused = []
    for c in cards:
        if c.units > 0 and getattr(c, "proven", "") \
                and (spot_clv.get(spot_key(c.proven)) or {}).get("factor") == 0.0:
            c.units, c.best_rank = 0.0, None
            if c.tier in ("lock", "dog", "value"):
                c.tier = "lean"
            c.reasons = [SPOT_PAUSED] + [r for r in c.reasons if not r.startswith("✅ Money play")]
            paused.append(c)
    return paused


def _pause_props(ledger: Ledger, now: datetime) -> list:
    """Owner, Nov 29: props posted with money before the pause, on games not started, drop to no money."""
    from .proven import PROPS_MONEY, PROPS_PAUSED

    done = []
    if PROPS_MONEY:
        return done
    for e in ledger.entries.values():
        if e.player and e.units > 0 and e.status == "pending" and e.start > now \
                and any("projects" in r for r in (e.reasons or [])):
            e.units, e.tier, e.best_rank = 0.0, "lean", None
            e.reasons = [PROPS_PAUSED] + [r for r in (e.reasons or []) if not r.startswith("✅ Money play")]
            done.append(e)
    return done


def _pull_neutral_altitude(ledger: Ledger, scans, now: datetime) -> list:
    """Owner, Nov 14: an altitude over posted on a game that turns out to be at a neutral site (not the home
    team's high gym) is pulled before it starts: the spot doesn't apply."""
    ctxs = {eid: ctx for s in scans for eid, ctx in (s.contexts or {}).items()}
    pulled = []
    for e in ledger.entries.values():
        ctx = ctxs.get(e.event_id)
        if e.status == "pending" and e.start > now and e.units > 0 and "visiting altitude" in (e.headline or "") \
                and ctx is not None and ctx.neutral:
            e.status, e.profit, e.graded_at = "void", 0.0, now.isoformat()
            e.reasons = ["Pulled: this game is at a neutral site, not the home team's high-altitude gym, so the "
                         "altitude spot doesn't apply."] + list(e.reasons or [])
            pulled.append(e)
    return pulled


# Owner: the Lock is always a moneyline favorite from -170 to -120 (tiers.is_lock_price) and the Dog a
# +100 to +220 dog. Bug fix, Nov 18: this promoter used -150..-101 and +100..+200, so a -110 favorite
# could be the Lock.
LOCK_RANGE = (LOCK_MIN_ODDS, LOCK_MAX_ODDS)
MIN_GAP = 0.03  # owner, Nov 24 ("wins, not guesses"): our number 3+ points over the book's, or no Lock / Dog
DOG_RANGE = (DOG_MIN_ODDS, DOG_MAX_ODDS)


def _new_today(ledger: Ledger, cards: list, now: datetime, hours: float = 24) -> int:
    """This run's new cards that will count toward today's board once published (Ledger.posted_today's
    rules: games in the next ``hours``, no early value, no live bets), so the daily card doesn't
    overfill on a run where the D503 board or the proven finder is posting too."""
    from .ledger import entry_id
    from .tiers import LIVE_TIERS

    cut = now + timedelta(hours=hours)
    return len({entry_id(c.pick) for c in cards
                if entry_id(c.pick) not in ledger.entries and c.tier != "early" and c.tier not in LIVE_TIERS
                and c.pick.commence_time <= cut})


def _live_dog_wanted(ledger: Ledger, now: datetime):
    """When today has no Dog yet, ask the board for its best live dog on today's games (tiers.live_dog_pick)."""
    taken = ledger.taken_today(now)
    if "dog" in taken or "dog_lean" in taken:
        return None
    today = ledger.day_of(now)
    return lambda p: ledger.day_of(p.commence_time) == today


def _fits_slot(tier: str, e) -> bool:
    """The owner's standing rules for the slot: a Dog of the Day is a dog we give a real shot (40%+,
    tiers.DOG_FLOOR_WIN; withdraw would pull anything less and void the lean with it), and a Lock is never
    a football favorite only our model likes (tiers.favorite_overreach)."""
    from .tiers import DOG_FLOOR_WIN, FAVORITE_OVERREACH, FOOTBALL

    if tier == "dog":
        return (e.win_prob or 0) >= DOG_FLOOR_WIN
    return not (e.sport in FOOTBALL and e.model_prob - e.market_prob >= FAVORITE_OVERREACH)


def slot_ok(tier: str, pick) -> bool:
    """Can this pick wear the Lock / Dog label? The owner's ranges: the Lock is a moneyline favorite from -170 to
    -120 (tiers.is_lock_price, which also bars a football favorite only our model likes), the Dog a +100 to +220
    moneyline dog we give a real shot (40%+, tiers.DOG_FLOOR_WIN). Bug fix, Dec 11: the proven-card promoter took
    ANY proven favorite as the Lock (a -105 could be it) and any proven dog as the Dog (a +280 at 30% could be it)."""
    if tier == "lock":
        return is_lock_price(pick)
    return (pick.market == "h2h" and not pick.is_prop and DOG_MIN_ODDS <= pick.american <= DOG_MAX_ODDS
            and (pick.win_prob or 0) >= DOG_FLOOR_WIN)


SLOT_MOVED = ("Not today's {name}: at {price:+.0f} it's outside the {name}'s range ({rng}), so it posts as a "
              "regular play. Same stake, same proof.")


def off_slot(cards: list) -> list:
    """A Lock / Dog card whose price is outside the owner's range posts as a regular value play instead: its stake
    and proof stay (a proven formula pick passed its test at this price), only the label goes, and the slot
    stays open for a real Lock / Dog. Bug fix, Dec 11: the D503 NHL Lock picks from -150 to +125, so a +110
    dog could have posted as the Lock of the Day."""
    moved = []
    for c in cards:
        if c.tier in ("lock", "dog") and not slot_ok(c.tier, c.pick):
            name, rng = ("Lock", "-170 to -120 favorites") if c.tier == "lock" else ("Dog", "+100 to +220, 40%+ to win")
            c.tier = "value" if c.units > 0 else "lean"
            rs = list(c.reasons or [])
            at = 1 if rs and rs[0].startswith("No bet") else 0  # a 'No bet: no injury report' line stays first (withdraw reads it)
            c.reasons = rs[:at] + [SLOT_MOVED.format(name=name, price=c.pick.american, rng=rng)] + rs[at:]
            moved.append(c)
    return moved


def _small_conference(pool, root: str) -> set[str]:
    """Event ids of the pool's small-conference college hoops games. The study never stops a run."""
    from . import smallconfstudy

    hoops = [e for e in pool if e.sport == "ncaab"]
    try:
        small = smallconfstudy.small_games("ncaab", [(e.home, e.away) for e in hoops], root)
    except Exception as exc:
        log.warning("small-conference check failed: %s", exc)
        return set()
    return {e.event_id for e in hoops if (e.home, e.away) in small}


def daily_lock_dog(ledger: Ledger, now: datetime, root: str = "data") -> list:
    """Owner, Nov 12 ("do both": a Lock and Dog every day, no money unless proven). When today has no
    Lock (or Dog) yet, the best open lean moneyline on today's games becomes it, at 0u: a favorite from
    -120 to -170, or a dog from +100 to +220, where our number beats the market's by the most and still
    beats the price's break-even (withdraw pulls a Lock / Dog lean that doesn't). The board posts its best
    live dog as a lean when no posted lean can be the Dog (tiers.live_dog_pick). It keeps the Lock / Dog
    record; units still come only from proven spots.
    Dec 28: the Lock takes a small-conference college hoops favorite only when nothing else qualifies. At the
    Lock's price those lost 10.7% (751 bets, tuning) and 7.5% (1,070, blind), and lost in all nine seasons.
    Picks from the posted leans (a game is posted once, so a run's new cards miss the morning's leans)."""
    from .ledger import break_even

    taken = ledger.taken_today(now)
    today = ledger.day_of(now)
    done = []
    for tier, (lo, hi) in (("lock", LOCK_RANGE), ("dog", DOG_RANGE)):
        if tier in taken or f"{tier}_lean" in taken:
            continue
        pool = [e for e in ledger.entries.values()
                if e.units <= 0 and e.tier in ("lean", "early", "value") and not e.player and e.market == "h2h"
                and e.status == "pending" and e.start > now and ledger.day_of(e.start) == today
                and lo <= e.odds <= hi and e.win_prob > break_even(e.odds) and e.market_prob is not None
                and e.win_prob - e.market_prob >= MIN_GAP and _fits_slot(tier, e)]
        if not pool:
            continue
        small = _small_conference(pool, root) if tier == "lock" and len(pool) > 1 else set()
        e = max(pool, key=lambda x: (x.event_id not in small, x.win_prob - x.market_prob, x.win_prob))
        name = "Lock" if tier == "lock" else "Dog"
        e.tier, e.day, e.best_rank = tier, today, None
        e.headline = f"{name} of the Day, no money: {e.headline}"
        e.reasons = [f"{name} of the Day with no units: our best {'favorite' if tier == 'lock' else 'underdog'} today, "
                     "but it isn't in a proven spot, so it's tracked, not bet."] + list(e.reasons or [])
        done.append(e)
    return done


def lock_funnel(ledger: Ledger, now: datetime, tier: str = "lock") -> dict | None:
    """Why today has no Lock (or Dog): the daily_lock_dog checks one at a time, on today's open posted
    moneylines, so the run log says which rule stopped it (Dec 4: the Lock missed 10 of the last 20 days
    and nothing in the log said why). None when today already has one. Read-only: it changes nothing."""
    from .ledger import break_even

    taken = ledger.taken_today(now)
    if tier in taken or f"{tier}_lean" in taken:
        return None
    lo, hi = LOCK_RANGE if tier == "lock" else DOG_RANGE
    today = ledger.day_of(now)
    steps = [("open moneylines today", lambda e: True),
             ("in the price range", lambda e: lo <= e.odds <= hi),
             ("beat break-even", lambda e: e.win_prob > break_even(e.odds)),
             (f"our number {MIN_GAP * 100:.0f}+ pts over the market",
              lambda e: e.market_prob is not None and e.win_prob - e.market_prob >= MIN_GAP),
             ("fit the slot rules", lambda e: _fits_slot(tier, e))]
    pool = [e for e in ledger.entries.values()
            if e.units <= 0 and e.tier in ("lean", "early", "value") and not e.player and e.market == "h2h"
            and e.status == "pending" and e.start > now and ledger.day_of(e.start) == today]
    counts = {}
    best = None
    for name, ok in steps:
        if name == f"our number {MIN_GAP * 100:.0f}+ pts over the market" and pool:
            # the closest miss on the gap rule, so the log shows how near it came
            best = max(pool, key=lambda e: e.win_prob - (e.market_prob or e.win_prob))
        pool = [e for e in pool if ok(e)]
        counts[name] = len(pool)
    return {"tier": tier, "counts": counts,
            "closest": None if best is None else
            f"{best.selection} {best.odds:+.0f} (ours {best.win_prob:.0%}, market "
            f"{(best.market_prob or 0):.0%})"}


def lock_funnel_line(f: dict) -> str:
    name = "Lock" if f["tier"] == "lock" else "Dog"
    steps = ", ".join(f"{k} {v}" for k, v in f["counts"].items())
    return f"no {name} yet today: {steps}" + (f"; closest on the gap: {f['closest']}" if f["closest"] else "")


def _audit(ledger: Ledger, now: datetime, root: str) -> None:
    """Owner, Oct 25: every money pick the D503 engine posts today, caught or not, and why not."""
    from pathlib import Path

    from . import rival
    from .d5 import audit
    from .d5.board import LAST_SIDES
    from .ledger import is_formula_pick

    if not LAST_SIDES:  # the board read no D503 games: nothing to compare (and no fetch)
        return
    try:
        picks = rival.fetch(Path(root) / "rival_picks.json")
        today = ledger.day_of(now)
        posted = {(e.event_id, e.side): e.tier for e in ledger.entries.values()
                  if e.units > 0 and e.status != "void" and is_formula_pick(e.reasons)}
        rows = audit.run(picks, LAST_SIDES, posted, now, Path(root) / "d5_audit.json", days=(today,))
        if rows:
            print(f"D503 audit: {sum(r['status'] == 'caught' for r in rows)} of {len(rows)} of his money picks today caught")
    except Exception as exc:  # the audit never stops a run
        log.warning("D503 audit failed: %s", exc)


def _hold_questionable(cards, scans, root: str) -> int:
    """Owner, Oct 28: when a sport's study shows that betting into a key player's unresolved questionable
    status loses to the close, a money pick on that side waits at 0u until the status is final."""
    import json

    from . import injurytiming

    try:
        timing = json.loads((Path(root) / "injury_timing.json").read_text())
    except (OSError, ValueError):
        return 0
    ctxs = {s.sport.key: s.contexts for s in scans}
    held = 0
    for c in cards:
        if c.units <= 0:
            continue
        ctx = (ctxs.get(c.sport) or {}).get(c.pick.event_id)
        who = injurytiming.holding(timing.get(c.sport), c, ctx, c.sport, root)
        if who:
            c.units, c.best_rank = 0.0, None
            if c.tier in ("lock", "dog"):
                c.tier = "lean"
            c.reasons.insert(0, f"⏸ On hold: {who} is questionable. Betting before a key player's status is "
                                "final has lost to the closing line in our study; it posts if he's cleared.")
            held += 1
    return held


def simulate_history(
    provider,
    sports: list[SportConfig],
    ledger: Ledger,
    settings: Settings,
    days: int = 21,
    runs_per_day: int = 2,
    props: bool = True,
) -> dict[str, BrainReport]:
    """Demo only: replay past days on the synthetic provider so the ledger has
    a graded history (picks are made with data available at that time)."""
    end = provider.now
    brains: dict[str, BrainReport] = {}
    step = timedelta(hours=24 / runs_per_day)
    t = end - timedelta(days=days)
    while t < end:
        provider.clock = t
        res = run_cycle(provider, sports, ledger, settings, t, props=props, hours_ahead=36)
        brains.update(res.brains)
        t += step
    provider.clock = end
    return brains


def _funnel(scans, settings) -> None:
    """Log how many sides survive each rule, so an empty board can be explained."""
    from collections import Counter

    from .edge import best_per_event, qualifying
    from .tiers import LEGIT_MIN_WIN, backed, not_legit

    game = [p for s in scans for p in s.picks if not p.is_prop]
    ev_ok = qualifying(game, settings)
    best = best_per_event(game, settings)
    reasons = Counter()
    for p in best:
        if not backed(p, settings):
            reasons["paused by CLV"] += 1
        elif (r := not_legit(p, settings)):
            reasons[r.split(" (")[0][:60]] += 1
        elif p.win_prob < LEGIT_MIN_WIN:
            reasons["under 45% to win"] += 1
        else:
            reasons["passes"] += 1
    top = sorted(game, key=lambda p: p.ev, reverse=True)[:5]
    print(f"funnel: {len(game)} sides, {len(ev_ok)} with {settings.min_ev:.0%}+ edge, {len(best)} best per game: "
          + ", ".join(f"{k} {v}" for k, v in reasons.most_common()))
    for p in top:
        print(f"  top edge: {p.sport} {p.selection} {p.american:+.0f} ev {p.ev:+.1%} win {p.win_prob:.0%} "
              f"market {p.market_prob if p.market_prob is None else round(p.market_prob, 3)} warn {bool(p.warnings)}")
