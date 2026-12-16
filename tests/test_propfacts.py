"""Stats & why for NBA player props (Dec 16): props used to post with only 3 price/proof lines."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sportsedge import propfacts as F

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _store(points, name="Nikola Jokić", minutes=30.0):
    store = {}
    for i, p in enumerate(points):
        row = ["Denver Nuggets", name, "C", i % 2 == 0, minutes, p, 10.0, 8.0, 0.0, 9.0, 18.0, 1.0, 3.0, 4.0, 5.0]
        bench = ["Denver Nuggets", "Somebody Else", "G", False, 0.0, 0.0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        store[str(i)] = {"date": (T0 + timedelta(days=i)).isoformat(), "home": "Denver Nuggets", "away": "X",
                         "players": [row, bench]}
    return store


def test_game_log_uses_earlier_games_only_and_matches_spelling():
    store = _store([20, 25, 30, 35])
    log = F.game_log(store, "Nikola Jokic", T0 + timedelta(days=3))  # no accent, the book's spelling
    assert [r["pts"] for r in log] == [20, 25, 30]  # the game on the day itself never leaks in
    assert F.game_log(store, "Somebody Else", T0 + timedelta(days=9)) == []  # 0 minutes: didn't play
    assert F.norm("Jaren Jackson Jr.") == F.norm("jaren jackson")


def test_facts_count_the_picks_direction_at_todays_line():
    log = F.game_log(_store([10, 30, 12, 14, 40]), "Nikola Jokic", T0 + timedelta(days=30))
    out = F.facts(log, "player_points", "under", 20.5)
    assert 5 <= len(out) <= 10 and all(x.startswith(F.MARK) for x in out)
    assert "Went under 20.5 in 3 of the last 5." in out[1]
    assert "40, 14, 12" in out[2]  # most recent first
    over = F.facts(log, "player_points", "over", 20.5)
    assert "Went over 20.5 in 2 of the last 5." in over[1]


def test_too_few_games_or_unknown_market_gives_nothing():
    log = F.game_log(_store([10, 30]), "Nikola Jokic", T0 + timedelta(days=30))
    assert F.facts(log, "player_points", "under", 20.5) == []
    log = F.game_log(_store([10, 30, 20]), "Nikola Jokic", T0 + timedelta(days=30))
    assert F.facts(log, "player_blocks", "under", 1.5) == []


@dataclass
class _E:
    player: str
    start: datetime
    status: str = "pending"
    sport: str = "nba"
    market: str = "player_points"
    side: str = "under"
    point: float = 20.5
    reasons: list = field(default_factory=lambda: ["money line", "proof line", "closing note"])

    @property
    def settled(self):
        return self.status not in ("pending", "live")


def test_backfill_adds_facts_once_after_the_price_lines(tmp_path, monkeypatch):
    import json

    (tmp_path / "players" / "nba").mkdir(parents=True)
    (tmp_path / "players" / "nba" / "2026.json").write_text(json.dumps(_store([10, 30, 12, 14, 40])))
    e = _E("Nikola Jokic", T0 + timedelta(days=30))
    done = _E("Nikola Jokic", T0 + timedelta(days=30), status="won")
    assert F.backfill([e, done], tmp_path) == 1
    assert e.reasons[:2] == ["money line", "proof line"] and e.reasons[-1] == "closing note"
    assert len(e.reasons) == 3 + 6 and done.reasons == ["money line", "proof line", "closing note"]
    assert F.backfill([e], tmp_path) == 0  # never twice
    assert F.backfill([_E("Nobody Here", T0 + timedelta(days=30))], tmp_path) == 0
