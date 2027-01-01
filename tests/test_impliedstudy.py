"""Implied team points (Jan 1): what the spread and total ask of ONE team, against what it usually scores."""

from datetime import datetime, timedelta, timezone

from sportsedge import impliedstudy as I
from tests.test_dogstudy import _g


def _game(n, home="A", away="B", hs=110, as_=100, spread=-4.0, total=220.0, season=2021):
    g = _g(1, home, away, hs, as_)
    g.sport, g.season, g.neutral = "nba", season, False
    g.start = datetime(season, 11, 1, tzinfo=timezone.utc) + timedelta(days=n)
    g.spread, g.total = spread, total
    g.ml = {"home": -150, "away": 130}
    g.spread_odds = {"home": -110, "away": -110}
    g.total_odds = {"over": -110, "under": -110}
    return g


def test_the_favorite_is_expected_to_score_the_bigger_half():
    g = _game(0)  # home -4, total 220
    assert (I.implied(g, "home"), I.implied(g, "away")) == (112, 108)
    g.total = None
    assert I.implied(g, "home") is None


def test_the_ask_uses_earlier_games_this_season_only():
    games = [_game(i) for i in range(11)] + [_game(0, season=2022)]
    feats = I.features(games)
    assert feats[9]["home"]["ask"] is None  # nine earlier games: too few
    assert feats[10]["home"]["ask"] == 112 - 110 and feats[10]["away"]["ask"] == 108 - 100
    assert feats[11]["home"]["ask"] is None and feats[11]["home"]["level"] == 112  # a new season starts over
    games[10].hs = 300  # this game's own score never leaks into its own number
    assert I.features(games)[10] == feats[10]


def test_the_fifths_are_cut_on_tuning_seasons_only():
    tune = [_game(i, total=200.0 + i) for i in range(20)]
    blind = [_game(i, total=900.0, season=2024) for i in range(20)]
    assert I.cutoffs(tune + blind, I.features(tune + blind)) == I.cutoffs(tune, I.features(tune))
    assert I.cutoffs(tune[:2], I.features(tune[:2])) == {}


def test_tags_and_a_total_counts_once_when_both_teams_are_in_the_spot():
    cuts = {"level": (100, 115), "ask": (-5, 5)}
    assert I.tags({"level": 99, "ask": 6}, cuts) == {"expected to barely score", "asked for far more than it averages"}
    assert I.tags({"level": 110, "ask": None}, cuts) == set()
    games = [_game(i, total=200.0 + i) for i in range(20)] + [_game(1, total=400.0, season=2024)]
    recs, control = {}, {}
    I.study(games, "nba", recs, control, n_random=2)
    r = recs[("nba", "over: expected to score a lot")]["blind"]
    assert r.bets == 1 and r.lost == 1  # 210 points against a 400 total, both teams in the spot, one bet
    assert recs[("nba", "spread: expected to score a lot")]["blind"].bets == 2  # each side is its own bet


def test_run_with_no_data_is_empty(tmp_path):
    res = I.run(tmp_path)
    assert res["rows"] == [] and "0 of 0 passed" in I.report(res)
