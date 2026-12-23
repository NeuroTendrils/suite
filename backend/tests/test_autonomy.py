"""Shared autonomy: goal selection from left/right evidence, and straight-line paths for the gate."""
import numpy as np

from suite_backend.live.autonomy import Goal, GoalSelector, plan_path, simulate

GOALS = [Goal(f"g{i}", (float(10 * i), 0.0)) for i in range(4)]


def test_perfect_decoder_picks_goal_by_binary_search():
    sel = GoalSelector(GOALS, accuracy=0.9)
    st = {}
    for label in ["right"] * 10:
        st = sel.update(label)
        if st["chosen"]:
            break
    assert st["chosen"].name == "g3"
    sel.reset()
    for label in ["right"] * 2 + ["left"] * 2:
        st = sel.update(label)
    assert st["chosen"].name == "g2"


def test_weak_decoder_refuses_to_start():
    sel = GoalSelector(GOALS, accuracy=0.52)
    st = sel.update("right")
    assert st["usable"] is False and st["chosen"] is None


def test_timeout_without_enough_evidence():
    sel = GoalSelector(GOALS, accuracy=0.6, max_commands=6)
    st = {}
    for label in ["left", "right"] * 3:
        st = sel.update(label)
    assert st.get("timeout") and st["chosen"] is None


def test_unknown_labels_are_ignored():
    sel = GoalSelector(GOALS, accuracy=0.8)
    st = sel.update("rest")
    assert st["used"] == 0


def test_plan_path_steps_are_small_and_end_at_goal():
    path = plan_path((0.0, 0.0), (23.0, -7.0), max_step_deg=5.0)
    assert path[-1] == (23.0, -7.0)
    prev = np.zeros(2)
    for wp in path:
        assert np.max(np.abs(np.array(wp) - prev)) <= 5.0 + 1e-9
        prev = np.array(wp)


def test_goal_selection_cuts_unintended_moves():
    r = simulate(0.7, n_goals=4, trials=600, max_commands=60, seed=1)
    assert r["select_unintended_moves"] < 0.25 * r["direct_unintended_moves"]
    assert r["select_correct"] > 0.85
    assert r["select_commands"] > r["direct_commands"]  # the price is time
