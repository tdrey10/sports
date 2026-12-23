import json
from pathlib import Path

from sportsedge import leaguestudy as Q
from tests.test_dogstudy import _g


def _game(i, home, away, hs=70, as_=60, season=2023, month=1, neutral=False):
    g = _g(i, home, away, hs, as_)
    g.season, g.stype, g.neutral = season, "2", neutral
    g.start = g.start.replace(month=month)
    return g


def _round_robin(teams, season, month=1, start=0):
    return [_game(start + i, a, b, season=season, month=month)
            for i, (a, b) in enumerate((a, b) for a in teams for b in teams if a != b)]


EAST, WEST = ["E1", "E2", "E3"], ["W1", "W2", "W3"]


def test_leagues_come_from_who_met_in_the_league_window():
    games = _round_robin(EAST, 2023) + _round_robin(WEST, 2023) + [_game(99, "E1", "W1", month=11)]
    mates = Q.league_map(games, "ncaab")
    assert mates["E1"] == {"E2", "E3"} and mates["W1"] == {"W2", "W3"}  # the November game doesn't join them


def test_features_use_last_season_only_and_flag_each_sides_first_league_game():
    last = _round_robin(EAST, 2023) + _round_robin(WEST, 2023) + [_game(50, "E1", "W1", 90, 60, month=11)]
    now = [_game(100, "E1", "W1", season=2024), _game(101, "E1", "E2", season=2024),
           _game(102, "E3", "E1", season=2024), _game(103, "E1", "NEW", season=2024)]
    f = Q.features(last + now, "ncaab")
    assert all(x is None for x in f[:len(last)])  # no season before 2023: nothing is known
    a, b, c, d = f[len(last):]
    assert a["league"] is False and a["opener"] == {"home": False, "away": False}
    assert a["gap"] == 50.0  # E won its only non-league game by 30, capped at 25: 25 - (-25)
    assert b["league"] and b["opener"] == {"home": True, "away": True}
    assert c["opener"] == {"home": True, "away": False}
    assert d is None  # a team with no last season is skipped


def test_spots_and_grading():
    g = _game(0, "A", "B", 60, 70)
    f = {"league": True, "opener": {"home": True, "away": False}, "gap": 20.0}
    assert Q.side_spots(g, f, "home", 10.0) == ["league home", "league opener home"]
    assert Q.side_spots(g, f, "away", 10.0) == ["league road"]
    out = {"league": False, "opener": {"home": False, "away": False}, "gap": -20.0}
    assert Q.side_spots(g, out, "away", 10.0) == ["non-league road", "side from the much stronger league"]
    assert Q.side_spots(g, out, "home", 10.0) == ["non-league home", "side from the much weaker league"]
    g.neutral = True
    assert Q.side_spots(g, f, "home", 10.0) == []
    g.total, g.total_odds = 130.0, {"over": -110, "under": -110}
    assert Q.total_bets(g) == [("over", -110, 0.5), ("under", -110, 0.5)]  # lands on the number: push
    assert Q.total_spots(f) == ["league", "league opener"] and Q.total_spots(out) == ["non-league"]
    g.spread, g.spread_odds = 3.5, {"home": -110, "away": -110}
    assert [b for b in Q.side_bets(g, "home") if b[0] == "spread"] == [("spread", -110, 0.0)]  # +3.5, lost by 10


def test_empty_archive_and_log(tmp_path):
    assert Q.run(tmp_path)["rows"] == []
    log = json.loads((Path(__file__).resolve().parents[1] / "data" / "study_log.json").read_text())
    assert any(e["date"] == "2026-12-23" and "non-league" in e["idea"] for e in log)
