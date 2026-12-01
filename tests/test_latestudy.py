from dataclasses import replace

from sportsedge import latestudy as S
from tests.test_dogstudy import _g


def _season(n_games, season=2022, sport="nba"):
    """A and B play n_games times; A wins every one (home A -150 vs B +130)."""
    return [replace(_g(i, "A", "B", 110, 100), sport=sport, season=season) for i in range(n_games)]


def test_late_records_use_earlier_games_and_only_the_last_quarter(monkeypatch):
    monkeypatch.setitem(S.MIN_GAMES, "nba", 4)
    games = _season(12)
    priors = S.late_records(games, "nba")
    # season length 12 -> late from 9 games played; game 9's record counts only games 0-8
    assert all(p is None for p in priors[:9])
    assert priors[9] == {"home": 1.0, "away": 0.0}
    # a playoff game is never "late regular season"
    po = games + [replace(_g(50, "A", "B", 1, 0), stype="3")]
    assert S.late_records(po, "nba")[-1] is None


def test_records_reset_each_season(monkeypatch):
    monkeypatch.setitem(S.MIN_GAMES, "nba", 4)
    games = _season(12) + _season(12, season=2023)
    priors = S.late_records(games, "nba")
    assert priors[12] is None and priors[12 + 9] == {"home": 1.0, "away": 0.0}


def test_spots_name_the_bet_side():
    prior = {"home": 0.7, "away": 0.3}
    assert S.spots(prior, "home") == ["vs a team out of it", "contender vs a team out of it"]
    assert S.spots(prior, "away") == ["side out of it", "side out of it vs a contender"]
    assert S.spots({"home": 0.3, "away": 0.35}, "home") == ["both out of it"]
    assert S.spots(None, "home") == [] and S.total_spots(None) == []
    assert S.total_spots({"home": 0.3, "away": 0.35}) == ["a team out of it", "both out of it"]


def test_bets_grade_at_the_closing_price():
    g = _g(0, "A", "B", 110, 100)  # home -150 wins, away +130 loses, 210 over 200
    assert S.bets_for(g, "nba", "home") == [("lock-price fav ML", -150, 1.0)]
    assert S.bets_for(g, "nba", "away") == [("dog ML", 130, 0.0)]
    assert S.total_bets(g) == [("over", -110, 1.0), ("under", -110, 0.0)]
