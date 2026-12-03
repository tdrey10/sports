import json

from sportsedge import threestudy as S
from tests.test_dogstudy import _g


def _box(tpa_h, tpa_a, fga=80.0):
    s = lambda a: {"tpa": a, "fga": fga, "tpm": 10.0, "ftm": 10.0, "fta": 15.0}  # noqa: E731
    return {"home": s(tpa_h), "away": s(tpa_a)}


def _games(n, season=2024):
    out = []
    for i in range(n):
        g = _g(i, "A", "B", 100, 90)
        g.season = season
        out.append(g)
    return out


def test_features_use_only_earlier_games_and_need_five():
    games = _games(7)
    box = {g.gid: _box(40.0, 20.0) for g in games}
    box["5"] = _box(0.0, 80.0)  # game 5's own shots must not leak into game 5
    f = S.features(games, box)
    assert f["4"]["home"] is None  # only 4 earlier games
    assert f["5"]["home"] == 0.5 and f["5"]["away"] == 0.25
    assert abs(f["6"]["home"] - (0.5 * 5 + 0.0) / 6) < 1e-9  # game 6 sees games 0-5


def test_history_resets_each_season_and_skips_bad_boxes(tmp_path):
    games = _games(6) + [_g(10, "A", "B", 1, 0)]
    games[-1].season = 2025
    f = S.features(games, {g.gid: _box(40.0, 20.0) for g in games})
    assert f["10"]["home"] is None
    d = tmp_path / "nba"
    d.mkdir()
    (d / "2025-01.json").write_text(json.dumps({"1": _box(30.0, 20.0), "2": _box(30.0, 20.0, fga=0.0)}))
    assert list(S.load_box(d)) == ["1"]  # zero field-goal tries would divide by zero


def test_spots_tag_heavy_dog_vs_light_fav_and_totals():
    g = _g(0, "A", "B", 100, 90)  # A home -150, B away +130
    cut = {"lo": 0.3, "hi": 0.45}
    spots, every = S.spots_for(g, {"home": 0.25, "away": 0.5}, cut)
    names = [s[0] for s in spots]
    assert "dog ML: three-heavy side" in names
    assert "dog ML: three-heavy dog vs three-light fav" in names
    assert "lock-price fav ML: three-light fav vs three-heavy dog" in names
    assert not any(n.startswith(("over", "under")) for n in names)  # one heavy, one light
    assert len(every) == 4
    spots, _ = S.spots_for(g, {"home": 0.5, "away": 0.5}, cut)
    names = [s[0] for s in spots]
    assert "over: both three-heavy" in names and "under: both three-heavy" in names
    assert S.tag(None, cut) is None and S.tag(0.4, cut) == "mid"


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
            b[str(i)] = _box(40.0 if i % 2 else 20.0, 30.0)
    (box / "2025-01.json").write_text(json.dumps(b))
    res = S.run(tmp_path / "lines", tmp_path / "box", sports=("nba",), random_n=5)
    assert res["control"]["spots"] == 5 and res["rows"]
    assert all(r["study"] == S.STUDY for r in res["rows"])
