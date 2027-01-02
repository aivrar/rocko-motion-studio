# Rocko Motion Studio — Agent Co-Driving Skill

This skill teaches Agent Rocko orchestrators and specialist workers how to safely co-drive **`rocko-motion-studio`** (`v0.4.0`, MIT) alongside humans inside Agent Rocko's sandboxed Canvas.

## When to Use This Skill

Use Rocko Motion Studio when you need to:
- Draft and iterate on product launch videos ("Brag" reels) directly from a local repository.
- Author code-first motion graphics: kinetic typography, feature spotlights, isometric system diagrams, math/graph explainers, lower-thirds/bumpers, and 3D cinematic shots (`3D Cinematic Shot (Rocko 3D)`).
- Align visual cuts to BPM / beat-grid markers from `Rocko DAW` or VME audio analysis.
- Audit pacing, per-shot narration speaking rates (WPM), long static holds, transition overflows, and audio/SRT-to-visual sync drift before rendering (`pacing_audit`).
- Render videos, PNG sequences, and storyboard contact sheets immediately with built-in native MIT render engines (`rocko_motion`, `rocko_3d`, `rocko_montage`, `rocko_capture`) — zero external downloads required.
- Export self-contained, zero-CDN HTML5 motion deliverables for browser playback or headless frame capture.
- Generate deterministic render plans (`rocko_motion`, `rocko_3d`, `rocko_montage`, `rocko_capture`, `ffmpeg`, `hyperframes`, `manimgx`) and verified VME timeline handoff manifests.

## Tool Side-Effect Matrix (16 Tools)

| Tool | Permissions | Read-Only Context Allowed? | Side Effects & Storage | Concurrency / Preconditions |
| --- | --- | --- | --- | --- |
| `runtime_status` | `data.read` | Yes | Strictly read-only DB health + native MIT engine & local PATH tool probe | None |
| `composition_list` | `data.read` | Yes | Read-only paginated SQLite query (`data/motion_studio.sqlite3`) | `offset >= 0` |
| `composition_get` | `data.read` | Yes | Read-only full composition document + `revision` + `sha256` fetch | `composition_id` must exist (`404`) |
| `preflight` | `data.read`, `workspace.read` | Yes | Read-only bounds, linked asset existence, and engine readiness check | `composition_id` must exist (`404`) |
| `pacing_audit` | `data.read` | Yes | Pure in-memory audit of shot WPM, static holds (`>7.0s`), transition overflows, and SRT/beat sync drift returning score + timing suggestions | `composition_id` must exist (`404`); optional `srt_text`/`srt_cues`/`shot_narrations` |
| `composition_create` | `data.read`, `data.write` | **No (`403`)** | Inserts new composition (`revision=1`) into SQLite (+ bumps host `app_state`) | Unique `composition_id` (`409`), `fps` in `{30, 60}` |
| `brag_from_repo` | `data.read`, `data.write`, `workspace.read` | **No (`403`)** | Read-only scan of allowed `repo_path`; inserts drafted 30–60s composition into SQLite (+ bumps host `app_state`) | `repo_path` contained off `C:` (`400`/`403`/`404`) |
| `brand_kit_save` | `data.read`, `data.write` | **No (`403`)** | Saves named brand kit in SQLite; optionally applies to composition (`revision+1`, bumps host `app_state`) | Optional `expected_revision` / `expected_sha256` (`409`) |
| `shot_edit` | `data.read`, `data.write` | **No (`403`)** | Adds, updates, reorders, or deletes shots/layers/keyframes in SQLite (`revision+1`, bumps host `app_state`) | **Requires** `expected_revision` (`409`) |
| `beat_sync_attach` | `data.read`, `data.write` | **No (`403`)** | Quantizes BPM/timestamps into `beat_cues` (and optional `snap_cuts`) in SQLite (`revision+1`, bumps host `app_state`) | Optional `expected_revision` (`409`), `bpm` in `1..600` |
| `export_html_motion` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Atomically publishes `motion-<sha256>.html` into allowed `output_dir` (+ bumps host `app_state`) | Must pass `preflight` (`422`), `output_dir` off `C:` |
| `render_plan` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Publishes immutable HTML + `render_plan-<sha256>.json` off `C:` (+ bumps host `app_state`) | Must pass `preflight` (`422`), valid `backend` |
| `vme_handoff` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Publishes immutable HTML + `vme_handoff-<sha256>.json` timeline manifest off `C:` (+ bumps host `app_state`) | Must pass `preflight` (`422`), `output_dir` off `C:` |
| `backend_install` | `data.read`, `data.write` | **No (`403`)** | Confirms built-in native MIT engine readiness with zero downloads; refuses external legacy repo installs (`410 legacy_backend_replaced`) | Valid `backend` |
| `backend_remove` | `data.read`, `data.write` | **No (`403`)** | Safely removes leftover pre-v0.4.0 managed directories (`install.json` required); protects built-in MIT engines (`409 builtin_engine_protected`) and `PATH` binaries (`409 path_install_protected`) | Active render lock (`409 backend_in_use`) |
| `render_execute` | `data.read`, `data.write`, `workspace.read`, `workspace.write` | **No (`403`)** | Writes job workspace in `data/renders/<job_id>/` and executes built-in native MIT renderer (`rocko_motion`, `rocko_3d`, `rocko_montage`, `rocko_capture`) (+ bumps host `app_state`) | Must pass `preflight` (`422`), bounded timeout, safe `output_name` |

