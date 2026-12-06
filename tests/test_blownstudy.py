"""Blown lead / big comeback study (Dec 6): a side's last game read from halftime scores."""

from sportsedge import blownstudy as B
from tests.test_dogstudy import _g


def _game(i, home, away, hs, as_, h1_home, h1_away, season=2024):
    g = _g(i, home, away, hs, as_)
    g.season, g.h1 = season, {"home": h1_home, "away": h1_away}
    return g


def test_story_needs_a_big_halftime_gap_and_the_opposite_result():
    g = _game(0, "A", "B", 100, 105, 60, 44)  # A led by 16 at the half and lost
    assert B.game_story(g, "home", 15) == "blew a big lead"
    assert B.game_story(g, "away", 15) == "came back from a big hole"
    assert B.game_story(g, "home", 17) == "other"  # 16 is not big enough at a 17 cut
    held = _game(1, "A", "B", 110, 90, 60, 44)
    assert B.game_story(held, "home", 15) == "other"  # led big and won: no story
    assert B.game_story(_game(2, "A", "B", 1, 0, None, 3), "home", 15) is None


def test_last_story_uses_earlier_games_only_and_resets_by_season():
    g0 = _game(0, "A", "B", 100, 105, 60, 44)
    g1 = _game(1, "A", "C", 120, 80, 70, 30)
    g2 = _game(2, "B", "A", 90, 95, 40, 60)
    p = B.last_story([g0, g1, g2], "nba")
    assert p[0] == {"home": None, "away": None}  # the game's own halves never leak in
    assert p[1] == {"home": "blew a big lead", "away": None}
    assert p[2] == {"home": "came back from a big hole", "away": "other"}
    assert B.spots(p[1], "away") == ["opponent last game: blew a big lead"]
    assert B.spots(p[2], "home") == ["own last game: came back from a big hole"]
    later = _game(3, "A", "B", 1, 1, 0, 0, season=2025)
    assert B.last_story([g0, later], "nba")[1] == {"home": None, "away": None}


def test_run_with_no_data_is_empty(tmp_path):
    out = B.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
