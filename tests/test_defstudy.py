from sportsedge import defstudy as S
from tests.test_dogstudy import _g


def _game(i, home, away, hs, as_):
    g = _g(i, home, away, hs, as_)
    g.sport, g.season = "nfl", 2024
    return g


def test_style_is_relative_to_league_scoring():
    assert S.style_of(0, 0, 0, 20) is None
    assert S.style_of(10, 10, 1, 0) is None
    off, dfn = S.style_of(100, 60, 5, 20.0)  # 20 scored, 12 allowed a game in a 20-point league
    assert abs(off) < 1e-9 and abs(dfn - 0.4) < 1e-9


def test_labels_need_one_strength_and_a_non_strength():
    assert S.label((-0.05, 0.2), 0.08) == "defense-first"
    assert S.label((0.2, -0.05), 0.08) == "offense-first"
    assert S.label((0.2, 0.2), 0.08) is None  # good at both: just a good team
    assert S.label((0.0, 0.05), 0.08) is None  # under the cut
    assert S.label(None, 0.08) is None


def test_history_uses_earlier_games_only_and_resets_by_season():
    # D allows nothing and scores little; O scores a lot and allows a lot; fillers keep league scoring honest
    games = []
    for i in range(5):
        games.append(_game(2 * i, "D", "X", 14, 3))
        games.append(_game(2 * i + 1, "O", "Y", 40, 35))
    games.append(_game(20, "D", "O", 0, 0))
    h = S.history(games)
    assert h[0] == {"home": None, "away": None}
    assert h[-1] == {"home": "defense-first", "away": "offense-first"}
    later = _game(40, "D", "O", 1, 0)
    later.season = 2025
    assert S.history(games + [later])[-1] == {"home": None, "away": None}
    # the game's own score never leaks in: a blowout in the last game changes nothing for it
    games[-1].hs, games[-1].as_ = 99, 0
    assert S.history(games)[-1] == h[-1]


def test_spots_tag_style_matchups_price_band_and_road():
    g = _game(0, "A", "B", 20, 10)
    g.ml = {"home": -140, "away": 120}
    g.spread, g.spread_odds = -2.5, {"home": -110, "away": -110}
    got = S.spots(g, {"home": "offense-first", "away": "defense-first"})
    assert ("lock fav on a offense-first vs defense-first side", "home", "ml") in got
    assert ("dog on a defense-first on the road side", "away", "ml") in got
    assert ("spread on a defense-first vs offense-first side", "away", "spread") in got
    g.neutral = True
    assert not any("on the road" in s[0] for s in S.spots(g, {"home": None, "away": "defense-first"}))
    assert S.spots(g, {"home": None, "away": None}) == []
    g.ml = {"home": -400, "away": 300}  # outside both price bands: spreads only
    assert all(m == "spread" for _, _, m in S.spots(g, {"home": "offense-first", "away": None}))


def test_run_with_no_data_is_empty(tmp_path):
    out = S.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
