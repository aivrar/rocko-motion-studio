# Rocko Motion Studio — Agent Co-Driving Skill

This skill teaches Agent Rocko orchestrators and specialist workers how to safely co-drive **`rocko-motion-studio`** (`v0.3.7`, MIT) alongside humans inside Agent Rocko's sandboxed Canvas.

## When to Use This Skill

Use Rocko Motion Studio when you need to:
- Draft and iterate on product launch videos ("Brag" reels) directly from a local repository.
- Author code-first motion graphics: kinetic typography, feature spotlights, isometric system diagrams, math/graph explainers, lower-thirds/bumpers, and 3D cinematic shots.
- Align visual cuts to BPM / beat-grid markers from `Rocko DAW` or VME audio analysis.
- Audit pacing, per-shot narration speaking rates (WPM), long static holds, transition overflows, and audio/SRT-to-visual sync drift before rendering (`pacing_audit`).
- Export self-contained, zero-CDN HTML5 motion deliverables for browser playback or headless frame capture.
- Generate deterministic render plans (`ffmpeg`, `hyperframes`, `manimgx`, or external handoffs) and verified VME timeline handoff manifests.
- Install, manage, and execute opt-in external render engines (`raea`, `ashen_core`, `bloodshot`, `openmontage`) with explicit user license acceptance and portable shared runtime storage.

## Tool Side-Effect Matrix (16 Tools)

| Tool | Permissions | Read-Only Context Allowed? | Side Effects & Storage | Concurrency / Preconditions |
| --- | --- | --- | --- | --- |
| `runtime_status` | `data.read` | Yes | Strictly read-only DB health + shared/local/PATH renderer probe | None |
| `composition_list` | `data.read` | Yes | Read-only paginated SQLite query (`data/motion_studio.sqlite3`) | `offset >= 0` |
| `composition_get` | `data.read` | Yes | Read-only full composition document + `revision` + `sha256` fetch | `composition_id` must exist (`404`) |
| `preflight` | `data.read`, `workspace.read` | Yes | Read-only bounds, linked asset existence, and backend readiness check | `composition_id` must exist (`404`) |
| `pacing_audit` | `data.read` | Yes | Pure in-memory audit of shot WPM, static holds (`>7.0s`), transition overflows, and SRT/beat sync drift returning score + timing suggestions | `composition_id` must exist (`404`); optional `srt_text`/`srt_cues`/`shot_narrations` |
| `composition_create` | `data.read`, `data.write` | **No (`403`)** | Inserts new composition (`revision=1`) into SQLite (+ bumps host `app_state`) | Unique `composition_id` (`409`), `fps` in `{30, 60}` |
| `brag_from_repo` | `data.read`, `data.write`, `workspace.read` | **No (`403`)** | Read-only scan of allowed `repo_path`; inserts drafted 30–60s composition into SQLite | `repo_path` contained off `C:` (`400`/`403`/`404`) |
| `brand_kit_save` | `data.read`, `data.write` | **No (`403`)** | Saves named brand kit in SQLite; optionally applies to composition (`revision+1`) | Optional `expected_revision` / `expected_sha256` (`409`) |
| `shot_edit` | `data.read`, `data.write` | **No (`403`)** | Adds, updates, reorders, or deletes shots/layers/keyframes in SQLite (`revision+1`) | **Requires** `expected_revision` (`409`) |
| `beat_sync_attach` | `data.read`, `data.write` | **No (`403`)** | Quantizes BPM/timestamps into `beat_cues` (and optional `snap_cuts`) in SQLite (`revision+1`) | Optional `expected_revision` (`409`), `bpm` in `1..600` |
| `export_html_motion` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Atomically publishes `motion-<sha256>.html` into allowed `output_dir` | Must pass `preflight` (`422`), `output_dir` off `C:` |
| `render_plan` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Publishes immutable HTML + `render_plan-<sha256>.json` off `C:` (no external binary executed) | Must pass `preflight` (`422`), valid `backend` |
| `vme_handoff` | `data.read`, `workspace.read`, `workspace.write` | **No (`403`)** | Publishes immutable HTML + `vme_handoff-<sha256>.json` timeline manifest off `C:` | Must pass `preflight` (`422`), `output_dir` off `C:` |
| `backend_install` | `data.read`, `data.write`, `network` | **No (`403`)** | Downloads, checksum-verifies, stages, smoke-checks, and publishes opt-in renderer off `C:` | **Requires** literal `accept_license: true` (`403 license_required`); active render lock (`409 backend_in_use`) |
| `backend_remove` | `data.read`, `data.write` | **No (`403`)** | Removes verified managed runtime dir (`install.json` required); never removes `PATH` installs | Fails `409` on `PATH` install (`path_install_protected`) or active render (`backend_in_use`) |
| `render_execute` | `data.read`, `data.write`, `workspace.read`, `workspace.write` | **No (`403`)** | Writes job workspace in `data/renders/<job_id>/` and executes installed renderer (`raea`, `ashen_core`, `bloodshot`, `openmontage`) | Backend installed + `preflight` pass (`422`), bounded timeout, safe `output_name` |

