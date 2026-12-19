from datetime import datetime, timezone

from sportsedge import propstats as ps
from sportsedge.propusage import Book


def _row(name, reb, starter=True):
    return {"team": "T", "name": name, "pos": "F", "starter": starter, "min": 30, "pts": 10, "reb": reb,
            "ast": 2, "pm": 0, "fgm": 4, "fga": 9, "tpm": 1, "tpa": 3, "ftm": 2, "fta": 2}


def test_average_needs_five_games():
    b = Book()
    for i in range(4):
        b.add({"T": [_row("P", 6)]})
    assert ps.average(b, "P", ps.STATS["player_rebounds"][0]) is None
    b.add({"T": [_row("P", 11)]})
    assert ps.average(b, "P", ps.STATS["player_rebounds"][0]) == 7.0


def test_run_market_counts_clean_unders(tmp_path):
    games = [(datetime(2026, 11, d, tzinfo=timezone.utc), f"g{d}", {"T": [_row("P", 6)]}) for d in range(1, 9)]
    graded = tmp_path / "props_graded" / "nba"
    graded.mkdir(parents=True)
    hdr = "event_id,start,home,away,player,market,open_line,close_line,close_over_price,close_under_price,actual,result\n"
    body = "".join(f"g{d},2026-11-0{d}T00:00:00+00:00,T,U,P,player_rebounds,8.5,8.5,-115,-115,6,under\n" for d in (7, 8))
    (graded / "2026-11.csv").write_text(hdr + body)
    rows = ps.run_market(tmp_path, "player_rebounds", games)
    one = next(r for r in rows if r["variant"].startswith("clean under: rebounds 2+"))
    assert one["in_sample"]["bets"] + one["blind"]["bets"] == 2
