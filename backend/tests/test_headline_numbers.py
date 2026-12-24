"""The calibration-free table in docs/guides/CALIBRATION_FREE.md, recomputed from the committed per-person file.

Offline replay of PhysioNet EEGMMIDB (105 people, 3 channels), not live use. Regenerate the file with
suite_backend.sim.train_population (needs the dataset).
"""
import csv
from collections import defaultdict
from pathlib import Path

F = Path(__file__).resolve().parents[2] / "docs" / "results" / "neurotendrils_calibration_transfer_per_person.csv"


def _load():
    by = defaultdict(list)
    with open(F, newline="") as f:
        for r in csv.DictReader(f):
            by[r["k"]].append(r)
    return by


def _mean(rows, col):
    v = [float(r[col]) for r in rows]
    return sum(v) / len(v)


def test_zero_calibration_population_vs_full_own_decoder():
    by = _load()
    assert len(by["0"]) == 105
    assert round(100 * _mean(by["0"], "transfer"), 1) == 62.6
    assert round(100 * _mean(by["all"], "own_only"), 1) == 58.6


def test_table_rows():
    by = _load()
    expect = {"4": (53.7, 62.5, 78), "8": (55.8, 62.6, 76), "16": (57.3, 62.7, 69), "all": (58.6, 63.3, 52)}
    for k, (own, pop, better) in expect.items():
        rows = by[k]
        assert len(rows) == 105
        assert round(100 * _mean(rows, "own_only"), 1) == own
        assert round(100 * _mean(rows, "transfer"), 1) == pop
        assert sum(float(r["transfer"]) > float(r["own_only"]) for r in rows) == better
