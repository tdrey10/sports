import json

from sportsedge import fourfactorstudy as S
from tests.test_dogstudy import _g


def _side(fga=80.0, fgm=36.0, tpm=10.0, ftm=15.0, fta=20.0, oreb=10.0, dreb=30.0, tov=12.0):
    return {"fga": fga, "fgm": fgm, "tpm": tpm, "ftm": ftm, "fta": fta, "oreb": oreb, "dreb": dreb, "tov": tov}


def _box(home=None, away=None):
    return {"home": home or _side(), "away": away or _side()}


def _games(n, season=2024):
    out = []
    for i in range(n):
        g = _g(i, "A", "B", 100, 90)
        g.season = season
        out.append(g)
    return out


def test_game_factors_formulas():
    f = S.game_factors(_side(), _side(dreb=40.0))
    assert abs(f["efg"] - (36 + 5) / 80) < 1e-9
    assert abs(f["tov"] - 12 / S.possessions(_side())) < 1e-9
    assert abs(f["orb"] - 10 / 50) < 1e-9
    assert abs(f["ftr"] - 15 / 80) < 1e-9


def test_profile_signs_favor_the_better_team():
    good = S.game_factors(_side(fgm=45.0, tov=8.0, oreb=15.0, ftm=20.0), _side())
    bad = S.game_factors(_side(), _side(fgm=45.0, tov=8.0, oreb=15.0, ftm=20.0))
    p = S.profile([(good, bad)] * 3)
    assert all(p[k] > 0 for k in S.FACTORS)  # shoots, protects the ball, rebounds, gets to the line better


def test_features_use_only_earlier_games_and_need_eight():
    games = _games(10)
    box = {g.gid: _box() for g in games}
    box["8"] = _box(home=_side(fgm=70.0))  # game 8's own box must not leak into game 8
    f = S.features(games, box)
    assert f["7"]["home"] is None  # only 7 earlier games
    assert abs(f["8"]["home"]["shooting"]) < 1e-12  # 8 identical earlier games, no leak
    assert f["9"]["home"]["shooting"] > 0 and f["9"]["away"]["shooting"] < 0  # game 8 counts for game 9


def test_history_resets_each_season_and_skips_bad_boxes(tmp_path):
    games = _games(9) + [_g(20, "A", "B", 1, 0)]
    games[-1].season = 2025
    f = S.features(games, {g.gid: _box() for g in games})
    assert f["20"]["home"] is None
    d = tmp_path / "nba"
    d.mkdir()
    bad = _box()
    del bad["away"]["dreb"]
    junk = _box(home=_side(fga=0.0))
    (d / "2025-01.json").write_text(json.dumps({"1": _box(), "2": bad, "3": junk}))
    assert list(S.load_box(d)) == ["1"]


def test_spots_tag_the_better_dog_and_single_factor_edges():
    g = _g(0, "A", "B", 100, 90)  # A home -150, B away +130
    sc = {k: 1.0 for k in S.FACTORS}
    cut = {k: {"lo": -0.05, "hi": 0.05} for k in (*S.FACTORS, "composite")}
    away_better = {"shooting": 0.1, "turnovers": 0.1, "rebounding": 0.1, "free throws": 0.1}
    zero = {k: 0.0 for k in S.FACTORS}
    spots, every = S.spots_for(g, {"home": zero, "away": away_better}, sc, cut)
    names = [s[0] for s in spots]
    assert "dog ML: better on four factors" in names
    assert "dog ML: dog better on four factors at all" in names
    assert "dog ML: big rebounding edge" in names
    assert "lock-price fav ML: worse on four factors" in names
    assert not any(n.startswith("lock-price fav ML: big") for n in names)
    assert len(every) == 2
    spots, every = S.spots_for(g, {"home": zero, "away": None}, sc, cut)
    assert spots == [] and len(every) == 2  # short of games: no spot, still in the luck control


def test_run_end_to_end_with_luck_control(tmp_path):
    import csv
    import gzip
    lines = tmp_path / "lines" / "nba"
    lines.mkdir(parents=True)
    box = tmp_path / "box" / "nba"
    box.mkdir(parents=True)
    cols = ["game_id", "season", "home_team", "away_team", "home_score", "away_score", "location", "start",
            "home_moneyline", "away_moneyline", "total_line", "over_odds", "under_odds"]
    b = {}
    with gzip.open(lines / "2024.csv.gz", "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for i in range(40):
            season = 2024 if i < 20 else 2025
            w.writerow([str(i), season, "A", "B", 100, 90 + i % 3 * 10, "Home", f"2025-{1 + i // 28:02d}-{i % 28 + 1:02d}T00:00Z",
                        -150, 130, 200, -110, -110])
            b[str(i)] = _box(home=_side(fgm=30.0 + i % 7), away=_side(oreb=5.0 + i % 5))
    (box / "2025-01.json").write_text(json.dumps(b))
    res = S.run(tmp_path / "lines", tmp_path / "box", sports=("nba",), random_n=5)
    assert res["control"]["spots"] == 5 and res["rows"]
    assert all(r["study"] == S.STUDY for r in res["rows"])
