from datetime import timedelta

from sportsedge import ruststudy as S
from tests.test_dogstudy import _g


def test_days_off_uses_earlier_games_and_resets_each_season():
    a = _g(0, "A", "B", 100, 90)
    b = _g(1, "C", "B", 100, 90)
    c = _g(8, "A", "C", 100, 90)  # A off 8 days, C off 7
    d = _g(9, "A", "B", 1, 0)
    d.season = 2023  # a new season: nobody has a previous game
    f = S.days_off([d, c, b, a])  # order in doesn't matter
    assert f["0"] == {"home": None, "away": None}
    assert f["1"] == {"home": None, "away": 1}
    assert f["8"] == {"home": 8, "away": 7}
    assert f["9"] == {"home": None, "away": None}


def test_states_and_spots_need_one_rusty_side_vs_one_in_rhythm():
    assert S.state("nba", None) is None and S.state("nba", 0) is None
    assert S.state("nba", 6) == "long" and S.state("ncaab", 6) == "mid" and S.state("ncaab", 7) == "long"
    assert S.state("mlb", 4) == "long" and S.state("mlb", 2) == "mid" and S.state("nhl", 3) == "rhythm"
    g = _g(0, "A", "B", 100, 90)  # A home -150, B away +130
    spots, every = S.spots_for("nba", g, {"home": 2, "away": 8})
    names = [s[0] for s in spots]
    assert "dog ML: off a long layoff vs a team in rhythm" in names
    assert "lock-price fav ML: vs a team off a long layoff" in names
    assert "over: one team off a long layoff" in names and len(every) == 4
    spots, _ = S.spots_for("nba", g, {"home": 8, "away": 9})
    assert {s[0] for s in spots} == {"over: both off a long layoff", "under: both off a long layoff"}
    spots, _ = S.spots_for("nba", g, {"home": 5, "away": 8})  # opponent not in rhythm: no side spot
    assert not any("ML" in s[0] for s in spots)


def test_run_end_to_end_with_luck_control(tmp_path):
    import csv
    import gzip
    from datetime import datetime, timezone
    lines = tmp_path / "nba"
    lines.mkdir()
    cols = ["game_id", "season", "home_team", "away_team", "home_score", "away_score", "location", "start",
            "home_moneyline", "away_moneyline", "total_line", "over_odds", "under_odds"]
    t0 = datetime(2021, 1, 1, tzinfo=timezone.utc)
    with gzip.open(lines / "2021.csv.gz", "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for i in range(40):
            season = 2021 if i < 20 else 2022
            gap = 7 if i % 5 == 0 else 2
            start = (t0 + timedelta(days=i * 3 + gap)).strftime("%Y-%m-%dT%H:%MZ")
            w.writerow([str(i), season, "A" if i % 2 else "B", "C", 100, 95, "Home", start, -150, 130, 200, -110, -110])
    res = S.run(tmp_path, sports=("nba",), random_n=5)
    assert res["control"]["spots"] == 5
    assert all(r["study"] == S.STUDY for r in res["rows"])
