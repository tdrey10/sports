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
