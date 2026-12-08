"""Quick turnaround study (Dec 8): hours between starts come from each team's own earlier game only."""

from datetime import timedelta

from sportsedge import turnstudy as T
from tests.test_dogstudy import _g


def _at(i, home, away, hours):
    g = _g(0, home, away, 3, 1)
    g.gid, g.start = str(i), g.start + timedelta(hours=hours)
    return g


def test_turnaround_hours_per_team_and_long_gaps_reset():
    games = [_at(0, "A", "B", 0), _at(1, "C", "A", 18), _at(2, "B", "C", 18 + 40 * 24)]
    h = T.turnaround_hours(games)
    assert h[0] == {"home": None, "away": None}  # nobody played before
    assert h[1] == {"home": None, "away": 18.0}  # A played 18h ago; C never
    assert h[2] == {"home": None, "away": None}  # 40 days is a break, not a turnaround


def test_state_cuts_are_fixed_per_sport_and_skip_doubleheaders():
    assert T.state(19.9, "mlb") == "tight" and T.state(21, "mlb") is None
    assert T.state(23.5, "nba") == "tight" and T.state(26, "nhl") is None
    assert T.state(6, "mlb") is None  # doubleheader game 2: not a turnaround
    assert T.state(40, "nba") == "rested" and T.state(None, "nba") is None


def test_spots_name_both_sides():
    hours = {"home": 18.0, "away": 48.0}
    assert T.spots(hours, "home", "nba") == ["own team on a quick turnaround",
                                             "own team quick turnaround vs a rested opponent"]
    assert T.spots(hours, "away", "nba") == ["opponent on a quick turnaround",
                                             "opponent quick turnaround, own team rested"]
    assert T.spots({"home": 30.0, "away": 30.0}, "home", "nba") == []


def test_run_with_no_data_is_empty(tmp_path):
    out = T.run(tmp_path)
    assert out["rows"] == [] and out["control"]["spots"] == 0
