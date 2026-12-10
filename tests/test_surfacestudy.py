"""Tennis surface switch / specialist study (Dec 9): state comes from each player's earlier matches only."""

import csv
import gzip
from datetime import date

from sportsedge import surfacestudy as S


def test_switch_only_on_first_match_of_a_new_tournament_within_the_window():
    h = S.History()
    clay = ("2024-04-01", "Clay Open")
    h.add("atp", "A", clay, "Clay", date(2024, 4, 1), True)
    grass = ("2024-04-20", "Grass Open")
    assert h.state("atp", "A", grass, "Grass", date(2024, 4, 20))["switch"] == "switched"
    assert h.state("atp", "A", ("2024-04-20", "Clay Two"), "Clay", date(2024, 4, 20))["switch"] == "settled"
    h.add("atp", "A", grass, "Grass", date(2024, 4, 20), True)
    assert h.state("atp", "A", grass, "Grass", date(2024, 4, 20))["switch"] is None  # 2nd match there
    assert h.state("atp", "A", ("2024-07-01", "Late"), "Hard", date(2024, 7, 1))["switch"] is None  # a break
    assert h.state("atp", "Nobody", grass, "Grass", date(2024, 4, 20))["switch"] is None


def test_specialist_gap_needs_enough_matches_and_uses_earlier_results():
    h = S.History()
    for i in range(S.MIN_ALL):
        surf = "Clay" if i < S.MIN_SURF else "Hard"
        h.add("wta", "B", (str(i), "t"), surf, date(2020, 1, 1), surf == "Clay")  # wins every clay match
    st = h.state("wta", "B", ("x", "y"), "Clay", date(2020, 1, 2))
    assert abs(st["gap"] - 0.5) < 1e-9  # 100% on clay vs 50% overall
    assert h.state("wta", "C", ("x", "y"), "Clay", date(2020, 1, 2))["gap"] is None


def test_spots_name_both_sides():
    own = {"switch": "switched", "gap": 0.2}
    opp = {"switch": "settled", "gap": -0.15}
    assert S.spots(own, opp) == [S.SPOTS[0], S.SPOTS[2], S.SPOTS[5]]
    assert S.spots(opp, own) == [S.SPOTS[1], S.SPOTS[3], S.SPOTS[4]]
    assert S.spots({"switch": None, "gap": None}, {"switch": None, "gap": 0.05}) == []


def test_run_tiny_file_counts_bets_without_peeking(tmp_path):
    p = tmp_path / "h.csv.gz"
    cols = ["tour", "season", "date", "tourney", "surface", "round", "winner", "loser", "comment", "psw", "psl"]
    with gzip.open(p, "wt", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerow(dict(tour="atp", season=2015, date="2015-05-01", tourney="Clay", surface="Clay",
                        round="1st Round", winner="A", loser="B", comment="Completed", psw=1.8, psl=2.1))
        w.writerow(dict(tour="atp", season=2015, date="2015-05-20", tourney="Grass", surface="Grass",
                        round="1st Round", winner="A", loser="C", comment="Completed", psw=2.5, psl=1.6))
    res = S.run(p, random_n=3)
    rows = {(r["sport"], r["variant"]): r for r in res["rows"]}
    # A switched clay -> grass; C has no recent tournament, so "settled" is unknown and no switch spot fires
    assert not any("switched" in v for _, v in rows)
    assert res["control"]["spots"] <= 3


def test_later_rounds_of_the_same_tournament_are_not_a_new_tournament():
    """Bug fixed 2026-12-10: the archive's date is the MATCH date, so keying a tournament on
    (date, name) made every round look like a new tournament and counted it as 'settled'."""
    r1 = dict(tourney="Grass Open", season="2024", date="2024-06-10")
    r2 = dict(tourney="Grass Open", season="2024", date="2024-06-12")
    assert S.event_key(r1) == S.event_key(r2)
    assert S.event_key(r1) != S.event_key(dict(r1, season="2025"))
    h = S.History()
    h.add("atp", "A", ("Clay Open", "2024"), "Clay", date(2024, 6, 1), True)
    assert h.state("atp", "A", S.event_key(r1), "Grass", date(2024, 6, 10))["switch"] == "switched"
    h.add("atp", "A", S.event_key(r1), "Grass", date(2024, 6, 10), True)
    assert h.state("atp", "A", S.event_key(r2), "Grass", date(2024, 6, 12))["switch"] is None  # 2nd round
