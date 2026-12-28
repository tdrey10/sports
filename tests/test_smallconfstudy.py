import json
from datetime import datetime, timezone
from pathlib import Path

from sportsedge import smallconfstudy as S
from tests.test_dogstudy import _g


def _game(i, home, away, season, hs=70, as_=60, spread=-4.0):
    g = _g(i, home, away, hs, as_)
    g.sport, g.season, g.spread = "ncaab", season, spread
    g.start = datetime(season, 1, 1 + i % 28, tzinfo=timezone.utc)
    g.spread_odds = {"home": -110.0, "away": -110.0}
    return g


def test_groups_rank_leagues_by_strength():
    g = S.groups({f"t{i}": float(i) for i in range(12)})
    assert [g[f"t{i}"] for i in (0, 3, 4, 8, 9, 11)] == ["small", "small", "middle", "middle", "big", "big"]
    assert S.groups({"a": 1.0, "b": 2.0}) == {}  # too few teams to rank


def test_a_season_is_grouped_only_by_the_one_before_it(monkeypatch):
    seen = []
    monkeypatch.setattr(S, "league_map", lambda gs, sport: seen.append({g.season for g in gs}) or {})
    monkeypatch.setattr(S, "strengths", lambda gs, mates, sport: {f"t{i}": float(i) for i in range(12)})
    out = S.season_groups([_game(0, "A", "B", 2022), _game(1, "A", "B", 2023)], "ncaab")
    assert seen == [{2022}, {2023}] and set(out) == {2023, 2024}


def test_bets_name_the_spread_favorite_and_grade_the_close():
    made = {k: r for k, _, r in S.bets(_game(0, "A", "B", 2022, hs=70, as_=68))}  # favorite wins by 2, laying 4
    assert made["spread favorite"] == 0.0 and made["spread dog"] == 1.0
    assert made["lock-price fav ML"] == 1.0 and made["dog ML"] == 0.0


def test_only_games_inside_one_group_count(monkeypatch):
    monkeypatch.setattr(S, "season_groups", lambda games, sport: {2023: {"A": "small", "B": "small", "C": "big"}})
    recs, control = {}, {}
    S.study([_game(0, "A", "B", 2023), _game(1, "A", "C", 2023), _game(2, "A", "Z", 2023)], "ncaab", recs, control, 5)
    r = recs[("ncaab", "lock-price fav ML: both small-league")]
    assert r["blind"].bets == 1 and r["in_sample"].bets == 0
    assert not any("big" in label for _, label in recs)


def test_run_with_no_data_is_empty(tmp_path):
    out = S.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0


def test_the_study_is_logged_with_its_luck_control():
    log = json.loads((Path(__file__).resolve().parents[1] / "data" / "study_log.json").read_text())
    row = next(x for x in log if x["date"] == "2026-12-27" and "Small-conference" in x["idea"])
    assert row["luck_control"] and row["verdict"].startswith("dead")


def test_todays_small_conference_games_are_found_by_name(monkeypatch):
    from sportsedge import factorstudy

    names = {"Smalls": "A", "Tinys": "B", "Bigs": "C"}
    monkeypatch.setattr(factorstudy, "history", lambda sport, root: ([_game(0, "A", "B", 2026)], names))
    monkeypatch.setattr(S, "season_groups", lambda games, sport: {2026: {"A": "small", "B": "small", "C": "big"}})
    games = [("Smalls", "Tinys"), ("Smalls", "Bigs"), ("Mystery", "Unknown")]
    assert S.small_games("ncaab", games) == {("Smalls", "Tinys")}
    assert S.small_games("ncaaf", games) == set() and S.small_games("ncaab", []) == set()
