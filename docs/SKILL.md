# Rocko Motion Studio — Agent Co-Driving Skill

This skill teaches Agent Rocko orchestrators and specialist workers how to safely co-drive **`rocko-motion-studio`** (`v0.2.1`, MIT) alongside humans inside Agent Rocko's sandboxed Canvas.

## When to Use This Skill

Use Rocko Motion Studio when you need to:
- Draft and iterate on product launch videos ("Brag" reels) directly from a local repository.
- Author code-first motion graphics: kinetic typography, feature spotlights, isometric system diagrams, math/graph explainers, and lower-thirds/bumpers.
- Align visual cuts to BPM / beat-grid markers from `Rocko DAW` or VME audio analysis.
- Export self-contained, zero-CDN HTML5 motion deliverables for browser playback or headless frame capture.
- Generate deterministic render plans (`ffmpeg`, `hyperframes`, `manimgx`) and verified VME timeline handoff manifests.

## Optional external renderers

| backend | Upstream | License | Intended use |
| --- | --- | --- | --- |
| `ashen_core` | nkieswetter/ashen-engine | Apache-2.0 · Copyright 2026 Nick | Python 3.14 ModernGL offscreen 3D |
| `raea` | shinyobjectz/raea | FSL-1.1-ALv2 | React/TypeScript and Rust/Bevy local GPU rendering |
| `openmontage` | OpenMontageInc/OpenMontage | AGPL-3.0 | Agentic AI video production pipeline |
| `bloodshot` | anomalyco/bloodshot | MIT | Code-first film studio |

`runtime_status.render_backends` checks for each backend ID on PATH. A match indicates presence only. A source checkout can go undetected. Review `external_renderers` for upstream details. Motion Studio bundles no renderer code and never installs, contacts or runs these tools.

Set `shot.recipe` to `3D Cinematic Shot (Ashen Core)` in `shot_edit`. Select the renderer separately with `render_plan({"composition_id":"<id>","backend":"ashen_core"})`. Omitting `backend` or selecting `hyperframes`, `ffmpeg` or `manimgx` keeps the combined legacy plan.

Planning requires write access for the HTML source and JSON plan. Read the full JSON at `output_path` for large responses. Review `license_disclosure` before manually adapting the timeline and shot parameters to the user-installed renderer. The MP4 in `planned_output` is a target only.

## Hard Safety & Contract Rules

1. **Read-Only First**: Always inspect `runtime_status` and `composition_list` before mutating state. When operating with `context={"read_only": True}`, call only read-only tools (`runtime_status`, `composition_list`, `composition_get`, `preflight`).
2. **Optimistic Concurrency (`expected_revision`)**: Always fetch the latest `revision` with `composition_get` before calling `shot_edit`. Pass `expected_revision` on every edit. If the tool returns `ok: false` with `status: 409`, re-read via `composition_get`, merge your changes with the human's or peer agent's latest edits, and retry. Never overwrite blind.
3. **Strict Path Containment (Off `C:`)**: Any `output_dir`, logo path, or repository path passed to `brag_from_repo`, `brand_kit_save`, `export_html_motion`, `render_plan`, or `vme_handoff` must reside inside allowed roots (`/var/lib/agent-rocko` excluding secrets/credentials, or `/mnt/e/`). Never target `C:`, `.git`, `..` traversals, or symlinks escaping allowed roots.
4. **Zero Downloads or Installs**: `preflight` and `runtime_status` probe optional local renderers (`ffmpeg`, `playwright`, `hyperframes`, `openmotion`, `manimgx`, `effectcraft`) read-only. Never attempt `pip install`, `npm install`, or network downloads to satisfy optional engines.
5. **Response Budget**: Keep shot counts and layer payloads concise so every tool response stays well under the `36,000`-byte UTF-8 host cap.
6. **Clean Co-Driving Contract**: Tool responses are flat objects with `ok`, `revision`, and `composition` (when applicable) on success, and `ok: false` with `error` and numeric `status` on failure.

## Tool Quick Reference

