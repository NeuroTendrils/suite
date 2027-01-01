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


def test_dec30_decision_window_numbers():
    """CALIBRATION_FREE.md, Dec 30 retrain: 3 s window 62.1% vs 2 s window 65.1%, 109 people, Wilcoxon p < 0.01."""
    from scipy.stats import wilcoxon
    W = F.parent / "neurotendrils_decision_window_per_person.csv"
    with open(W, newline="") as f:
        rows = list(csv.DictReader(f))
    old = [float(r["acc_3s_window_dec26_model"]) for r in rows]
    new = [float(r["acc_2s_window_dec30_model"]) for r in rows]
    assert len(rows) == 109
    assert round(100 * sum(old) / len(old), 1) == 62.1
    assert round(100 * sum(new) / len(new), 1) == 65.1
    assert sum(n > o for n, o in zip(new, old)) == 50 and sum(n < o for n, o in zip(new, old)) == 29
    assert sum(n > 0.6 for n in new) == 60 and sum(o > 0.6 for o in old) == 49
    assert wilcoxon(new, old).pvalue < 0.01


def test_dec31_seven_channel_numbers():
    """CALIBRATION_FREE.md: the 7-channel model (C5 to C6) 67.3% vs 65.1% for C3/Cz/C4, same 109 people, p < 0.05."""
    from scipy.stats import wilcoxon
    W = F.parent / "neurotendrils_decision_window_per_person.csv"
    with open(W, newline="") as f:
        rows = list(csv.DictReader(f))
    three = [float(r["acc_2s_window_dec30_model"]) for r in rows]
    seven = [float(r["acc_7ch_2s_window_dec31_model"]) for r in rows]
    assert round(100 * sum(seven) / len(seven), 1) == 67.3
    assert sum(s > t for s, t in zip(seven, three)) == 44 and sum(s < t for s, t in zip(seven, three)) == 25
    assert sum(s > 0.6 for s in seven) == 60
    assert wilcoxon(seven, three).pvalue < 0.05
