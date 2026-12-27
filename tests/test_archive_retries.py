"""Dec 27, 2026: GitHub's file host answered 503 for a while during the morning studies. The price-shopping
study saved nothing and the tennis form results were wiped from tennis_history.json."""

import json
from argparse import Namespace

import pytest
import requests

from sportsedge import cli, shopstudy, tennis, tennishist
from tests.test_shopstudy import _Resp


class _Busy:
    """503 for the first ``fails`` calls, then ``status``."""

    def __init__(self, fails, status=200):
        self.fails, self.status, self.calls = fails, status, 0

    def get(self, url, timeout=0):
        self.calls += 1
        return _Resp(503 if self.calls <= self.fails else self.status)


@pytest.fixture
def waits(monkeypatch):
    out = []
    monkeypatch.setattr(shopstudy.time, "sleep", out.append)
    return out


def test_a_busy_host_gets_longer_waits_before_giving_up(waits):
    s = _Busy(4)
    assert shopstudy._get(s, "u", 1).content == b"x"
    assert s.calls == 5 and waits == [2, 4, 8, 16]
    with pytest.raises(requests.HTTPError):
        shopstudy._get(_Busy(99), "u", 1)


def test_a_missing_file_is_not_retried(waits):
    s = _Busy(0, status=404)
    assert shopstudy._get(s, "u", 1) is None
    assert s.calls == 1 and waits == []


def test_tennis_lines_survive_a_short_outage(tmp_path, waits):
    tennis.fetch(tmp_path, _Busy(2))
    assert all((tmp_path / f).exists() for f in tennis.FILES)
    with pytest.raises(FileNotFoundError):
        tennis.fetch(tmp_path / "gone", _Busy(0, status=404))


def _tennis_history(tmp_path, monkeypatch):
    monkeypatch.setattr(requests, "Session", lambda: _Busy(10**6))
    monkeypatch.setattr(tennishist, "load", lambda path: [])
    monkeypatch.setattr(tennishist, "run", lambda rows: {"rows": ["today"]})
    monkeypatch.setattr(tennishist, "report", lambda res: "")
    assert cli.cmd_tennis_history(Namespace(data_dir=str(tmp_path), fetch=True)) == 0
    return json.loads((tmp_path / "tennis_history.json").read_text())


def test_an_outage_keeps_the_last_tennis_form_results(tmp_path, monkeypatch, waits):
    (tmp_path / "tennis_history.json").write_text(json.dumps({"rows": ["old"], "form": {"joined": 7}}))
    assert _tennis_history(tmp_path, monkeypatch) == {"rows": ["today"], "form": {"joined": 7}}


def test_an_outage_with_nothing_saved_still_writes_the_rest(tmp_path, monkeypatch, waits):
    assert _tennis_history(tmp_path, monkeypatch) == {"rows": ["today"]}
