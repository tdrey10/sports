import json

from sportsedge import pacestudy as S
from tests.test_dogstudy import _g


def _side(fga, oreb=10.0, tov=12.0, fta=20.0):
    return {"fga": fga, "oreb": oreb, "tov": tov, "fta": fta, "tpa": 30.0, "pts": 100.0}


def _box(fga_h, fga_a):
    return {"home": _side(fga_h), "away": _side(fga_a)}


def _games(n, season=2024):
    out = []
    for i in range(n):
        g = _g(i, "A", "B", 100, 90)
        g.season = season
        out.append(g)
    return out


def test_possessions_formula():
    assert abs(S.possessions(_side(80.0)) - (80 - 10 + 12 + 0.44 * 20)) < 1e-9


def test_features_use_only_earlier_games_and_need_five():
    games = _games(7)
    box = {g.gid: _box(80.0, 80.0) for g in games}
    box["5"] = _box(200.0, 200.0)  # game 5's own pace must not leak into game 5
    f = S.features(games, box)
    base = S.possessions(_side(80.0))
    assert f["4"]["home"] is None  # only 4 earlier games
    assert abs(f["5"]["home"] - base) < 1e-9 and abs(f["5"]["away"] - base) < 1e-9
    fast = S.possessions(_side(200.0))
    assert abs(f["6"]["home"] - (base * 5 + fast) / 6) < 1e-9  # game 6 sees games 0-5


def test_history_resets_each_season_and_skips_bad_boxes(tmp_path):
    games = _games(6) + [_g(10, "A", "B", 1, 0)]
    games[-1].season = 2025
    f = S.features(games, {g.gid: _box(80.0, 80.0) for g in games})
    assert f["10"]["home"] is None
    d = tmp_path / "nba"
    d.mkdir()
    bad = _box(80.0, 80.0)
    del bad["away"]["tov"]
    (d / "2025-01.json").write_text(json.dumps({"1": _box(80.0, 80.0), "2": bad, "3": _box(5.0, 5.0)}))
    assert list(S.load_box(d)) == ["1"]  # missing turnovers or a junk box are skipped


def test_spots_tag_slow_dog_vs_fast_fav_and_totals():
    g = _g(0, "A", "B", 100, 90)  # A home -150, B away +130
    cut = {"lo": 95.0, "hi": 105.0}
    spots, every = S.spots_for(g, {"home": 110.0, "away": 90.0}, cut)
    names = [s[0] for s in spots]
    assert "dog ML: slow side" in names
    assert "dog ML: slow dog vs fast fav" in names
    assert "lock-price fav ML: fast fav vs slow dog" in names
    assert "over: fast vs slow" in names and "under: fast vs slow" in names
    assert len(every) == 4
    spots, _ = S.spots_for(g, {"home": 90.0, "away": 90.0}, cut)
    names = [s[0] for s in spots]
    assert "under: both slow" in names and "dog ML: slow dog vs fast fav" not in names
    spots, _ = S.spots_for(g, {"home": 100.0, "away": 90.0}, cut)
    assert not any(n.startswith(("over", "under")) for n, _, _ in spots)  # mid vs slow: no totals spot
    assert S.tag(None, cut) is None and S.tag(100.0, cut) == "mid"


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
        for i in range(30):
            season = 2024 if i < 15 else 2025
            w.writerow([str(i), season, "A", "B", 100, 90 + i % 3 * 10, "Home", f"2025-01-{i + 1:02d}T00:00Z",
                        -150, 130, 200, -110, -110])
            b[str(i)] = _box(100.0 if i % 2 else 70.0, 80.0)
    (box / "2025-01.json").write_text(json.dumps(b))
    res = S.run(tmp_path / "lines", tmp_path / "box", sports=("nba",), random_n=5)
    assert res["control"]["spots"] == 5 and res["rows"]
    assert all(r["study"] == S.STUDY for r in res["rows"])