## Built-In Native MIT Render Engines

All four render engines are 100% MIT built-ins requiring zero external downloads and zero network access:

| Engine | Replaces Legacy Alias | Capabilities |
| --- | --- | --- |
| `rocko_motion` | `raea` | Motion graphics & kinetic typography renderer: gradients, shapes, eased keyframes, lower-thirds, typography cards, progress bar, `draft`/`high`/`master` presets, PNG sequence + storyboard + FFmpeg MP4/WebM/GIF encode. |
| `rocko_3d` | `ashen_core` | Offscreen 3D shaded & turntable renderer: tries headless ModernGL (`egl` / standalone) first when available, falling back cleanly to a deterministic Z-buffered 3D software rasterizer + FFmpeg MP4/WebM/GIF encode, reporting `renderer_used`. |
| `rocko_montage` | `openmontage` | FFmpeg timeline NLE compositor: multi-scene assembly, crossfades (`xfade`), overlays, color-grade filtergraph, and audio normalization metadata (with honest PNG sequence fallback when `ffmpeg` is absent). |
| `rocko_capture` | `bloodshot` | Storyboard contact-sheet (`storyboard.png`), keyframe PNG sequence, and animated preview capture renderer. |

### Legacy Alias Compatibility
- Passing legacy names (`raea`, `ashen_core`, `openmontage`, `bloodshot`) to `render_execute` or `render_plan` automatically routes to the corresponding native MIT renderer and includes `"migrated_from": "<legacy_name>"` in the response.
- Calling `backend_install` with a legacy name performs zero network/subprocess calls and returns `status: 410` (`code: "legacy_backend_replaced"`) pointing to the ready built-in native MIT engine.
- Calling `backend_remove` with a legacy name safely cleans up any leftover pre-v0.4.0 managed directory under `_shared_runtimes/` or `data/runtime/` after verifying its `install.json` receipt.

## Hard Safety & Contract Rules

1. **Read-Only First**: Always inspect `runtime_status` and `composition_list` before mutating state. When operating with `context={"read_only": True}`, call only read-only tools (`runtime_status`, `composition_list`, `composition_get`, `preflight`, `pacing_audit`). Write and render execution tools return `status: 403` in read-only contexts.
2. **Optimistic Concurrency (`expected_revision`)**: Always fetch the latest `revision` with `composition_get` before calling `shot_edit`. Pass `expected_revision` on every edit. If the tool returns `ok: false` with `status: 409`, re-read via `composition_get`, merge changes, and retry.
3. **Strict Path Containment (Off `C:`)**: Any path passed to tools or render outputs must stay within authorized roots (`state_root`, `data_dir`, `workspace_root`, `workspace_dir`, `allowed_roots`). Never target `C:`, `/mnt/c`, `.git`, `..` traversals, or symlinks.
4. **Zero Network Downloads & Bounded Memory**: All render engines run offline with streamed SHA-256 hashing and `POSIX_FADV_DONTNEED` page-cache eviction on large files (`>= 4 MiB`).
5. **Response Budget**: Keep shot counts, layer payloads, SRT cues, and custom `tsx_source` concise so every tool response stays under the `35,000`-byte UTF-8 cap. Subprocess logs are bounded automatically.
6. **Clean Co-Driving Contract**: Tool responses are flat objects with `ok: true` on success, and `ok: false` with `error` and numeric `status` (plus machine-readable `code` where applicable) on failure.

## Tool Quick Reference (16 Tools)

### Read-Only Tools
- `runtime_status({})` — Returns app version (`0.4.0`), SQLite health (`data/motion_studio.sqlite3`), `storage_root`, `render_backends` booleans, `native_renderers` / `backends`, and `legacy_aliases`.
- `composition_list({"offset": 0})` — Lists existing compositions and available shot recipe templates (including `3D Cinematic Shot (Rocko 3D)`).
- `composition_get({"composition_id": "<id>"})` — Returns the full `composition` object (shots, layers, keyframes, beat cues, brand kit), `revision`, and `sha256`.
- `preflight({"composition_id": "<id>"})` — Validates timing, bounds, asset paths, and renderer readiness without side effects.
- `pacing_audit({"composition_id": "<id>", "srt_text": "...", "max_wpm": 185, "max_static_hold_seconds": 7.0, "default_transition_seconds": 0.0, "max_sync_drift_seconds": 0.35})` — Computes per-shot WPM speaking rate, flags rushed narration (`>185 WPM`), long static holds (`>7.0s`), transition overflows, and sync drift, returning a `0–100` score and concrete shot timing adjustments.

