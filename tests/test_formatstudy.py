"""Tennis format and stage study (Dec 11): matches split by level (Slam / 1000 / small), best of 5 vs 3, round."""

import csv
import gzip

from sportsedge import formatstudy as S


def test_level_groups_series_and_skips_tour_finals():
    assert S.level("Grand Slam") == "Slam"
    assert S.level("Masters 1000") == "1000" and S.level("WTA1000") == "1000"
    assert S.level("ATP250") == "small" and S.level("Premier") == "small" and S.level("International") == "small"
    assert S.level("Masters Cup") is None and S.level("Tour Championships") is None and S.level("") is None


def test_spots_name_level_format_and_round():
    assert S.spots({"series": "Grand Slam", "bo": "5", "round": "1st Round"}) == ["Slam bo5 early", "Slam bo5 all rounds"]
    assert S.spots({"series": "Grand Slam", "bo": "3", "round": "Quarterfinals"}) == ["Slam bo3 late", "Slam bo3 all rounds"]
    assert S.spots({"series": "Masters Cup", "bo": "3", "round": "Round Robin"}) == []


def test_run_bets_both_sides_in_range_at_the_close_and_skips_retirements(tmp_path):
    p = tmp_path / "h.csv.gz"
    cols = ["tour", "season", "date", "tourney", "series", "surface", "round", "bo", "winner", "loser", "comment",
            "psw", "psl"]
    with gzip.open(p, "wt", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        base = dict(tour="atp", tourney="Open", series="Grand Slam", surface="Hard", round="1st Round", bo=5)
        # Tuning: the favorite wins at 1.7 (in range), the dog loses at 2.2.
        w.writerow(dict(base, season=2015, date="2015-01-20", winner="A", loser="B", comment="Completed", psw=1.7, psl=2.2))
        # Out of range on one side: a 1.2 favorite is not bet, its 5.0 dog is over +300.
        w.writerow(dict(base, season=2015, date="2015-01-21", winner="C", loser="D", comment="Completed", psw=1.2, psl=5.0))
        # A retirement is never bet; 2020 is left out; 2022 is blind.
        w.writerow(dict(base, season=2015, date="2015-01-22", winner="E", loser="F", comment="Retired", psw=2.2, psl=1.7))
        w.writerow(dict(base, season=2020, date="2020-01-22", winner="G", loser="H", comment="Completed", psw=2.2, psl=1.7))
        w.writerow(dict(base, season=2022, date="2022-01-22", winner="I", loser="J", comment="Completed", psw=2.2, psl=1.7))
    res = S.run(p, random_n=2)
    rows = {(r["sport"], r["variant"]): r for r in res["rows"]}
    fav, dog = rows[("atp", "fav: Slam bo5 early")], rows[("atp", "dog: Slam bo5 early")]
    assert fav["in_sample"]["bets"] == 1 and fav["in_sample"]["flat_roi"] > 0
    assert dog["in_sample"]["bets"] == 1 and dog["in_sample"]["flat_roi"] == -1.0
    assert dog["blind"]["bets"] == 1 and dog["blind"]["flat_roi"] > 0  # 2022 dog won at 2.2
    assert fav["blind"]["bets"] == 1 and fav["blind"]["flat_roi"] == -1.0
    assert all(r["verdict"] == "" for r in res["rows"])  # one bet never clears the 60-bet bar
