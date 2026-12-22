import gzip
import json
from argparse import Namespace

import pytest
import requests

from sportsedge import cli, shopstudy


def test_best_price_against_the_other_books_consensus():
    books = {f"b{i}": [-150, 130] for i in range(6)}
    books["soft"] = [-150, 150]  # the away side at +150 vs a consensus near 40.4%
    pick = shopstudy.best_bet({"books": books}, 0.02)
    assert pick and pick[1] is False and pick[2] == 150 and 0.0 < pick[0] < 0.15
    assert shopstudy.best_bet({"books": {f"b{i}": [-150, 130] for i in range(6)}}, 0.02) is None


def test_run_grades_snapshots_on_results(tmp_path):
    (tmp_path / "results").mkdir()
    rows, lines = [], []
    for i in range(80):
        season = 2021 if i < 40 else 2024
        start = f"{season}-10-{i % 28 + 1:02d}T18:00Z"
        rows.append(f"g{i},nfl,{start},final,1,2,Home{i},Away{i},{20 if i % 3 else 10},17")
        books = {f"b{k}": [-150, 130] for k in range(6)}
        books["soft"] = [-150, 150]
        lines.append(json.dumps({"snap": start.replace("18:00Z", "10:00Z").replace(f"-{i % 28 + 1:02d}T", f"-{i % 28 + 1:02d}T"),
                                 "id": f"e{i}", "t": start, "h": f"Home{i} Hawks", "a": f"Away{i} Owls", "b": books}))
    (tmp_path / "results" / "nfl-2021-10.csv").write_text(
        "id,league,start,status,home,away,home_name,away_name,home_score,away_score\n" + "\n".join(rows))
    with gzip.open(tmp_path / "americanfootball_nfl.jsonl.gz", "wt") as fh:
        fh.write("\n".join(lines))
    with gzip.open(tmp_path / "americanfootball_ncaaf.jsonl.gz", "wt") as fh:
        fh.write("")
    res = shopstudy.run(tmp_path, random_n=6)
    nfl = [r for r in res["rows"] if r["sport"] == "nfl" and r["hours"] == 1 and r["edge"] == 0.02][0]
    assert nfl["in_sample"]["bets"] == 40 and nfl["blind"]["bets"] == 40
    assert "luck control" in shopstudy.report(res)


def test_football_sharp_value_skips_edges_over_four_percent():
    from sportsedge.sharp import MAX_EV, MAX_EV_BY_SPORT

    assert MAX_EV_BY_SPORT["nfl"] == MAX_EV_BY_SPORT["ncaaf"] == 0.04 < MAX_EV


class _Resp:
    def __init__(self, status, content=b"x"):
        self.status_code, self.content = status, content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


class _Archive:
    """The public archive: football months exist, summer months are 404."""

    def __init__(self, broken=""):
        self.urls, self.broken = [], broken

    def get(self, url, timeout=0):
        self.urls.append(url)
        if self.broken and self.broken in url:
            return _Resp(403)
        return _Resp(404 if url.endswith(("-04.csv", "-05.csv", "-06.csv")) else 200)


def test_fetch_never_asks_githubs_rate_limited_api(tmp_path):
    # Dec 22, 2026: "403 rate limit exceeded" from api.github.com, so the study saved nothing.
    s = _Archive()
    shopstudy.fetch(tmp_path, s)
    assert not any("api.github.com" in u for u in s.urls)
    names = {f.name for f in (tmp_path / "results").iterdir()}
    assert {"nfl-2020-01.csv", "nfl-2024-10.csv", "ncaaf-2024-10.csv"} <= names
    assert "nfl-2024-05.csv" not in names  # a month the archive doesn't have is skipped
    assert (tmp_path / shopstudy.COMPLETE).exists()
    again = _Archive()
    shopstudy.fetch(tmp_path, again)
    assert not any("2024-10" in u for u in again.urls)  # past months are kept


def test_fetch_fails_loudly_when_the_archive_has_no_results(tmp_path):
    class Empty(_Archive):
        def get(self, url, timeout=0):
            return _Resp(404 if "/games/" in url else 200)

    with pytest.raises(FileNotFoundError):
        shopstudy.fetch(tmp_path, Empty())
    assert not (tmp_path / shopstudy.COMPLETE).exists()


def test_an_incomplete_download_keeps_the_last_saved_study(tmp_path, monkeypatch):
    monkeypatch.setattr(shopstudy.time, "sleep", lambda s: None)
    monkeypatch.setattr(shopstudy.requests, "Session", lambda: _Archive(broken="games/ncaaf"))
    saved = tmp_path / "shop_study.json"
    saved.write_text('{"rows": ["yesterday"]}')
    args = Namespace(data_dir=str(tmp_path), fetch=True)
    assert cli.cmd_shop_study(args) == 1  # shows up as an error in the run, not a silent pass
    assert saved.read_text() == '{"rows": ["yesterday"]}'
