from sportsedge import shootoutstudy as S
from tests.test_dogstudy import _g


def _game(i, home, away, pts, total=50.0, season=2024):
    g = _g(i, home, away, pts, 0)
    g.sport, g.season, g.total = "nfl", season, total
    g.total_odds = {"over": -110, "under": -110}
    return g


def test_misses_use_only_the_previous_game_and_reset_each_season():
    games = [_game(0, "A", "B", 70), _game(1, "A", "C", 30), _game(2, "B", "C", 50)]
    m = S.misses(games)
    assert m[0] == {"home": None, "away": None}
    assert m[1] == {"home": 20.0, "away": None}  # A's last game went 20 over; C hasn't played
    assert m[2] == {"home": 20.0, "away": -20.0}
    later = _game(3, "A", "B", 50, season=2025)
    assert S.misses(games + [later])[-1] == {"home": None, "away": None}


def test_spots_label_shootouts_duds_and_sums():
    c = {"hi": 10, "lo": -10, "sum_hi": 15, "sum_lo": -15}
    got = [lab for lab, _ in S.spots({"home": 12, "away": 11}, c)]
    assert "under: both off a shootout" in got and "over: last-game misses summed top 20%" in got
    got = [lab for lab, _ in S.spots({"home": 12, "away": 0}, c)]
    assert "over: one off a shootout" in got and not any("both" in x for x in got)
    assert S.spots({"home": 12, "away": -12}, c) == []  # one each way: no spot
    assert S.spots({"home": None, "away": 5}, c) == []


def test_run_with_no_data_is_empty(tmp_path):
    out = S.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
