# Rocko Motion Studio

![Rocko Motion Studio Hero Banner](docs/assets/hero.png)

[![CI](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Code-First Motion Graphics, Explainers & Launch Video Studio** (`rocko-motion-studio` v0.1.0, MIT)

Rocko Motion Studio is an official MIT Rocko App for co-driven motion graphics inside Agent Rocko's sandboxed Canvas. Humans and agents collaborate on the same composition — authoring kinetic typography, product launch reels, isometric system diagrams, math/graph explainers, lower-thirds, and beat-synced cuts — with live 60fps HTML5 Canvas playback, zero-CDN standalone HTML motion exports, deterministic render plans, and verified Video & Motion Editor (VME) timeline handoffs.

## Key Features

- **Live 60fps Canvas Preview Stage**: Real-time HTML5 Canvas player with scrubbable timeline, aspect-ratio switcher (`16:9` 1080p YouTube, `9:16` Shorts/Reels, `1:1` Square), safe margins, and play/pause/step controls.
- **Shot Recipes & Keyframes**: Built-in recipes for `Product Launch / Brag`, `Kinetic Typography`, `Feature Spotlight`, `Isometric System Diagram`, `Math/Graph Explainer`, and `Lower-Third / Bumper`, with camera zooms and easing curves.
- **Reusable Brand Kits**: Save and apply palettes, typography, logo paths, and intro/outro styles across compositions.
- **Repo-to-Launch-Video (`brag_from_repo`)**: Read-only scan of an allowed local repository (`README.md`, `rocko-app.json`, screenshots) to auto-generate a structured 30–60s launch-video shot plan.
- **Beat-Sync Alignment (`beat_sync_attach`)**: Attach BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis so scene cuts lock cleanly to beats without jitter.
- **Self-Contained HTML Motion Export (`export_html_motion`)**: Compiles a single-file, zero-CDN interactive HTML deliverable ready for browser playback or headless frame capture.
- **Render Plans & VME Handoff (`render_plan`, `vme_handoff`)**: Generates deterministic FFmpeg / HyperFrames / ManimGX render plans off `C:` and verified VME-compatible timeline clip & overlay manifests for compositing with voiceover and music.
- **Read-Only Engine Readiness (`preflight`, `runtime_status`)**: Probes optional local tools (`ffmpeg`, `playwright`, `hyperframes`, `openmotion`, `manimgx`, `effectcraft`) without downloading or installing anything.

## Architecture & Host Contract

Rocko Motion Studio follows the Agent Rocko Tier 2 isolated app contract:

- **Manifest (`rocko-app.json`)**: `tier: 2`, `isolate_from_shared: true`, `uses_rocko_components: []`, `requirements: []`, `allow_source_builds: false`, strict `additionalProperties: false` on all tool input schemas, and zero unsupported JSON Schema keywords.
- **Backend (`src/main.py`)**: Pure Python 3.14.7 standard library exposing `invoke(tool, arguments, context=None)`.
  - Isolated SQLite database at `data/motion_studio.sqlite3` (never touches `data/app.sqlite3`), with every connection closed cleanly (`0` `ResourceWarning`s).
  - Strict `read_only=True` enforcement rejecting all write tools cleanly.
  - Every tool response fits under the `36,000`-byte UTF-8 response budget.
  - Strict path containment allowing only roots under `/var/lib/agent-rocko` (excluding secrets/credentials) or `/mnt/e/`, rejecting `C:`, `..` traversal, symlink escapes, and `.git` writes.
  - Flat invoke result objects with `ok`, `revision`, and `composition` on success, and structured `error` with numeric `status` (e.g., `409` on revision conflict, `403` on read-only rejection) on failure.
- **Canvas UI (`ui/`)**: Sandboxed iframe client (`index.html`, `styles.css`, `bridge.js`, `player.js`, `app.js`) using `rocko-app-bridge` v1 (`arguments` payload), zero `innerHTML`, zero `eval`/`new Function`, zero `fetch`, zero external CDNs, and `.filter(Boolean)` before `replaceChildren(...)`.

## Tools Reference (12 Tools)

| Tool | Mode | Purpose |
| --- | --- | --- |
| `composition_list` | Read-only | List saved motion compositions and shot recipe templates. |
| `composition_create` | Write | Create a composition with resolution, FPS (`30`/`60`), aspect ratio, duration, and brand kit. |
| `composition_get` | Read-only | Load a composition's full shots, layers, keyframes, beat cues, brand kit, and current `revision`. |
| `shot_edit` | Write | Add, update, reorder, or delete shots, kinetic text layers, diagram nodes, zooms, and easings using `expected_revision` (`409` on conflict). |
| `brand_kit_save` | Write | Save a reusable brand kit (colors, typography, logo path, intro/outro style). |
| `brag_from_repo` | Write (read-only repo scan) | Scan an allowed local repository directory and generate a structured 30–60s launch-video draft. |
| `beat_sync_attach` | Write | Attach BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis to align scene cuts. |
| `export_html_motion` | Write | Export a self-contained, zero-CDN single-file interactive HTML motion deliverable into an allowed `output_dir`. |
| `render_plan` | Read/Plan | Generate a deterministic FFmpeg / HyperFrames / ManimGX render job plan and VME import manifest off `C:`. |
| `vme_handoff` | Read/Plan | Produce a verified VME-compatible timeline clip and overlay manifest for audio/video compositing. |
| `preflight` | Read-only | Validate composition bounds, asset paths, frame timing, and optional external renderer availability. |
| `runtime_status` | Read-only | Report app version, SQLite DB health, available render backends, and storage root off `C:`. |

## Typical Workflows

### 1. Repo-to-Launch-Video ("Brag" Workflow)
1. Call `runtime_status` to confirm DB health and storage root.
2. Call `brag_from_repo` on an allowed local project folder to draft a 30–60s launch reel.
3. Refine shots and kinetic typography with `shot_edit` (passing `expected_revision`).
4. Optionally call `beat_sync_attach` with BPM/beat markers from `Rocko DAW` or VME.
5. Run `preflight`, then `export_html_motion` to an allowed `output_dir` and `vme_handoff` for final compositing.

### 2. Custom Branded Explainer
1. Save your visual identity via `brand_kit_save`.
2. Create a `16:9` or `9:16` composition at `60` FPS with `composition_create`.
3. Build shots with `shot_edit`, verify with `preflight`, and generate a deterministic `render_plan`.

## Agent Co-Driving Guide

See [`docs/SKILL.md`](docs/SKILL.md) for the complete operational playbook for Agent Rocko orchestrators and specialist workers.

## Running Tests

Run the pure-stdlib `unittest` suite from the repository root:

```bash
python -m unittest discover -s rocko-motion-studio/tests -v
```

## License

MIT — see [`LICENSE`](LICENSE).
