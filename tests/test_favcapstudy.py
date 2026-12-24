import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sportsedge import favcapstudy as Q
from sportsedge import proven
from tests.test_dogstudy import _g
from tests.test_ledger import make_pick


def _game(i, home, away, hs, as_, ml, season=2023, day=1):
    g = _g(i, home, away, hs, as_)
    g.season, g.stype, g.neutral, g.ml = season, "2", False, ml
    g.start = g.start.replace(month=1, day=day)
    return g


def test_the_band_is_exactly_the_untested_prices():
    assert [Q.in_band(p) for p in (-201, -200, -171, -170, 150, None)] == [False, True, True, False, False, False]
    assert Q.in_band(-170, Q.TESTED) and not Q.in_band(-171, Q.TESTED)


def test_parlays_pair_a_days_legs_once_and_grade_them():
    a, b, c = (_game(i, f"H{i}", f"A{i}", 70, 60, {"home": -200, "away": 170}) for i in range(3))
    d = _game(3, "H3", "A3", 70, 60, {"home": -200, "away": 170}, day=5)
    [(_, price, res)] = Q.parlays([(a, -200, 1.0), (b, -200, 1.0), (c, -200, 1.0), (d, -200, 1.0)])
    assert price == pytest.approx(125) and res == 1.0  # 1.5 x 1.5; the odd leg and the other day's leg sit out
    assert Q.parlays([(a, -200, 1.0), (b, -200, 0.0)])[0][2] == 0.0
    assert Q.parlays([(a, -200, 1.0), (b, -200, 0.5)])[0][1:] == (pytest.approx(-200), 1.0)  # a push drops out
    assert Q.parlays([(a, -200, 0.5), (b, -200, 0.5)])[0][2] == 0.5


def test_spots_use_earlier_games_only():
    ml = {"home": -190, "away": 160}
    games = [_game(0, "A", "B", 100, 70, ml, day=1), _game(1, "A", "C", 90, 80, ml, day=4)]
    first, second = Q.spot_hits(games, "nba")
    assert first["home"] == []  # the blowout itself isn't known before it happens
    assert second["home"] == ["back: off a blowout win (20+)"]
    recs, control = {}, {}
    Q.study(games, "nba", recs, control, n_random=2)
    assert recs[("nba", "back: off a blowout win (20+)")]["blind"].bets == 1
    assert recs[("nba", "all favorites")]["blind"].bets == 2
    assert not any(k[1].startswith(Q.REFERENCE) for k in recs)  # nothing here was priced -170 to -101


def test_a_money_card_past_minus_170_says_its_record_does_not_cover_the_price():
    """Bug fix Dec 24: at -198 the card still said "We only put money on spots that already made money in the past.
    This one did", but every one of those tests stopped at -170."""
    row = {"verdict": "STRONG", "variant": "back: off a blowout win (20+)", "study": "NBA game factors",
           "blind": {"bets": 194, "flat_roi": 0.0935, "se": 0.0615}, "in_sample": {"bets": 164, "flat_roi": 0.086}}
    ctx = SimpleNamespace(home="Wolves", away="Raptors")
    card = lambda price, **kw: proven._card("NBA", ctx, make_pick(market="h2h", point=None, american=price), {**row, **kw}, "x")  # noqa: E731
    past, ok = card(-198), card(-170)
    assert proven.PAST_TESTED in past.reasons and not any("This one did" in r for r in past.reasons)
    assert proven.PAST_TESTED not in ok.reasons and any("This one did" in r for r in ok.reasons)
    assert past.units == ok.units == 1.0  # the owner's -200 cap and stakes stand
    early = card(-198, watch=True, bet_early="⏰ Bet it early: x")
    assert early.units == proven.WATCH_UNITS and early.reasons[-1].startswith("⏰") and proven.PAST_TESTED in early.reasons
    assert proven.PAST_TESTED not in card(150).reasons


def test_empty_archive_and_log(tmp_path):
    res = Q.run(tmp_path)
    assert res["rows"] == [] and res["control"]["spots"] == 0 and "luck control" in Q.report(res)
    log = json.loads((Path(__file__).parent.parent / "data" / "study_log.json").read_text())
    assert any(e["date"] == "2026-12-24" and "-200 to -171" in e["idea"] for e in log)
