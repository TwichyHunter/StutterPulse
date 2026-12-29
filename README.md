# StutterPulse v5.1.0 Beta 2

## Experimental Incomplete Beta

**This is an incomplete experimental beta.** It is not a final release, it is not guaranteed to be stable, and it does not promise to eliminate stutter. It may contain bugs, incorrect diagnoses, features not yet verified on real hardware/games, and changes that temporarily make performance worse. Use it only if you know what you are doing, keep backups, and prefer dry-run/rollback whenever available.

> **Warning:** Do not use as a final solution. This project is under active development and experimentation. No guarantee of eliminating stutter.

## About StutterPulse

StutterPulse is an **Italian-developed Windows project** for:

- **Frametime measurement** — capturing and analyzing frame timing data
- **Stutter diagnosis** — correlating stutter with CPU/GPU/disk/RAM/shader/streaming activity
- **Reversible A/B comparisons** — comparing one change at a time with before/after measurements

The workflow is: **read-only measurement** → **evidence-based diagnosis** → **user-approved reversible fixes**.

### PresentMon Integration

- PresentMon integration is **included** in this repository.
- PresentMon/SCSKiller are **optional external tools** and are **not included** in this repository.
- Real PresentMon/ETW capture may require administrative privileges (`3_START_APP_ADMIN.bat`).

### Anti-Cheat Guard

- Anti-cheat guard is **hardened and fail-closed**: no DLL injection, no game memory reading, no anti-cheat bypass.
- This does **not** mean the tool is approved or safe with every anti-cheat. Always check the rules of the game.
- Incomplete process/folder scan, unavailable guard, or `UNKNOWN` state must **never** produce a verified `GREEN` and must **never** allow risky fixes.

### Timeline Correlation Fix

- Fixed `diagnose_session` `NameError` root cause: `limitations.append()` inside `try` block but variable defined after it; moved definition before try/except.
- All 175 tests pass (0 failures, 0 errors, 4 skipped) — stable baseline confirmed.

### Module Status Reporting

- Improved UI/probe status: dark, modern, professional, fail-closed.
- Shows honest status: `blocked`/`unsupported` when native helpers not verified; no false `GREEN`.
- `_collect_module_probe()` reports `native_helper: found: False, detail: "Binario helper non incluso"` when build not available.
- Shader backend gate: `gate: "closed"`, `capabilities: {"limitations": ["Motore shader non disponibile"]}`.

### Native ETW/Shader Helpers

- Native Windows ETW and shader helper **source code is available in the repository** (`native/` directory).
- Helpers are **built through the GitHub Actions Windows workflow** (`.github/workflows/windows-native.yml`).
- Native helpers **remain blocked/unsupported** until binaries are downloaded, SHA-256 hashes are verified and pinned consciously.
- No signed EXE is included in this repository.
- On this system, MSVC `cl` and CMake are not available; native helpers cannot be compiled locally.

### How to Run on Windows

1. Download this repository as a **ZIP from GitHub** and extract it to a normal folder, for example `C:\StutterPulse\`.
2. Run `0_DOWNLOAD_EVERYTHING.bat` to prepare Python/isolated environment and download the official verified PresentMon.
3. Start `StutterPulse.bat`.
4. Real PresentMon/ETW capture may require `3_START_APP_ADMIN.bat` (run as administrator if prompted).

### How to Run GitHub Actions Workflow and Download Artifact

1. Push to `main`/`release` or use **Actions > Run workflow** manually.
2. Job `build-native-helpers` runs on `windows-latest`, configures CMake + MSVC, compiles `StutterPulseNativeHelper.exe` and `StutterPulseShaderHelper.exe` in Release.
3. After the workflow finishes, go to **Actions > Artifacts**.
4. Download the artifact `windows-native-helpers-<run_number>` — it contains the EXE files and `hashes.txt`.
5. **Verify SHA-256 manually** (e.g., `CertUtil -hashfile StutterPulseNativeHelper.exe SHA256` or Python `hashlib`).
6. Only after manual verification, pin the hashes in the release configuration to enable helpers in UI.
7. Until hash verification, UI shows `blocked`/`unsupported` for helper and shader modules (no false `GREEN`).

### Safety / Privacy Notes

- Diagnostics and logs stay **local**.
- Always review reports and debug bundles before sharing: they may contain game/process names and PC specifications.
- Debug bundles may contain process names/paths — review before sharing.
- No secrets, tokens, personal keys, or personal paths are included in this repository.
- Keep `data/` and `logs/` outside the repository (they are gitignored: captured sessions, real Windows capture evidence).
- `.gitignore` excludes: `data/`, `logs/`, `__pycache__/`, `*.pyc`, `*.tmp`, `reports/`, `debug_bundles/`, `.venv/`, `venv/`, `build/`, `dist/`, `*.spec.bak`, `*.log`, `*.zip`, `*.exe`, `*.dll`, `*.pdb`, `tools/PresentMon*.exe`, `.env`, `*.pem`, `*.key`, `PROJECT_MEMORY.md`.

### License

No open-source license has been selected for this repository yet. Until a license is added, **all rights are reserved** by the author. Third-party component licenses are listed in `THIRD_PARTY_NOTICES.txt`.

### Reporting Bugs

Useful reports include: game, GPU/CPU/RAM, Windows version, capture mode, capture duration, repeatable scene, and before/after comparison. Do not send passwords, tokens, keys, or unchecked logs.