## External Render Engines (Opt-In, License-Gated)

Rocko Motion Studio bundles **zero** upstream renderer source code inside its MIT repository. Every installation is strictly user-triggered on demand and requires literal `accept_license: true`.

| backend | Upstream URL | License & Attribution | Storage Location | Shared With |
| --- | --- | --- | --- | --- |
| `raea` | `https://github.com/shinyobjectz/raea` | `FSL-1.1-ALv2` (`shinyobjectz/raea`) | `SHARED_RUNTIMES/raea` | `rocko-game-studio` |
| `ashen_core` | `https://github.com/nkieswetter/ashen-engine` | `Apache-2.0` (`Copyright 2026 Nick`) + `CC-BY-4.0` sample art | `SHARED_RUNTIMES/ashen_core` | `rocko-3d-studio` |
| `bloodshot` | `https://github.com/anomalyco/bloodshot` | `MIT` (`anomalyco/bloodshot`) | `data_dir/runtime/bloodshot` | Local to Motion Studio |
| `openmontage` | `https://github.com/OpenMontageInc/OpenMontage` | `AGPL-3.0` (`OpenMontageInc/OpenMontage`) | `data_dir/runtime/openmontage` | Local to Motion Studio |

### Portable Shared Runtime Formula
Shared runtimes (`raea`, `ashen_core`) resolve via:
```python
Path(os.environ.get("ROCKO_SHARED_RUNTIMES_DIR") or (data_dir.parent.parent / "_shared_runtimes"))
```
- No Windows drive letters (`C:`, `E:`) or hard-coded `/mnt/c` / `/mnt/e` paths exist in shipped code.
- Both `ROCKO_SHARED_RUNTIMES_DIR` overrides and derived paths reject `C:` / `/mnt/c` / `/cygdrive/c`, `..` traversal, dot-prefixed segments, `credentials`/`secrets`, and symbolic links.
- Per-engine cross-process locks (`_locks/<backend>.lock`) coordinate concurrent installs and deduplicate shared runtimes so sibling Rocko apps reuse a single verified install.

### Install, Smoke Check & Removal Guarantees
- **Explicit License Gate**: Calling `backend_install` without literal boolean `accept_license: true` performs zero network requests or subprocess calls and returns a structured `license_required` error (`status: 403`) containing canonical `upstream_url`, `license`, `license_url`, `license_text`, and `attribution`.
- **Archive & Checksum Verification** (`raea`, `bloodshot`): Downloads release metadata from GitHub HTTPS allowlisted hosts only, verifies exact archive-to-checksum filename association, validates SHA-256 via constant-time comparison, safely extracts `.tar.gz` archives while rejecting symlinks, hardlinks, device nodes, absolute paths, and traversal, stages into a temporary directory, runs `--version` / `--help` smoke checks, and publishes atomically with rollback on failure.
- **Isolated Virtualenv Installs** (`ashen_core`, `openmontage`): Performs shallow clone (`--depth 1`), rejects symlinks in cloned trees, preserves upstream `NOTICE`/`LICENSE` files, creates the isolated virtualenv (`python -m venv --copies`) directly at its final canonical path so shebangs remain valid after publication, installs dependencies, runs real import/CLI smoke checks, and rolls back to any previous working install on error.
- **Managed-Only Removal**: `backend_remove` removes only directories containing a verified managed `install.json` receipt matching the target path. It never removes `PATH`-discovered binaries (`status: 409`, `code: "path_install_protected"`) and surfaces `shared_runtime`, `affected_apps`, and `shared_impact_warning` for shared runtimes.

### Engine Rendering Contracts & Upstream Verification Notes
- **`raea`**: Compiles the composition into `data/renders/<job_id>/edit.tsx` + `package.json` (or writes caller-supplied `tsx_source`), optionally runs `raea check edit.tsx` when `run_check: true`, executes `raea render edit.tsx -o <output_name>`, verifies non-empty output, and probes duration via `ffprobe` when available.
- **`ashen_core`**: Writes `composition.json` and a ModernGL offscreen frame renderer script into `data/renders/<job_id>/`, executes it inside the managed `ashen_core` virtualenv to render PNG frames, encodes MP4 via `ffmpeg` when available, or returns an honest `png_sequence` frame fallback (`mp4_encoded: false`, `fallback_reason`) when `ffmpeg` is absent.
- **`bloodshot` & `openmontage`**: Write structured job specs (`bloodshot_project.json` / `pipeline_manifest.json`) and inspect the installed entrypoint's real `--help` output before invoking a verified render/run subcommand and output flag. If the installed binary/entrypoint does not advertise a verified render CLI contract or does not produce a non-empty output file, `render_execute` fails honestly (`code: "unverified_cli_contract"` or `"render_failed"`) rather than inventing unverified flags or fabricating output. Live upstream release asset names and CLI flags for `anomalyco/bloodshot` and `OpenMontageInc/OpenMontage` require online integration verification outside offline CI.

