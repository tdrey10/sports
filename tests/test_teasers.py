from datetime import datetime, timedelta, timezone

from sportsedge import nflhist, teasers
from sportsedge.ledger import Ledger
from sportsedge.models.ratings import GameResult

NOW = datetime(2026, 10, 11, 12, tzinfo=timezone.utc)
STUDY = {"teasers": {"wong_dog": {"proven": True, "in_sample": {"rate": 0.764, "legs": 292},
                                   "blind": {"rate": 0.772, "legs": 381}},
                     "wong_dog_low_total": {"proven": True, "in_sample": {"rate": 0.768, "legs": 254},
                                            "blind": {"rate": 0.790, "legs": 329, "se": 0.0225}}}}


def _leg(i, side="away", point=2.5, low=True, cover=0.8, kind="wong_dog", rate=0.764, proven=True):
    t = NOW + timedelta(hours=5)
    return {"event_id": f"e{i}", "team": f"T{i}", "side": side, "home": f"H{i}", "away": f"A{i}",
            "commence_time": t.isoformat(), "point": point, "teased": point + 6, "total": 44.5,
            "low_total": low, "model_cover": cover, "status": "pending", "final": None,
            "kind": kind, "rate": rate, "proven": proven}


def test_teaser_legs_study_finds_small_dogs_and_flags_proven():
    def g(season, spread, margin, total=44.0):
        return nflhist.Game(season, 3, None, "Sunday", "H", "A", 20 + margin, 20, False, 7, 7, None, None,
                            spread, None, None, total, None, None, "", "")

    games = [g(2010, -2.0, -5) for _ in range(80)] + [g(2020, -2.0, -5) for _ in range(80)]  # home dog +2 loses by 5: covers +8
    res = nflhist.teaser_legs(games, 2018)
    assert res["wong_dog"]["blind"]["rate"] == 1.0 and res["wong_dog"]["proven"]
    assert "wong_dog_low_total" in res
    assert nflhist.teaser_kind(2.5, 44) == ["wong_dog", "wong_dog_low_total"] and nflhist.teaser_kind(3.0, 44) == ["dog_3_7", "dog_3_7_low_total"]
    assert nflhist.teaser_kind(0.0, 44) == []


def test_builds_one_2_and_3_team_a_day_without_reusing_legs(monkeypatch):
    legs = [_leg(i) for i in range(4)]
    monkeypatch.setattr(teasers, "candidate_legs", lambda scans, now, rates=None: [dict(x) for x in legs])
    made = teasers.build([], [], STUDY, NOW, "2026-10-11")
    assert [t.size for t in made] == [2, 3] and made[0].units == 1.0 and made[1].units == 0.5
    assert teasers.build([], made, STUDY, NOW, "2026-10-11") == []  # once a day
    later = teasers.build([], made, STUDY, NOW, "2026-10-12")
    assert later == []  # every leg is already in an open teaser
    assert teasers.build([], [], None, NOW, "2026-10-11") == []  # no study: no teaser
    unproven = {"teasers": {"wong_dog": {"proven": False, "in_sample": {"rate": 0.75}, "blind": {"rate": 0.75}}}}
    assert all(t.units == 0 for t in teasers.build([], [], unproven, NOW, "2026-10-11"))


def test_grading_leg_by_leg_with_a_push_dropping_out(tmp_path):
    t = teasers.Teaser("x", "2026-10-11", 3, 160.0, 0.5, [_leg(0), _leg(1), _leg(2)], NOW.isoformat(), 0.77, True)
    start = NOW + timedelta(hours=5)
    games = [GameResult("g0", start, "H0", "A0", 24, 20, state="post"),   # A0 +8.5 covers (lost by 4)
             GameResult("g1", start, "H1", "A1", 28, 20, state="post"),   # A1 +8.5 covers (lost by 8)
             GameResult("g2", start, "H2", "A2", 27, 20, state="post")]   # A2 +8.5 covers (lost by 7)
    assert teasers.grade([t], lambda sport, s, e: games, start + timedelta(hours=4)) == 1
    assert t.status == "won" and abs(t.profit - 0.5 * 1.6) < 1e-9
    lose = teasers.Teaser("y", "2026-10-11", 2, -120.0, 1.0, [_leg(0, point=1.5), _leg(1, point=1.5)], NOW.isoformat())
    games2 = [GameResult("g0", start, "H0", "A0", 30, 20, state="post"), GameResult("g1", start, "H1", "A1", 27, 20, state="post")]
    teasers.grade([lose], lambda sport, s, e: games2, start + timedelta(hours=4))
    assert lose.status == "lost" and lose.legs[0]["status"] == "lost" and lose.legs[1]["status"] == "won"
    push = teasers.Teaser("z", "2026-10-11", 2, -120.0, 1.0, [_leg(0, point=2.0), _leg(1, point=1.5)], NOW.isoformat())
    games3 = [GameResult("g0", start, "H0", "A0", 28, 20, state="post"),  # A0 +8 vs lost by 8: push, leg drops out
              GameResult("g1", start, "H1", "A1", 20, 20, state="post")]  # A1 +7.5: covers
    teasers.grade([push], lambda sport, s, e: games3, start + timedelta(hours=4))
    assert push.legs[0]["status"] == "push" and push.status == "push" and push.profit == 0.0  # one leg left: no action
    L = Ledger()
    L.teasers = [t, lose, push]
    L.save(tmp_path / "l.json")
    assert {x.id: x.status for x in Ledger.load(tmp_path / "l.json").teasers} == {"x": "won", "y": "lost", "z": "push"}
    assert teasers.record([t, lose, push]) == {"2": {"won": 0, "lost": 1, "units": -1.0}, "3": {"won": 1, "lost": 0, "units": 0.8},
                                               "6": {"won": 0, "lost": 0, "units": 0}}