### Read-Only Tools
- `runtime_status({})` — Returns app version, SQLite health (`data/motion_studio.sqlite3`), storage root off `C:`, and available optional render backends.
- `composition_list({})` — Lists existing compositions and available shot recipe templates.
- `composition_get({"composition_id": "<id>"})` — Returns the full `composition` object (shots, layers, keyframes, beat cues, brand kit) and current `revision`.
- `preflight({"composition_id": "<id>"})` — Validates timing, bounds, asset paths, and external renderer readiness without side effects.

### Authoring & Mutation Tools
- `brand_kit_save({...})` — Saves a reusable brand kit (`name`, palette colors, typography, optional safe logo path, intro/outro style).
- `composition_create({...})` — Creates a new composition (`name`, resolution/aspect ratio `16:9` | `9:16` | `1:1`, `fps` `30` | `60`, duration, brand kit) starting at `revision: 1`.
- `shot_edit({"composition_id": "<id>", "expected_revision": <int>, ...})` — Adds, updates, reorders, or deletes shots, kinetic text layers, SVG/isometric diagram nodes, camera zooms, and easing curves. Returns incremented `revision` on success or `status: 409` on revision conflict.
- `brag_from_repo({...})` — Performs a read-only scan of an allowed local repo (`README.md`, `rocko-app.json`, screenshots) and generates a structured 30–60s launch-video composition draft.
- `beat_sync_attach({"composition_id": "<id>", ...})` — Attaches BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis to align scene cuts cleanly.

### Export & Handoff Tools
- `export_html_motion({"composition_id": "<id>", "output_dir": "<allowed_dir>"})` — Compiles a single-file, zero-CDN interactive HTML motion deliverable ready for browser playback or Playwright/HyperFrames capture.
- `render_plan({"composition_id": "<id>", ...})` — Produces a deterministic FFmpeg / HyperFrames / ManimGX render job plan and VME import manifest with all paths off `C:`.
- `vme_handoff({"composition_id": "<id>", ...})` — Produces a verified VME-compatible timeline clip & overlay manifest so Agent Rocko's native VME can composite video with voiceover and music.

## Co-Drive Playbooks

### Playbook A: Repo-to-Launch-Video ("Brag" Reel)
1. Call `runtime_status` to confirm the studio is healthy.
2. Call `brag_from_repo` pointing at the allowed local project directory. Capture `composition_id` and `revision`.
3. Call `composition_get` to inspect the generated shot plan.
4. Polish titles, timing, camera zooms, or diagram nodes with `shot_edit` (passing `expected_revision`).
5. Call `preflight` to verify bounds, paths, and frame timing.
6. Call `export_html_motion` with an allowed `output_dir` and `vme_handoff` to produce the VME timeline manifest.

### Playbook B: Beat-Synced Explainer + VME Handoff
1. Save or select a brand kit via `brand_kit_save`.
2. Create a composition via `composition_create` (`16:9` at `60` FPS for YouTube or `9:16` at `60` FPS for Shorts/Reels).
3. Author structured shots (`Kinetic Typography`, `Feature Spotlight`, `Isometric System Diagram`, `Math/Graph Explainer`, `Lower-Third / Bumper`) via `shot_edit`.
4. Attach BPM and beat timestamps from `Rocko DAW` or VME audio analysis via `beat_sync_attach`.
5. Run `preflight`, generate `render_plan`, and emit `vme_handoff` for final audio/video compositing.

### Playbook C: Handling Concurrent Edits (`409` Conflict)
1. If `shot_edit` (or another revision-checked tool) returns `ok: false` and `status: 409`:
2. Call `composition_get` with `composition_id` to retrieve the latest `revision` and current shots.
3. Re-apply only your intended delta onto the fresh state with the updated `expected_revision`.
4. Retry once; if conflicts persist, pause and report the conflict to the human or coordinator.

## Handoff Verification Checklist

Before declaring a motion deliverable complete:
- `preflight` returns `ok: true` with no blocking issues.
- `export_html_motion` writes a non-empty, zero-CDN standalone `.html` file inside an allowed output directory off `C:`.
- `render_plan` and `vme_handoff` contain only allowed paths off `C:` and fit under `36,000` UTF-8 bytes.
