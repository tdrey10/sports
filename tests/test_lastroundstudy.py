"""Tennis last-round hangover study (Dec 10): spots come from the player's previous match in THIS tournament."""

import csv
import gzip

from sportsedge import lastroundstudy as S


def _row(**kw):
    base = dict(tour="wta", season=2015, tourney="Open", surface="Hard", bo=3, comment="Completed",
                psw=1.8, psl=2.1, w1=6, l1=4, w2=6, l2=4, wsets=2, lsets=0)
    base.update(kw)
    return base


def test_match_info_reads_sets_games_upsets_and_retirements():
    long3 = S.match_info(_row(w1=7, l1=6, w2=6, l2=7, w3=7, l3=6, wsets=2, lsets=1))
    assert long3["distance"] and long3["long"] and not long3["straight"] and long3["completed"]
    quick = S.match_info(_row())
    assert quick["straight"] and not quick["distance"] and not quick["long"] and not quick["upset"]
    assert S.match_info(_row(psw=3.2))["upset"]
    ret = S.match_info(_row(comment="Retired", wsets=1, lsets=0))
    assert ret["free"] and not ret["completed"] and not ret["distance"]
    five = S.match_info(_row(bo=5, wsets=3, lsets=2, w3=6, l3=4, w4=4, l4=6, w5=6, l5=4))
    assert five["distance"] and five["long"]  # 50 games: over the best-of-5 bar of 48
    three = S.match_info(_row(bo=5, wsets=3, lsets=0, w3=6, l3=4))
    assert three["straight"] and not three["long"]  # 30 games is long in best of 3, not in best of 5


def test_spots_need_both_previous_matches():
    tired = S.match_info(_row(w1=7, l1=6, w2=6, l2=7, w3=7, l3=6, wsets=2, lsets=1))
    fresh = S.match_info(_row())
    assert S.spots(tired, None) == [] and S.spots(None, fresh) == []
    assert S.spots(tired, fresh) == [S.SPOTS[0], S.SPOTS[2]]
    assert S.spots(fresh, tired) == [S.SPOTS[1], S.SPOTS[3]]


def test_run_uses_only_the_previous_round_of_the_same_tournament(tmp_path):
    p = tmp_path / "h.csv.gz"
    cols = ["tour", "season", "date", "tourney", "surface", "round", "bo", "winner", "loser", "comment",
            "psw", "psl", "w1", "l1", "w2", "l2", "w3", "l3", "wsets", "lsets"]
    long = dict(w1=7, l1=6, w2=6, l2=7, w3=7, l3=6, wsets=2, lsets=1)
    short = dict(w1=6, l1=1, w2=6, l2=1, w3="", l3="", wsets=2, lsets=0)
    with gzip.open(p, "wt", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        # A and B win round 1 on different days of the same event; A's match is long, B's short.
        w.writerow(dict(tour="wta", season=2015, date="2015-05-01", tourney="Open", surface="Hard",
                        round="1st Round", bo=3, winner="A", loser="X", comment="Completed", psw=1.8, psl=2.1, **long))
        w.writerow(dict(tour="wta", season=2015, date="2015-05-02", tourney="Open", surface="Hard",
                        round="1st Round", bo=3, winner="B", loser="Y", comment="Completed", psw=1.8, psl=2.1, **short))
        w.writerow(dict(tour="wta", season=2015, date="2015-05-03", tourney="Open", surface="Hard",
                        round="2nd Round", bo=3, winner="B", loser="A", comment="Completed", psw=1.7, psl=2.3, **short))
        # A new tournament: nobody carries a previous match in.
        w.writerow(dict(tour="wta", season=2015, date="2015-05-10", tourney="Next", surface="Hard",
                        round="1st Round", bo=3, winner="B", loser="Z", comment="Completed", psw=1.7, psl=2.3, **short))
    res = S.run(p, random_n=2)
    rows = {(r["sport"], r["variant"]): r for r in res["rows"]}
    won = rows[("wta", "fav: " + S.SPOTS[1])]["in_sample"]  # B, fav, vs A who went the distance
    assert won["bets"] == 1 and won["flat_roi"] > 0
    lost = rows[("wta", "dog: " + S.SPOTS[0])]["in_sample"]  # A, dog, went the distance vs B in straight sets
    assert lost["bets"] == 1 and lost["flat_roi"] == -1.0
    assert sum(r["in_sample"]["bets"] for k, r in rows.items() if k[0] == "wta") == 8  # 2nd round only: A 2 spots, B 2 spots, x2 price bands
