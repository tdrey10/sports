import json
from pathlib import Path

from sportsedge import stagestudy as S
from sportsedge.linestudies import annotate
from tests.test_dogstudy import _g


def _game(i, home="A", away="B", season=2024, hs=100, as_=90, spread=-5.0, total=180.0, stype="2"):
    g = _g(i, home, away, hs, as_)
    g.sport, g.season, g.stype, g.spread, g.total = "nba", season, stype, spread, total
    g.spread_odds = {"home": -110.0, "away": -105.0}
    g.total_odds = {"over": -112.0, "under": -108.0}
    return g


def test_phase_needs_both_teams_in_it_and_skips_the_postseason():
    g = _game(0)
    g.ctx = {"home": {"played": 9}, "away": {"played": 9}}
    assert S.phase(g, "nba") == "first 10 games"
    g.ctx["away"]["played"] = 10  # one team already in the next phase
    assert S.phase(g, "nba") is None
    g.ctx["away"]["played"] = 9
    g.stype = "3"
    assert S.phase(g, "nba") is None


def test_phase_counts_only_earlier_games_and_resets_each_season():
    games = [_game(i) for i in range(11)] + [_game(20, season=2025)]
    annotate(games)
    assert [S.phase(g, "nba") for g in games] == ["first 10 games"] * 10 + ["games 11-40", "first 10 games"]


def test_bets_use_each_sides_own_price_and_result():
    got = {k: (p, r) for k, p, r in S.bets(_game(0), "nba")}  # home -5 won by 10, 190 points vs 180
    assert got == {"under": (-108.0, 0.0), "over": (-112.0, 1.0),
                   "spread favorite": (-110.0, 1.0), "spread dog": (-105.0, 0.0)}
    road = {k: (p, r) for k, p, r in S.bets(_game(0, spread=4.0), "nba")}  # away favored, home won outright
    assert road["spread favorite"] == (-105.0, 0.0) and road["spread dog"] == (-110.0, 1.0)
    push = {k: r for k, _, r in S.bets(_game(0, spread=-10.0, total=190.0), "nba")}
    assert set(push.values()) == {0.5}


def test_no_spread_bets_on_a_pickem_or_in_hockey():
    assert [b[0] for b in S.bets(_game(0, spread=0.0), "nba")] == ["under", "over"]
    assert [b[0] for b in S.bets(_game(0), "nhl")] == ["under", "over"]


def test_run_with_no_data_is_empty(tmp_path):
    out = S.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0


def test_the_study_is_logged_with_its_luck_control():
    log = json.loads((Path(__file__).resolve().parents[1] / "data" / "study_log.json").read_text())
    row = next(x for x in log if x["date"] == "2026-12-25" and "season stage" in x["idea"])
    assert row["luck_control"] and "no units" in row["verdict"]
