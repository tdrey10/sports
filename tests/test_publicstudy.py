from dataclasses import replace
from datetime import datetime, timezone

from sportsedge import publicstudy as S
from tests.test_dogstudy import _g


NOON_ET = datetime(2023, 1, 1, 17, 0, tzinfo=timezone.utc)


def _nba(home, away, **kw):
    kw.setdefault("start", NOON_ET)
    return replace(_g(0, home, away, 110, 100), **kw)  # home -150 wins, away +130 loses


def test_public_list_is_fixed_espn_ids():
    assert "13" in S.PUBLIC["nba"] and "6" in S.PUBLIC["nfl"] and "10" in S.PUBLIC["mlb"]
    assert "150" in S.PUBLIC["ncaab"] and "333" in S.PUBLIC["ncaaf"]


def test_spots_name_the_bet_side_and_skip_public_vs_public():
    g = _nba("13", "99")  # Lakers at home, noon Eastern: not prime time
    assert S.spots(g, "home") == ["public team"]
    assert S.spots(g, "away") == ["vs a public team"]
    both = _nba("13", "2")
    assert S.spots(both, "home") == [] and S.total_spots(both) == ["a public team", "two public teams"]
    assert S.spots(_nba("1", "99"), "home") == [] and S.total_spots(_nba("1", "99")) == []


def test_prime_time_and_line_move_toward_the_public_team():
    g = _nba("13", "99", start=datetime(2023, 1, 2, 1, 30, tzinfo=timezone.utc))  # 8:30pm Eastern
    assert "vs a public team in prime time" in S.spots(g, "away")
    moved = replace(g, open_ml={"home": -120, "away": 100})  # Lakers -120 -> -150: shortened
    assert f"vs a public team, {S.MOVE_TAG}" in S.spots(moved, "away")
    drifted = replace(g, open_ml={"home": -180, "away": 155})
    assert f"vs a public team, {S.MOVE_TAG}" not in S.spots(drifted, "away")
    assert f"vs a public team, {S.MOVE_TAG}" not in S.spots(g, "away")  # no opener: no move spot


def test_opener_spots_split_on_the_opener_seasons():
    g = _nba("13", "99")
    assert S._arm(replace(g, season=2023), f"x: {S.MOVE_TAG}") == "in_sample"
    assert S._arm(replace(g, season=2023), "dog ML: vs a public team") == "blind"


def test_run_with_no_data_is_empty(tmp_path):
    out = S.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
