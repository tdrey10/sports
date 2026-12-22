import json
from pathlib import Path

from sportsedge import faststartstudy as F
from tests.test_dogstudy import _g


def _game(i, home, away, h1h, h1a, hs, as_, season=2024):
    g = _g(i, home, away, hs, as_)
    g.season, g.h1 = season, {"home": h1h, "away": h1a}
    return g


def test_index_uses_only_earlier_games_and_resets_each_season():
    games = [_game(0, "A", "B", 60, 50, 100, 100), _game(1, "A", "B", 50, 50, 110, 100),
             _game(2, "A", "B", 99, 0, 200, 0), _game(3, "A", "B", 50, 50, 100, 90, season=2025)]
    idx = F.indexes(games, 0.5, 2)
    assert idx[0] == idx[1] == {"home": None, "away": None}
    # A led by 10 and 0 at the half, won by 0 and 10: (10 - 0.5*10) / 2. Game 2's own score never leaks in.
    assert idx[2] == {"home": 2.5, "away": -2.5}
    assert idx[3] == {"home": None, "away": None}


def test_share_and_cutoffs_read_tuning_seasons_only():
    tune = [_game(i, "A", "B", 55, 50, 110, 100, season=2020) for i in range(120)]
    later = [_game(200 + i, "A", "B", 90, 50, 110, 100, season=2024) for i in range(120)]
    assert F.share(tune + later) == 0.5
    idx = [{"home": 1.0, "away": -1.0}] * 120 + [{"home": 99.0, "away": -99.0}] * 120
    assert F.cutoffs(tune + later, idx) == (-1.0, 1.0)


def test_spots():
    cut = (-1.0, 1.0)
    r = {"home": 2.0, "away": -2.0}
    assert F.spots(r, "home", cut) == ["fast starter", "fast starter vs a slow one"]
    assert F.spots(r, "away", cut) == ["slow starter", "slow starter vs a fast one"]
    assert F.spots({"home": 0.0, "away": 2.0}, "home", cut) == []
    assert F.spots({"home": None, "away": 2.0}, "home", cut) == []


def test_bets_grade_the_first_half_on_the_first_half_score():
    g = _game(0, "A", "B", 50, 47, 90, 100)  # A up 3 at the half, loses by 10
    g.h1_ml = {"home": -140, "away": 120}
    g.h1_spread, g.h1_spread_odds = -3.5, {"home": -110, "away": -110}
    assert F.bets(g, "home") == [("first-half ML", -140, 1.0), ("first-half spread", -110, 0.0),
                                 ("lock-price fav ML", -150, 0.0)]
    assert F.bets(g, "away") == [("first-half ML", 120, 0.0), ("first-half spread", -110, 1.0), ("dog ML", 130, 1.0)]
    g.h1_spread = -3.0
    assert F.bets(g, "home")[1][2] == 0.5  # lands on the number: push


def test_empty_archive_and_log(tmp_path):
    assert F.run(tmp_path)["rows"] == []
    log = json.loads((Path(__file__).resolve().parents[1] / "data" / "study_log.json").read_text())
    assert any(e["date"] == "2026-12-22" and "starters" in e["idea"] for e in log)
