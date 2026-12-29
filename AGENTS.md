# AGENTS.md — Permanent instructions for StutterPulse

Read `PROJECT_MEMORY.md` and `README.md` at the start of every new session, before modifying code. Verify every statement against the current source tree; memory is a starting point, not proof.

## What StutterPulse is
StutterPulse is a Windows desktop tool for measuring frametimes, correlating stutter with CPU/GPU/disk/RAM/shader/streaming activity, and comparing one reversible change at a time with before/after measurements. Source version **5.1.0 beta**: an incomplete experimental beta, not a final release, with no guarantee of eliminating stutter. The workflow is read-only measurement -> evidence-based diagnosis -> user-approved reversible fixes.

## Universal goal
The goal is **universal anti-stutter diagnosis for Windows games**. Minecraft and Roblox are only real test cases. Never tune diagnosis, thresholds, scores, or fixes for a single game, engine, or anti-cheat. Universal logic must stay game-agnostic.

## Non-negotiable rules

### Safety and reversibility
- No DLL injection, no game-memory reading, no anti-cheat bypass, no hooks into games.
- No hidden system changes and no irreversible tweaks.
- Dry-run before applying a real fix; every applied fix must have a backup and a working rollback.
- Never suspend or modify the game process, anti-cheat processes, drivers, or hardware/fan services.
- Shader-cache cleanup is never routine maintenance: game/launcher closed, allowlisted paths, verified backup/quarantine, one cache at a time.

### Anti-cheat guard
- Incomplete process/folder scan, unavailable guard, or `UNKNOWN` state must **never** produce a verified `GREEN` and must **never** allow risky fixes.
- `core/fix_engine.py` must stay fail-closed when `core.anticheat_guard` cannot be imported or validated.
- `RED` blocks risky fixes; `verified_green` requires complete scans, known target, and no detections.
- Callers must not pass a partial process list (for example only the game executable) as if it were the full active-process snapshot; use `active_process_names=None` so the guard takes a real `psutil` snapshot or reports incompleteness.

### Evidence-based diagnosis
- Prioritize differential spike-time evidence (presence/lift during spikes vs baseline), not vague suspicion.
- An isolated single freeze is not distributed stutter; frame pacing is a symptom; constantly high RAM alone is not proof.
- Heuristic scores are not probabilities and do not establish causality (`confidence_is_probability=False`, `causal_claim=False`).
- Never repeat a measurement without changing one variable and explaining why.

### Honesty about verification
Always distinguish, explicitly: **implemented**, **tested locally/simulated**, **verified on real Windows**, **experimental**, and **missing**. Local or simulated tests never count as real Windows verification. Keep simulated sessions watermarked (`SIMULATO`) and excluded from real A/B history. Never invent functions, files, or test results.

### UI
Dark, modern, professional, simple for normal users, with personality — not generic AI output and not a guided wizard/step flow. Few clear buttons, icons where useful, running-game detection, and a language setting. Do not change UI/design as a side effect of backend work.

### Public repository (GitHub)
Public-facing content, `README.md`, file names, and launchers must be in English. Internal Italian documents (`CHANGELOG_V51.txt`, `HOW_TO_USE.txt`, `READ_ME_FIRST.txt`, `docs/*`, manifest description, packaging comments, hardcoded Italian UI strings) are known debt: flag them, do not silently translate them during unrelated tasks. No open-source license has been selected: all rights reserved until the author chooses one.

### Clean repository
No secrets, tokens, private keys, personal paths, logs, caches, `__pycache__`, crash reports, useless binaries, or old/duplicate launchers. Respect `.gitignore`. Keep temporary test output outside the repository.

### Maintenance obligations
- Run the relevant tests after every code change and report exact commands and results.
- Update `PARTS_MANIFEST.json` whenever a manifest-listed file is modified or a new repository file is added, recalculating SHA-256 hashes accurately and leaving unrelated hashes untouched.
- Update `PROJECT_MEMORY.md` at the end of every significant task (status, files, tests, next steps, open questions).
- **Memory is mandatory, never optional**: never ask whether to write to `PROJECT_MEMORY.md`. Record every significant action, observation, change and test result; when something is removed or invalidated, remove or correct it in memory too. Keep `AGENTS.md` in sync with standing rules.
- Give the user explanations and prompts in Italian; keep code, identifiers, file names, and public repository content in English.
