from datetime import datetime, timezone
from types import SimpleNamespace as NS

from sportsedge import newscheck

HEAD = "seen_at,event_id,start,team,side,player,pos,tier,was,now\n"
START = "2026-12-23T03:30:00+00:00"


def _inj(tmp_path, rows):
    d = tmp_path / "injuries" / "nba"
    d.mkdir(parents=True)
    (d / "2026-12.csv").write_text(HEAD + "".join(
        f"{t},E1,{START},{team},{side},{who},G,{tier},{was},{now}\n" for t, team, side, who, tier, was, now in rows))


def _e(**kw):
    base = {"status": "pending", "units": 0.5, "event_id": "E1", "created_at": "2026-12-22T15:46:46+00:00",
            "player": None, "market": "h2h", "side": "home", "sport": "nba", "selection": "X", "matchup": "A @ H",
            "reasons": ["why"], "start": datetime(2026, 12, 23, 3, 30, tzinfo=timezone.utc), "profit": None,
            "graded_at": None}
    return NS(**{**base, **kw})


NOW = datetime(2026, 12, 22, 21, 0, tzinfo=timezone.utc)
CURRY = [("2026-12-22T15:46:46+00:00", "Golden State Warriors", "home", "Stephen Curry", "Starter", "active", "questionable"),
         ("2026-12-22T20:39:24+00:00", "Golden State Warriors", "home", "Stephen Curry", "Starter", "questionable", "out")]


def test_gui_santos_under_comes_down_when_curry_is_ruled_out(tmp_path, monkeypatch):
    _inj(tmp_path, CURRY)
    from sportsedge import propusage

    monkeypatch.setattr(propusage, "current", lambda root: NS(team_of={"Gui Santos": "GS", "Stephen Curry": "GS"}))
    santos = _e(player="Gui Santos", market="player_points", side="under")
    led = NS(entries={"s": santos})
    assert newscheck.pull(led, tmp_path, NOW) == [santos]
    assert santos.status == "void" and santos.reasons[0].startswith("Pulled before the game: Stephen Curry")


def test_sides_only_come_down_for_our_own_team(tmp_path):
    _inj(tmp_path, CURRY)
    rows = newscheck._latest(tmp_path, "nba", "E1")
    assert newscheck.hurts(_e(side="home"), rows)  # we backed the Warriors: Curry out hurts
    assert newscheck.hurts(_e(side="away"), rows) is None  # we backed the other team: it helps
    assert newscheck.hurts(_e(market="totals", side="over"), rows)  # fewer points
    assert newscheck.hurts(_e(market="totals", side="under"), rows) is None


def test_old_news_and_bench_guys_leave_it_alone(tmp_path):
    _inj(tmp_path, [("2026-12-21T10:00:00+00:00", "Golden State Warriors", "home", "Stephen Curry", "Starter", "active", "out"),
                    ("2026-12-22T20:00:00+00:00", "Golden State Warriors", "home", "Bench Guy", "Bench", "active", "out")])
    rows = newscheck._latest(tmp_path, "nba", "E1")
    assert newscheck.hurts(_e(side="home"), rows) is None  # Curry was out before we posted: the bet knew
