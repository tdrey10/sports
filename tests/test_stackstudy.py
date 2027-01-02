"""Stacked signals (Jan 2): every weak spot in one model that starts from the closing price."""

from datetime import datetime, timedelta, timezone

import numpy as np

from sportsedge import stackstudy as S
from tests.test_dogstudy import _g


def _game(n, home="A", away="B", hs=110, as_=100, season=2021, total=212.0):
    g = _g(1, home, away, hs, as_)
    g.sport, g.season, g.neutral = "nba", season, False
    g.start = datetime(season, 11, 1, tzinfo=timezone.utc) + timedelta(days=2 * n)
    g.spread, g.total = -4.0, total
    g.ml = {"home": -150, "away": 130}
    g.spread_odds = {"home": -110, "away": -110}
    g.total_odds = {"over": -110, "under": -110}
    return g


def _season(season, n=40, rng=None):
    rng = rng or np.random.default_rng(season)
    return [_game(i, hs=int(105 + rng.integers(-12, 13)), as_=int(102 + rng.integers(-12, 13)), season=season)
            for i in range(n)]


def test_signals_know_only_earlier_games_this_season():
    games = _season(2021, 12) + _season(2022, 3)
    feats = S.rows(games, "nba")
    assert feats[9] is None and feats[10] is not None  # ten earlier games needed
    assert feats[12:] == [None] * 3  # a new season starts over
    games[10].hs, games[11].as_ = 300, 300  # its own score, and a later one, never leak in
    assert S.rows(games, "nba")[10] == feats[10]


def test_a_huge_penalty_hands_back_the_market():
    rng = np.random.default_rng(0)
    x, base = rng.normal(size=(400, 3)), rng.normal(size=400)
    y = (rng.random(400) < S._sigmoid(base + 2 * x[:, 0])).astype(float)
    assert np.abs(S.fit(x, y, base, 1e12)).max() < 1e-6
    w = S.fit(x, y, base, 1.0)
    assert w[0] > 1 and abs(w[1]) < 0.5 and abs(w[2]) < 0.5  # a real signal is found, noise is not


def test_blind_results_never_reach_the_model():
    rng = np.random.default_rng(3)
    season = np.repeat([2019, 2020, 2021, 2023], 80)
    x, base = rng.normal(size=(320, 2)), np.zeros(320)
    y = (rng.random(320) < S._sigmoid(x[:, 0])).astype(float)
    p, pen = S.read(x, y, base, season)
    flipped = np.where(season == 2023, 1 - y, y)
    p2, pen2 = S.read(x, flipped, base, season)
    assert pen == pen2 and np.allclose(p, p2)
    # Out of fold: a tuning season's own results don't move its own calls.
    own = np.where(season == 2020, 1 - y, y)
    p3, _ = S.read(x, own, base, season, penalty=pen)
    assert np.allclose(p3[season == 2020], S.read(x, y, base, season, penalty=pen)[0][season == 2020])


def test_bets_carry_the_models_edge_at_the_real_price():
    g = _game(0)
    made = {k: ev for k, _, _, ev in S.bets(g, "winner", 0.62)}
    assert abs(made["lock-price fav ML"] - (0.62 * (1 + 100 / 150) - 1)) < 1e-9
    assert abs(made["dog ML"] - (0.38 * 2.3 - 1)) < 1e-9
    over = {k: (res, ev) for k, _, res, ev in S.bets(g, "total", 0.55)}
    assert over["over"][0] == 0.0 and over["under"][0] == 1.0  # 210 points, line 212
    assert over["over"][1] > 0 > over["under"][1]


def test_altitude_games_can_be_left_out_and_the_report_adds_up():
    games = [g for s in (2019, 2020, 2021, 2022) for g in _season(s)]
    for g in games[::2]:
        g.elev = 1600.0
    every = S.study(games, "nba", n_random=1)
    low = S.study(games, "nba", n_random=1, altitude=False)
    count = lambda r: next(f["games"] for f in r["fits"] if f["market"] == "total")  # noqa: E731
    assert count(every) == 120 and count(low) == 60
    res = {"rows": every["rows"], "fits": every["fits"], "control": {"spots": 0, "proven": 0, "strong": 0}}
    assert f"of {len(every['rows'])} passed" in S.report(res)


def test_run_with_no_data_is_empty(tmp_path):
    res = S.run(tmp_path)
    assert res["rows"] == [] and "0 of 0 passed" in S.report(res)
