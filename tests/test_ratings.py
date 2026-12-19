from sportsedge import ratings as R


def _r(name, mins, pm):
    return {"name": name, "min": mins, "pm": pm}


def test_value_shrinks_small_samples():
    rat = R.Ratings()
    rat.add({"T": [_r("A", 10, 20)]})
    v, mpg = rat.value("A")
    assert mpg == 10 and 0 < v < 20 / 10  # +20 in 10 minutes is shrunk hard


def test_strength_scales_to_240_minutes_and_win_prob_is_symmetric():
    rat = R.Ratings()
    for _ in range(3):
        rat.add({"T": [_r(f"P{i}", 48, 10) for i in range(5)]})
    s = rat.strength([f"P{i}" for i in range(5)])
    assert s > 0
    assert abs(R.win_prob(3) + R.win_prob(-3) - 1) < 1e-9
    assert R.win_prob(0) == 0.5
