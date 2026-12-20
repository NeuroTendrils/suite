## What this changes

## Why

## How it was tested
- [ ] Backend: `cd backend && pytest`
- [ ] Desktop: `cd apps/desktop && npx tsc --noEmit && npx vitest run`
- [ ] Robot core: `cd apps/desktop/src-tauri && cargo test`

## Safety checklist (robot or live EEG changes)
- [ ] Every motion still passes the Rust safety gate (armed, confidence, cooldown, limits, watchdog)
- [ ] Nothing new can move the arm without the operator enabling motion
- [ ] No participant data or identifiers added to logs, fixtures or screenshots
