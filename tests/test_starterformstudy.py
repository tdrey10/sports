from dataclasses import replace

from sportsedge import starterformstudy as S
from tests.test_dogstudy import _g


def _s(i, home, away, hs, as_, sp_home, sp_away, season=2022):
    return replace(_g(i, home, away, hs, as_), sport="mlb", season=season, starter={"home": sp_home, "away": sp_away})


def test_form_uses_only_earlier_starts_and_resets_each_season():
    games = [_s(0, "A", "B", 1, 2, "Ace", "X"), _s(1, "B", "A", 9, 4, "Y", "Ace"),
             _s(2, "A", "B", 0, 6, "Ace", "Z"), _s(3, "A", "B", 0, 99, "Ace", "W"),
             _s(4, "A", "B", 0, 0, "Ace", "V", season=2023)]
    f = S._forms(games)
    assert f["2"]["home"] is None  # only two earlier starts
    # Ace's team allowed 2, 9, 6 in his three earlier starts; game 3's own 99 never leaks in
    assert f["3"]["home"] == (2 + 9 + 6) / 3
    assert f["4"]["home"] is None  # new season, fresh run
    assert f["3"]["away"] is None  # W never started before


def test_tags_and_spots_name_the_bet_side():
    cut = (3.0, 6.0)
    assert S.tag_of(2.0, cut) == "hot" and S.tag_of(7.0, cut) == "cold" and S.tag_of(4.0, cut) is None
    assert S.tag_of(None, cut) is None and S.tag_of(2.0, None) is None
    g = _g(0, "A", "B", 3, 1)  # home -150 wins, away +130 loses, total 200 -> under wins
    spots, every = S.spots_for(g, {"home": "hot", "away": "cold"})
    assert ("lock-price fav ML: side WITH a hot starter", -150, 1.0) in spots
    assert ("lock-price fav ML: hot starter vs a cold one", -150, 1.0) in spots
    assert ("dog ML: side WITH a cold starter", 130, 0.0) in spots
    assert ("dog ML: side AGAINST a hot starter", 130, 0.0) in spots
    assert any(v.startswith("under: one hot, one cold") for v, _, _ in spots)
    assert len(every) == 4  # two sides plus over and under, all in the luck pool


def test_cutoffs_come_from_tuning_seasons_only():
    games = [_s(i, "A", "B", 0, i % 10, "Ace", "X", season=2019) for i in range(80)]
    games += [_s(100 + i, "A", "B", 0, 50, "Ace", "X", season=2024) for i in range(80)]
    cut = S.cutoffs(games, S._forms(games))
    assert cut is not None and cut[1] < 50  # blind seasons' huge numbers don't move the cut-offs
