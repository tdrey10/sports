"""Dog weather (Dec 30): plain weather bet on the side, at the closing price."""

from sportsedge import dogweatherstudy as W
from sportsedge import site
from tests.test_dogstudy import _g


def _game(season=2024, sport="nfl", wind=None, rain=None, temp=60.0, indoor=False):
    g = _g(1, "A", "B", 20, 17)
    g.sport, g.season, g.indoor = sport, season, indoor
    g.wind, g.rain, g.temp = wind, rain, temp
    g.ml, g.spread, g.spread_odds = {"home": 130, "away": -150}, 3.0, {"home": -110, "away": -110}
    return g


def test_spots_are_outdoors_only_with_the_fixed_cuts():
    assert W.spots(_game(wind=30, indoor=True)) == []
    assert W.spots(_game(temp=None)) == []  # no reading
    assert W.spots(_game(wind=14.9, rain=0.9, temp=41)) == [W.BASELINE]
    assert W.spots(_game(wind=15, temp=40)) == [W.BASELINE, "wind 15+ mph", "40F or colder", "rough: two of wind, rain, cold"]
    assert W.spots(_game(temp=85)) == [W.BASELINE, "85F or hotter"]


def test_bets_grade_the_dog_and_favorite_at_the_real_price():
    assert W.bets(_game()) == [("dog ML", 130, 1.0), ("spread dog", -110, 1.0),
                               ("lock-price fav ML", -150, 0.0), ("spread favorite", -110, 0.0)]
    g = _game()
    g.spread = -3.0  # home by exactly 3: a push both ways
    assert [r for k, _, r in W.bets(g) if k.startswith("spread")] == [0.5, 0.5]
    assert [k for k, _, _ in W.bets(_game(sport="mlb"))] == ["dog ML", "lock-price fav ML"]  # run lines carry no information


def test_seasons_split_tuning_and_blind():
    recs = {}
    W.study([_game(season=2021, wind=20), _game(season=2022, wind=20)], "nfl", recs, {}, n_random=1)
    r = recs[("nfl", "dog ML: wind 15+ mph")]
    assert (r["in_sample"].bets, r["blind"].bets) == (1, 1) and round(r["blind"].units, 6) == 1.3


def test_run_with_no_data_is_empty(tmp_path):
    assert W.run(tmp_path)["rows"] == []


def test_old_prop_cards_show_the_dates_their_lines_cover():
    """Bug fix, Dec 30: prop cards already in the ledger claimed a 2018-2026 record; the page now fixes the words."""
    old = {"validation": ["The proof: from 2018 to 2026 this spot came up 742 times and made about $8 for every $100 bet. And on "
                          "the 309 games from 2022 on, which we never used to build it, it made $10 per $100, so it's not luck."]}
    new = site._prop_dates(old)["validation"][0]
    assert "2018" not in new and "2022" not in new and "luck" not in new
    assert "since Oct 20, 2026 this spot came up 742 times" in new and "the 309 newest of those" in new
