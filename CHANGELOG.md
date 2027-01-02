# Changelog

All notable changes to **Rocko Motion Studio** (`rocko-motion-studio`) are documented in this file.

## [0.4.0] - 2027-01-02

### Added
- **100% Native MIT Render Engines (`src/native_renderers.py`)**: Replaced all external third-party render engine downloads with four self-contained, built-in MIT renderers (`python.requirements = []`, zero network permissions):
  - `rocko_motion`: Native motion graphics & kinetic typography renderer with `draft`/`high`/`master` presets, animated gradients, eased keyframes, cards, lower-thirds, typography, progress bars, PNG frame sequences, storyboard output, and FFmpeg MP4/WebM/GIF encoding.
  - `rocko_3d`: Native offscreen 3D shaded & turntable renderer using headless ModernGL (`egl` / standalone) when available with a deterministic Z-buffered 3D software rasterizer fallback and explicit `renderer_used` reporting.
  - `rocko_montage`: Native FFmpeg timeline NLE compositor with multi-scene assembly, crossfades (`xfade`), overlays, color-grade filtergraph, and audio normalization metadata (with honest PNG sequence fallback when `ffmpeg` is absent).
  - `rocko_capture`: Native storyboard contact-sheet (`storyboard.png`), keyframe PNG sequence, and animated preview capture renderer.
- **3D Cinematic Shot (Rocko 3D)** recipe preview directly inside the 60fps HTML5 Canvas stage (`ui/player.js`).
- **Node UI & Manifest Contract Suite (`tests/ui.test.mjs`)**: Verifies `<= 64 KiB` manifest cap, strict CSP compliance, ES module syntax, `onState` live auto-sync contract, and native MIT engine catalog.
- **RAM & Process Safety Hardening**:
  - Added `_evict_page_cache` (`os.posix_fadvise(..., POSIX_FADV_DONTNEED)`) and streamed 256 KiB SHA-256 hashing on large media outputs (`>= 4 MiB`).
  - Hardened Windows `_pid_is_alive` with `ctypes.WinDLL("kernel32", use_last_error=True)` and `ERROR_ACCESS_DENIED` (`5`) handling; `os.kill(pid, 0)` is strictly POSIX-only.
  - Added automatic stale render lock and aged temp staging cleanup (`prune_stale_locks_and_tmp`).
  - Extended host `app_state.state_revision` updates to all mutating, export, runtime, and render tools, paired with focus-safe live `onState` auto-sync in `ui/app.js`.

### Changed
- Legacy backend names (`raea`, `ashen_core`, `openmontage`, `bloodshot`) route automatically to their native MIT equivalents (`rocko_motion`, `rocko_3d`, `rocko_montage`, `rocko_capture`) with an explicit `migrated_from` field on status, plan, and render calls.
- `backend_install` refuses external legacy repository downloads and reports built-in MIT engine readiness with zero installation required.
- `backend_remove` remains able to safely clean up any leftover pre-v0.4.0 managed directories on disk while protecting built-in MIT engines and `PATH` binaries.
- Removed `network` permission from `rocko-app.json`.

## [0.3.7] - 2026-12-20

- Enforced narration and SRT duration floor in `pacing_audit` static-hold trim suggestions.
- Derived workspace roots in `locations()` for `brag_from_repo` when host passes `db_path` only.
- Added strict Content-Security-Policy meta header in `ui/index.html`.

## [0.3.6] - 2026-12-15

- Added `pacing_audit` tool and Pacing UI tab for per-shot WPM, static holds, transition overflows, and SRT/beat sync drift with 1-click timing fixes.

## [0.3.5] - 2026-12-10

- Added host `db_path` sync, `beat_sync_attach(snap_cuts=True)` overlap clamping, sequential shot append defaults, and active render locking.
