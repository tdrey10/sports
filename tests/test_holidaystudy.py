"""Holiday games (Dec 31): fixed holiday windows at the closing price, fake holidays as the luck control."""

from datetime import date, datetime, timezone

from sportsedge import holidaystudy as H
from sportsedge import site
from tests.test_dogstudy import _g


def _game(day, season=2024, neutral=False, ml=(130, -150), sport="nba"):
    g = _g(1, "A", "B", 110, 100)
    g.sport, g.season, g.neutral, g.start = sport, season, neutral, day
    g.ml = {"home": ml[0], "away": ml[1]}
    return g


def _utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_the_windows_are_the_real_holidays():
    assert H._span("Thanksgiving", 2024) == (date(2024, 11, 27), date(2024, 12, 1))  # Thanksgiving was Nov 28
    assert H._span("Thanksgiving", 2023) == (date(2023, 11, 22), date(2023, 11, 26))  # and Nov 23
    assert H._span("Memorial Day", 2024) == (date(2024, 5, 24), date(2024, 5, 27))
    assert H._span("Memorial Day", 2021)[1] == date(2021, 5, 31)
    assert H._span("Labor Day", 2024) == (date(2024, 8, 30), date(2024, 9, 2))
    assert H._span("Labor Day", 2025)[1] == date(2025, 9, 1)
    assert H.in_window("New Year's", date(2025, 1, 2)) and H.in_window("New Year's", date(2024, 12, 31))
    assert not H.in_window("New Year's", date(2025, 1, 3))


def test_bets_grade_each_side_and_skip_home_road_on_a_neutral_floor():
    assert H.bets(_game(_utc(2024, 12, 25))) == [("home dog ML", 130, 1.0), ("road lock-price fav ML", -150, 0.0),
                                                 ("over", -110, 1.0), ("under", -110, 0.0)]
    assert [k for k, _, _ in H.bets(_game(_utc(2024, 12, 25), neutral=True))] == ["over", "under"]


def test_real_holidays_fakes_and_the_season_split():
    recs, control = {}, {}
    games = [_game(_utc(2021, 12, 26, 1), season=2021),  # Dec 25 Eastern
             _game(_utc(2024, 12, 26, 1)),
             _game(_utc(2025, 1, 22, 1)),  # three weeks after New Year's Eve: a fake holiday only
             _game(_utc(2024, 7, 4, 20))]  # no NBA holiday there
    H.study(games, "nba", recs, control)
    r = recs[("nba", "home dog ML: Christmas")]
    assert (r["in_sample"].bets, r["blind"].bets) == (1, 1)
    assert {k[1] for k in recs} == {f"{b}: Christmas" for b in ("home dog ML", "road lock-price fav ML", "over", "under")}
    assert ("nba", "New Year's", "over", 21) in control
    assert all(r["in_sample"].bets == 0 for r in control.values())  # real holiday games never count as fakes


def test_run_with_no_data_is_empty(tmp_path):
    res = H.run(tmp_path)
    assert res["rows"] == [] and "0 of 0 passed" in H.report(res)


def test_only_the_real_lock_or_dog_wears_the_label():
    """Bug fix, Dec 31: a no-money Dog posted as a lean still said "Dog of the Day" next to the day's real one."""
    rs = ["No money on this one", "Dog of the Day · no units", "Dog of the Day is for dogs that can win"]
    assert site._slot_label(rs, "lean") == [rs[0], "Lean · no units", rs[2]]
    assert site._slot_label(["Lock of the Day · no units"], "lean") == ["Lean · no units"]
    assert site._slot_label(rs, "dog") == rs and site._slot_label(None, "lean") == []


def test_the_page_shows_one_dog_of_the_day():
    from sportsedge.ledger import Ledger
    from sportsedge.sports import resolve
    from tests.test_proven import card

    lean = card(tier="lean", units=0.0, best=None)
    lean.reasons = ["Dog of the Day · no units", "They won 5 straight."]
    led = Ledger()
    now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    led.publish([lean], now)
    [e] = site.build_data(led, {}, {}, resolve("nba"), now)["entries"]
    assert "Lean · no units" in e["reasons"] and not any("Dog of the Day" in r for r in e["reasons"])
