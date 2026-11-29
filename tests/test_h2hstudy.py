from sportsedge import h2hstudy as H
from tests.test_dogstudy import _g


def test_tags_use_only_earlier_meetings_across_venues():
    # A beats B three times (home and away), then the 4th meeting is tagged; its own result never leaks in.
    games = [_g(0, "A", "B", 3, 1), _g(1, "B", "A", 1, 3), _g(2, "A", "B", 3, 1), _g(3, "B", "A", 9, 0)]
    tags = H.h2h_tags(games)
    assert tags["2"][(3, 3)] == {}  # only two earlier meetings
    t = tags["3"][(3, 3)]
    assert t == {"home": "owned", "away": "owns"}  # B is home in game 3, A owns it
    assert tags["3"][(5, 4)] == {}  # not five meetings yet


def test_other_matchups_do_not_count():
    games = [_g(0, "A", "C", 3, 1), _g(1, "A", "C", 3, 1), _g(2, "A", "C", 3, 1), _g(3, "A", "B", 3, 1)]
    assert H.h2h_tags(games)["3"][(3, 3)] == {}


def test_spots_tag_the_bet_side():
    games = [_g(i, "A", "B", 3, 1) for i in range(4)]
    tags = H.h2h_tags(games)["3"]
    spots, every = H.spots_for(games[3], tags)
    # home -150 is a lock-price favorite, away +130 a dog: both tagged, both in the control pool
    assert ("lock-price fav ML: owns the matchup (3+ of last 3)", -150, 1.0) in spots
    assert ("dog ML: owned the matchup (3+ of last 3)", 130, 0.0) in spots
    assert len(every) == 2
