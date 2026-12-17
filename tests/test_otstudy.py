import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from sportsedge import otstudy as S
from tests.test_dogstudy import _g


def test_periods_from_keeps_finished_games_only():
    payload = {"events": [
        {"id": 1, "status": {"period": 5, "type": {"completed": True}}},
        {"id": 2, "status": {"period": 4, "type": {"completed": True}}},
        {"id": 3, "status": {"period": 2, "type": {"completed": False}}},
    ]}
    assert S.periods_from(payload) == {"1": 5, "2": 4}
    assert S.periods_from({}) == {}


def test_key_complete_waits_for_the_month_and_day_to_end():
    now = datetime(2026, 12, 17, 18, tzinfo=timezone.utc)
    assert S.key_complete("202611", now)
    assert not S.key_complete("202612", now)  # games still to come this month
    assert S.key_complete("20261215", now)
    assert not S.key_complete("20261216", now)  # needs a full day after it ends
    assert S.key_complete("202612", datetime(2027, 1, 2, tzinfo=timezone.utc))


def test_fetch_never_marks_the_current_month_done(tmp_path):
    """Bug guard: marking this month checked on its first fetch would miss every later overtime in it."""
    games = [replace(_g(0, "A", "B", 110, 100), start=datetime(2026, 11, 20, tzinfo=timezone.utc)),
             replace(_g(1, "A", "B", 110, 100), start=datetime(2026, 12, 10, tzinfo=timezone.utc))]
    calls = []

    def get(key):
        calls.append(key)
        return {"0": 5, "x": 4} if key == "202611" else {"1": 6}

    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    d = S.fetch("nba", games, tmp_path, now=now, workers=1, get=get)
    assert d["checked"] == ["202611"] and set(d["partial"]) == {"202612"}
    assert d["ot"] == {"0": 5, "1": 6}  # period 4 is regulation in the NBA
    calls.clear()
    S.fetch("nba", games, tmp_path, now=now, workers=1, get=get)
    assert calls == ["202612"]  # the finished month is not fetched again, this month is
    saved = json.loads((tmp_path / "nba.json").read_text())
    known = S.known_fn(saved, "nba")
    assert known(datetime(2026, 11, 20, tzinfo=timezone.utc))
    assert known(datetime(2026, 12, 10, tzinfo=timezone.utc))
    assert not known(now)  # a game that started after the fetch is unknown, not "no overtime"
    assert not known(datetime(2026, 10, 5, tzinfo=timezone.utc))


def test_last_games_use_only_the_previous_game():
    t0 = datetime(2023, 1, 1, tzinfo=timezone.utc)
    games = [replace(_g(0, "A", "B", 110, 100), start=t0),   # A won in OT
             replace(_g(1, "A", "C", 100, 90), start=t0 + timedelta(hours=24)),  # A on a back-to-back
             replace(_g(2, "C", "B", 100, 90), start=t0 + timedelta(days=3))]
    rows = S.last_games(games, {"0": 5}, "nba")
    assert rows[0] == {"home": None, "away": None}
    assert rows[1]["home"] == {"ot": True, "won": True, "b2b": True} and rows[1]["away"] is None
    assert rows[2]["home"] == {"ot": False, "won": False, "b2b": False}  # C lost game 1 in regulation
    assert rows[2]["away"] == {"ot": True, "won": False, "b2b": False}  # B lost game 0 in OT
    # an unchecked date counts as unknown, never as "no overtime"
    assert S.last_games(games, {}, "nba", known=lambda s: False)[1]["home"] is None


def test_spots_and_bets():
    me_ot = {"ot": True, "won": False, "b2b": True}
    fresh = {"ot": False, "won": True, "b2b": False}
    assert S.spots({"home": me_ot, "away": fresh}, "home") == [
        "side off OT", "side off OT on a back-to-back", "side lost its last game in OT"]
    assert S.spots({"home": me_ot, "away": fresh}, "away") == [
        "opponent off OT (side not)", "opponent off OT on a back-to-back (side rested)"]
    assert S.spots({"home": None, "away": fresh}, "away") == []
    assert S.total_spots({"home": me_ot, "away": fresh}) == ["a team off OT"]
    g = _g(0, "A", "B", 110, 100)  # home -150 wins, away +130 loses, 210 over 200
    assert S.bets_for(g, "nba", "away") == [("dog ML", 130, 0.0)]
    assert S.bets_for(g, "nba", "home") == [("lock-price fav ML", -150, 1.0)]
    assert S.total_bets(g) == [("over", -110, 1.0), ("under", -110, 0.0)]


def test_watch_reports_z_and_the_luck_guard():
    row = {"sport": "nba", "variant": S.WATCH[0][1], "verdict": "STRONG",
           "blind": {"flat_roi": 0.135, "se": 0.102}, "in_sample": {}}
    w = S.watch({"rows": [row, {**row, "sport": "nhl"}]})
    assert len(w) == 1 and abs(w[0]["blind_z"] - 0.135 / 0.102) < 1e-9 and not w[0]["clears_luck_guard"]
    w = S.watch({"rows": [{**row, "blind": {"flat_roi": 0.2, "se": 0.1}}]})
    assert w[0]["clears_luck_guard"]


def test_board_never_reads_the_ot_study():
    """Watch only: no units until a human looks. Nothing on the live board may import it."""
    import re
    from pathlib import Path

    src = Path(S.__file__).parent
    for f in src.rglob("*.py"):
        if f.name in ("otstudy.py", "cli.py"):
            continue
        text = f.read_text()
        assert not re.search(r"\botstudy\b|\bot_study\b", text), f
