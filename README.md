# Rocko Motion Studio

![Rocko Motion Studio Hero Banner](docs/assets/hero.png)

> [**App Wiki**](https://github.com/aivrar/rocko-motion-studio/wiki) · [**Releases (`v0.2.2`)**](https://github.com/aivrar/rocko-motion-studio/releases) · [**Agent Rocko Hub**](https://github.com/aivrar/AgentRocko) · [**All 11 Rocko Apps**](https://agentrocko.com/projects/#rocko-apps)

[![CI](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Code-First Motion Graphics, Explainers & Launch Video Studio** (`rocko-motion-studio` v0.2.2, MIT)

Rocko Motion Studio is an official MIT Rocko App for co-driven motion graphics inside Agent Rocko's sandboxed Canvas. Humans and agents collaborate on the same composition — authoring kinetic typography, product launch reels, isometric system diagrams, math/graph explainers, lower-thirds, and beat-synced cuts — with live 60fps HTML5 Canvas playback, zero-CDN standalone HTML motion exports, deterministic render plans, and verified Video & Motion Editor (VME) timeline handoffs.

## Key Features

- **Live 60fps Canvas Preview Stage**: Real-time HTML5 Canvas player with scrubbable timeline, aspect-ratio switcher (`16:9` 1080p YouTube, `9:16` Shorts/Reels, `1:1` Square), safe margins, and play/pause/step controls.
- **Shot Recipes & Keyframes**: Built-in recipes for `Product Launch / Brag`, `Kinetic Typography`, `Feature Spotlight`, `Isometric System Diagram`, `Math/Graph Explainer`, `Lower-Third / Bumper`, and `3D Cinematic Shot (Ashen Core)`, with camera zooms and easing curves.
- **Reusable Brand Kits**: Save and apply palettes, typography, logo paths, and intro/outro styles across compositions.
- **Repo-to-Launch-Video (`brag_from_repo`)**: Read-only scan of an allowed local repository (`README.md`, `rocko-app.json`, screenshots) to auto-generate a structured 30–60s launch-video shot plan.
- **Beat-Sync Alignment (`beat_sync_attach`)**: Attach BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis so scene cuts lock cleanly to beats without jitter.
- **Self-Contained HTML Motion Export (`export_html_motion`)**: Compiles a single-file, zero-CDN interactive HTML deliverable ready for browser playback or headless frame capture.
- **Render Plans & VME Handoff (`render_plan`, `vme_handoff`)**: Generates deterministic FFmpeg / HyperFrames / ManimGX render plans off `C:` and verified VME-compatible timeline clip & overlay manifests for compositing with voiceover and music.
- **Read-Only Engine Readiness (`preflight`, `runtime_status`)**: Probes optional local tools (`ffmpeg`, `playwright`, `hyperframes`, `openmotion`, `manimgx`, `effectcraft`) without downloading or installing anything.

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
| `render_plan` | Write | Generate a deterministic FFmpeg / HyperFrames / ManimGX render job plan and VME import manifest off `C:`. |
| `vme_handoff` | Write | Produce a verified VME-compatible timeline clip and overlay manifest for audio/video compositing. |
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

## Part of the Agent Rocko Ecosystem

This app is built for [**Agent Rocko**](https://github.com/aivrar/AgentRocko) — an open-source, MIT-licensed local-first multi-agent AI desktop workspace for Windows and Linux. Install any official app directly from **Apps → Discover** inside Agent Rocko or browse [`topic:agent-rocko-app`](https://github.com/topics/agent-rocko-app).

### Official MIT Rocko Apps (11 Apps)

| Project | Version | What It Does | Links |
| --- | --- | --- | --- |
| [**Agent Rocko**](https://github.com/aivrar/AgentRocko) | **Core Hub** | Local-first multi-agent AI desktop workspace (Windows & Linux), Canvas apps, Role/Skill Packs & GPU creative studios | [Website](https://agentrocko.com/) · [Wiki](https://github.com/aivrar/AgentRocko/wiki) · [Windows `.exe`](https://github.com/aivrar/AgentRocko/releases/latest) |
| [**Rocko App Manager**](https://github.com/aivrar/rocko-app-manager) | `v1.2.1` | Starter hub & visual App Builder — pin apps, wrap GitHub repos, design `rocko-app.json` blueprints | [Wiki](https://github.com/aivrar/rocko-app-manager/wiki) · [Releases](https://github.com/aivrar/rocko-app-manager/releases) |
| [**Rocko DAW**](https://github.com/aivrar/rocko-daw) | `v0.3.1` | AI-native multi-track DAW — Web Audio synth, piano roll, per-track FX rack, deterministic 44.1 kHz game SFX WAVs, MIDI, FluidSynth & ACE-Step 1.5 | [Wiki](https://github.com/aivrar/rocko-daw/wiki) · [Releases](https://github.com/aivrar/rocko-daw/releases) |
| [**Rocko 3D Studio**](https://github.com/aivrar/rocko-3d-studio) | `v0.3.1` | 3D Asset Factory — 17 backends (TRELLIS.2, Ashen Core, MCP for Blender, MeshLab, Hunyuan3D-2, HY-Motion, Nerfstudio), CPU procedural OBJ/glTF, UniRig planning & Canvas 3D preview | [Wiki](https://github.com/aivrar/rocko-3d-studio/wiki) · [Releases](https://github.com/aivrar/rocko-3d-studio/releases) |
| [**Rocko Game Studio**](https://github.com/aivrar/rocko-game-studio) | `v0.2.1` | Co-driven 2D & 3D playable game workbench (Phaser/Three.js/PlayCanvas/Gelatin 3D/Rapier/Rigby2D/PixelFX/jsfxr), live Canvas playtest, HTML5 export & Godot/Unity/Unreal/Raea bridges | [Wiki](https://github.com/aivrar/rocko-game-studio/wiki) · [Releases](https://github.com/aivrar/rocko-game-studio/releases) |
| [**Rocko CAD Studio**](https://github.com/aivrar/rocko-cad-studio) | `v0.2.1` | Code-first parametric mechanical CAD & 3D printing workbench in millimeters — 3D Canvas preview, printability checks, CadQuery scripts, opt-in OpenSCAD CLI bridge & binary STL/OBJ export | [Wiki](https://github.com/aivrar/rocko-cad-studio/wiki) · [Releases](https://github.com/aivrar/rocko-cad-studio/releases) |
| **Rocko Motion Studio** *(this app)* | `v0.2.2` | Code-first 60 FPS motion graphics, explainers & launch video workbench — 7 shot recipes incl. Ashen Core 3D cinematic shot, beat-synced timeline, Brand Kits, `brag_from_repo`, external renderer handoffs & VME export | [Wiki](https://github.com/aivrar/rocko-motion-studio/wiki) · [Releases](https://github.com/aivrar/rocko-motion-studio/releases) |
| [**Rocko Code IDE**](https://github.com/aivrar/rocko-code-ide) | `v0.1.1` | VS Code-inspired co-driven codebase workbench — live diffs, SHA-256 locking, local Git, diagnostics, bounded runner & Stage 2 OpenVSCode status | [Wiki](https://github.com/aivrar/rocko-code-ide/wiki) · [Releases](https://github.com/aivrar/rocko-code-ide/releases) |
| [**Rocko LoRA Studio**](https://github.com/aivrar/rocko-lora-studio) | `v0.1.1` | Flux, Wan 2.1, and SDXL LoRA training studio wrapping `ostris/ai-toolkit` with captioning | [Wiki](https://github.com/aivrar/rocko-lora-studio/wiki) · [Releases](https://github.com/aivrar/rocko-lora-studio/releases) |
| [**Rocko Talking Studio**](https://github.com/aivrar/rocko-talking-studio) | `v0.2.1` | Audio-driven lip-sync & portrait expression studio — MuseTalk lip-sync + LivePortrait expression/gaze/head-pose animation & combined pipeline | [Wiki](https://github.com/aivrar/rocko-talking-studio/wiki) · [Releases](https://github.com/aivrar/rocko-talking-studio/releases) |
| [**Rocko Torrent**](https://github.com/aivrar/rocko-torrent) | `v0.1.3` | BitTorrent & open-weight AI model downloader — PirateFace, NostrFace, magnets, optional seeding & static GGUF safety scanning | [Wiki](https://github.com/aivrar/rocko-torrent/wiki) · [Releases](https://github.com/aivrar/rocko-torrent/releases) |
| [**Rocko Train Studio**](https://github.com/aivrar/rocko-train-studio) | `v0.2.1` | Full-spectrum local trainer — LLM QLoRA/GRPO, VLM, ACE-Step 1.5, TTS, Whisper, diffusion + AnyFlow preset & pre-training GGUF safety checks | [Wiki](https://github.com/aivrar/rocko-train-studio/wiki) · [Releases](https://github.com/aivrar/rocko-train-studio/releases) |

### Official Curated MIT Skill Packs (6 Packs · `v2.0.0` · `74` Deep Skills, `140` Lessons · [`topic:agent-rocko-skill`](https://github.com/topics/agent-rocko-skill))

Install directly inside Agent Rocko via **Work → Role Packs → Discover & Import → Search GitHub (Skill Packs)**:

| Skill Pack | Version | Included Craft | Links |
| --- | --- | --- | --- |
| [**Rocko GameDev Skills**](https://github.com/aivrar/rocko-gamedev-skills) | `v2.0.0` | 24 deep skills, 40 lessons — photoreal Three.js/WebGPU, every visual style, GPU/CPU speed & compression, all engines, combat feel, procedural worlds, adaptive audio & rollback netcode | [Wiki](https://github.com/aivrar/rocko-gamedev-skills/wiki) · [Release](https://github.com/aivrar/rocko-gamedev-skills/releases/latest) |
| [**Rocko 3D Blender Skills**](https://github.com/aivrar/rocko-3d-blender-skills) | `v2.0.0` | 12 deep skills, 24 lessons — metric GLB, UV/PBR cage baking, rigging/blendshapes, watertight LODs, bpy automation, Geometry Nodes, CAD decimation & Blender MCP/Ashen handoff | [Wiki](https://github.com/aivrar/rocko-3d-blender-skills/wiki) · [Release](https://github.com/aivrar/rocko-3d-blender-skills/releases/latest) |
| [**Rocko Motion Video Skills**](https://github.com/aivrar/rocko-motion-video-skills) | `v2.0.0` | 10 deep skills, 20 lessons — damped beat-reactor envelopes, spring/easing choreography, 3D/Ashen shots, VME/FFmpeg bt709 rendering, -14 LUFS audio ducking & shortform cuts | [Wiki](https://github.com/aivrar/rocko-motion-video-skills/wiki) · [Release](https://github.com/aivrar/rocko-motion-video-skills/releases/latest) |
| [**Rocko UI Craft Skills**](https://github.com/aivrar/rocko-ui-craft-skills) | `v2.0.0` | 10 deep skills, 20 lessons — OKLCH/WCAG/APCA color systems, fluid typography, concentric surfaces/shadows/icons, purposeful motion, UX copy/tokens & zero-jank Canvas UI | [Wiki](https://github.com/aivrar/rocko-ui-craft-skills/wiki) · [Release](https://github.com/aivrar/rocko-ui-craft-skills/releases/latest) |
| [**Rocko Gemini Dev Skills**](https://github.com/aivrar/rocko-gemini-dev-skills) | `v2.0.0` | 10 deep skills, 20 lessons — context caching, multimodal verification, structured tool loops, thinking budgets, streaming retries, eval harnesses & Search/Code grounding | [Wiki](https://github.com/aivrar/rocko-gemini-dev-skills/wiki) · [Release](https://github.com/aivrar/rocko-gemini-dev-skills/releases/latest) |
| [**Rocko Game Modding Skills**](https://github.com/aivrar/rocko-game-modding-skills) | `v2.0.0` | 8 deep skills, 16 lessons — sandbox isolation, Unreal/Unity/Godot/Bethesda loaders, DDS/BC7 normals, skeleton retargeting, audio banks, digest rollback & VME showcases | [Wiki](https://github.com/aivrar/rocko-game-modding-skills/wiki) · [Release](https://github.com/aivrar/rocko-game-modding-skills/releases/latest) |

> **Explore more:** [agentrocko.com](https://agentrocko.com/) · [User Manual](https://agentrocko.com/manual/) · [All Projects](https://agentrocko.com/projects/) · [Rocko Apps Guide](https://github.com/aivrar/AgentRocko/wiki/Rocko-Apps) · [Role & Skill Packs Guide](https://github.com/aivrar/AgentRocko/wiki/Role-and-Skill-Packs)

## License

MIT — see [`LICENSE`](LICENSE).
