import json
from pathlib import Path

import pytest

from sportsedge import runlinestudy as S
from tests.test_dogstudy import _g


def _game(i=0, season=2020, hs=5, as_=3, ml=(-150.0, 130.0), spread=-1.5, odds=(140.0, -165.0), total=8.5):
    g = _g(i, "A", "B", hs, as_)
    g.sport, g.season, g.spread, g.total = "mlb", season, spread, total
    g.ml = {"home": ml[0], "away": ml[1]}
    g.spread_odds = {"home": odds[0], "away": odds[1]}
    return g


def test_usable_finds_the_side_laying_the_run_and_a_half():
    assert S.usable(_game()) == "home"
    assert S.usable(_game(ml=(130.0, -150.0), spread=1.5, odds=(-165.0, 140.0))) == "away"


@pytest.mark.parametrize("bad", [
    {"spread": -2.5}, {"spread": None}, {"total": None}, {"odds": (None, -165.0)},
    {"odds": (140.0, 150.0)},  # break-evens add up to under 100%: two different markets
    {"odds": (-190.0, 165.0)},  # -1.5 priced shorter than just winning: mislabeled row
])
def test_usable_drops_rows_that_are_not_one_clean_market(bad):
    assert S.usable(_game(**bad)) is None


def test_a_one_run_win_does_not_cover_and_the_dog_side_does():
    assert S.covered(_game(hs=5, as_=3), "home")
    assert not S.covered(_game(hs=4, as_=3), "home")
    assert not S.covered(_game(hs=5, as_=3), "away")


def test_spots_bet_the_side_the_moneyline_likes_more():
    g = _game()  # no-vig -1.5 is about 40%
    labels = dict(S.spots(g, "home", 0.45, (8.5, 9.0)))
    assert labels["lay -1.5: moneyline says 4%+ more"] == "home"
    assert labels["take +1.5: road side"] == "away" and "take +1.5: moneyline says 2%+ more" not in labels
    assert labels["lay -1.5: lowest third of totals"] == "home" and "lay -1.5: highest third of totals" not in labels
    assert dict(S.spots(g, "home", 0.35, (7.0, 9.0)))["take +1.5: moneyline says 4%+ more"] == "away"


def test_the_fit_never_sees_the_blind_seasons():
    tune = [_game(i, hs=5 if i % 3 else 3, ml=(-150.0 - i % 7, 130.0), total=8.0 + i % 3) for i in range(150)]
    blind = [_game(200 + i, season=2024, hs=9, as_=0) for i in range(150)]
    a, b = S.study(tune, "mlb", {}, {}, 1), S.study(tune + blind, "mlb", {}, {}, 1)
    assert a["weights"] == b["weights"] and a["total_cuts"] == b["total_cuts"]


def test_run_with_no_data_is_empty(tmp_path):
    out = S.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0


def test_the_study_is_logged_with_its_luck_control():
    log = json.loads((Path(__file__).resolve().parents[1] / "data" / "study_log.json").read_text())
    row = next(x for x in log if x["date"] == "2026-12-26" and "puck line" in x["idea"])
    assert row["luck_control"] and row["verdict"].startswith("dead")
