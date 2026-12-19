# Contributing

Thanks for helping. NeuroTendrils is student-led, and chapter members are welcome.

1. Fork the repo, branch from `main`, and keep each PR focused on one change.
2. Run the checks before you push:
   - backend: `cd backend && pip install -e ".[dev,live]" && pytest -q`
   - desktop: `cd apps/desktop && npm ci && npx tsc --noEmit && npx vitest run`
   - robot: `cd apps/desktop/src-tauri && cargo test`
3. **Safety changes** (anything under `src-tauri/src/robot/`) need a test showing that the gate still refuses unsafe input.
4. Use conventional commit messages, such as `feat(bci-lab): ...` or `fix(robot): ...`.
5. Never commit EEG recordings of real people unless they gave written consent for public release.
6. Pick something from [ROADMAP.md](ROADMAP.md) or an issue labelled `good first issue`.
