# Rocko Motion Studio

![Rocko Motion Studio Hero Banner](docs/assets/hero.png)

> [**App Wiki**](https://github.com/aivrar/rocko-motion-studio/wiki) · [**Releases (`v0.4.0`)**](https://github.com/aivrar/rocko-motion-studio/releases) · [**Agent Rocko Hub**](https://github.com/aivrar/AgentRocko) · [**All 22 Rocko Apps**](https://agentrocko.com/projects/#rocko-apps)

[![CI](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Code-First Motion Graphics, Explainers & Launch Video Studio** (`rocko-motion-studio` v0.4.0, MIT)

Rocko Motion Studio is an official MIT Rocko App for co-driven motion graphics inside Agent Rocko's sandboxed Canvas. Humans and agents collaborate on the same composition — authoring kinetic typography, product launch reels, isometric system diagrams, math/graph explainers, lower-thirds, 3D cinematic turntables, and beat-synced cuts — with live 60fps HTML5 Canvas playback, zero-CDN standalone HTML motion exports, four built-in native MIT render engines, deterministic render plans, and verified Video & Motion Editor (VME) timeline handoffs.

## Key Features

- **Live 60fps Canvas Preview Stage**: Real-time HTML5 Canvas player with scrubbable timeline, aspect-ratio switcher (`16:9` 1080p YouTube, `9:16` Shorts/Reels, `1:1` Square), safe margins, alpha checkerboard preview, and play/pause/step controls.
- **Shot Recipes & Keyframes**: Built-in recipes for `Product Launch / Brag`, `Kinetic Typography`, `Feature Spotlight`, `Isometric System Diagram`, `Math/Graph Explainer`, `Lower-Third / Bumper`, and `3D Cinematic Shot (Rocko 3D)`, with camera zooms and easing curves.
- **Four Built-In Native MIT Render Engines (`render_execute`)**: Ready immediately with zero external downloads and zero pip dependencies: `rocko_motion`, `rocko_3d`, `rocko_montage`, and `rocko_capture`, supporting `draft`, `high`, and `master` presets, PNG sequences, storyboard contact sheets, and system `ffmpeg` MP4/WebM/GIF encoding.
- **Reusable Brand Kits**: Save and apply palettes, typography, logo paths, and intro/outro styles across compositions.
- **Repo-to-Launch-Video (`brag_from_repo`)**: Read-only scan of an allowed local repository (`README.md`, `rocko-app.json`, screenshots) to auto-generate a structured 30–60s launch-video shot plan.
- **Beat-Sync Alignment (`beat_sync_attach`)**: Attach BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis so scene cuts lock cleanly to beats without jitter.
- **Pacing & Narration Sync Audit (`pacing_audit`)**: Compute per-shot WPM speaking rate from shot copy or SRT cues, flag rushed narration (`>185 WPM`), long static holds (`>7.0s` without visual change), transition duration overflows (`transition >= shot duration`), and audio/beat-to-visual sync drift, returning a concrete pacing score and suggested shot timing adjustments.
- **Self-Contained HTML Motion Export (`export_html_motion`)**: Compiles a single-file, zero-CDN interactive HTML deliverable ready for browser playback or headless frame capture.
- **Render Plans & VME Handoff (`render_plan`, `vme_handoff`)**: Generates deterministic native MIT or FFmpeg / HyperFrames / ManimGX render plans off `C:` and verified VME-compatible timeline clip & overlay manifests for compositing with voiceover and music.

## Built-In Native MIT Render Engines (Zero Install)

| Engine | License | Capabilities |
| --- | --- | --- |
| `rocko_motion` | MIT (Built-In) | Native motion graphics & kinetic typography renderer: animated gradients, eased keyframes, cards, lower-thirds, typography, progress bars, `draft`/`high`/`master` presets, PNG sequence + FFmpeg MP4/WebM/GIF encoding. |
| `rocko_3d` | MIT (Built-In) | Native offscreen 3D shaded & turntable renderer: attempts headless ModernGL (`egl` / standalone) when installed and falls back cleanly to a deterministic Z-buffered 3D software rasterizer + FFmpeg MP4/WebM/GIF encode. |
| `rocko_montage` | MIT (Built-In) | Native FFmpeg timeline NLE compositor: multi-scene assembly, crossfades (`xfade`), lower-third/text overlays, color-grade filtergraph, and audio normalization metadata (with honest PNG sequence fallback when `ffmpeg` is absent). |
| `rocko_capture` | MIT (Built-In) | Native storyboard contact-sheet (`storyboard.png`), keyframe PNG sequence, and animated preview capture renderer. |

All four engines are 100% self-contained MIT code requiring zero network permissions and zero third-party repository clones. Legacy backend names passed by older scripts are automatically routed to their native MIT equivalents with a `migrated_from` notice, while `backend_remove` can safely clean up any leftover pre-v0.4.0 managed runtime directories on disk.

## Architecture & Host Contract

Rocko Motion Studio follows the Agent Rocko Tier 2 isolated app contract:

- **Manifest (`rocko-app.json`)**: `tier: 2`, `isolate_from_shared: true`, `uses_rocko_components: []`, `requirements: []`, `allow_source_builds: false`, zero `network` permissions, strict `additionalProperties: false` on all tool input schemas, `<= 64 KiB` manifest cap, and zero unsupported JSON Schema keywords.
- **Backend (`src/main.py`, `src/backends.py`, `src/native_renderers.py`)**: Pure Python 3.13/3.14 standard library exposing `invoke(tool, arguments, context=None)`.
  - Isolated SQLite database at `data/motion_studio.sqlite3` (never touches `data/app.sqlite3`), with every connection closed cleanly (`0` `ResourceWarning`s) and host `app_state.state_revision` updates on every mutating or render tool for live Canvas auto-sync.
  - Strict `read_only=True` enforcement rejecting all write/render tools cleanly.
  - Streamed SHA-256 hashing with `POSIX_FADV_DONTNEED` page-cache eviction on large media files (`>= 4 MiB`), Windows-safe process liveness checks (`OpenProcess`/`GetExitCodeProcess`, never `os.kill(pid, 0)` on Windows), and automatic stale render lock cleanup.
  - Every tool response fits under the `35,000`-byte UTF-8 response budget.
  - Strict path containment rejecting `C:`, `/mnt/c`, `..` traversal, symlink escapes, and `.git` writes.
- **Canvas UI (`ui/`)**: Sandboxed iframe client (`index.html`, `styles.css`, `bridge.js`, `player.js`, `app.js`) using `rocko-app-bridge` v1 (`arguments` payload), strict CSP (zero inline scripts/styles/handlers), live `onState` auto-sync, zero `innerHTML`, zero `eval`/`new Function`, zero `fetch`, zero external CDNs, and `.filter(Boolean)` before `replaceChildren(...)`.

## Tools Reference (16 Tools)

| Tool | Mode | Purpose |
| --- | --- | --- |
| `composition_list` | Read-only | List saved motion compositions and shot recipe templates. |
| `composition_create` | Write | Create a composition with resolution, FPS (`30`/`60`), aspect ratio, duration, and brand kit. |
| `composition_get` | Read-only | Load a composition's full shots, layers, keyframes, beat cues, brand kit, and current `revision`. |
| `shot_edit` | Write | Add, update, reorder, or delete shots, kinetic text layers, narration copy, transitions, diagram nodes, zooms, and easings using `expected_revision` (`409` on conflict). |
| `brand_kit_save` | Write | Save a reusable brand kit (colors, typography, logo path, intro/outro style). |
| `brag_from_repo` | Write (read-only repo scan) | Scan an allowed local repository directory and generate a structured 30–60s launch-video draft. |
| `beat_sync_attach` | Write | Attach BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis to align scene cuts. |
| `pacing_audit` | Read-only | Audit shots + narration/caption text or SRT cues for WPM speaking rate, rushed narration (`>185 WPM`), long static holds (`>7.0s`), transition overflows, and audio-to-visual sync drift with score & timing suggestions. |
| `export_html_motion` | Write | Export a self-contained, zero-CDN single-file interactive HTML motion deliverable into an allowed `output_dir`. |
| `render_plan` | Write | Generate a deterministic native MIT or FFmpeg / HyperFrames / ManimGX render plan and VME import manifest off `C:`. |
| `vme_handoff` | Write | Produce a verified VME-compatible timeline clip and overlay manifest for audio/video compositing. |
| `preflight` | Read-only | Validate composition bounds, asset paths, frame timing, and renderer readiness. |
| `runtime_status` | Read-only | Report app version, SQLite DB health, built-in native MIT render engine status, and storage root off `C:`. |
| `backend_install` | Write | Confirm readiness of built-in native MIT renderers (`rocko_motion`, `rocko_3d`, `rocko_montage`, `rocko_capture`); refuses legacy external downloads. |
| `backend_remove` | Write | Safely clean up any leftover pre-v0.4.0 managed directories on disk without touching built-in MIT engines or system `PATH`. |
| `render_execute` | Write | Run a native MIT renderer (`rocko_motion`, `rocko_3d`, `rocko_montage`, `rocko_capture`) live to produce MP4/WebM/GIF/PNG/storyboard outputs inside `data/renders/`. |

## Typical Workflows

### 1. Repo-to-Launch-Video ("Brag" Workflow)
1. Call `runtime_status` to confirm DB health and storage root.
2. Call `brag_from_repo` on an allowed local project folder to draft a 30–60s launch reel.
3. Refine shots and kinetic typography with `shot_edit` (passing `expected_revision`).
4. Optionally call `beat_sync_attach` with BPM/beat markers from `Rocko DAW` or VME.
5. Run `pacing_audit` and `preflight`, then render directly via `render_execute` (`rocko_motion`, `rocko_3d`, `rocko_montage`, or `rocko_capture`) or export via `export_html_motion` + `vme_handoff`.

### 2. Custom Branded Explainer
1. Save your visual identity via `brand_kit_save`.
2. Create a `16:9`, `9:16`, or `1:1` composition at `60` FPS with `composition_create`.
3. Build shots with `shot_edit`, verify with `preflight`, and render with `render_execute` or generate a deterministic `render_plan`.

## Agent Co-Driving Guide

See [`docs/SKILL.md`](docs/SKILL.md) for the complete operational playbook for Agent Rocko orchestrators and specialist workers, and [`CHANGELOG.md`](CHANGELOG.md) for release history.

## Running Tests

Run both the pure-stdlib Python `unittest` suite and the Node UI contract suite from the repository root:

```bash
python -W error::ResourceWarning -m unittest discover -s tests -v
node --test tests/ui.test.mjs
```

---

## Part of the Agent Rocko Ecosystem

This app is built for [**Agent Rocko**](https://github.com/aivrar/AgentRocko) — an open-source, MIT-licensed local-first multi-agent AI desktop workspace for Windows and Linux. Browse all 22 official apps in [**Rocko App Manager**](https://github.com/aivrar/rocko-app-manager) or install directly from **Apps → Discover** (`topic:agent-rocko-app`) and **Work → Role Packs** (`topic:agent-rocko-skill`).

> **Explore more:** [agentrocko.com](https://agentrocko.com/) · [User Manual](https://agentrocko.com/manual/) · [All Projects](https://agentrocko.com/projects/) · [Rocko Apps Guide](https://github.com/aivrar/AgentRocko/wiki/Rocko-Apps) · [Role & Skill Packs Guide](https://github.com/aivrar/AgentRocko/wiki/Role-and-Skill-Packs)

## License

MIT — see [LICENSE](LICENSE).
