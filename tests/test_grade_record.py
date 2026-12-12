from types import SimpleNamespace as NS

from sportsedge.site import _grade_record


def test_grade_record_counts_whole_ledger():
    es = [
        NS(grade="A+", settled=True, status="won", units=1.0, profit=0.91),
        NS(grade="A+", settled=True, status="lost", units=1.0, profit=-1.0),
        NS(grade="A+", settled=True, status="void", units=1.0, profit=0.0),
        NS(grade="A+", settled=False, status="pending", units=1.0, profit=None),
        NS(grade="C", settled=True, status="won", units=0.0, profit=1.1),
        NS(grade=None, settled=True, status="won", units=1.0, profit=1.0),
    ]
    rec = _grade_record(NS(entries={i: e for i, e in enumerate(es)}))
    assert rec["A+"] == {"won": 1, "lost": 1, "units": -0.09}
    assert rec["C"] == {"won": 1, "lost": 0, "units": 0.0}  # no-money picks never count units
    assert set(rec) == {"A+", "C"}
