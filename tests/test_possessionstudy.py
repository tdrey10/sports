import json

from sportsedge import possessionstudy as P
from tests.test_dogstudy import _g


def _box(shots_h, shots_a, fow_h=30.0, fow_a=30.0):
    return {"home": {"pts": 3.0, "shots": shots_h, "fow": fow_h},
            "away": {"pts": 2.0, "shots": shots_a, "fow": fow_a}}


def _games(n, season=2024):
    out = []
    for i in range(n):
        g = _g(i, "A", "B", 3, 2)
        g.sport = "nhl"
        g.season = season
        out.append(g)
    return out


def test_share_is_own_over_both():
    b = _box(30.0, 10.0, 20.0, 30.0)
    assert abs(P.share(b, "home", "shot") - 0.75) < 1e-9
    assert abs(P.share(b, "away", "shot") - 0.25) < 1e-9
    assert abs(P.share(b, "home", "faceoff") - 0.4) < 1e-9


def test_load_box_drops_games_without_shots_or_faceoffs(tmp_path):
    b = {"1": _box(30.0, 20.0), "2": _box(0.0, 0.0), "3": {"home": {"shots": 30.0}, "away": {"shots": 20.0}},
         "4": _box(30.0, 20.0, 0.0, 0.0)}
    (tmp_path / "2024-10.json").write_text(json.dumps(b))
    assert set(P.load_box(tmp_path)) == {"1"}


def test_features_use_only_earlier_games_and_need_five():
    games = _games(7)
    box = {g.gid: _box(30.0, 10.0) for g in games}  # A out-shoots B 3 to 1 every game
    box["6"] = _box(0.1, 99.0)  # game 6's own box score must not leak into game 6
    f = P.features(games, box)
    assert f["4"]["home"] is None  # only 4 earlier games
    assert abs(f["5"]["home"]["shot"] - 0.75) < 1e-9 and abs(f["5"]["away"]["shot"] - 0.25) < 1e-9
    assert f["6"]["home"] == f["5"]["home"]  # game 6 sees only games 0-5


def test_history_resets_each_season():
    games = _games(6)
    g = _g(10, "A", "B", 1, 0)
    g.sport, g.season = "nhl", 2025
    games.append(g)
    box = {x.gid: _box(30.0, 10.0) for x in games}
    assert P.features(games, box)["10"]["home"] is None


def test_possession_dog_spot_needs_the_gap():
    g = _games(1)[0]
    g.ml = {"home": -150, "away": 130}
    cut = {"shot": (0.0, 1.0), "faceoff": (0.0, 1.0)}  # nothing tags high or low
    feat = {"home": {"shot": 0.48, "faceoff": 0.5}, "away": {"shot": 0.53, "faceoff": 0.5}}
    spots, every = P.spots_for(g, feat, cut)
    names = [s[0] for s in spots]
    assert "dog ML: possession dog (out-shoots the favorite)" in names
    assert "fav ML: vs a possession dog" in names
    assert len(every) == 2
    feat["away"]["shot"] = 0.51  # 3 points: under the fixed 4-point gap
    assert P.spots_for(g, feat, cut)[0] == []
