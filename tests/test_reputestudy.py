"""Last year's reputation study (Dec 7): early-season tags come from last season's record only."""

from sportsedge import reputestudy as R
from tests.test_dogstudy import _g


def _game(i, home, away, hs, as_, season, stype="2"):
    g = _g(i, home, away, hs, as_)
    g.season, g.stype = season, stype
    return g


def _season(season, start, n=10):
    # A beats B every time (A 1.000, B .000), both play n games
    return [_game(start + k, "A", "B", 3, 1, season) for k in range(n)]


def test_last_season_pct_needs_ten_regular_games_and_skips_playoffs():
    games = _season(2020, 0) + [_game(50, "B", "A", 9, 0, 2020, stype="3")]
    pct = R.last_season_pct(games)
    assert pct[(2021, "A")] == 1.0 and pct[(2021, "B")] == 0.0  # the playoff loss never counts
    assert (2020, "A") not in pct  # a season never rates itself
    assert R.last_season_pct(_season(2020, 0, n=9)) == {}  # under 10 games: no reputation


def test_reputation_cuts_are_per_sport():
    assert R.reputation(0.65, "nba") == "last year's top team"
    assert R.reputation(0.60, "nba") is None
    assert R.reputation(0.60, "nhl") == "last year's top team"
    assert R.reputation(0.42, "mlb") == "last year's bottom team"
    assert R.reputation(0.36, "nfl") is None
    assert R.reputation(None, "nfl") is None


def test_early_tags_only_in_each_teams_first_games():
    games = _season(2020, 0) + [_game(100 + k, "A", "B", 1, 2, 2021) for k in range(6)]
    tags = R.early_tags(games, "nfl")  # NFL: first 4 games
    assert all(t is not None and t["home"] is None for t in tags[:4])  # 2020: no 2019 record
    assert tags[4] is None  # 2020 game 5: no longer early
    assert tags[10] == {"home": "last year's top team", "away": "last year's bottom team"}
    assert tags[13] is not None and tags[14] is None and tags[15] is None  # game 5 on is not early
    assert R.spots(tags[10], "away") == ["own team was last year's bottom team", "opponent was last year's top team"]


def test_run_with_no_data_is_empty(tmp_path):
    out = R.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
