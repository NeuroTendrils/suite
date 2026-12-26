import { test } from "node:test";
import assert from "node:assert/strict";
import { calibrationPlan } from "../src/lib/calibration.ts";

test("calibration alternates class order and balances classes", () => {
  const plan = calibrationPlan(["left_hand", "right_hand"], 4);
  assert.deepEqual(plan, ["left_hand", "right_hand", "right_hand", "left_hand", "left_hand", "right_hand", "right_hand", "left_hand"]);
  assert.equal(plan.filter((c) => c === "left_hand").length, 4);
});