def test_six_team_at_550_only_when_the_legs_records_beat_the_price(monkeypatch):
    dogs = [_leg(i) for i in range(4)]  # 76.4% each
    others = [_leg(10 + i, point=4.0, kind="dog_3_7", rate=0.691, proven=False) for i in range(4)]
    monkeypatch.setattr(teasers, "candidate_legs", lambda scans, now, rates=None: [dict(x) for x in dogs + others])
    made = {t.size: t for t in teasers.build([], [], STUDY, NOW, "2026-10-11")}
    six = made[6]
    assert six.odds == 550.0 and six.units == 0  # filled with unproven legs: no units
    assert abs(six.hit - 0.764 ** 4 * 0.691 ** 2) < 1e-4 and six.hit * 6.5 > 1
    assert sum(leg["kind"] == "wong_dog" for leg in six.legs) == 4  # the proven dogs lead
    two_dogs = dogs[:2] + others
    monkeypatch.setattr(teasers, "candidate_legs", lambda scans, now, rates=None: [dict(x) for x in two_dogs])
    assert 6 not in {t.size for t in teasers.build([], [], STUDY, NOW, "2026-10-12")}  # 0.764^2 0.691^4 x 6.5 < 1
    six_dogs = [_leg(20 + i) for i in range(6)]
    monkeypatch.setattr(teasers, "candidate_legs", lambda scans, now, rates=None: [dict(x) for x in six_dogs])
    big = {t.size: t for t in teasers.build([], [], STUDY, NOW, "2026-10-13")}[6]
    assert big.units == 0.25 and big.proven


def test_only_low_total_dogs_that_beat_luck_carry_units(monkeypatch):
    """Owner, Nov 1: Wong dogs in any game could be luck (1.5 SE); in a 49-or-less game they beat it."""
    monkeypatch.setattr(teasers, "candidate_legs", lambda scans, now, rates=None: [_leg(1, low=False), _leg(2, low=False)])
    [two] = teasers.build([], [], STUDY, NOW, "2026-10-14")
    assert two.units == 0.0
    monkeypatch.setattr(teasers, "candidate_legs", lambda scans, now, rates=None: [_leg(3), _leg(4)])
    [two] = teasers.build([], [], STUDY, NOW, "2026-10-15")
    assert two.units == 1.0
    weak = {"teasers": {**STUDY["teasers"], "wong_dog_low_total": {"proven": True, "blind": {"rate": 0.76, "se": 0.0225}}}}
    [two] = teasers.build([], [], weak, NOW, "2026-10-16")
    assert two.units == 0.0


def test_a_teaser_lost_early_still_grades_its_later_legs():
    # Bug fix, Nov 30: the first leg lost on Sunday afternoon, the teaser settled as lost, and the night
    # game's leg sat at "pending"/"live" on the site for good.
    early, late = NOW + timedelta(hours=5), NOW + timedelta(hours=12)
    legs = [_leg(0, point=1.5), dict(_leg(1, point=1.5), commence_time=late.isoformat())]
    t = teasers.Teaser("w", "2026-10-11", 2, -120.0, 1.0, legs, NOW.isoformat())
    first = [GameResult("g0", early, "H0", "A0", 30, 20, state="post"),   # A0 +7.5 lost by 10: leg lost
             GameResult("g1", late, "H1", "A1", 0, 0, state="pre")]
    assert teasers.grade([t], lambda sport, s, e: first, early + timedelta(hours=4)) == 1
    assert t.status == "lost" and t.profit == -1.0 and t.legs[1]["status"] == "pending"
    graded_at = t.graded_at
    later = [first[0], GameResult("g1", late, "H1", "A1", 27, 24, state="post")]  # A1 +7.5 lost by 3: covers
    assert teasers.grade([t], lambda sport, s, e: later, late + timedelta(hours=4)) == 0  # nothing newly settled
    assert t.legs[1]["status"] == "won" and t.legs[1]["final"] == "A1 24 @ H1 27"
    assert t.status == "lost" and t.profit == -1.0 and t.graded_at == graded_at  # the teaser itself never changes