## Hard Safety & Contract Rules

1. **Read-Only First**: Always inspect `runtime_status` and `composition_list` before mutating state. When operating with `context={"read_only": True}`, call only read-only tools (`runtime_status`, `composition_list`, `composition_get`, `preflight`, `pacing_audit`). Write, install, remove, and render execution tools return `status: 403` in read-only contexts.
2. **Optimistic Concurrency (`expected_revision`)**: Always fetch the latest `revision` with `composition_get` before calling `shot_edit`. Pass `expected_revision` on every edit. If the tool returns `ok: false` with `status: 409`, re-read via `composition_get`, merge changes, and retry.
3. **Strict Path Containment (Off `C:`)**: Any path passed to tools, overrides, `PATH` results, or render outputs must stay within authorized roots (`state_root`, `data_dir`, `workspace_root`, `workspace_dir`, `allowed_roots`). Never target `C:`, `/mnt/c`, `.git`, `..` traversals, or symlinks.
4. **Explicit User Consent Before Installs**: Never call `backend_install` with `accept_license: true` unless the user has explicitly reviewed and accepted the target engine's license terms. `runtime_status`, `preflight`, and `pacing_audit` remain strictly read-only and never trigger downloads.
5. **Response Budget**: Keep shot counts, layer payloads, SRT cues, and custom `tsx_source` concise so every tool response stays under the `35,000`-byte UTF-8 cap. Subprocess logs are bounded automatically.
6. **Clean Co-Driving Contract**: Tool responses are flat objects with `ok: true` on success, and `ok: false` with `error` and numeric `status` (plus machine-readable `code` where applicable) on failure.

## Tool Quick Reference (16 Tools)

### Read-Only Tools
- `runtime_status({})` — Returns app version (`0.3.7`), SQLite health (`data/motion_studio.sqlite3`), `storage_root`, `shared_runtimes_dir`, `local_runtimes_dir`, `render_backends` booleans, and detailed `external_renderers` / `backends` discovery across `SHARED_RUNTIMES`, app-local `data/runtime`, and validated `PATH`.
- `composition_list({"offset": 0})` — Lists existing compositions and available shot recipe templates (including `3D Cinematic Shot (Ashen Core)`).
- `composition_get({"composition_id": "<id>"})` — Returns the full `composition` object (shots, layers, keyframes, beat cues, brand kit), `revision`, and `sha256`.
- `preflight({"composition_id": "<id>"})` — Validates timing, bounds, asset paths, and external renderer readiness without side effects.
- `pacing_audit({"composition_id": "<id>", "srt_text": "...", "max_wpm": 185, "max_static_hold_seconds": 7.0, "default_transition_seconds": 0.0, "max_sync_drift_seconds": 0.35})` — Computes per-shot WPM speaking rate, flags rushed narration (`>185 WPM`), long static holds (`>7.0s` without visual change), transition duration overflows (`transition >= shot duration`), and audio/beat-to-visual sync drift, returning a `0–100` pacing score and concrete shot timing adjustments.

### Authoring & Mutation Tools
- `brand_kit_save({"brand_kit": {...}, ...})` — Saves a reusable brand kit (`name`, palette colors, typography, optional safe logo path, intro/outro style) and optionally applies it to a composition.
- `composition_create({...})` — Creates a new composition (`name`, resolution/aspect ratio `16:9` | `9:16` | `1:1`, `fps` `30` | `60`, duration, brand kit) starting at `revision: 1`.
- `shot_edit({"composition_id": "<id>", "expected_revision": <int>, ...})` — Adds, updates, reorders, or deletes shots, kinetic text layers, narration copy, transition durations, diagram nodes, camera zooms, and easing curves. Returns incremented `revision` or `status: 409` on conflict.
- `brag_from_repo({"repo_path": "<allowed_dir>", ...})` — Performs a read-only scan of an allowed local repo (`README.md`, `rocko-app.json`, screenshots) and generates a 30–60s launch-video draft.
- `beat_sync_attach({"composition_id": "<id>", ...})` — Attaches BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis to align scene cuts cleanly.

