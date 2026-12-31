# Rocko Motion Studio

![Rocko Motion Studio Hero Banner](docs/assets/hero.png)

> [**App Wiki**](https://github.com/aivrar/rocko-motion-studio/wiki) · [**Releases (`v0.3.6`)**](https://github.com/aivrar/rocko-motion-studio/releases) · [**Agent Rocko Hub**](https://github.com/aivrar/AgentRocko) · [**All 12 Rocko Apps**](https://agentrocko.com/projects/#rocko-apps)

[![CI](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/aivrar/rocko-motion-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Code-First Motion Graphics, Explainers & Launch Video Studio** (`rocko-motion-studio` v0.3.6, MIT)

Rocko Motion Studio is an official MIT Rocko App for co-driven motion graphics inside Agent Rocko's sandboxed Canvas. Humans and agents collaborate on the same composition — authoring kinetic typography, product launch reels, isometric system diagrams, math/graph explainers, lower-thirds, and beat-synced cuts — with live 60fps HTML5 Canvas playback, zero-CDN standalone HTML motion exports, deterministic render plans, and verified Video & Motion Editor (VME) timeline handoffs.

## Key Features

- **Live 60fps Canvas Preview Stage**: Real-time HTML5 Canvas player with scrubbable timeline, aspect-ratio switcher (`16:9` 1080p YouTube, `9:16` Shorts/Reels, `1:1` Square), safe margins, and play/pause/step controls.
- **Shot Recipes & Keyframes**: Built-in recipes for `Product Launch / Brag`, `Kinetic Typography`, `Feature Spotlight`, `Isometric System Diagram`, `Math/Graph Explainer`, `Lower-Third / Bumper`, and `3D Cinematic Shot (Ashen Core)`, with camera zooms and easing curves.
- **Reusable Brand Kits**: Save and apply palettes, typography, logo paths, and intro/outro styles across compositions.
- **Repo-to-Launch-Video (`brag_from_repo`)**: Read-only scan of an allowed local repository (`README.md`, `rocko-app.json`, screenshots) to auto-generate a structured 30–60s launch-video shot plan.
- **Beat-Sync Alignment (`beat_sync_attach`)**: Attach BPM and beat-grid timestamps from `Rocko DAW` or VME audio analysis so scene cuts lock cleanly to beats without jitter.
- **Pacing & Narration Sync Audit (`pacing_audit`)**: Compute per-shot WPM speaking rate from shot copy or SRT cues, flag rushed narration (`>185 WPM`), long static holds (`>7.0s` without visual change), transition duration overflows (`transition >= shot duration`), and audio/beat-to-visual sync drift, returning a concrete pacing score and suggested shot timing adjustments.
- **Self-Contained HTML Motion Export (`export_html_motion`)**: Compiles a single-file, zero-CDN interactive HTML deliverable ready for browser playback or headless frame capture.
- **Render Plans & VME Handoff (`render_plan`, `vme_handoff`)**: Generates deterministic FFmpeg / HyperFrames / ManimGX render plans off `C:` and verified VME-compatible timeline clip & overlay manifests for compositing with voiceover and music.
- **1-Click Optional External Renderers & Live Execution (`backend_install`, `backend_remove`, `render_execute`, `runtime_status`)**: Opt-in per-backend installation with explicit license acceptance, SHA-256 verification, and shared zero-duplication runtimes under `<apps_root>/_shared_runtimes/` (`raea` shared with Game Studio; `ashen_core` shared with 3D Studio) plus app-local `openmontage` and `bloodshot`.

## Optional External Renderers (1-Click Opt-In Install & Live Execution)

| Backend | Upstream | License | Install Location | Live Capabilities |
| --- | --- | --- | --- | --- |
| `raea` | [`shinyobjectz/raea`](https://github.com/shinyobjectz/raea) | FSL-1.1-ALv2 | Shared (`_shared_runtimes/raea`) | 1-click SHA-256 verified binary + SDK install, shared with Rocko Game Studio; live React/TSX + Rust/Bevy GPU MP4 rendering & `raea check` floor validation. |
| `ashen_core` | [`nkieswetter/ashen-engine`](https://github.com/nkieswetter/ashen-engine) | Apache-2.0 (Copyright 2026 Nick; sample art CC-BY-4.0) | Shared (`_shared_runtimes/ashen_core`) | 1-click isolated Python venv + ModernGL offscreen 3D renderer, shared with Rocko 3D Studio; preserves upstream `LICENSE`/`NOTICE`; live 1080p MP4 rendering. |
| `openmontage` | [`OpenMontageInc/OpenMontage`](https://github.com/OpenMontageInc/OpenMontage) | AGPL-3.0 | App-local (`data/runtime/openmontage`) | 1-click isolated Python venv install (`lib.pipeline_loader` verified); never bundled in Rocko Motion Studio. |
| `bloodshot` | [`anomalyco/bloodshot`](https://github.com/anomalyco/bloodshot) | MIT | App-local (`data/runtime/bloodshot`) | 1-click SHA-256 verified release install with automatic private LGPL FFmpeg 8.1 shared libraries (`data/runtime/bloodshot/lib/`, leaving system FFmpeg 6 untouched); live deterministic path-traced & 2D MP4 rendering (`bloodshot demo` + `bloodshot qa`/`probe`/`project` tools). |

All external renderers are **100% opt-in** (zero code bundled in this repo), require literal `accept_license: true`, install strictly off `C:`, and can be cleanly removed via `backend_remove`. Use `render_execute` to render real MP4 video files directly into `data/renders/<job_id>/`.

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
| `render_plan` | Write | Generate a deterministic FFmpeg / HyperFrames / ManimGX / external renderer job plan and VME import manifest off `C:`. |
| `vme_handoff` | Write | Produce a verified VME-compatible timeline clip and overlay manifest for audio/video compositing. |
| `preflight` | Read-only | Validate composition bounds, asset paths, frame timing, and optional external renderer availability. |
| `runtime_status` | Read-only | Report app version, SQLite DB health, shared & app-local external renderer readiness, and storage root off `C:`. |
| `backend_install` | Write | Opt-in 1-click installer for `raea`, `ashen_core`, `openmontage`, or `bloodshot` (`accept_license: true` required). |
| `backend_remove` | Write | Safely remove a managed optional external renderer runtime without touching system `PATH`. |
| `render_execute` | Write | Run an installed external renderer (`raea`, `ashen_core`, `openmontage`, `bloodshot`) live to produce MP4/frame outputs inside `data/renders/`. |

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

---

## Part of the Agent Rocko Ecosystem

This app is built for [**Agent Rocko**](https://github.com/aivrar/AgentRocko) — an open-source, MIT-licensed local-first multi-agent AI desktop workspace for Windows and Linux. Install any official app directly from **Apps → Discover** (`topic:agent-rocko-app`) or any official skill pack from **Work → Role Packs** (`topic:agent-rocko-skill`).

### Official MIT Rocko Apps (12 Apps)

| Project | Version | What It Does | Links |
| --- | --- | --- | --- |
| [**Agent Rocko**](https://github.com/aivrar/AgentRocko) | **Core Hub** | Local-first multi-agent AI desktop workspace (Windows & Linux), Canvas apps, Role/Skill Packs & GPU creative studios | [Website](https://agentrocko.com/) · [Wiki](https://github.com/aivrar/AgentRocko/wiki) · [Windows `.exe`](https://github.com/aivrar/AgentRocko/releases/latest) |
| [**Rocko App Manager**](https://github.com/aivrar/rocko-app-manager) | `v1.2.2` | Starter hub & visual App Builder — pin apps, wrap GitHub repos, design `rocko-app.json` blueprints | [Wiki](https://github.com/aivrar/rocko-app-manager/wiki) · [Releases](https://github.com/aivrar/rocko-app-manager/releases) |
| [**Rocko DAW**](https://github.com/aivrar/rocko-daw) | `v0.4.1` | AI-native multi-track DAW — tactile piano roll, live stereo oscilloscope & FFT, per-track FX rack, FluidSynth WAV synthesis, Overtone 48 kHz mastering & ACE-Step 1.5 | [Wiki](https://github.com/aivrar/rocko-daw/wiki) · [Releases](https://github.com/aivrar/rocko-daw/releases) |
| [**Rocko 3D Studio**](https://github.com/aivrar/rocko-3d-studio) | `v0.4.2` | 3D Asset Factory — WebGL2 Cook-Torrance PBR viewport, shared `ashen_core` rendering, opt-in installers (`TRELLIS.2`, `TripoSR`, `UniRig`, `Hunyuan3D-2`, `HY-Motion-1.0`, `nerfstudio`) & procedural meshes | [Wiki](https://github.com/aivrar/rocko-3d-studio/wiki) · [Releases](https://github.com/aivrar/rocko-3d-studio/releases) |
| [**Rocko Game Studio**](https://github.com/aivrar/rocko-game-studio) | `v0.3.3` | Co-driven 2D & 3D playable game workbench — JS engine packs (Three.js/PlayCanvas/Phaser/Rapier/Gelatin/Rigby2D), Godot 4, shared Raea MP4 render & portable HTML5 export | [Wiki](https://github.com/aivrar/rocko-game-studio/wiki) · [Releases](https://github.com/aivrar/rocko-game-studio/releases) |
| [**Rocko CAD Studio**](https://github.com/aivrar/rocko-cad-studio) | `v0.3.1` | Code-first parametric mechanical CAD & 3D printing workbench in millimeters — CNC 3D viewport, printability checks, CadQuery/OpenSCAD/FreeCAD installers & binary STL/OBJ export | [Wiki](https://github.com/aivrar/rocko-cad-studio/wiki) · [Releases](https://github.com/aivrar/rocko-cad-studio/releases) |
| **Rocko Motion Studio** *(this app)* | `v0.3.6` | Code-first 60 FPS motion graphics, explainers & launch video workbench — shared `raea` & `ashen_core`, `openmontage`, `bloodshot`, beat-synced timeline, Pacing & Narration Sync Audit, Brand Kits & VME handoff | [Wiki](https://github.com/aivrar/rocko-motion-studio/wiki) · [Releases](https://github.com/aivrar/rocko-motion-studio/releases) |
| [**Rocko Code IDE**](https://github.com/aivrar/rocko-code-ide) | `v0.1.2` | VS Code-inspired co-driven codebase workbench — live diffs, SHA-256 locking, local Git, diagnostics, bounded runner & Stage 2 OpenVSCode status | [Wiki](https://github.com/aivrar/rocko-code-ide/wiki) · [Releases](https://github.com/aivrar/rocko-code-ide/releases) |
| [**Rocko LoRA Studio**](https://github.com/aivrar/rocko-lora-studio) | `v0.2.1` | FLUX.2, Wan 2.2, Qwen-Image, LTX-Video, HunyuanVideo, Z-Image Turbo, Flux, Wan 2.1 & SDXL LoRA training studio wrapping `ostris/ai-toolkit` | [Wiki](https://github.com/aivrar/rocko-lora-studio/wiki) · [Releases](https://github.com/aivrar/rocko-lora-studio/releases) |
| [**Rocko Model Arena**](https://github.com/aivrar/rocko-model-arena) | `v0.1.0` | Zero-dependency blind side-by-side AI evaluation lab — shuffled cards, unique-word diff highlights, local Elo leaderboard (base 1500, K=32) & Markdown/JSON scorecards | [Wiki](https://github.com/aivrar/rocko-model-arena/wiki) · [Releases](https://github.com/aivrar/rocko-model-arena/releases) |
| [**Rocko Talking Studio**](https://github.com/aivrar/rocko-talking-studio) | `v0.3.1` | Audio-driven lip-sync & portrait expression studio — 1-click isolated `MuseTalk` & `LivePortrait` runtime installers, TTS integration & VME handoff | [Wiki](https://github.com/aivrar/rocko-talking-studio/wiki) · [Releases](https://github.com/aivrar/rocko-talking-studio/releases) |
| [**Rocko Torrent**](https://github.com/aivrar/rocko-torrent) | `v0.1.4` | BitTorrent & open-weight AI model downloader — PirateFace, NostrFace, AcademicTorrents, Internet Archive, Torznab, magnets, optional seeding & static GGUF safety scanning | [Wiki](https://github.com/aivrar/rocko-torrent/wiki) · [Releases](https://github.com/aivrar/rocko-torrent/releases) |
| [**Rocko Train Studio**](https://github.com/aivrar/rocko-train-studio) | `v0.2.3` | Full-spectrum local model & adapter trainer (LLM QLoRA, VLM, `FLUX.2`, `Wan 2.2`, `LTX-Video`, `Kokoro-82M`, `ACE-Step 1.5`, `Whisper`, embeddings & `AnyFlow`) + static GGUF safety checks | [Wiki](https://github.com/aivrar/rocko-train-studio/wiki) · [Releases](https://github.com/aivrar/rocko-train-studio/releases) |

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

MIT — see [LICENSE](LICENSE).
