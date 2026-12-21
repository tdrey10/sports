from datetime import datetime, timezone

from sportsedge import doctorclose
from sportsedge.ledger import Entry, Ledger

HEAD = "seen_at,event_id,start,home,away,market,side,point,book,price\n"
START = "2026-12-01T01:15:00+00:00"


def _odds(tmp_path):
    d = tmp_path / "odds" / "nfl"
    d.mkdir(parents=True)
    rows = [
        ("2026-12-01T00:00:00+00:00", "h2h", "home", "", -150), ("2026-12-01T00:00:00+00:00", "h2h", "away", "", 130),
        ("2026-12-01T01:00:00+00:00", "h2h", "home", "", -170), ("2026-12-01T01:00:00+00:00", "h2h", "away", "", 145),
        ("2026-12-01T01:30:00+00:00", "h2h", "home", "", -400), ("2026-12-01T01:30:00+00:00", "h2h", "away", "", 300),
        ("2026-12-01T01:00:00+00:00", "totals", "over", "41.5", -110),
        ("2026-12-01T01:00:00+00:00", "totals", "under", "41.5", -110),
    ]
    (d / "2026-12.csv").write_text(HEAD + "".join(
        f"{t},E1,{START},H,A,{m},{s},{p},draftkings,{pr}\n" for t, m, s, p, pr in rows))


def _entry(i, market, side, point, odds):
    e = Entry.__new__(Entry)
    for k, v in Entry.__dataclass_fields__.items():
        setattr(e, k, v.default if v.default is not v.default_factory else None)
    e.id, e.sport, e.event_id, e.commence_time, e.market, e.side, e.point, e.odds = i, "nfl", "E1", START, market, side, point, odds
    e.player, e.status, e.close_odds, e.close_fair, e.close_point = None, "won", None, None, None
    return e


def test_fill_and_beat(tmp_path):
    _odds(tmp_path)
    L = Ledger.__new__(Ledger)
    ml = _entry("a", "h2h", "home", None, -150)
    under = _entry("b", "totals", "under", 43.5, -110)
    L.entries = {"a": ml, "b": under}
    assert doctorclose.fill(L, tmp_path, datetime(2026, 12, 2, tzinfo=timezone.utc)) == 2
    assert ml.close_odds == -170 and ml.close_fair > 0.6  # the in-game -400 is not the close
    assert doctorclose.beat(ml) == 1  # took -150, closed -170
    assert under.close_point == 41.5 and under.close_fair is None  # moved off his number: no fake chance
    assert doctorclose.beat(under) == 1  # got 43.5, closed 41.5
    s = doctorclose.summary(L.entries.values())
    assert s["picks"] == 2 and s["better"] == 2 and s["worse"] == 0 and s["avg_clv"] > 0


def test_not_started_left_alone(tmp_path):
    _odds(tmp_path)
    L = Ledger.__new__(Ledger)
    e = _entry("a", "h2h", "home", None, -150)
    L.entries = {"a": e}
    assert doctorclose.fill(L, tmp_path, datetime(2026, 11, 30, tzinfo=timezone.utc)) == 0
    assert e.close_odds is None