### Export & Handoff Tools
- `export_html_motion({"composition_id": "<id>", "output_dir": "<allowed_dir>"})` — Compiles a single-file, zero-CDN interactive HTML motion deliverable ready for browser playback or frame capture.
- `render_plan({"composition_id": "<id>", "backend": "...", ...})` — Produces a deterministic legacy capture/encode plan (`hyperframes`, `ffmpeg`, `manimgx`) or offline external handoff plan (`raea`, `ashen_core`, `bloodshot`, `openmontage`) with `license_disclosure`.
- `vme_handoff({"composition_id": "<id>", "output_dir": "<allowed_dir>"})` — Produces a verified VME-compatible timeline clip & overlay manifest for audio/video compositing.

### External Engine Lifecycle & Live Rendering Tools
- `backend_install({"backend": "raea" | "ashen_core" | "bloodshot" | "openmontage", "accept_license": true, "force": false, "timeout_seconds": 300})` — Installs and smoke-checks an external render engine into shared or app-local storage after explicit literal `accept_license: true`. Reuses an existing verified install unless `force: true`.
- `backend_remove({"backend": "raea" | "ashen_core" | "bloodshot" | "openmontage"})` — Removes a verified managed installation and reports shared-runtime impact (`affected_apps`, `shared_impact_warning`). Refuses to remove PATH or unverified directories.
- `render_execute({"composition_id": "<id>", "backend": "raea" | "ashen_core" | "bloodshot" | "openmontage", "output_name": "out.mp4", "tsx_source": "...", "run_check": false, "quality": "draft" | "high" | "master", "expected_revision": <int>, "expected_sha256": "<hex>", "timeout_seconds": 180})` — Executes a bounded render job inside `data/renders/<job_id>/` and returns verified output path, size, SHA-256, measured or estimated duration, optional `check_result` and `floor_diagnostics`, and bounded stdout/stderr logs.

## Co-Drive Playbooks

### Playbook A: Repo-to-Launch-Video ("Brag" Reel) with Pacing Audit
1. Call `runtime_status` to confirm DB health and check installed render engines.
2. Call `brag_from_repo` pointing at an allowed local project directory. Capture `composition_id` and `revision`.
3. Call `composition_get` to inspect the generated shot plan.
4. Polish titles, timing, narration copy, camera zooms, or diagram nodes with `shot_edit` (passing `expected_revision`).
5. Call `pacing_audit` (optionally supplying `srt_text` or `srt_cues`) and apply any suggested shot timing adjustments for rushed WPM, static holds, transition overflows, or sync drift.
6. Call `preflight` to verify bounds, paths, and frame timing.
7. Export via `export_html_motion` + `vme_handoff`, or render directly via `render_execute`.

### Playbook B: Consent-Gated Engine Install & Live Video Render
1. Call `runtime_status({})` to check whether the target engine (`raea`, `ashen_core`, `bloodshot`, or `openmontage`) is already installed in `SHARED_RUNTIMES`, `data/runtime`, or `PATH`.
2. If not installed, present the engine's canonical `upstream_url`, `license`, `license_terms`, and `attribution` to the user and obtain explicit consent.
3. Only after user consent, call `backend_install({"backend": "<engine>", "accept_license": true})`.
4. Call `preflight({"composition_id": "<id>"})` and `pacing_audit({"composition_id": "<id>"})` to confirm the composition is valid and well-paced.
5. Call `render_execute({"composition_id": "<id>", "backend": "<engine>", "output_name": "launch.mp4", "run_check": true})` (for `raea`, optionally pass custom `tsx_source`).
6. Inspect `output_path`, `output_format`, `size_bytes`, `sha256`, `duration_seconds`, and `stderr`.

### Playbook C: Handling Concurrent Edits (`409` Conflict)
1. If `shot_edit` (or another revision-checked tool) returns `ok: false` and `status: 409`:
2. Call `composition_get` with `composition_id` to retrieve the latest `revision` and current shots.
3. Re-apply only your intended delta onto the fresh state with the updated `expected_revision`.
4. Retry once; if conflicts persist, pause and report the conflict to the human or coordinator.

## Handoff Verification Checklist

Before declaring a motion deliverable complete:
- `preflight` returns `ok: true` and `ready: true` with no blocking issues.
- `pacing_audit` returns `ok: true` with `ready: true` (`score >= 75`, zero rushed-narration/transition-overflow/sync-drift critical issues).
- `export_html_motion` writes a non-empty, zero-CDN standalone `.html` file inside an allowed output directory off `C:`.
- `render_execute` (when used) returns `ok: true` with a verified non-empty output file inside `data/renders/<job_id>/` (or an explicit `png_sequence` fallback for `ashen_core` when `ffmpeg` is unavailable).
- `render_plan` and `vme_handoff` contain only allowed paths off `C:` and fit under `35,000` UTF-8 bytes.
