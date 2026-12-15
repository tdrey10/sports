"""Tennis tiebreak and record luck study (Dec 15): luck comes only from a player's EARLIER matches."""

import csv
import gzip

from sportsedge import tiebreakstudy as S


def _row(**kw):
    base = dict(tour="wta", season=2015, w1=6, l1=4, w2=6, l2=4, w3="", l3="", wsets=2, lsets=0)
    base.update(kw)
    return base


def test_match_line_counts_tiebreaks_and_games_from_each_side():
    r = _row(w1=7, l1=6, w2=6, l2=7, w3=7, l3=6, wsets=2, lsets=1)
    win, loss = S.match_line(r, True), S.match_line(r, False)
    assert (win["tbw"], win["tbp"], win["gw"], win["gp"], win["won"]) == (2, 3, 20, 39, 1.0)
    assert (loss["tbw"], loss["tbp"], loss["gw"], loss["gp"], loss["won"]) == (1, 3, 19, 39, 0.0)
    plain = S.match_line(_row(), True)
    assert plain["tbp"] == 0 and plain["gw"] == 12 and plain["gp"] == 20


def test_state_needs_enough_matches_and_tiebreaks():
    from collections import deque

    h = deque([{"won": 1.0, "tbw": 1, "tbp": 1, "gw": 12, "gp": 20}] * (S.MIN_MATCHES - 1))
    assert S.state(h) is None
    h.append({"won": 0.0, "tbw": 0, "tbp": 0, "gw": 8, "gp": 20})
    st = S.state(h)
    assert st["tb"] == 1.0 and abs(st["win"] - 0.9) < 1e-9
    few = deque([{"won": 1.0, "tbw": 0, "tbp": 0, "gw": 12, "gp": 20}] * S.MIN_MATCHES)
    assert S.state(few)["tb"] is None  # under MIN_TB tiebreaks: no tiebreak read


def test_labels_and_spots():
    line, cuts = (0.0, 1.0), (-0.05, 0.05)  # expected win% = game share
    lucky = {"win": 0.8, "gs": 0.55, "tb": 0.8}
    unlucky = {"win": 0.4, "gs": 0.55, "tb": 0.2}
    assert S.labels(lucky, line, cuts) == {"tiebreak": "lucky", "record": "lucky"}
    assert S.labels(unlucky, line, cuts) == {"tiebreak": "unlucky", "record": "unlucky"}
    assert S.labels(None, line, cuts) == {}
    got = S.spots(S.labels(unlucky, line, cuts), S.labels(lucky, line, cuts))
    assert "own tiebreak unlucky" in got and "opponent record lucky" in got and S.SPOTS[-1] in got
    assert S.SPOTS[-1] not in S.spots(S.labels(lucky, line, cuts), S.labels(unlucky, line, cuts))


def test_fit_line_recovers_a_straight_line():
    a, b = S.fit_line([(0.4, 0.1), (0.5, 0.4), (0.6, 0.7)])
    assert abs(a + 1.1) < 1e-9 and abs(b - 3.0) < 1e-9


def test_run_uses_only_earlier_matches(tmp_path):
    p = tmp_path / "h.csv.gz"
    cols = ["tour", "season", "date", "tourney", "surface", "round", "bo", "winner", "loser", "comment",
            "psw", "psl", "w1", "l1", "w2", "l2", "w3", "l3", "wsets", "lsets"]
    tb = dict(w1=7, l1=6, w2=7, l2=6, w3="", l3="", wsets=2, lsets=0)
    with gzip.open(p, "wt", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        # A wins S.MIN_MATCHES tiebreak-heavy matches, then is a dog against B and loses.
        for i in range(S.MIN_MATCHES):
            w.writerow(dict(tour="wta", season=2015, date=f"2015-03-{i + 1:02d}", tourney=f"T{i}", surface="Hard",
                            round="1st Round", bo=3, winner="A", loser=f"X{i}", comment="Completed",
                            psw=1.9, psl=1.9, **tb))
        w.writerow(dict(tour="wta", season=2015, date="2015-04-01", tourney="Last", surface="Hard",
                        round="1st Round", bo=3, winner="B", loser="A", comment="Completed",
                        psw=1.7, psl=2.3, **tb))
    res = S.run(p, random_n=2)
    rows = {(r["sport"], r["variant"]): r for r in res["rows"]}
    lucky_dog = rows[("wta", "dog: own tiebreak lucky")]["in_sample"]
    assert lucky_dog["bets"] == 1 and lucky_dog["flat_roi"] == -1.0  # only A's final match: earlier ones had no history
    assert rows[("wta", "fav: opponent tiebreak lucky")]["in_sample"]["bets"] == 1
