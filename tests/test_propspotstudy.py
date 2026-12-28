import csv
import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sportsedge import propspotstudy as S
from sportsedge import propusage
from tests.test_prop_usage import store

ROW = {"spread": -9.0, "total": 240.0, "rest": 1, "line": 25.5, "move": 1.0}


def test_spots_read_the_spread_from_the_players_side():
    got = S.spots(ROW, (215.0, 235.0), (8.5, 22.5))
    assert got == ["team favored by 8+", "high game total", "back-to-back", "big line for the market", "line went up"]
    assert S.spots({**ROW, "spread": 3.0, "total": 220.0, "rest": 2, "line": 15.5, "move": 0.0},
                   (215.0, 235.0), (8.5, 22.5)) == ["spread 3 or less"]
    assert S.spots({**ROW, "spread": None, "total": None, "rest": None, "move": 0.0}, None, None) == []


def test_ten_props_in_one_game_are_not_ten_separate_bets():
    same, apart = S.ClusterRecord(), S.ClusterRecord()
    for i in range(80):
        res = 1.0 if (i // 10) % 2 else 0.0  # whole games win or lose together
        same.put(f"g{i // 10}", -110.0, res)
        apart.put(f"g{i}", -110.0, res)
    assert same.flat_roi == apart.flat_roi and same.se > 2.5 * apart.se
    assert S.ClusterRecord().se is None


def _data(root: Path, n=140):
    """Every game: Brown's assists line goes 4.5 -> 5.5 and he always has 5, so the under 'wins' at the last number."""
    t0 = datetime(2026, 10, 21, tzinfo=timezone.utc)
    for d in ("players/nba", "props_graded/nba", "lines/espn/nba"):
        (root / d).mkdir(parents=True)
    box, props, lines = {}, [], []
    for i in range(n):
        when, gid = (t0 + timedelta(hours=12 * i)).isoformat(), f"g{i}"
        box[gid] = {"date": when, "players": [["Celtics", "Brown", "G", True, 30] + [5] * 10]}
        props.append({"event_id": gid, "start": when, "home": "Knicks", "away": "Celtics", "player": "Brown",
                      "market": "player_assists", "open_line": 4.5, "close_line": 5.5, "close_over_price": -115,
                      "close_under_price": -115, "actual": 5, "result": "under"})
        lines.append({"game_id": gid, "season": 2026, "start": when, "home_team": "1", "away_team": "2",
                      "home_score": 110, "away_score": 100, "location": "Home", "spread_line": 9.0, "total_line": 220,
                      "home_rest": 2, "away_rest": 1})
    (root / "players/nba/2026.json").write_text(json.dumps(box))
    for path, rows, op in ((root / "props_graded/nba/2026-10.csv", props, open),
                           (root / "lines/espn/nba/2026.csv.gz", lines, gzip.open)):
        with op(path, "wt", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


def test_a_line_move_can_never_pass_on_an_assumed_price(tmp_path):
    _data(tmp_path)
    res = S.run(tmp_path, random_n=5)
    rows = {(r["side"], r["variant"]): r for r in res["rows"]}
    # the road player is getting 9 and on a back-to-back: read from his side, not the home team's
    assert rows[("under", "team getting 8+")]["verdict"] and ("under", "team favored by 8+") not in rows
    assert rows[("under", "line went up")]["verdict"] == S.UNPRICED
    assert res["moves"]["player_assists up"] == {"props": 140, "over_at_first": 1.0, "over_at_last": 0.0}
    b = rows[("under", "back-to-back")]
    assert b["in_sample"]["bets"] == b["blind"]["bets"] == 70
    assert "luck control" in S.report(res)


def test_no_data_is_empty(tmp_path):
    res = S.run(tmp_path)
    assert res["rows"] == [] and res["control"]["spots"] == 0


def test_the_points_under_rule_is_also_graded_at_the_first_number(tmp_path):
    """We post at the first number we see, the study graded only the last one."""
    t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
    (tmp_path / "players/nba").mkdir(parents=True)
    (tmp_path / "players/nba/2026.json").write_text(json.dumps(store(14)))
    (tmp_path / "props_graded/nba").mkdir(parents=True)
    with (tmp_path / "props_graded/nba/2026-10.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "start", "player", "market", "open_line", "close_line", "close_over_price",
                    "close_under_price", "actual", "result"])
        for i in (12, 13):  # averages 20: under 23.5 at first, but 19.5 by the close (no bet there)
            w.writerow([f"g{i}", (t0 + timedelta(days=i)).isoformat(), "Brown", "player_points", 23.5, 19.5, -115, -115,
                        20, "over"])
    res = propusage.run(tmp_path)
    assert not any(r["variant"] == propusage.CLEAN_UNDER for r in res["rows"])
    c = res["clean_under_at_first_line"]
    assert (c["in_sample"]["won"], c["blind"]["won"]) == (0, 2) or (c["in_sample"]["won"], c["blind"]["won"]) == (1, 1)
    assert "first line we saw" in propusage.report(res)


def test_the_study_is_logged_with_its_luck_control():
    log = json.loads((Path(__file__).resolve().parents[1] / "data" / "study_log.json").read_text())
    row = next(x for x in log if x["date"] == "2026-12-28" and "props by game situation" in x["idea"])
    assert row["luck_control"] and row["verdict"].startswith("dead")
