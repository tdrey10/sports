"""Price whiplash study (Dec 12): a team's closing price swinging hard from its last game."""

from sportsedge import whiplashstudy as W
from tests.test_dogstudy import _g


def _game(i, home, away, home_ml, away_ml, season=2024):
    g = _g(i, home, away, 100, 90)
    g.season, g.ml = season, {"home": home_ml, "away": away_ml}
    return g


def test_last_prices_use_earlier_games_only_and_reset_by_season():
    g0 = _game(0, "A", "B", -400, 320)  # A a big favorite
    g1 = _game(1, "C", "A", -150, 130)  # A now a dog
    g2 = _game(2, "A", "C", None, 120)  # no price: A's last price becomes unknown
    g3 = _game(3, "A", "D", -110, -110, season=2025)
    games = [g0, g1, g2, g3]
    prev = W.last_prices(games, W.fair_chances(games))
    assert prev[0] == {"home": None, "away": None}  # the game's own price never leaks in
    assert prev[1]["away"] > 0.75 and prev[1]["home"] is None
    assert prev[2]["home"] < 0.5 and prev[2]["away"] > 0.5
    assert prev[3] == {"home": None, "away": None}  # new season starts clean


def test_states_and_spots_use_the_fixed_cuts():
    assert W.states(None, 0.4) == []
    assert W.states(0.80, 0.42) == ["last game a big favorite", "price swung 30+ pts down"]
    assert W.states(0.65, 0.40) == ["last game a big favorite"]  # a 25 pt swing is not whiplash
    assert W.states(0.30, 0.62) == ["last game a big dog", "price swung 30+ pts up"]
    assert W.states(0.50, 0.50) == []
    prev, now = {"home": 0.80, "away": 0.50}, {"home": 0.42, "away": 0.58}
    assert W.spots(prev, now, "home") == ["own last game a big favorite", "own price swung 30+ pts down"]
    assert W.spots(prev, now, "away") == ["opponent last game a big favorite", "opponent price swung 30+ pts down"]


def test_fallen_favorite_dog_lands_in_its_spot_and_luck_control_runs():
    games = [_game(0, "A", "B", -400, 320), _game(1, "C", "A", -150, 130)]
    recs, control = {}, {}
    W.study(games, "nba", recs, control, n_random=5)
    key = ("nba", "dog ML: own last game a big favorite")
    assert key in recs and recs[key]["blind"].bets == 1  # 2024 is a blind season; A at +130 lost (C won 100-90)
    assert recs[key]["blind"].won == 0 and recs[key]["in_sample"].bets == 0
    assert ("nba", "lock-price fav ML: opponent last game a big favorite") in recs


def test_run_with_no_data_is_empty(tmp_path):
    out = W.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
