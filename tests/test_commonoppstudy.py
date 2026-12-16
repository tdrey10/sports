"""Common-opponent study (Dec 16): how each side did vs the same earlier opponents."""

from sportsedge import commonoppstudy as C
from tests.test_dogstudy import _g


def _game(i, home, away, hs, as_, season=2024, sport="nfl", spread=None):
    g = _g(i, home, away, hs, as_)
    g.season, g.sport, g.spread = season, sport, spread
    g.spread_odds = {"home": -110, "away": -110}
    return g


def test_common_margins_use_earlier_games_venue_adjusted_and_reset_by_season():
    games = [_game(0, "A", "C", 30, 20), _game(1, "B", "C", 20, 20),  # vs C: A +10-2, B 0-2
             _game(2, "A", "D", 24, 10), _game(3, "D", "B", 17, 10),  # vs D: A +14-2, B -7+2
             _game(4, "A", "B", 0, 50),
             _game(5, "A", "B", 0, 0, season=2025)]
    co = C.common_margins(games)
    assert co[:4] == [None, None, None, None]
    # C: (8 - -2) = 10; D: (12 - -5) = 17; mean 13.5, plus home field 2.0. Game 4's own score never leaks in.
    assert co[4] == 13.5 + 2.0
    assert co[5] is None  # a new season starts clean


def test_tags_use_the_fixed_edge():
    assert C.tags(4.0, 4.0) == ["common opps like the side by EDGE+"]
    assert C.tags(8.0, 4.0) == ["common opps like the side by EDGE+", "common opps like the side by 2xEDGE+"]
    assert C.tags(-4.0, 4.0) == ["common opps dislike the side by EDGE+"]
    assert C.tags(3.9, 4.0) == []


def test_study_books_a_spot_and_runs_the_luck_control():
    games = [_game(0, "A", "C", 30, 20), _game(1, "B", "C", 20, 20), _game(2, "A", "D", 24, 10),
             _game(3, "D", "B", 17, 10), _game(4, "A", "B", 0, 50, spread=-3.0)]
    recs, control = {}, {}
    C.study(games, "nfl", recs, control, n_random=5)
    # co margin 15.5 vs the market's 3 for the home side: liked by 2x EDGE; it lost (and missed the spread)
    key = ("nfl", "spread: common opps like the side by 2xEDGE+")
    assert recs[key]["blind"].bets == 1 and recs[key]["blind"].won == 0
    assert ("nfl", "spread: common opps dislike the side by EDGE+") in recs  # the away side


def test_run_with_no_data_is_empty(tmp_path):
    out = C.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