### Authoring & Mutation Tools
- `brand_kit_save({"brand_kit": {...}, ...})` — Saves a reusable brand kit (`name`, palette colors, typography, optional safe logo path, intro/outro style) and optionally applies it to a composition.
- `composition_create({...})` — Creates a new composition (`name`, resolution/aspect ratio `16:9` | `9:16` | `1:1`, `fps` `30` | `60`, duration, brand kit) starting at `revision: 1`.
- `shot_edit({"composition_id": "<id>", "expected_revision": <int>, ...})` — Adds, updates, reorders, or deletes shots, kinetic text layers, narration copy, transition durations, diagram nodes, camera zooms, and easing curves. Returns incremented `revision` or `status: 409` on conflict.
- `brag_from_repo({"repo_path": "<allowed_dir>", ...})` — Performs a read-only scan of an allowed local repo (`README.md`, `rocko-app.json`, screenshots) and generates a 30–60s launch-video draft.
- `beat_sync_attach({"composition_id": "<id>", ...})` — Attaches BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis to align scene cuts cleanly.

### Export, Rendering & Lifecycle Tools
- `export_html_motion({"composition_id": "<id>", "output_dir": "<allowed_dir>"})` — Compiles a single-file, zero-CDN interactive HTML motion deliverable ready for browser playback or frame capture.
- `render_plan({"composition_id": "<id>", "backend": "rocko_motion" | "rocko_3d" | "rocko_montage" | "rocko_capture" | "ffmpeg" | "hyperframes" | "manimgx", ...})` — Produces a deterministic native MIT or pipeline render plan.
- `vme_handoff({"composition_id": "<id>", "output_dir": "<allowed_dir>"})` — Produces a verified VME-compatible timeline clip & overlay manifest for audio/video compositing.
- `render_execute({"composition_id": "<id>", "backend": "rocko_motion" | "rocko_3d" | "rocko_montage" | "rocko_capture", "output_name": "out.mp4", "quality": "draft" | "high" | "master", "run_check": false, "tsx_source": "...", "expected_revision": <int>, "expected_sha256": "<hex>", "timeout_seconds": 180})` — Executes a bounded native MIT render job inside `data/renders/<job_id>/` and returns verified output path, format, size, SHA-256, `renderer_used`, duration, optional `storyboard_path`, `check_result`, and bounded logs.
- `backend_install({"backend": "rocko_motion" | "rocko_3d" | "rocko_montage" | "rocko_capture"})` — Confirms built-in native MIT readiness (zero install); returns `410 legacy_backend_replaced` for legacy external names.
- `backend_remove({"backend": "raea" | "ashen_core" | "bloodshot" | "openmontage"})` — Safely cleans up leftover pre-v0.4.0 managed directories on disk without touching built-in MIT engines or system `PATH`.

## Co-Drive Playbooks

### Playbook A: Repo-to-Launch-Video ("Brag" Reel) with Pacing Audit & Native Render
1. Call `runtime_status` to confirm DB health and check `ffmpeg` availability.
2. Call `brag_from_repo` pointing at an allowed local project directory. Capture `composition_id` and `revision`.
3. Call `composition_get` to inspect the generated shot plan.
4. Polish titles, timing, narration copy, camera zooms, or diagram nodes with `shot_edit` (passing `expected_revision`).
5. Call `pacing_audit` (optionally supplying `srt_text` or `srt_cues`) and apply any suggested shot timing adjustments.
6. Call `preflight` to verify bounds, paths, and frame timing.
7. Render immediately via `render_execute({"composition_id": "<id>", "backend": "rocko_motion", "quality": "high", "output_name": "launch.mp4"})` (or `rocko_3d` / `rocko_montage` / `rocko_capture`), and optionally export via `export_html_motion` + `vme_handoff`.

### Playbook B: Handling Concurrent Edits (`409` Conflict)
1. If `shot_edit` (or another revision-checked tool) returns `ok: false` and `status: 409`:
2. Call `composition_get` with `composition_id` to retrieve the latest `revision` and current shots.
3. Re-apply only your intended delta onto the fresh state with the updated `expected_revision`.
4. Retry once; if conflicts persist, pause and report the conflict to the human or coordinator.

## Handoff Verification Checklist

Before declaring a motion deliverable complete:
- `preflight` returns `ok: true` and `ready: true` with no blocking issues.
- `pacing_audit` returns `ok: true` with `ready: true` (`score >= 75`, zero critical issues).
- `export_html_motion` writes a non-empty, zero-CDN standalone `.html` file inside an allowed output directory off `C:`.
- `render_execute` returns `ok: true` with a verified non-empty output file inside `data/renders/<job_id>/` (MP4/WebM/GIF when `ffmpeg` is available, or honest `png_sequence` / `storyboard_png` fallback when `ffmpeg` is unavailable).
- `render_plan` and `vme_handoff` contain only allowed paths off `C:` and fit under `35,000` UTF-8 bytes.
