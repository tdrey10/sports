from sportsedge import rolestudy as R
from tests.test_dogstudy import _g


def _game(i, home, away, hml, aml, season=2024, hs=1, as_=0):
    g = _g(i, home, away, hs, as_)
    g.sport, g.season, g.ml = "nba", season, {"home": hml, "away": aml}
    return g


def test_roles_use_only_earlier_games_and_reset_each_season():
    games = [_game(0, "A", "B", -150, 130), _game(1, "C", "A", 120, -140), _game(2, "A", "B", 130, -150)]
    r = R.roles(games, min_games=2)
    assert r[0] == {"home": None, "away": None}
    assert r[1]["away"] is None  # A has one earlier game: under the minimum
    assert r[2] == {"home": 1.0, "away": None}  # A favored in both earlier games; B has only 1 game
    assert R.roles(games, min_games=1)[2] == {"home": 1.0, "away": 0.0}  # B a dog in its one game
    assert R.roles(games, min_games=1)[1]["home"] is None  # C has no earlier game
    later = _game(3, "A", "B", -150, 130, season=2025)
    assert R.roles(games + [later], min_games=1)[-1] == {"home": None, "away": None}


def test_roles_need_min_games():
    games = [_game(0, "A", "B", -150, 130), _game(1, "A", "B", 130, -150)]
    assert R.roles(games, min_games=2)[1] == {"home": None, "away": None}
    assert R.roles(games, min_games=1)[1] == {"home": 1.0, "away": 0.0}


def test_spots_label_both_sides():
    g = _game(0, "A", "B", 150, -140)  # home A is the dog, away B the lock-price favorite
    got = R.spots(g, {"home": 1.0, "away": 0.1})
    assert ("usual favorite as a dog: back the dog", "home") in got
    assert ("never a dog this season, now a dog: back the dog", "home") in got
    assert ("role swap (usual favorite dog vs usual dog favorite): back the dog", "home") in got
    assert ("usual favorite as a dog: back the favorite against it", "away") in got
    assert ("usual dog as a lock favorite: back it", "away") in got
    assert ("usual dog as a lock favorite: back the dog against it", "home") in got
    assert R.spots(g, {"home": 0.5, "away": 0.5}) == []
    big = _game(1, "A", "B", 300, -380)  # outside both price ranges
    assert R.spots(big, {"home": 1.0, "away": 0.0}) == []


def test_run_with_no_data_is_empty(tmp_path):
    out = R.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
