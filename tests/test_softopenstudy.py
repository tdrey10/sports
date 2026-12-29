"""Soft openers (Dec 29): the opener against the market's own earlier closes, and the fake openers found on the way."""

import csv
import gzip
from datetime import timedelta

from sportsedge import espnhist, linestudies, proven
from sportsedge import softopenstudy as S
from tests.test_dogstudy import _g


def _game(i, home, away, close, opened, season=2024, days=None):
    g = _g(i, home, away, 100, 90)
    if days is not None:
        g.start += timedelta(days=days - i)
    g.season, g.ml = season, dict(zip(("home", "away"), close))
    g.open_ml = dict(zip(("home", "away"), opened))
    return g


def test_gap_uses_only_closes_from_before_the_opener_went_up(monkeypatch):
    monkeypatch.setitem(S.MIN_GAMES, "nba", 1)
    even = (-110, -110)
    past = [_game(i, "A", "B", (-400, 320), even) for i in range(6)]
    late = _game(6, "A", "B", (-110, -110), even, days=7)
    base = S.gaps(past + [late], "nba")
    assert base[0] is None  # nobody has a game yet
    assert base[-1] > 0.3  # the closes say A is good, the opener says even: A opened cheap
    # Its own close, and a close from inside the lag, change nothing.
    own = _game(6, "A", "B", (-900, 600), even, days=7)
    assert S.gaps(past + [own], "nba")[-1] == base[-1]
    near = _game(7, "A", "B", (900, -1500), even, days=6)
    assert S.gaps(past + [near, late], "nba")[-1] == base[-1]


def test_no_gap_without_an_opener_or_in_a_new_season(monkeypatch):
    monkeypatch.setitem(S.MIN_GAMES, "nba", 1)
    past = [_game(i, "A", "B", (-400, 320), (-110, -110)) for i in range(4)]
    assert S.gaps(past + [_game(9, "A", "B", (-110, -110), (None, None))], "nba")[-1] is None
    assert S.gaps(past + [_game(9, "A", "B", (-110, -110), (-110, -110), season=2025)], "nba")[-1] is None


def test_cutoffs_come_from_tuning_seasons_only():
    games = [_game(i, "A", "B", (-110, -110), (-110, -110), season=2023 if i < 50 else 2024) for i in range(100)]
    lo, hi, top = S.cutoffs(games, [i / 100 if i < 50 else 99.0 for i in range(100)])
    assert -0.5 < lo < 0 < hi < top < 0.5
    assert S.cutoffs(games[:10], [0.1] * 10) is None
    assert S.spots(top, (lo, hi, top)) == [S.CHEAP, S.VERY_CHEAP] and S.spots(lo, (lo, hi, top)) == [S.DEAR]


def test_bets_pay_the_opening_price_and_nfl_is_left_out(monkeypatch):
    assert "nfl" not in S.SPORTS  # its openers are preseason lines: the test would look into the future
    games = [_game(0, "A", "B", (-150, 130), (110, -130))]
    monkeypatch.setattr(S, "gaps", lambda gs, sport: [0.5])
    monkeypatch.setattr(S, "cutoffs", lambda gs, x: (-0.1, 0.1, 0.9))
    recs, clv = {}, {}
    S.study(games, "nba", recs, {}, clv, n_random=2)
    key = ("nba", f"dog ML: {S.CHEAP}")
    assert recs[key]["blind"].units == 1.10  # A won at +110, the opener, not the -150 close
    assert clv[key]["blind"][0] > 0.1


def test_run_with_no_data_is_empty(tmp_path):
    assert S.run(tmp_path)["rows"] == []


def test_openers_copied_from_the_close_are_dropped(tmp_path):
    """Bug fixed Dec 29: MLB's 2019-21 openers are the closing prices copied, so its opener test tuned on closes."""
    folder = tmp_path / "mlb"
    folder.mkdir()
    cols = ["game_id", "season", "start", "home_team", "away_team", "home_score", "away_score", "location",
            "home_moneyline", "away_moneyline", "open_home_ml", "open_away_ml"]
    for season in (2021, 2023):
        with gzip.open(folder / f"{season}.csv.gz", "wt", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for i in range(60):
                w.writerow(dict(zip(cols, [f"{season}-{i}", season, f"{season}-06-01T00:00Z", "A", "B", 3, 1, "Home",
                                           -150, 130, -150 if season == 2021 else -140, 130 if season == 2021 else 120])))
    ex = espnhist.extras(folder)
    assert ex["2021-0"] == {"open_home_ml": None, "open_away_ml": None} and ex["2023-0"]["open_home_ml"] == -140
    games = {g.gid: g for g in linestudies.load(folder, "mlb")}
    assert games["2021-0"].open_ml == {"home": None, "away": None} and games["2021-0"].ml["home"] == -150
    assert games["2023-0"].open_ml == {"home": -140, "away": 120}


def test_a_few_unmoved_openers_are_real():
    rows = [(2024, (-150, 130), (-150, 130))] * 10 + [(2024, (-140, 120), (-150, 130))] * 90
    assert espnhist.copied_openers(rows) == set()
    assert espnhist.copied_openers([(2024, (-150, 130), (-150, 130))] * 49) == set()  # too few games to say


def test_usual_starter_tie_goes_to_the_latest_one_every_run():
    games = [_g(i, "A", "B", 3, 1) for i in range(7)]
    for g, name in zip(games, ("X", "Y", "X", "Y", "X", "Y", "X")):
        g.starter = {"home": name, "away": ""}
    linestudies.annotate(games)
    assert games[6].ctx["home"]["backup"] is True  # 3-3 tie: Y started last, so X is the change


def test_nfl_cards_never_say_bet_it_early_off_a_summer_price(tmp_path):
    import json

    t = [{"market": "moneyline dog", "spot": "s", "bets": 200, "open": {"roi": 0.3}, "close": {"roi": 0.1}}]
    (tmp_path / "spot_study.json").write_text(json.dumps({"nfl": {"timing": t}, "nba": {"timing": t}}))
    assert {k[0] for k in proven._timing(tmp_path)} == {"nba"}
