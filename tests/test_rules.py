"""The blueprint's money rules: each one gets a test so it never quietly comes back."""

from dataclasses import replace

from sportsedge.data.espn import parse_injuries
from sportsedge.data.sample import SampleProvider
from sportsedge.edge import Settings, qualifying
from sportsedge.engine import Engine, injury_factor
from sportsedge.models.game import predict_game
from sportsedge.sports import SPORTS, resolve
from sportsedge.tiers import build_cards

from tests.test_ledger import make_pick


def test_never_bet_worse_than_minus_200():
    s = Settings(min_ev=0.0)  # owner, Dec 23: "If it's not over -200 post it" (was -150)
    ok = make_pick(american=-200, ev=0.03)
    too_short = make_pick(american=-201, ev=0.03, event_id="ev2")
    assert qualifying([ok, too_short], s) == [ok]


def test_injury_report_lists_every_team_with_positions():
    report = parse_injuries({"injuries": [
        {"displayName": "Buffalo Bills", "injuries": [
            {"athlete": {"displayName": "Josh Allen", "position": {"abbreviation": "QB"}}, "status": "Out"}]},
        {"displayName": "Miami Dolphins", "injuries": []},
    ]})
    assert report["Buffalo Bills"] == [("Josh Allen", "Out", "QB")]
    assert report["Miami Dolphins"] == []  # listed with nobody out: known healthy, not unknown


def test_nfl_qb_out_costs_about_eight_points_of_win_chance():
    from sportsedge.models.ratings import TeamRatings

    cfg = SPORTS["nfl"]
    r = TeamRatings(link="identity", mu=22.0, hfa=0.0, off={"A": 0.0, "B": 0.0}, deff={"A": 0.0, "B": 0.0})
    base = predict_game(cfg, r, "A", "B", neutral=True).p_home
    eh, _ = r.expected_scores("A", "B", True)
    hurt = predict_game(cfg, r, "A", "B", neutral=True, home_factor=injury_factor(cfg, 0.08, eh)).p_home
    assert 0.06 < base - hurt < 0.10
    assert injury_factor(SPORTS["nhl"], 0.08, 3.0) == 1.0  # weights only where the blueprint sets them


def test_unknown_injuries_mean_no_bet():
    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,epl")]
    epl = next(s for s in scans if s.sport.key == "epl")
    # Soccer has no injury feed at all: judged on form and stats, not blocked (owner's call).
    assert epl.contexts and not any(ctx.injuries_unknown for ctx in epl.contexts.values())
    nba = next(s for s in scans if s.sport.key == "nba")
    assert nba.contexts and not any(ctx.injuries_unknown for ctx in nba.contexts.values())
    cards = build_cards(scans, engine.settings, provider.now)
    soccer = [c for c in cards if c.sport == "epl"]
    assert all(any(r.startswith("No injury report is published") for r in c.reasons) for c in soccer)
    assert any(c.units > 0 for c in cards if c.sport == "nba")


def test_failed_injury_feed_is_unknown_not_healthy():
    provider = SampleProvider(seed=5)

    def broken(cfg):
        raise RuntimeError("feed down")

    provider.injuries = broken
    engine = Engine(provider, Settings(), now=provider.now)
    scan = engine.scan(SPORTS["nba"])
    assert scan.contexts and all(ctx.injuries_unknown for ctx in scan.contexts.values())
    assert not [c for c in build_cards([scan], engine.settings, provider.now) if c.units > 0]


def test_unproven_bet_types_are_sized_at_half_a_unit():
    from sportsedge.tiers import units_for

    big = make_pick(kelly=0.03, sport="nfl", market="spreads")
    assert units_for(big) == 3.0  # no studies loaded: normal quarter-Kelly sizing
    assert units_for(big, Settings(proven=set())) == 0.5
    assert units_for(big, Settings(proven={"nfl:spreads"})) == 3.0
    assert units_for(big, Settings(proven={"nfl:over/under", "nba:spreads"})) == 0.5


