/** Calibration script: alternate classes so drift does not line up with one label. */
export function calibrationPlan(classes: string[], reps: number): string[] {
  const out: string[] = [];
  for (let i = 0; i < reps; i++) for (const c of i % 2 ? [...classes].reverse() : classes) out.push(c);
  return out;
}
