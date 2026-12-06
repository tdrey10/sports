"""Each proven spot keeps its own closing-line record and loses its money when that record says so (Dec 5)."""
from datetime import timedelta

import pytest

from sportsedge.ledger import Ledger, spot_key
from sportsedge.runner import SPOT_PAUSED, _pause_losing_spots
from tests.test_ledger import NOW, START, card, make_pick

SPOT = "PROVEN: 40 upset hangover · dog ML: own last game was a shock loss"


def _book(n, fair, proven=SPOT, units=0.5, tier="value"):
    L = Ledger()
    for i in range(n):
        c = card(make_pick(market="h2h", side="home", point=None, american=100, event_id=f"ev{i}",
                           market_prob=fair), tier=tier, units=units)
        c.proven = proven
        L.publish([c], NOW)
    return L


def test_spot_key_drops_only_the_grade():
    assert spot_key(SPOT) == "40 upset hangover · dog ML: own last game was a shock loss"
    assert spot_key("STRONG: 40 upset hangover · x") == spot_key("CLV: 40 upset hangover · x") == "40 upset hangover · x"
    assert spot_key("Price shopping: our own picks beat the closing line") \
        == "Price shopping: our own picks beat the closing line"  # not a grade: kept whole
    assert spot_key("") == ""


def test_publish_saves_the_spot_and_it_survives_a_reload(tmp_path):
    L = _book(1, 0.5)
    (e,) = L.entries.values()
    assert e.proven == spot_key(SPOT)
    L.save(tmp_path / "l.json")
    assert next(iter(Ledger.load(tmp_path / "l.json").entries.values())).proven == spot_key(SPOT)


def test_spot_clv_pauses_a_spot_that_keeps_losing_to_the_close():
    after = START + timedelta(hours=1)
    # +100 on a side that closed at 45%: -10% CLV every time; 40 of them is past the pause bar
    t = _book(40, 0.45).spot_clv(after)[spot_key(SPOT)]
    assert t["picks"] == 40 and t["avg_clv"] == pytest.approx(-0.10) and t["factor"] == 0.0
    assert _book(39, 0.45).spot_clv(after)[spot_key(SPOT)]["factor"] == 0.5  # not enough picks to pause yet
    assert _book(40, 0.55).spot_clv(after)[spot_key(SPOT)]["factor"] == 1.25  # beating the close
    assert _book(40, 0.45).spot_clv(NOW) == {}  # games not started: no close yet


def test_spot_clv_ignores_leans_and_picks_without_a_spot():
    after = START + timedelta(hours=1)
    assert _book(40, 0.45, units=0.0, tier="lean").spot_clv(after) == {}  # leans aren't the spot's money
    assert _book(40, 0.45, proven="").spot_clv(after) == {}


def test_a_paused_spot_loses_its_money_and_nothing_else_does():
    key = spot_key(SPOT)
    paused = card(make_pick(market="h2h", point=None, american=120), units=0.5)
    paused.proven, paused.best_rank, paused.reasons = SPOT, 1, ["✅ Money play · 0.5u: dog off a shock loss.", "why"]
    other = card(make_pick(market="h2h", point=None, american=120, event_id="ev2"), units=0.5)
    other.proven = "PROVEN: 07 altitude · over"
    halved = card(make_pick(market="h2h", point=None, american=120, event_id="ev3"), units=0.5)
    halved.proven = "STRONG: 99 other · x"
    out = _pause_losing_spots([paused, other, halved], {key: {"factor": 0.0}, "99 other · x": {"factor": 0.5}})
    assert out == [paused]
    assert paused.units == 0.0 and paused.tier == "lean" and paused.best_rank is None
    assert paused.reasons == [SPOT_PAUSED, "why"]
    assert other.units == 0.5 and halved.units == 0.5 and other.tier == "value"
    assert _pause_losing_spots([other], {}) == [] and other.units == 0.5  # no record yet: untouched


def _old_book(n, reason, sport="nfl", market="totals", side="under", fair=0.45, units=1.0):
    """Money picks from before Dec 5: no proven tag, the spot only in the money line."""
    L = Ledger()
    for i in range(n):
        c = card(make_pick(market=market, side=side, point=None if market == "h2h" else 41.5, american=100,
                           event_id=f"ev{i}", sport=sport,
                           market_prob=fair), tier="value", units=units)
        L.publish([c], NOW)
    for e in L.entries.values():  # saved before the tag existed
        e.proven, e.reasons = "", [reason, "why"]
    return L


def test_untagged_older_money_picks_count_for_their_spot():
    """Bug fix, Dec 6: only 1 of ~195 money picks had a proven tag, so spot_clv started every spot from zero."""
    after = START + timedelta(hours=1)
    t = _old_book(40, "✅ Money play · 1u: wind 16 mph at kickoff: under.").spot_clv(after)
    assert t["06 weather totals · under, wind 15+ mph"]["factor"] == 0.0
    alt = _old_book(3, "✅ Money play · 1u: A @ B: road team visiting altitude.", sport="ncaab", side="over")
    assert list(alt.spot_clv(after)) == ["College hoops game factors · road team visiting altitude"]
    dog = _old_book(2, "✅ Money play · 0.5u: Home got upset as a big favorite last game, and dogs...", sport="nba",
                    market="h2h", side="home")
    assert list(dog.spot_clv(after)) == ["40 upset hangover · dog ML: own last game was a shock loss"]


def test_untagged_picks_need_the_matching_bet_and_money():
    after = START + timedelta(hours=1)
    wind = "✅ Money play · 1u: wind 16 mph at kickoff: under."
    assert _old_book(5, wind, side="over").spot_clv(after) == {}  # an over is not the wind-under spot
    assert _old_book(5, wind, sport="ncaaf").spot_clv(after) == {}  # NFL only
    assert _old_book(5, wind, units=0.0).spot_clv(after) == {}  # leans never count
    assert _old_book(5, "Lean: wind 16 mph at kickoff: under.").spot_clv(after) == {}  # not the money line
    assert _old_book(5, "✅ Money play · 1u: some model edge.").spot_clv(after) == {}


def test_a_tag_wins_over_the_text():
    after = START + timedelta(hours=1)
    L = _old_book(2, "✅ Money play · 1u: wind 16 mph at kickoff: under.")
    for e in L.entries.values():
        e.proven = spot_key(SPOT)
    assert list(L.spot_clv(after)) == [spot_key(SPOT)]