def test_a_lock_and_a_dog_every_morning():
    from sportsedge.ledger import Ledger
    from sportsedge.tiers import DOG_MAX_ODDS, DOG_MIN_ODDS

    provider = SampleProvider(seed=5)
    strict = Settings(min_ev=0.5, fill=True)  # nothing can clear this bar; no-unit fill switched on
    engine = Engine(provider, strict, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    cards = build_cards(scans, strict, provider.now)
    heads = {c.tier: c for c in cards if c.tier in ("lock", "dog")}
    assert set(heads) == {"lock", "dog"}  # a Lock and a Dog every day
    assert all(c.units == 0 for c in heads.values())  # no units without a real edge
    assert heads["lock"].reasons[0].startswith("Today's most likely winner")
    assert heads["dog"].reasons[0].startswith("Lean ")
    assert DOG_MIN_ODDS <= heads["dog"].pick.american <= DOG_MAX_ODDS
    assert heads["lock"].pick.american >= -150

    # A no-unit pick this morning doesn't block a real Lock or Dog later in the day.
    ledger = Ledger()
    ledger.publish(cards, provider.now)
    assert ledger.taken_today(provider.now) >= {"lock_lean", "dog_lean"}
    assert not {"lock", "dog"} & ledger.taken_today(provider.now)
    again = build_cards(scans, strict, provider.now, taken_today=ledger.taken_today(provider.now))
    assert not [c for c in again if c.tier in ("lock", "dog")]  # no second lean the same day


def test_lock_and_dog_even_when_no_side_shows_an_edge():
    provider = SampleProvider(seed=5)
    strict = Settings(min_ev=0.5, fill=True)
    engine = Engine(provider, strict, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    for scan in scans:
        for p in scan.picks:
            p.ev = -0.02  # the market is right about everything today
    heads = {c.tier: c for c in build_cards(scans, strict, provider.now) if c.tier in ("lock", "dog")}
    assert set(heads) == {"lock", "dog"} and all(c.units == 0 for c in heads.values())
    # By default nothing unbacked is posted: no maybes on the board.
    plain = Settings(min_ev=0.5)
    # No Lock or Dog without an edge: a day with nothing that beats its price posts nothing.
    def unbacked(settings):
        return [c for c in build_cards(scans, settings, provider.now) if c.units == 0]
    assert not unbacked(plain)
    assert not unbacked(Settings(min_ev=0.5, daily_lock=True))  # the daily Lock never posts a side that loses to its price


def test_daily_lock_and_dog_leans_must_beat_break_even():
    from sportsedge.ledger import break_even

    provider = SampleProvider(seed=5)
    settings = Settings(min_ev=0.5)  # nothing clears the bar for units today
    engine = Engine(provider, settings, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    for scan in scans:
        for i, p in enumerate(scan.picks):
            p.ev = 0.01 if i % 3 == 0 else -0.02  # a few sides beat their price, most don't
    heads = {c.tier: c for c in build_cards(scans, settings, provider.now) if c.tier in ("lock", "dog")}
    assert set(heads) == {"lock", "dog"}  # one of each, every day
    assert all(c.units == 0 for c in heads.values())  # no units: a lean, clearly labeled
    assert all(c.pick.ev > 0 for c in heads.values())  # never a side that loses to its price
    off = Settings(min_ev=0.5, daily_heads=False)
    assert not [c for c in build_cards(scans, off, provider.now) if c.tier in ("lock", "dog")]


def test_withdraw_keeps_a_daily_lock_lean_only_while_it_beats_break_even():
    from datetime import timedelta

    from sportsedge.ledger import Ledger
    from tests.test_ledger import START, card, make_pick

    now = START - timedelta(hours=5)
    led = Ledger()
    good = make_pick(event_id="a", american=-120, win_prob=0.58)  # needs 54.5%
    bad = make_pick(event_id="b", american=-142, win_prob=0.56)  # needs 58.7%: the brother's catch
    led.publish([card(good, tier="lock", units=0.0), card(bad, tier="dog", units=0.0)], now)
    led.withdraw(Settings(), now)
    status = {e.event_id: e.status for e in led.entries.values()}
    assert status == {"a": "pending", "b": "void"}


def test_only_bets_backed_by_a_blind_test_are_posted():
    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    assert build_cards(scans, Settings(), provider.now)  # no studies loaded: open
    strict = dict(require_proven=True)
    assert build_cards(scans, Settings(proven=set(), **strict), provider.now) == []  # nothing proven
    from sportsedge.tiers import market_key

    kind = market_key(next(c for c in build_cards(scans, Settings(), provider.now) if c.units > 0).pick)
    only = [c for c in build_cards(scans, Settings(proven={kind}, lock_units=0, **strict), provider.now)
            if c.units > 0]
    assert only and all(market_key(c.pick) == kind for c in only)


def test_a_lock_must_pass_every_strict_check():
    from sportsedge.tiers import LOCK_MIN_CASH, LOCK_MIN_MARKET, LOCK_MIN_PROB

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb,nfl")]
    for c in build_cards(scans, engine.settings, provider.now):
        if c.tier == "lock" and c.units > 0:
            p = c.pick
            assert p.model_prob >= LOCK_MIN_PROB and p.market_prob >= LOCK_MIN_MARKET
            assert p.win_prob >= LOCK_MIN_CASH - 0.05 and p.american >= -150 and not p.warnings


def test_bets_the_blind_study_says_lose_are_flagged():
    from sportsedge.tiers import losing_kind, track_line

    pick = make_pick(sport="nba", market="spreads", american=-110)
    losing = {"bets": 120, "won": 50, "lost": 70, "roi": -0.12, "se": 0.05}
    luck = {"bets": 120, "won": 58, "lost": 62, "roi": -0.03, "se": 0.09}
    assert losing_kind(pick, Settings()) is None  # no studies: nothing to go on
    assert losing_kind(pick, Settings(track={"nba:spreads": luck})) is None  # within luck
    assert losing_kind(pick, Settings(track={"nba:spreads": losing})) == "spreads"
    assert losing_kind(pick, Settings(track={"nba:coin flips (-149 to +149)": losing})) == "coin flips"
    assert losing_kind(pick, Settings(track={"nfl:spreads": losing})) is None  # other sport
    small = dict(losing, bets=12)
    assert losing_kind(pick, Settings(track={"nba:spreads": small})) is None  # too few bets to judge
    assert "spreads 58-62 (-3.0%)" in track_line(pick, Settings(track={"nba:spreads": luck}))


def test_only_legitimate_edges_get_units():
    from sportsedge.tiers import not_legit

    ok = make_pick(sport="nfl", market="spreads", american=-110, win_prob=0.55, market_prob=0.52)
    assert not_legit(ok, Settings()) is None
    assert "market price" in not_legit(make_pick(market_prob=None), Settings())
    assert "only 22%" in not_legit(make_pick(american=400, win_prob=0.22, market_prob=0.18), Settings(), min_win=0.45)
    losing = {"bets": 23, "won": 6, "lost": 17, "roi": -0.5, "se": 0.2}
    assert "lost in the blind study" in not_legit(ok, Settings(track={"nfl:all": losing}))


def test_open_picks_that_fail_the_bar_are_withdrawn():
    from datetime import timedelta

    from sportsedge.ledger import Ledger
    from tests.test_ledger import NOW, card

    led = Ledger()
    good = make_pick(event_id="1", win_prob=0.55, market_prob=0.52)
    longshot = make_pick(event_id="2", market="h2h", side="away", point=None, american=425, win_prob=0.2, market_prob=0.18)
    nomarket = make_pick(event_id="3", market_prob=None)
    led.publish([card(good, tier="early"), card(longshot, tier="early"), card(nomarket, tier="value")], NOW)
    dup = make_pick(event_id="abcdef0123456789abcdef0123456789", win_prob=0.55, market_prob=0.52)  # same game, other source
    led.publish([card(dup, tier="early")], NOW)
    pulled = led.withdraw(Settings(), NOW - timedelta(hours=1))
    assert {e.event_id for e in pulled} == {"2", "3", "abcdef0123456789abcdef0123456789"}
    assert all(e.status == "void" and e.reasons[0].startswith("Withdrawn") for e in pulled)
    assert next(e for e in led.entries.values() if e.event_id == "1").status == "pending"


def test_a_withdrawn_pick_can_come_back_as_the_daily_lock():
    from datetime import timedelta

    from sportsedge.ledger import Ledger
    from tests.test_ledger import NOW, card

    led = Ledger()
    p = make_pick(event_id="9", market_prob=None)
    led.publish([card(p, tier="value")], NOW)
    led.withdraw(Settings(), NOW - timedelta(hours=1))
    e = next(iter(led.entries.values()))
    assert e.status == "void" and "lock_lean" not in led.taken_today(NOW)
    led.publish([card(p, tier="lock", units=0.0)], NOW)
    assert e.status == "pending" and e.tier == "lock" and e.units == 0.0
    assert "lock_lean" in led.taken_today(NOW)


def test_clv_is_the_reward_that_adapts_trust():
    from datetime import timedelta

    from sportsedge.ledger import Ledger
    from sportsedge.tiers import backed, units_for
    from tests.test_ledger import NOW, card

    def ledger_with(clv_fair, n):
        led = Ledger()
        for i in range(n):
            led.publish([card(make_pick(event_id=f"e{i}", sport="nba", american=-110))], NOW)
        for e in led.entries.values():
            e.close_fair = clv_fair  # -110 pays 1.909: fair 0.50 -> CLV -4.5%, 0.55 -> +5%
        return led

    later = NOW + timedelta(days=1)
    bad = ledger_with(0.50, 60).clv_trust(later)["nba:spreads"]
    good = ledger_with(0.55, 60).clv_trust(later)["nba:spreads"]
    few = ledger_with(0.50, 5).clv_trust(later)["nba:spreads"]
    assert bad["factor"] == 0.0 and good["factor"] == 1.25 and few["factor"] == 1.0  # few picks: no change
    pick = make_pick(sport="nba", market="spreads", kelly=0.02)
    assert not backed(pick, Settings(clv_trust={"nba:spreads": 0.0}))
    assert backed(pick, Settings(proven=set()))  # unproven but with a real edge: posts (half a unit)
    assert units_for(pick, Settings(clv_trust={"nba:spreads": 0.5})) == 1.0
    assert units_for(pick) == 2.0


def test_no_bet_posts_below_its_break_even():
    from sportsedge.ledger import Ledger, break_even
    from tests.test_ledger import NOW, card

    assert round(break_even(-142), 3) == 0.587 and break_even(150) == 0.4
    led = Ledger()
    short = make_pick(event_id="a", market="h2h", side="home", point=None, american=-142, win_prob=0.56)
    good = make_pick(event_id="b", market="h2h", side="home", point=None, american=-142, win_prob=0.62)
    added = led.publish([card(short, tier="lock"), card(good, tier="lock")], NOW)
    assert [e.event_id for e in added] == ["b"]  # 56% at -142 (needs 59%) never posts


def test_daily_lock_weighs_the_edge_not_just_the_favorite():
    provider = SampleProvider(seed=5)
    settings = Settings(min_ev=0.5)
    engine = Engine(provider, settings, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    sides = [p for scan in scans for p in scan.picks if not p.is_prop and p.market in ("h2h", "spreads")]
    for p in sides:
        p.ev, p.warnings = -0.05, []
    fav, edge = sorted(sides, key=lambda p: p.american)[:2]
    fav.american, fav.win_prob, fav.ev = -165, 0.63, 0.002  # the favorite: barely beats -165
    edge.american, edge.win_prob, edge.ev = -125, 0.59, 0.062  # a smaller favorite with a real edge
    fav.market = edge.market = "h2h"  # a Lock is a moneyline favorite, never a spread
    for p in (fav, edge):
        p.market_prob, p.model_prob = p.win_prob - 0.01, p.win_prob
    lock = next(c for c in build_cards(scans, settings, provider.now) if c.tier == "lock")
    assert lock.pick is edge


def test_money_only_on_proven_bet_types():
    from sportsedge.tiers import market_key

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    open_cards = [c for c in build_cards(scans, Settings(), provider.now) if c.units > 0]
    assert open_cards  # no studies loaded: everything is open
    first = open_cards[0].pick
    proven_one = Settings(proven={market_key(first)})
    cards = build_cards(scans, proven_one, provider.now)
    money = [c for c in cards if c.units > 0 and c.tier != "lock"]  # the daily Lock: see the next test
    assert money and all(market_key(c.pick) == market_key(first) for c in money)  # only the proven kind
    unproven = [c for c in cards if market_key(c.pick) != market_key(first) and not c.pick.is_prop
                and c.tier != "lock"]
    assert unproven and all(c.units == 0 for c in unproven)  # still posted, as no-unit leans
    assert all(c.tier in ("lean", "lock", "dog") for c in unproven)
    old_way = build_cards(scans, Settings(proven={market_key(first)}, units_proven_only=False, lock_units=0),
                          provider.now)
    assert any(c.units == 0.5 and market_key(c.pick) != market_key(first) for c in old_way)  # ½ unit before


def test_the_lock_is_never_a_lean_when_it_passes_every_rule():
    """Owner's rule: an unproven Lock carries a stake sized to its edge (½u thin, 1u strong) if it
    passes every bet rule; an edge too thin for ½u gets none. It stays out of the Top bets, and
    lock_units=0 turns the stake off."""
    from sportsedge.ledger import break_even

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    nothing_proven = Settings(proven=set())
    (lock,) = [c for c in build_cards(scans, nothing_proven, provider.now) if c.tier == "lock"]
    from sportsedge.tiers import HEAD_MAX_UNITS, units_for

    assert lock.units == units_for(lock.pick, nothing_proven, cap=HEAD_MAX_UNITS) and lock.best_rank is None
    assert lock.units in (0.0, 0.5, 1.0)  # sized to the edge; this sample's thin edge gets none
    assert lock.pick.ev > 0 and lock.pick.american >= -170
    assert lock.pick.win_prob > break_even(lock.pick.american)
    strong = make_pick(market="h2h", american=-130, win_prob=0.62, kelly=0.03)
    assert units_for(strong, nothing_proven, cap=HEAD_MAX_UNITS) == 1.0  # a strong edge gets more
    (off,) = [c for c in build_cards(scans, Settings(proven=set(), lock_units=0), provider.now) if c.tier == "lock"]
    assert off.units == 0


def test_a_lock_is_a_moneyline_favorite_and_overreaching_spreads_never_post():
    from sportsedge.tiers import LOCK_MAX_ODDS, LOCK_MIN_ODDS, overreach

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb,nfl")]
    # The Florida -10.5 case: our model 62%, the market 50% on a spread.
    florida = make_pick(market="spreads", american=-115, win_prob=0.54, market_prob=0.50)
    florida.model_prob = 0.62
    assert overreach(florida)
    ok = make_pick(market="spreads", american=-110, win_prob=0.54, market_prob=0.52)
    ok.model_prob = 0.57
    assert not overreach(ok)
    cards = build_cards(scans, Settings(), provider.now)
    for c in cards:
        if c.tier == "lock":
            assert c.pick.market == "h2h" and LOCK_MIN_ODDS <= c.pick.american <= LOCK_MAX_ODDS
        assert not overreach(c.pick)


def test_leans_never_go_to_a_favorite_on_the_models_word_alone():
    from sportsedge.tiers import favorite_overreach, is_lock_price

    def pick(market, american, model, mkt, sport="nfl", point=None):
        p = make_pick(market=market, american=american, sport=sport, point=point, market_prob=mkt)
        p.model_prob = model
        return p

    assert favorite_overreach(pick("h2h", -142, 0.665, 0.567))  # the Vikings lean: model 10 pts above
    assert not favorite_overreach(pick("h2h", 130, 0.48, 0.42))  # a dog the model likes: fine
    assert not favorite_overreach(pick("h2h", -142, 0.58, 0.567))  # model and market agree
    assert favorite_overreach(pick("spreads", -110, 0.56, 0.52, point=-4.0))  # football favorite laying points
    assert not favorite_overreach(pick("spreads", -110, 0.56, 0.52, sport="nba", point=-4.0))  # not football
    assert not is_lock_price(pick("h2h", -142, 0.665, 0.567))  # no football Lock on the model's word alone
    assert is_lock_price(pick("h2h", -142, 0.665, 0.567, sport="nhl"))

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb,nfl")]
    leans = [c for c in build_cards(scans, Settings(), provider.now) if c.tier == "lean"]
    assert leans and not any(favorite_overreach(c.pick) for c in leans)


def test_unproven_early_value_stays_early_with_no_units_and_is_kept_on_the_board():
    from datetime import timedelta

    from sportsedge.ledger import Ledger

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb,nfl")]
    early_now = provider.now - timedelta(days=3)  # every game is more than 24 hours out
    cards = [c for c in build_cards(scans, Settings(proven=set()), early_now) if c.tier == "early"]
    assert cards and all(c.units == 0 and c.pick.win_prob >= 0.45 for c in cards)
    L = Ledger()
    entries = L.publish(cards, early_now)
    assert entries
    assert not L.withdraw(Settings(proven=set()), early_now)  # no-unit early value is not pulled


def test_daily_card_fills_only_with_sides_that_beat_the_price_once_vegas_is_trusted():
    from sportsedge.tiers import DAILY_FLOOR_EV, DAILY_MIN, LEAN_MAX_GAP, trusted_ev

    provider = SampleProvider(seed=5)
    settings = Settings(min_ev=0.5, show_leans=False, daily_lock=False, daily_heads=False)  # an empty board
    engine = Engine(provider, settings, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    base = build_cards(scans, settings, provider.now)
    filled = build_cards(scans, settings, provider.now, posted_today=0)
    card = [c for c in filled if c.reasons and c.reasons[0].startswith("Daily card")]
    assert card and len(filled) > len(base)
    assert len(card) <= DAILY_MIN  # a short card beats one padded with coin flips paying the juice
    for c in card:
        assert c.tier == "lean" and c.units == 0 and c.pick.ev >= DAILY_FLOOR_EV and c.pick.win_prob >= 0.45
        assert trusted_ev(c.pick, settings) > 0 and abs(c.pick.model_prob - c.pick.market_prob) <= LEAN_MAX_GAP
        assert -200 <= c.pick.american <= 300
    assert len({c.pick.event_id for c in card}) == len(card)  # one per game
    full = build_cards(scans, settings, provider.now, posted_today=DAILY_MIN)
    assert not any(c.reasons and c.reasons[0].startswith("Daily card") for c in full)


def test_dog_of_the_day_only_when_we_think_the_dog_can_win():
    from datetime import timedelta

    from sportsedge.ledger import Ledger
    from sportsedge.tiers import DOG_MIN_WIN
    from tests.test_ledger import START, card, make_pick

    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    from sportsedge.tiers import DOG_FLOOR_WIN

    for c in build_cards(scans, engine.settings, provider.now):
        if c.tier == "dog":  # only a dog we think can win, at a price it beats
            assert c.pick.win_prob >= max(DOG_FLOOR_WIN, DOG_MIN_WIN) and c.pick.ev > 0
    led = Ledger()
    now = START - timedelta(hours=3)
    long = card(make_pick(event_id="d1", market="h2h", side="away", point=None, american=220, win_prob=0.32,
                          ev=0.01), tier="dog", units=0.0)
    live = card(make_pick(event_id="d2", market="h2h", side="away", point=None, american=120, win_prob=0.48,
                          ev=0.05), tier="dog", units=0.0)
    gone, kept = led.publish([long, live], now)
    led.withdraw(Settings(), now)
    assert gone.status == "void" and gone.reasons[0].startswith("Pulled: we only had them winning 32%")
    assert kept.status == "pending"


def test_trusted_ev_shrinks_our_number_to_what_the_study_says_it_earned():
    from sportsedge.tiers import model_trust, trusted_ev
    from tests.test_ledger import make_pick

    p = replace(make_pick(), market="totals", sport="nhl", american=-110, model_prob=0.56, market_prob=0.52)
    trust = model_trust({"nhl": {"weights": {"total": 0.0, "margin": 0.0, "win": 0.0}}})
    assert trust["nhl:totals"] == 0.0
    # Vegas gets all the say: 52% at -110 loses to the juice, whatever our ratings think.
    assert trusted_ev(p, Settings(model_trust=trust)) < 0
    full = model_trust({"nhl": {"weights": {"total": 1.0}}})
    assert trusted_ev(p, Settings(model_trust=full)) > 0
    # Our model 10 points off the market is the model missing something: never a lean.
    assert trusted_ev(replace(p, model_prob=0.63), Settings(model_trust=full)) < 0


def test_value_early_and_best_bets_need_an_edge_the_data_backs():
    from sportsedge.tiers import trusted_ev

    provider = SampleProvider(seed=5)
    loose = Settings(min_ev=0.0, show_leans=False, daily_lock=False, daily_heads=False)
    engine = Engine(provider, loose, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    trust = {f"{s}:{m}": 0.0 for s in ("nba", "nhl", "mlb") for m in ("h2h", "totals", "spreads")}
    strict = Settings(min_ev=0.0, show_leans=False, daily_lock=False, daily_heads=False, model_trust=trust)
    before = [c for c in build_cards(scans, loose, provider.now) if c.tier in ("value", "early")]
    after = [c for c in build_cards(scans, strict, provider.now) if c.tier in ("value", "early")]
    assert len(after) < len(before)
    # No proven types or spots here: what's left beats its price with Vegas getting all the say.
    assert all(trusted_ev(c.pick, strict) > 0 for c in after if not c.pick.is_prop)


def test_props_use_this_seasons_box_scores_only():
    from datetime import datetime, timedelta, timezone

    from sportsedge.engine import this_season
    from sportsedge.models.props import PlayerGame
    from sportsedge.models.ratings import GameResult

    april = datetime(2026, 4, 10, tzinfo=timezone.utc)
    october = datetime(2026, 10, 21, tzinfo=timezone.utc)
    results = [GameResult(f"a{i}", april + timedelta(days=i), "A", "B", 100, 90) for i in range(5)]
    results += [GameResult(f"o{i}", october + timedelta(days=i), "A", "B", 100, 90) for i in range(2)]
    lines = [PlayerGame("a1", april + timedelta(days=1), "Old Guy", "A", {"points": 30}),
             PlayerGame("o1", october + timedelta(days=1), "New Guy", "A", {"points": 20})]
    assert [pg.player for pg in this_season(lines, results)] == ["New Guy"]
    assert this_season(lines, results[:5]) == lines  # no off-season in sight: nothing dropped



def test_dog_of_the_day_gets_units_sized_to_its_edge():
    provider = SampleProvider(seed=5)
    settings = Settings(proven=set())
    engine = Engine(provider, settings, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    for c in build_cards(scans, settings, provider.now):
        if c.tier in ("lock", "dog"):
            assert c.pick.market_prob is not None  # always checked against a market price
            if c.tier == "dog" and c.units > 0:
                assert c.units in (0.5, 1.0) and c.pick.ev > 0 and c.pick.american > 0  # sized to the edge
    none = Settings(proven=set(), dog_units=0.0)
    assert all(c.units == 0 for c in build_cards(scans, none, provider.now) if c.tier == "dog")


def test_no_pick_is_ever_unverified():
    from dataclasses import replace

    from sportsedge.data.espn_odds import ESTIMATED_BOOK
    from sportsedge.tiers import verified

    p = make_pick(market="h2h", american=120, market_prob=0.45)
    assert verified(p) and not verified(replace(p, market_prob=None))
    prop = replace(p, player="Somebody", market="player_points")
    assert verified(replace(prop, book="draftkings")) and not verified(replace(prop, book=ESTIMATED_BOOK))
    provider = SampleProvider(seed=5)
    engine = Engine(provider, Settings(), now=provider.now)
    scans = [engine.scan(c, props=True) for c in resolve("nba,nhl,mlb")]
    assert all(verified(c.pick) for c in build_cards(scans, engine.settings, provider.now))


def test_daily_card_fills_from_sports_another_board_runs_but_only_as_card_leans(capsys):
    """Bug fix Dec 7: the D503 board runs the six US sports, so the old board (where the daily card
    lives) only saw soccer and a 7-pick Monday couldn't add one NBA/NHL side. ``card_scans`` feeds
    their sides to the daily card fill only: no value, early or lean pick of its own, never units."""
    provider = SampleProvider(seed=5)
    settings = Settings(min_ev=0.5, show_leans=False, daily_lock=False, daily_heads=False)
    engine = Engine(provider, settings, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba,nhl,mlb")]
    alone = build_cards(scans, settings, provider.now, posted_today=0)
    assert not build_cards([], settings, provider.now, posted_today=0)  # the old bug: nothing to fill from
    via_card = build_cards([], settings, provider.now, posted_today=0, card_scans=scans)
    assert via_card
    assert {(c.pick.event_id, c.pick.side, c.pick.market) for c in via_card} \
        == {(c.pick.event_id, c.pick.side, c.pick.market) for c in alone if c.reasons[0].startswith("Daily card")}
    assert all(c.tier == "lean" and c.units == 0 and c.reasons[0].startswith("Daily card") for c in via_card)
    # A game another board already posted this run is covered: never a second pick on it.
    taken = {c.pick.event_id for c in via_card}
    again = build_cards([], settings, provider.now, posted_today=0, card_scans=scans, posted_events=taken)
    assert not {c.pick.event_id for c in again} & taken
    # With a full card nothing is added, and value picks from card_scans never post even with a big board.
    assert not build_cards([], Settings(), provider.now, posted_today=8, card_scans=scans)


def test_daily_card_log_counts_games_with_unknown_injuries(capsys):
    """Bug fix Dec 7: unknown-injury games were dropped before the daily card's log counted them, so
    the 'unknown injuries' reason could never show and a thin card had no explanation."""
    provider = SampleProvider(seed=5)
    settings = Settings(min_ev=0.5, show_leans=False, daily_lock=False, daily_heads=False)
    engine = Engine(provider, settings, now=provider.now)
    scans = [engine.scan(c) for c in resolve("nba")]
    for ctx in scans[0].contexts.values():
        ctx.injuries_unknown = [ctx.home]
    capsys.readouterr()
    cards = build_cards([], settings, provider.now, posted_today=0, card_scans=scans)
    assert not cards  # the owner's rule: no report, no post at all
    assert "nba unknown injuries" in capsys.readouterr().out


def test_new_today_counts_only_new_cards_that_join_todays_board():
    from datetime import timedelta

    from sportsedge.ledger import Ledger
    from sportsedge.runner import _new_today
    from tests.test_ledger import START, card, make_pick

    L = Ledger()
    soon = card(make_pick(event_id="g1"))
    later = card(make_pick(event_id="g2"))
    later.pick.commence_time = START + timedelta(days=3)
    early = card(make_pick(event_id="g3"))
    early.tier = "early"
    now = soon.pick.commence_time - timedelta(hours=2)
    assert _new_today(L, [soon, later, early], now) == 1
    L.publish([soon], now)
    assert _new_today(L, [soon], now) == 0  # already on the board: posted_today counts it


def test_run_cycle_on_the_d503_engine_fills_the_daily_card_from_us_sports():
    """Bug fix Dec 7, end to end: on the D503 engine a thin US board still gets its daily card leans."""
    from sportsedge.ledger import Ledger
    from sportsedge.runner import run_cycle

    provider = SampleProvider(seed=5)
    L = Ledger()
    settings = Settings()
    assert settings.engine == "d503"
    run_cycle(provider, resolve("nba,nhl,mlb"), L, settings, provider.now)
    card = [e for e in L.entries.values() if e.reasons and e.reasons[0].startswith("Daily card")]
    assert card and all(e.units == 0 and e.tier == "lean" and e.sport in ("nba", "nhl", "mlb") for e in card)
    assert len({e.event_id for e in card}) == len(card)
