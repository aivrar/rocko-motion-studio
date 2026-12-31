/**
 * Rocko Motion Studio — Interactive Offline Canvas UI Controller.
 * Connects to host via rocko-app-bridge v1 (`arguments` payload) and drives
 * the 60fps HTML5 Canvas motion runtime (`player.js`) with strict DOM safety.
 */

import { APP_ID, BridgeError, connect } from './bridge.js';
import {
  ASPECT_PRESETS,
  BRAND_PRESETS,
  MotionPlayer,
  SHOT_RECIPES,
  buildStandaloneHtmlMotion,
  clamp,
  computeShotTimeline,
  createDefaultComposition,
  createShotFromRecipe,
  formatTimecode,
  generateBeatGrid,
} from './player.js';

const DEFAULT_ENGINES = [
  { id: 'hyperframes', name: 'HyperFrames', available: false, detail: 'Read-only probe pending' },
  { id: 'openmotion', name: 'OpenMotion', available: false, detail: 'Read-only probe pending' },
  { id: 'manimgx', name: 'ManimGX', available: false, detail: 'Read-only probe pending' },
  { id: 'effectcraft', name: 'EffectCraft', available: false, detail: 'Read-only probe pending' },
  { id: 'ffmpeg', name: 'FFmpeg', available: false, detail: 'Read-only probe pending' },
  { id: 'playwright', name: 'Playwright', available: false, detail: 'Read-only probe pending' },
];

const DEFAULT_EXTERNAL_ENGINES = [
  {
    id: 'raea',
    display_name: 'Raea',
    repo: 'shinyobjectz/raea',
    upstream_url: '',
    license: 'FSL-1.1-ALv2',
    license_terms: 'Functional Source License 1.1 (ALv2 Future License). Review upstream LICENSE before installing.',
    attribution: 'shinyobjectz/raea (FSL-1.1-ALv2)',
    shared: true,
    shared_apps: ['rocko-motion-studio', 'rocko-game-studio'],
    installed: false,
    ready: false,
    managed: false,
    source: 'none',
    installed_path: null,
    install_root: '',
    version: null,
  },
  {
    id: 'ashen_core',
    display_name: 'Ashen Engine',
    repo: 'nkieswetter/ashen-engine',
    upstream_url: '',
    license: 'Apache-2.0',
    sample_art_license: 'CC-BY-4.0',
    license_terms: 'Apache License 2.0 (Copyright 2026 Nick) for engine code; CC-BY-4.0 for sample art. Preserves upstream NOTICE and LICENSE files.',
    attribution: 'Copyright 2026 Nick (nkieswetter/ashen-engine, Apache-2.0; sample art CC-BY-4.0)',
    shared: true,
    shared_apps: ['rocko-motion-studio', 'rocko-3d-studio'],
    installed: false,
    ready: false,
    managed: false,
    source: 'none',
    installed_path: null,
    install_root: '',
    version: null,
  },
  {
    id: 'bloodshot',
    display_name: 'Bloodshot',
    repo: 'anomalyco/bloodshot',
    upstream_url: '',
    license: 'MIT',
    license_terms: 'MIT License. Review upstream LICENSE in anomalyco/bloodshot before installing.',
    attribution: 'anomalyco/bloodshot (MIT)',
    shared: false,
    shared_apps: ['rocko-motion-studio'],
    installed: false,
    ready: false,
    managed: false,
    source: 'none',
    installed_path: null,
    install_root: '',
    version: null,
  },
  {
    id: 'openmontage',
    display_name: 'OpenMontage',
    repo: 'OpenMontageInc/OpenMontage',
    upstream_url: '',
    license: 'AGPL-3.0',
    license_terms: 'GNU Affero General Public License v3.0 (AGPL-3.0). Strong copyleft license; installed on user consent into an isolated local runtime directory.',
    attribution: 'OpenMontageInc/OpenMontage (AGPL-3.0)',
    shared: false,
    shared_apps: ['rocko-motion-studio'],
    installed: false,
    ready: false,
    managed: false,
    source: 'none',
    installed_path: null,
    install_root: '',
    version: null,
  },
];

const state = {
  connected: false,
  readOnly: false,
  compositions: [],
  composition: createDefaultComposition(),
  selectedShotId: null,
  timelineZoomPxPerSec: 72,
  engines: DEFAULT_ENGINES.map((e) => ({ ...e })),
  externalEngines: DEFAULT_EXTERNAL_ENGINES.map((e) => ({ ...e, shared_apps: [...e.shared_apps] })),
  busyBackend: null,
  isRendering: false,
  lastPacingAudit: null,
  tapTimestamps: [],
  storageRoot: 'local preview',
  dbHealth: 'standby',
  lastActiveShotId: null,
  isScrubbing: false,
  liveShotSyncTimer: null,
};

let bridge = null;
let player = null;

function el(id) {
  return document.getElementById(id);
}

function makeEl(tag, options = {}) {
  const node = document.createElement(tag);
  if (options.className) node.className = options.className;
  if (options.text !== undefined) node.textContent = String(options.text);
  if (options.type) node.type = options.type;
  if (options.title) node.title = options.title;
  if (options.value !== undefined) node.value = String(options.value);
  if (options.attrs) {
    for (const [k, v] of Object.entries(options.attrs)) {
      node.setAttribute(k, String(v));
    }
  }
  if (options.dataset) {
    for (const [k, v] of Object.entries(options.dataset)) {
      node.dataset[k] = String(v);
    }
  }
  return node;
}

function setChildren(parent, nodes) {
  if (!parent) return;
  const list = Array.isArray(nodes) ? nodes : [nodes];
  parent.replaceChildren(...list.filter(Boolean));
}

function isBlockedDrivePath(rawPath) {
  const trimmed = String(rawPath || '').trim();
  if (!trimmed) return false;
  return (
    /^[A-Za-z]:/.test(trimmed) ||
    /^\/(?:mnt|cygdrive)\/c(?:\/|$)/i.test(trimmed) ||
    trimmed.includes('\\') ||
    trimmed.includes('..')
  );
}

function showToast(message, kind = 'info') {
  const container = el('toast-container');
  if (!container) return;
  const toast = makeEl('div', {
    className: `toast ${kind === 'error' ? 'toast-error' : (kind === 'success' ? 'toast-success' : '')}`.trim(),
    text: message,
  });
  container.appendChild(toast);
  setTimeout(() => {
    if (toast.parentNode) {
      toast.parentNode.removeChild(toast);
    }
  }, 3600);
}

function setStatusMessage(text) {
  const node = el('status-message');
  if (node) node.textContent = String(text || '');
}

function setPipelineOutput(data) {
  const pre = el('pipeline-output');
  if (!pre) return;
  if (typeof data === 'string') {
    pre.textContent = data;
    return;
  }
  try {
    pre.textContent = JSON.stringify(data, null, 2);
  } catch (_err) {
    pre.textContent = String(data);
  }
}

function showConflictBanner(err) {
  const banner = el('conflict-banner');
  const title = el('conflict-title');
  const msg = el('conflict-message');
  if (!banner) return;
  if (title) {
    const revSuffix = err && err.currentRevision !== null ? ` (server rev ${err.currentRevision})` : '';
    title.textContent = `Revision conflict detected (409)${revSuffix}`;
  }
  if (msg) {
    msg.textContent = (err && err.message) || 'Another collaborator updated this composition. Reload to preserve consistency.';
  }
  banner.classList.remove('hidden');
}

function hideConflictBanner() {
  const banner = el('conflict-banner');
  if (banner) banner.classList.add('hidden');
}

function inferAspectFromDims(width, height) {
  const w = Number(width) || 1920;
  const h = Number(height) || 1080;
  if (Math.abs(w - h) < 40) return '1:1';
  if (h > w) return '9:16';
  return '16:9';
}

function parseResolution(rawRes, aspectRatio) {
  if (typeof rawRes === 'string' && /^\d+x\d+$/i.test(rawRes.trim())) {
    const parts = rawRes.trim().toLowerCase().split('x');
    return { width: Number(parts[0]), height: Number(parts[1]) };
  }
  const preset = ASPECT_PRESETS[aspectRatio] || ASPECT_PRESETS['16:9'];
  return { width: preset.width, height: preset.height };
}

function normalizeShot(raw, index, fps = 60) {
  const base = createShotFromRecipe(raw.recipe || raw.type || 'product_launch', index + 1);
  const rawNodes = raw.nodes || raw.highlights || raw.bullets;
  const nodes = Array.isArray(rawNodes)
    ? rawNodes.map((n) => (typeof n === 'string' ? n : String(n.label || n.name || n.id || 'Node')))
    : base.nodes;
  const cam = raw.camera && typeof raw.camera === 'object' ? raw.camera : {};
  const framesNum = Number(raw.duration_frames);
  const durationFromFrames = Number.isFinite(framesNum) && framesNum > 0 && fps > 0
    ? Math.round((framesNum / fps) * 1000) / 1000
    : null;
  const out = {
    shot_id: String(raw.shot_id || raw.id || base.shot_id),
    recipe: String(raw.recipe || raw.type || base.recipe),
    title: String(raw.title || raw.name || base.title),
    duration: Math.max(0.5, Number(durationFromFrames ?? raw.duration ?? raw.duration_sec ?? raw.duration_seconds ?? base.duration)),
    kicker: String(raw.kicker ?? raw.badge ?? base.kicker),
    headline: String(raw.headline ?? raw.text ?? raw.title ?? base.headline),
    subtitle: String(raw.subtitle ?? raw.description ?? base.subtitle),
    nodes,
    easing: String(raw.easing || base.easing),
    graph_mode: String(raw.graph_mode || base.graph_mode),
    camera: {
      zoom_from: Number(cam.zoom_from ?? raw.zoom_from ?? base.camera.zoom_from),
      zoom_to: Number(cam.zoom_to ?? raw.zoom_to ?? base.camera.zoom_to),
      pan_x: Number(cam.pan_x ?? base.camera.pan_x),
      pan_y: Number(cam.pan_y ?? base.camera.pan_y),
    },
    keyframes: Array.isArray(raw.keyframes) && raw.keyframes.length > 0
      ? raw.keyframes.map((kf, kIdx) => ({
        id: String(kf.id || `kf_${index}_${kIdx}`),
        time_pct: clamp(Number(kf.time_pct ?? kf.t ?? 0), 0, 100),
        property: String(kf.property || 'cameraZoom'),
        value: Number(kf.value ?? 1),
        easing: String(kf.easing || 'easeOutCubic'),
      }))
      : base.keyframes,
  };
  if (Number.isInteger(raw.start_frame) && raw.start_frame >= 0) {
    out.start_frame = raw.start_frame;
  }
  if (typeof raw.narration === 'string') out.narration = raw.narration;
  if (Number.isFinite(raw.transition_seconds)) out.transition_seconds = raw.transition_seconds;
  else if (Number.isInteger(raw.transition_frames)) out.transition_frames = raw.transition_frames;
  return out;
}

function serializeBrandKitForBackend(brandKit) {
  const bk = brandKit || BRAND_PRESETS[0];
  const col = bk.colors && typeof bk.colors === 'object' && !Array.isArray(bk.colors) ? bk.colors : {};
  const colors = Array.isArray(bk.colors)
    ? bk.colors.map((v) => String(v))
    : [
      String(col.background || BRAND_PRESETS[0].colors.background),
      String(col.text || BRAND_PRESETS[0].colors.text),
      String(col.primary || BRAND_PRESETS[0].colors.primary),
      String(col.secondary || BRAND_PRESETS[0].colors.secondary),
      String(col.accent || BRAND_PRESETS[0].colors.accent),
      String(col.surface || BRAND_PRESETS[0].colors.surface),
    ];
  const fnt = bk.fonts && typeof bk.fonts === 'object' && !Array.isArray(bk.fonts) ? bk.fonts : {};
  const fonts = Array.isArray(bk.fonts)
    ? bk.fonts.map((v) => String(v))
    : [
      String(fnt.heading || BRAND_PRESETS[0].fonts.heading),
      String(fnt.body || BRAND_PRESETS[0].fonts.body),
      String(fnt.mono || BRAND_PRESETS[0].fonts.mono),
    ];
  const out = {
    name: String(bk.name || BRAND_PRESETS[0].name),
    colors,
    font: fonts[0] || BRAND_PRESETS[0].fonts.heading,
    fonts,
    safe_margin: clamp(Number(bk.safe_margin_pct ?? bk.safe_margin ?? BRAND_PRESETS[0].safe_margin_pct), 2, 15),
    intro_style: String(bk.intro_style || BRAND_PRESETS[0].intro_style),
    outro_style: String(bk.outro_style || BRAND_PRESETS[0].outro_style),
  };
  if (bk.logo_path) {
    out.logo_path = String(bk.logo_path);
  }
  return out;
}

function normalizeBrandKit(rawBrand) {
  const fallback = BRAND_PRESETS[0];
  if (!rawBrand || typeof rawBrand !== 'object') {
    return {
      name: fallback.name,
      colors: { ...fallback.colors },
      fonts: { ...fallback.fonts },
      safe_margin_pct: fallback.safe_margin_pct,
      intro_style: fallback.intro_style,
      outro_style: fallback.outro_style,
      logo_path: '',
    };
  }
  const colArr = Array.isArray(rawBrand.colors) ? rawBrand.colors : null;
  const col = !colArr && rawBrand.colors && typeof rawBrand.colors === 'object' ? rawBrand.colors : rawBrand;
  const fntArr = Array.isArray(rawBrand.fonts) ? rawBrand.fonts : null;
  const fnt = !fntArr && rawBrand.fonts && typeof rawBrand.fonts === 'object' ? rawBrand.fonts : {};
  return {
    name: String(rawBrand.name || fallback.name),
    colors: {
      background: String((colArr && colArr[0]) || col.background || col.bg || fallback.colors.background),
      text: String((colArr && colArr[1]) || col.text || fallback.colors.text),
      primary: String((colArr && colArr[2]) || col.primary || fallback.colors.primary),
      secondary: String((colArr && colArr[3]) || col.secondary || fallback.colors.secondary),
      accent: String((colArr && colArr[4]) || col.accent || fallback.colors.accent),
      surface: String((colArr && colArr[5]) || col.surface || fallback.colors.surface),
    },
    fonts: {
      heading: String((fntArr && fntArr[0]) || fnt.heading || rawBrand.font_heading || rawBrand.font || fallback.fonts.heading),
      body: String((fntArr && fntArr[1]) || fnt.body || rawBrand.font_body || rawBrand.font || fallback.fonts.body),
      mono: String((fntArr && fntArr[2]) || fnt.mono || fallback.fonts.mono),
    },
    safe_margin_pct: clamp(Number(rawBrand.safe_margin_pct ?? rawBrand.safe_margin ?? fallback.safe_margin_pct), 2, 15),
    intro_style: String(rawBrand.intro_style || fallback.intro_style),
    outro_style: String(rawBrand.outro_style || fallback.outro_style),
    logo_path: String(rawBrand.logo_path || ''),
  };
}

function normalizeComposition(rawResponse) {
  const container = rawResponse && typeof rawResponse === 'object' ? rawResponse : {};
  const raw = container.composition && typeof container.composition === 'object'
    ? container.composition
    : container;

  const fallback = createDefaultComposition();
  const aspectRatio = String(
    raw.aspect_ratio || inferAspectFromDims(raw.width, raw.height) || fallback.aspect_ratio
  );
  const dims = parseResolution(raw.resolution, aspectRatio);
  const width = Number(raw.width) || dims.width;
  const height = Number(raw.height) || dims.height;
  const fps = Number(raw.fps) === 30 ? 30 : 60;

  const rawShots = Array.isArray(raw.shots)
    ? raw.shots
    : (Array.isArray(raw.scenes) ? raw.scenes : fallback.shots);
  const shots = rawShots.map((s, idx) => normalizeShot(s, idx, fps));

  const timeline = computeShotTimeline(shots);
  const rawBeat = raw.beat_sync && typeof raw.beat_sync === 'object' ? raw.beat_sync : {};
  const beatArr = Array.isArray(rawBeat.beats)
    ? rawBeat.beats
    : (Array.isArray(raw.beat_cues)
      ? raw.beat_cues
      : (Array.isArray(raw.beats) ? raw.beats : generateBeatGrid(120, timeline.totalDuration, 0)));
  const beats = beatArr
    .map((b) => (typeof b === 'number' ? b : Number(b && (b.time_seconds ?? b.time ?? b.timestamp ?? b.sec))))
    .filter((n) => Number.isFinite(n) && n >= 0);

  return {
    composition_id: String(raw.composition_id || raw.id || container.composition_id || fallback.composition_id),
    name: String(raw.name || raw.title || fallback.name),
    aspect_ratio: ASPECT_PRESETS[aspectRatio] ? aspectRatio : '16:9',
    width,
    height,
    fps,
    duration_sec: Math.max(timeline.totalDuration, Number(raw.duration_sec ?? raw.duration_seconds ?? raw.duration ?? timeline.totalDuration)),
    revision: Number(container.revision ?? raw.revision ?? 1) || 1,
    brand_kit: normalizeBrandKit(raw.brand_kit || raw.brand),
    beat_sync: {
      bpm: clamp(Number(rawBeat.bpm ?? raw.bpm ?? 120), 40, 240),
      offset_sec: Math.max(0, Number(rawBeat.offset_sec ?? rawBeat.offset ?? 0)),
      source: String(rawBeat.source || 'rocko-daw'),
      beats,
    },
    shots,
  };
}

function normalizeEngines(raw) {
  if (!raw || typeof raw !== 'object') return;
  const source =
    raw.engines ||
    raw.render_backends ||
    raw.backends ||
    raw.renderers ||
    raw.external_renderers ||
    raw.tools ||
    null;

  const lookup = new Map();
  if (Array.isArray(source)) {
    for (const item of source) {
      if (!item || typeof item !== 'object') continue;
      const key = String(item.id || item.name || '').toLowerCase();
      if (!key) continue;
      lookup.set(key, {
        available: Boolean(item.available ?? item.installed ?? item.ready),
        detail: String(item.version || item.path || item.detail || (item.available ? 'Ready' : 'Optional · Not installed')),
      });
    }
  } else if (source && typeof source === 'object') {
    for (const [k, v] of Object.entries(source)) {
      const key = k.toLowerCase();
      if (typeof v === 'boolean') {
        lookup.set(key, { available: v, detail: v ? 'Ready' : 'Optional · Not installed' });
      } else if (v && typeof v === 'object') {
        const avail = Boolean(v.available ?? v.installed ?? v.ready);
        lookup.set(key, {
          available: avail,
          detail: String(v.version || v.path || v.status || v.detail || (avail ? 'Ready' : 'Optional · Not installed')),
        });
      }
    }
  }

  state.engines = DEFAULT_ENGINES.map((eng) => {
    const match = lookup.get(eng.id) || lookup.get(eng.name.toLowerCase());
    if (!match) {
      return { ...eng, detail: 'Optional · Not detected' };
    }
    return {
      ...eng,
      available: match.available,
      detail: match.detail,
    };
  });

  const extSource =
    (raw.backends && typeof raw.backends === 'object' ? raw.backends : null) ||
    (raw.external_renderers && typeof raw.external_renderers === 'object' ? raw.external_renderers : null);

  if (extSource && !Array.isArray(extSource)) {
    state.externalEngines = DEFAULT_EXTERNAL_ENGINES.map((def) => {
      const info = extSource[def.id];
      if (!info || typeof info !== 'object') {
        const rb = lookup.get(def.id);
        return {
          ...def,
          shared_apps: [...def.shared_apps],
          installed: Boolean(rb && rb.available),
          ready: Boolean(rb && rb.available),
          source: rb && rb.available ? 'path' : 'none',
        };
      }
      return {
        ...def,
        display_name: String(info.display_name || def.display_name),
        repo: String(info.repo || def.repo),
        upstream_url: String(info.upstream_url || def.upstream_url || ''),
        license: String(info.license || def.license),
        sample_art_license: info.sample_art_license ? String(info.sample_art_license) : def.sample_art_license,
        license_terms: String(info.license_terms || def.license_terms),
        attribution: String(info.attribution || def.attribution),
        shared: Boolean(info.shared ?? def.shared),
        shared_apps: Array.isArray(info.shared_apps) ? info.shared_apps.map(String) : [...def.shared_apps],
        installed: Boolean(info.installed ?? info.ready),
        ready: Boolean(info.ready ?? info.installed),
        managed: Boolean(info.managed),
        source: String(info.source || (info.ready ? 'path' : 'none')),
        installed_path: info.installed_path ? String(info.installed_path) : null,
        install_root: String(info.install_root || ''),
        version: info.version ? String(info.version) : null,
      };
    });
  }

  renderEngineCards();
  renderExternalEngineCards();
}

function getSelectedShot() {
  const shots = state.composition.shots || [];
  if (shots.length === 0) return null;
  const found = shots.find((s) => s.shot_id === state.selectedShotId);
  return found || shots[0];
}

function ensureSelectedShot() {
  const shots = state.composition.shots || [];
  if (shots.length === 0) {
    state.selectedShotId = null;
    return;
  }
  if (!shots.some((s) => s.shot_id === state.selectedShotId)) {
    state.selectedShotId = shots[0].shot_id;
  }
}

function recipeMeta(recipeId) {
  return SHOT_RECIPES.find((r) => r.recipe === recipeId) || SHOT_RECIPES[0];
}

async function callTool(toolName, toolPayload = {}, options = {}) {
  if (!bridge || !state.connected) {
    return { offline: true };
  }
  try {
    const response = await bridge.invoke(toolName, toolPayload, options);
    return { offline: false, data: response };
  } catch (err) {
    if (err instanceof BridgeError && (err.isRevisionConflict || err.status === 409)) {
      showConflictBanner(err);
      showToast('Revision conflict (409) — reload latest composition.', 'error');
    } else {
      const statusTag = err && err.status ? ` [${err.status}]` : '';
      showToast(`${toolName} failed${statusTag}: ${err && err.message ? err.message : String(err)}`, 'error');
    }
    setStatusMessage(`${toolName} error: ${err && err.message ? err.message : String(err)}`);
    throw err;
  }
}

function applyCompositionToWorkspace(comp, keepPlayhead = false) {
  const prevTime = player ? player.currentTime : 0;
  state.composition = comp;
  ensureSelectedShot();

  const existingIdx = state.compositions.findIndex((c) => c.composition_id === comp.composition_id);
  const summary = {
    composition_id: comp.composition_id,
    name: comp.name,
    aspect_ratio: comp.aspect_ratio,
    fps: comp.fps,
    revision: comp.revision,
  };
  if (existingIdx >= 0) {
    state.compositions[existingIdx] = summary;
  } else {
    state.compositions.unshift(summary);
  }

  if (player) {
    player.setComposition(comp);
    player.resizeToContainer(el('stage-viewport'));
    if (keepPlayhead) {
      player.setTime(prevTime);
    } else {
      player.setTime(0);
    }
  }

  renderAll();
}

function renderHeader() {
  const select = el('composition-select');
  if (select) {
    const items = state.compositions.length > 0
      ? state.compositions
      : [{ composition_id: state.composition.composition_id, name: state.composition.name }];
    const opts = items.map((c) => {
      const opt = makeEl('option', {
        value: c.composition_id,
        text: c.name || c.composition_id,
      });
      if (c.composition_id === state.composition.composition_id) {
        opt.selected = true;
      }
      return opt;
    });
    setChildren(select, opts);
  }

  document.querySelectorAll('[data-ratio]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.ratio === state.composition.aspect_ratio);
  });
  document.querySelectorAll('[data-fps]').forEach((btn) => {
    btn.classList.toggle('active', Number(btn.dataset.fps) === Number(state.composition.fps));
  });

  const revPill = el('revision-pill');
  if (revPill) revPill.textContent = `rev ${state.composition.revision || 1}`;

  const bridgePill = el('bridge-pill');
  if (bridgePill) {
    if (state.connected) {
      bridgePill.textContent = state.readOnly ? 'Host (RO)' : 'Connected';
      bridgePill.className = 'pill pill-online';
    } else {
      bridgePill.textContent = 'Preview';
      bridgePill.className = 'pill pill-offline';
    }
  }

  const nameNode = el('stage-comp-name');
  if (nameNode) nameNode.textContent = state.composition.name;

  const resBadge = el('stage-res-badge');
  if (resBadge) {
    resBadge.textContent = `${state.composition.width}x${state.composition.height} @ ${state.composition.fps}fps`;
  }

  const storageEl = el('status-storage');
  if (storageEl) storageEl.textContent = `Storage: ${state.storageRoot}`;

  const dbEl = el('status-db');
  if (dbEl) dbEl.textContent = `DB: ${state.dbHealth}`;
}

function renderRecipePicker() {
  const grid = el('recipe-grid');
  if (!grid) return;
  const cards = SHOT_RECIPES.map((spec) => {
    const btn = makeEl('button', {
      type: 'button',
      className: 'recipe-card',
      title: `Append ${spec.label} shot`,
      dataset: { recipe: spec.recipe },
    });
    const title = makeEl('span', { className: 'recipe-card-title', text: spec.label });
    const tag = makeEl('span', { className: 'recipe-card-tag', text: `+ ${spec.shortTag} · ${spec.defaults.duration}s` });
    setChildren(btn, [title, tag]);
    btn.addEventListener('click', () => handleAddRecipeShot(spec.recipe));
    return btn;
  });
  setChildren(grid, cards);
}

function renderShotSequence() {
  const list = el('shot-list');
  const countBadge = el('shot-count-badge');
  if (!list) return;

  const timeline = computeShotTimeline(state.composition.shots || []);
  if (countBadge) {
    countBadge.textContent = `${timeline.shots.length} ${timeline.shots.length === 1 ? 'shot' : 'shots'}`;
  }

  const items = timeline.shots.map((shot, idx) => {
    const meta = recipeMeta(shot.recipe);
    const card = makeEl('div', {
      className: `shot-item ${shot.shot_id === state.selectedShotId ? 'active' : ''}`.trim(),
      attrs: { role: 'option', 'aria-selected': shot.shot_id === state.selectedShotId ? 'true' : 'false' },
    });

    const top = makeEl('div', { className: 'shot-item-top' });
    const nameEl = makeEl('span', { className: 'shot-item-name', text: `${idx + 1}. ${shot.title}` });
    const actions = makeEl('div', { className: 'shot-item-actions' });

    const upBtn = makeEl('button', { type: 'button', className: 'mini-btn', text: 'Up', title: 'Move shot earlier' });
    upBtn.disabled = idx === 0;
    upBtn.addEventListener('click', (evt) => {
      evt.stopPropagation();
      handleReorderShot(idx, idx - 1);
    });

    const downBtn = makeEl('button', { type: 'button', className: 'mini-btn', text: 'Dn', title: 'Move shot later' });
    downBtn.disabled = idx === timeline.shots.length - 1;
    downBtn.addEventListener('click', (evt) => {
      evt.stopPropagation();
      handleReorderShot(idx, idx + 1);
    });

    setChildren(actions, [upBtn, downBtn]);
    setChildren(top, [nameEl, actions]);

    const bottom = makeEl('div', { className: 'shot-item-meta' });
    const tagEl = makeEl('span', { text: meta.shortTag });
    const timeEl = makeEl('span', { className: 'mono', text: `${shot.start.toFixed(1)}s - ${shot.end.toFixed(1)}s` });
    setChildren(bottom, [tagEl, timeEl]);

    setChildren(card, [top, bottom]);
    card.addEventListener('click', () => {
      state.selectedShotId = shot.shot_id;
      if (player) {
        player.setTime(shot.start + 0.05);
      }
      renderShotSequence();
      renderShotInspector();
      renderTimeline();
    });
    return card;
  });

  setChildren(list, items);
}

function renderShotInspector() {
  const shot = getSelectedShot();
  const fields = [
    'shot-title',
    'shot-recipe',
    'shot-duration',
    'shot-kicker',
    'shot-headline',
    'shot-subtitle',
    'shot-nodes',
    'shot-easing',
    'shot-graph-mode',
    'shot-zoom-from',
    'shot-zoom-to',
  ];

  if (!shot) {
    fields.forEach((id) => {
      const node = el(id);
      if (node) node.disabled = true;
    });
    renderKeyframeList(null);
    return;
  }

  fields.forEach((id) => {
    const node = el(id);
    if (node) node.disabled = false;
  });

  el('shot-title').value = shot.title || '';
  el('shot-recipe').value = shot.recipe || 'product_launch';
  el('shot-duration').value = String(shot.duration ?? 3.5);
  el('shot-kicker').value = shot.kicker || '';
  el('shot-headline').value = shot.headline || '';
  el('shot-subtitle').value = shot.subtitle || '';
  el('shot-nodes').value = Array.isArray(shot.nodes) ? shot.nodes.join(', ') : '';
  el('shot-easing').value = shot.easing || 'easeOutCubic';
  el('shot-graph-mode').value = shot.graph_mode || 'sine_wave';
  el('shot-zoom-from').value = String((shot.camera && shot.camera.zoom_from) ?? 0.96);
  el('shot-zoom-to').value = String((shot.camera && shot.camera.zoom_to) ?? 1.04);

  renderKeyframeList(shot);
}

function renderKeyframeList(shot) {
  const container = el('keyframe-list');
  if (!container) return;
  if (!shot || !Array.isArray(shot.keyframes) || shot.keyframes.length === 0) {
    const empty = makeEl('div', { className: 'section-hint', text: 'No keyframes yet. Click "+ At Playhead" to add a cue.' });
    setChildren(container, [empty]);
    return;
  }

  const rows = shot.keyframes.map((kf, idx) => {
    const row = makeEl('div', { className: 'keyframe-row' });

    const pctInput = makeEl('input', {
      type: 'number',
      className: 'text-input mono',
      value: Math.round(kf.time_pct),
      title: 'Position % inside shot',
      attrs: { min: '0', max: '100', step: '5' },
    });
    pctInput.addEventListener('change', () => {
      kf.time_pct = clamp(Number(pctInput.value) || 0, 0, 100);
      if (player) player.render();
      renderTimeline();
    });

    const propSelect = makeEl('select', { className: 'select-control', title: 'Keyframe property' });
    const propChoices = [
      ['opacity', 'Opacity'],
      ['cameraZoom', 'Cam Zoom'],
      ['titleY', 'Offset Y'],
      ['rotation', 'Rotate deg'],
      ['accentSweep', 'Sweep'],
    ];
    setChildren(
      propSelect,
      propChoices.map(([val, lbl]) => {
        const opt = makeEl('option', { value: val, text: lbl });
        if (val === kf.property) opt.selected = true;
        return opt;
      })
    );
    propSelect.addEventListener('change', () => {
      kf.property = propSelect.value;
      if (player) player.render();
    });

    const valInput = makeEl('input', {
      type: 'number',
      className: 'text-input mono',
      value: kf.value,
      title: 'Keyframe target value',
      attrs: { step: '0.05' },
    });
    valInput.addEventListener('change', () => {
      kf.value = Number(valInput.value) || 0;
      if (player) player.render();
    });

    const delBtn = makeEl('button', {
      type: 'button',
      className: 'mini-btn',
      text: 'x',
      title: 'Remove keyframe',
    });
    delBtn.addEventListener('click', () => {
      shot.keyframes.splice(idx, 1);
      renderKeyframeList(shot);
      renderTimeline();
      if (player) player.render();
    });

    setChildren(row, [pctInput, propSelect, valInput, delBtn]);
    return row;
  });

  setChildren(container, rows);
}

function renderBrandInspector() {
  const presetRow = el('brand-preset-row');
  if (presetRow) {
    const chips = BRAND_PRESETS.map((preset) => {
      const btn = makeEl('button', {
        type: 'button',
        className: 'preset-chip',
        text: preset.name,
      });
      btn.addEventListener('click', () => {
        state.composition.brand_kit = {
          name: preset.name,
          colors: { ...preset.colors },
          fonts: { ...preset.fonts },
          safe_margin_pct: preset.safe_margin_pct,
          intro_style: preset.intro_style,
          outro_style: preset.outro_style,
          logo_path: state.composition.brand_kit.logo_path || '',
        };
        renderBrandInspector();
        if (player) player.render();
        setStatusMessage(`Applied ${preset.name} brand palette to preview.`);
      });
      return btn;
    });
    setChildren(presetRow, chips);
  }

  const bk = state.composition.brand_kit || BRAND_PRESETS[0];
  el('brand-name').value = bk.name || 'Rocko Neon';
  el('brand-bg').value = bk.colors.background || '#080d1a';
  el('brand-surface').value = bk.colors.surface || '#131d35';
  el('brand-primary').value = bk.colors.primary || '#38bdf8';
  el('brand-secondary').value = bk.colors.secondary || '#a855f7';
  el('brand-accent').value = bk.colors.accent || '#22d3ee';
  el('brand-text').value = bk.colors.text || '#f8fafc';
  el('brand-font-heading').value = bk.fonts.heading || BRAND_PRESETS[0].fonts.heading;
  el('brand-font-body').value = bk.fonts.body || BRAND_PRESETS[0].fonts.body;
  el('brand-safe-margin').value = String(bk.safe_margin_pct ?? 6);
  el('brand-intro-style').value = bk.intro_style || 'kinetic_wipe';
  el('brand-logo-path').value = bk.logo_path || '';
}

function renderBeatInspector() {
  const bs = state.composition.beat_sync || { bpm: 120, offset_sec: 0, source: 'rocko-daw', beats: [] };
  el('beat-bpm').value = String(bs.bpm ?? 120);
  el('beat-offset').value = String(bs.offset_sec ?? 0);
  el('beat-source').value = bs.source || 'rocko-daw';
  const markers = Array.isArray(bs.beats) ? bs.beats : [];
  el('beat-markers-text').value = markers.map((n) => Number(n).toFixed(2)).join(', ');
}

function renderEngineCards() {
  const container = el('engine-cards');
  if (!container) return;
  const cards = state.engines.map((eng) => {
    const card = makeEl('div', { className: 'engine-card' });
    const top = makeEl('div', { className: 'engine-card-top' });
    const nameEl = makeEl('span', { className: 'engine-name', text: eng.name });
    const dot = makeEl('span', {
      className: `engine-dot ${eng.available ? 'ready' : 'missing'}`,
      title: eng.available ? 'Available locally' : 'Optional engine not installed',
    });
    setChildren(top, [nameEl, dot]);
    const status = makeEl('span', { className: 'engine-status-text', text: eng.detail });
    setChildren(card, [top, status]);
    return card;
  });
  setChildren(container, cards);
}

function formatEngineSourceBadge(eng) {
  if (!eng.ready) return 'Not Installed';
  if (eng.source === 'shared') return 'Ready · Shared';
  if (eng.source === 'local') return 'Ready · Local';
  if (eng.source === 'path') return 'Ready · PATH';
  return 'Ready';
}

function renderExternalEngineCards() {
  const container = el('external-engine-cards');
  if (!container) return;
  const cards = state.externalEngines.map((eng) => {
    const isBusy = state.busyBackend === eng.id;
    const card = makeEl('div', {
      className: `ext-engine-card ${eng.ready ? 'ready' : ''}`.trim(),
      dataset: { backend: eng.id },
    });

    const head = makeEl('div', { className: 'ext-engine-head' });
    const title = makeEl('span', { className: 'ext-engine-title', text: eng.display_name });
    const badge = makeEl('span', {
      className: `ext-status-badge ${eng.ready ? 'ready' : 'missing'}`,
      text: isBusy ? 'Working...' : formatEngineSourceBadge(eng),
    });
    setChildren(head, [title, badge]);

    const meta = makeEl('div', { className: 'ext-engine-meta' });
    const licLabel = eng.sample_art_license ? `${eng.license} + ${eng.sample_art_license}` : eng.license;
    const licPill = makeEl('span', { className: 'ext-license-pill', text: licLabel });
    const repoText = makeEl('span', { className: 'mono', text: eng.repo });
    const sharedNodes = [];
    if (eng.shared) {
      const siblings = eng.shared_apps.filter((a) => a !== APP_ID);
      sharedNodes.push(
        makeEl('span', {
          className: 'ext-shared-pill',
          text: siblings.length > 0 ? `Shared: ${siblings.join(', ')}` : 'Shared runtime',
        })
      );
    }
    setChildren(meta, [licPill, repoText, ...sharedNodes]);

    const detailLines = [];
    if (eng.ready) {
      const verPart = eng.version ? `v: ${eng.version}` : `source: ${eng.source}`;
      const pathPart = eng.installed_path ? ` · ${eng.installed_path}` : '';
      detailLines.push(`${verPart}${pathPart}`);
    } else if (eng.install_root) {
      detailLines.push(`Target: ${eng.install_root}`);
    } else {
      detailLines.push('Opt-in download · Explicit license consent required');
    }
    const detail = makeEl('div', { className: 'ext-engine-detail mono', text: detailLines.join(' ') });

    const actions = makeEl('div', { className: 'ext-engine-actions' });
    const installBtn = makeEl('button', {
      type: 'button',
      className: eng.ready ? 'btn btn-ghost btn-sm' : 'btn btn-primary btn-sm',
      text: eng.ready ? 'Reinstall' : 'Install',
      title: `Review ${eng.license} license and install ${eng.display_name}`,
    });
    installBtn.disabled = isBusy || state.readOnly;
    installBtn.addEventListener('click', () => openInstallLicenseModal(eng));

    const removeBtn = makeEl('button', {
      type: 'button',
      className: 'btn btn-danger btn-sm',
      text: 'Remove',
      title: eng.managed
        ? `Remove managed ${eng.display_name} installation`
        : (eng.source === 'path'
          ? 'PATH installations are protected and cannot be removed here'
          : 'No managed installation to remove'),
    });
    removeBtn.disabled = isBusy || state.readOnly || !eng.managed;
    removeBtn.addEventListener('click', () => openRemoveEngineModal(eng));

    setChildren(actions, [installBtn, removeBtn]);
    setChildren(card, [head, meta, detail, actions]);
    return card;
  });
  setChildren(container, cards);
}

function updateRaeaExtraVisibility() {
  const sel = el('render-exec-backend');
  const box = el('raea-extra-controls');
  if (!sel || !box) return;
  box.classList.toggle('hidden', sel.value !== 'raea');
}

function setRenderExecResult(ok, lines) {
  const box = el('render-exec-result');
  if (!box) return;
  box.className = `render-exec-result ${ok ? 'ok' : 'err'}`;
  const nodes = (Array.isArray(lines) ? lines : [String(lines || '')]).map((line) =>
    makeEl('div', { className: 'mono', text: line })
  );
  setChildren(box, nodes);
  box.classList.remove('hidden');
}

function openInstallLicenseModal(eng) {
  const form = makeEl('form', { className: 'inspector-form' });
  const licLabel = eng.sample_art_license ? `${eng.license} + ${eng.sample_art_license}` : eng.license;
  const repoDisplay = eng.upstream_url || `github.com/${eng.repo}`;

  const metaBox = makeEl('div', { className: 'license-modal-meta' });
  setChildren(metaBox, [
    makeEl('div', { text: `Engine: ${eng.display_name} (${eng.id})` }),
    makeEl('div', { className: 'mono', text: `Upstream: ${repoDisplay}` }),
    makeEl('div', { text: `License: ${licLabel}` }),
    makeEl('div', { text: `Attribution: ${eng.attribution}` }),
  ]);

  const terms = makeEl('p', { className: 'license-modal-terms', text: eng.license_terms });
  const extraNodes = [];
  if (eng.shared) {
    const siblings = eng.shared_apps.filter((a) => a !== APP_ID);
    extraNodes.push(
      makeEl('div', {
        className: 'license-modal-warning',
        text: `Shared runtime storage: installs once into _shared_runtimes/${eng.id} and is shared with ${siblings.join(', ') || 'sibling Rocko apps'}.`,
      })
    );
  }

  const consentLabel = makeEl('label', { className: 'checkbox-row' });
  const consentBox = makeEl('input', { type: 'checkbox', attrs: { id: 'modal-accept-license-cb' } });
  const consentText = makeEl('span', {
    text: `I have reviewed and explicitly accept the ${licLabel} license terms for ${eng.display_name}.`,
  });
  setChildren(consentLabel, [consentBox, consentText]);

  const actions = makeEl('div', { className: 'form-actions' });
  const confirmBtn = makeEl('button', {
    type: 'submit',
    className: 'btn btn-primary',
    text: 'Accept License & Install',
  });
  confirmBtn.disabled = true;
  consentBox.addEventListener('change', () => {
    confirmBtn.disabled = !consentBox.checked;
  });

  const cancelBtn = makeEl('button', { type: 'button', className: 'btn btn-ghost', text: 'Cancel' });
  cancelBtn.addEventListener('click', closeModal);
  setChildren(actions, [confirmBtn, cancelBtn]);

  setChildren(form, [metaBox, terms, ...extraNodes, consentLabel, actions]);

  form.addEventListener('submit', async (evt) => {
    evt.preventDefault();
    if (!consentBox.checked) return;
    closeModal();
    await handleInstallBackend(eng, Boolean(eng.ready));
  });

  openModal(`License Acceptance — ${eng.display_name}`, [form]);
}

async function handleInstallBackend(eng, forceReinstall = false) {
  state.busyBackend = eng.id;
  renderExternalEngineCards();
  setStatusMessage(`Installing ${eng.display_name} (${eng.license})...`);
  try {
    const payload = {
      backend: eng.id,
      accept_license: true,
    };
    if (forceReinstall) {
      payload.force = true;
    }
    const res = await callTool('backend_install', payload, { timeoutMs: 300000 });
    if (!res.offline && res.data) {
      setPipelineOutput(res.data);
      const reuseMsg = res.data.reused ? ' (reused existing verified runtime)' : '';
      showToast(`Installed ${eng.display_name}${reuseMsg}.`, 'success');
      setStatusMessage(`${eng.display_name} ready at ${res.data.installed_path || res.data.install_root}.`);
      await handleRuntimeProbe();
    } else {
      setPipelineOutput({
        mode: 'offline_preview',
        tool: 'backend_install',
        backend: eng.id,
        accept_license: true,
        note: 'Connect host bridge to execute real downloads and verification.',
      });
      showToast('Host bridge required for real engine installation.', 'info');
    }
  } catch (err) {
    setPipelineOutput({
      ok: false,
      tool: 'backend_install',
      backend: eng.id,
      code: err && err.code ? err.code : 'install_error',
      error: err && err.message ? err.message : String(err),
      details: err && err.details ? err.details : null,
    });
  } finally {
    state.busyBackend = null;
    renderExternalEngineCards();
  }
}

function openRemoveEngineModal(eng) {
  const box = makeEl('div', { className: 'inspector-form' });
  const msg = makeEl('p', {
    className: 'license-modal-terms',
    text: `Remove verified managed installation of ${eng.display_name} (${eng.install_root || eng.id})? PATH installations are never removed.`,
  });
  const nodes = [msg];
  if (eng.shared) {
    const siblings = eng.shared_apps.filter((a) => a !== APP_ID);
    nodes.push(
      makeEl('div', {
        className: 'license-modal-warning',
        text: `Shared runtime impact: removing ${eng.display_name} also removes it for ${siblings.join(', ')}.`,
      })
    );
  }
  const actions = makeEl('div', { className: 'form-actions' });
  const confirmBtn = makeEl('button', { type: 'button', className: 'btn btn-danger', text: 'Confirm Remove' });
  const cancelBtn = makeEl('button', { type: 'button', className: 'btn btn-ghost', text: 'Cancel' });
  cancelBtn.addEventListener('click', closeModal);
  confirmBtn.addEventListener('click', async () => {
    closeModal();
    await handleRemoveBackend(eng);
  });
  setChildren(actions, [confirmBtn, cancelBtn]);
  nodes.push(actions);
  setChildren(box, nodes);
  openModal(`Remove ${eng.display_name}`, [box]);
}

async function handleRemoveBackend(eng) {
  state.busyBackend = eng.id;
  renderExternalEngineCards();
  setStatusMessage(`Removing managed ${eng.display_name} runtime...`);
  try {
    const res = await callTool('backend_remove', { backend: eng.id });
    if (!res.offline && res.data) {
      setPipelineOutput(res.data);
      const warn = res.data.shared_impact_warning ? ` ${res.data.shared_impact_warning}` : '';
      showToast(`Removed ${eng.display_name}.${warn}`, 'success');
      setStatusMessage(`Removed managed ${eng.display_name} runtime.`);
      await handleRuntimeProbe();
    } else {
      setPipelineOutput({
        mode: 'offline_preview',
        tool: 'backend_remove',
        backend: eng.id,
        note: 'Connect host bridge to remove managed runtimes.',
      });
    }
  } catch (err) {
    setPipelineOutput({
      ok: false,
      tool: 'backend_remove',
      backend: eng.id,
      code: err && err.code ? err.code : 'remove_error',
      error: err && err.message ? err.message : String(err),
    });
  } finally {
    state.busyBackend = null;
    renderExternalEngineCards();
  }
}

async function handleRenderExecute() {
  const backendSel = el('render-exec-backend');
  const outInput = el('render-exec-output');
  const checkInput = el('render-exec-run-check');
  const tsxInput = el('render-exec-tsx');
  const renderBtn = el('btn-render-execute');

  const backend = (backendSel && backendSel.value) || 'raea';
  const outputName = ((outInput && outInput.value) || 'out.mp4').trim() || 'out.mp4';
  if (/[/\\:]|\.\./.test(outputName)) {
    showToast('Output filename must be a simple filename without path separators or "..".', 'error');
    return;
  }

  const payload = {
    composition_id: state.composition.composition_id,
    backend,
    output_name: outputName,
  };
  if (backend === 'raea') {
    if (checkInput && checkInput.checked) {
      payload.run_check = true;
    }
    const customTsx = tsxInput ? tsxInput.value.trim() : '';
    if (customTsx) {
      payload.tsx_source = customTsx;
    }
  }

  state.isRendering = true;
  if (renderBtn) {
    renderBtn.disabled = true;
    renderBtn.textContent = `Rendering via ${backend}...`;
  }
  setStatusMessage(`Executing live render with ${backend}...`);

  try {
    const res = await callTool('render_execute', payload, { timeoutMs: 300000 });
    if (!res.offline && res.data) {
      const d = res.data;
      setPipelineOutput(d);
      const summary = [
        `Rendered (${d.output_format || 'mp4'}) via ${d.backend}`,
        `Output: ${d.output_path || d.frames_dir || 'n/a'}`,
        `Size: ${d.size_bytes ?? 0} bytes · Duration: ${d.duration_seconds ?? '?'}s${d.duration_measured ? ' (measured)' : ' (est)'}`,
      ];
      if (d.frame_count) {
        summary.push(`Frames: ${d.frame_count}${d.fallback_reason ? ` · Fallback: ${d.fallback_reason}` : ''}`);
      }
      setRenderExecResult(true, summary);
      showToast(`Render complete via ${d.backend}.`, 'success');
      setStatusMessage(`Render complete: ${d.output_path || d.job_dir}`);
    } else {
      const preview = {
        mode: 'offline_preview',
        tool: 'render_execute',
        ...payload,
        note: 'Connect host bridge to execute live rendering.',
      };
      setPipelineOutput(preview);
      setRenderExecResult(false, ['Host bridge not connected — live rendering runs via the host backend.']);
      showToast('Host bridge required for live video rendering.', 'info');
    }
  } catch (err) {
    const msg = err && err.message ? err.message : String(err);
    const code = err && err.code ? err.code : 'render_error';
    setRenderExecResult(false, [`Render failed [${code}]: ${msg}`]);
    setPipelineOutput({
      ok: false,
      tool: 'render_execute',
      backend,
      code,
      error: msg,
      details: err && err.details ? err.details : null,
    });
  } finally {
    state.isRendering = false;
    if (renderBtn) {
      renderBtn.disabled = false;
      renderBtn.textContent = 'Render Video Now';
    }
  }
}

function renderTimeline() {
  const wrap = el('timeline-canvas-wrap');
  const ruler = el('timeline-ruler');
  const beatTrack = el('beat-track');
  const shotsTrack = el('shots-track');
  const cuesTrack = el('cues-track');
  if (!wrap || !ruler || !beatTrack || !shotsTrack || !cuesTrack) return;

  const timeline = computeShotTimeline(state.composition.shots || []);
  const total = timeline.totalDuration;
  const pxPerSec = state.timelineZoomPxPerSec;
  const laneWidth = Math.max(520, Math.ceil(total * pxPerSec) + 40);
  wrap.style.width = `${laneWidth + 58}px`;

  // Ruler ticks
  const ticks = [];
  const stepSec = pxPerSec < 50 ? 2 : 1;
  for (let s = 0; s <= Math.ceil(total); s += stepSec) {
    const tick = makeEl('div', {
      className: 'ruler-tick mono',
      text: `${s}s`,
    });
    tick.style.left = `${Math.round(s * pxPerSec)}px`;
    ticks.push(tick);
  }
  setChildren(ruler, ticks);

  // Beat markers
  const beats = (state.composition.beat_sync && state.composition.beat_sync.beats) || [];
  const beatNodes = beats.map((b, idx) => {
    const marker = makeEl('div', {
      className: `beat-marker ${idx % 4 === 0 ? 'downbeat' : ''}`.trim(),
      title: `Beat ${idx + 1} at ${Number(b).toFixed(2)}s`,
    });
    marker.style.left = `${Math.round(Number(b) * pxPerSec)}px`;
    marker.addEventListener('click', (evt) => {
      evt.stopPropagation();
      if (player) {
        player.pause();
        player.setTime(Number(b));
      }
    });
    return marker;
  });
  setChildren(beatTrack, beatNodes);

  // Shot clips
  const clipNodes = timeline.shots.map((shot) => {
    const meta = recipeMeta(shot.recipe);
    const clip = makeEl('div', {
      className: `timeline-clip ${shot.shot_id === state.selectedShotId ? 'active' : ''}`.trim(),
      title: `${shot.title} (${shot.duration.toFixed(2)}s)`,
    });
    clip.style.left = `${Math.round(shot.start * pxPerSec)}px`;
    clip.style.width = `${Math.max(24, Math.round(shot.duration * pxPerSec) - 2)}px`;
    clip.style.background = meta.color;

    const titleEl = makeEl('span', { className: 'timeline-clip-title', text: shot.title });
    const durEl = makeEl('span', { className: 'timeline-clip-dur mono', text: `${shot.duration.toFixed(1)}s` });
    setChildren(clip, [titleEl, durEl]);

    clip.addEventListener('click', () => {
      state.selectedShotId = shot.shot_id;
      if (player) {
        player.setTime(shot.start + 0.05);
      }
      renderShotSequence();
      renderShotInspector();
      renderTimeline();
    });
    return clip;
  });
  setChildren(shotsTrack, clipNodes);

  // Keyframe cue diamonds for all shots (highlighting selected)
  const cueNodes = [];
  for (const shot of timeline.shots) {
    const kfs = Array.isArray(shot.keyframes) ? shot.keyframes : [];
    for (const kf of kfs) {
      const t = shot.start + (clamp(Number(kf.time_pct) || 0, 0, 100) / 100) * shot.duration;
      const diamond = makeEl('div', {
        className: 'cue-diamond',
        title: `${shot.title}: ${kf.property}=${kf.value} @ ${t.toFixed(2)}s`,
      });
      diamond.style.left = `${Math.round(t * pxPerSec)}px`;
      diamond.addEventListener('click', (evt) => {
        evt.stopPropagation();
        state.selectedShotId = shot.shot_id;
        if (player) {
          player.pause();
          player.setTime(t);
        }
        renderShotSequence();
        renderShotInspector();
        renderTimeline();
      });
      cueNodes.push(diamond);
    }
  }
  setChildren(cuesTrack, cueNodes);

  updatePlayheadPosition(player ? player.currentTime : 0, total);
}

function updatePlayheadPosition(timeSec, totalDuration) {
  const playhead = el('playhead');
  const ruler = el('timeline-ruler');
  const px = 58 + Math.round(timeSec * state.timelineZoomPxPerSec);
  if (playhead) {
    playhead.style.left = `${px}px`;
  }
  if (ruler) {
    const pct = totalDuration > 0 ? Math.round((timeSec / totalDuration) * 100) : 0;
    ruler.setAttribute('aria-valuenow', String(clamp(pct, 0, 100)));
  }
}

function renderAll() {
  renderHeader();
  renderShotSequence();
  renderShotInspector();
  renderBrandInspector();
  renderBeatInspector();
  renderTimeline();
  renderEngineCards();
  renderExternalEngineCards();
  updateRaeaExtraVisibility();
}

function onPlayerFrame(info) {
  const fps = Number(state.composition.fps) || 60;
  const tcCurr = el('timecode-current');
  const tcTot = el('timecode-total');
  const frameEl = el('stage-frame-counter');
  const fpsEl = el('stage-fps-meter');
  const shotBadge = el('stage-shot-badge');

  if (tcCurr) tcCurr.textContent = formatTimecode(info.currentTime, fps);
  if (tcTot) tcTot.textContent = formatTimecode(info.totalDuration, fps);
  if (frameEl) {
    const curF = String(Math.floor(info.currentTime * fps)).padStart(4, '0');
    const totF = String(Math.floor(info.totalDuration * fps)).padStart(4, '0');
    frameEl.textContent = `F ${curF} / ${totF}`;
  }
  if (fpsEl) fpsEl.textContent = `${info.measuredFps.toFixed(1)} fps`;
  if (shotBadge) {
    shotBadge.textContent = info.activeShot ? info.activeShot.title : 'No shot';
  }
  updatePlayheadPosition(info.currentTime, info.totalDuration);
}

function onPlayStateChange(isPlaying) {
  const btn = el('btn-play-pause');
  if (btn) btn.textContent = isPlaying ? 'Pause' : 'Play';
}

function readShotFormIntoObject(targetShot) {
  const nodesText = el('shot-nodes').value || '';
  const nodes = nodesText
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);

  return {
    ...targetShot,
    title: el('shot-title').value.trim() || targetShot.title,
    recipe: el('shot-recipe').value || targetShot.recipe,
    duration: clamp(Number(el('shot-duration').value) || targetShot.duration, 0.5, 60),
    kicker: el('shot-kicker').value.trim(),
    headline: el('shot-headline').value.trim(),
    subtitle: el('shot-subtitle').value.trim(),
    nodes: nodes.length > 0 ? nodes : targetShot.nodes,
    easing: el('shot-easing').value || 'easeOutCubic',
    graph_mode: el('shot-graph-mode').value || 'sine_wave',
    camera: {
      zoom_from: clamp(Number(el('shot-zoom-from').value) || 1, 0.5, 2.5),
      zoom_to: clamp(Number(el('shot-zoom-to').value) || 1, 0.5, 2.5),
      pan_x: (targetShot.camera && targetShot.camera.pan_x) || 0,
      pan_y: (targetShot.camera && targetShot.camera.pan_y) || 0,
    },
  };
}

function previewLiveShotEdit() {
  const shot = getSelectedShot();
  if (!shot) return;
  const updated = readShotFormIntoObject(shot);
  const idx = state.composition.shots.findIndex((s) => s.shot_id === shot.shot_id);
  if (idx >= 0) {
    state.composition.shots[idx] = updated;
    if (player) player.setComposition(state.composition);
    renderTimeline();
  }
}

async function handleSaveShot(evt) {
  if (evt) evt.preventDefault();
  const shot = getSelectedShot();
  if (!shot) return;
  const updated = readShotFormIntoObject(shot);
  const idx = state.composition.shots.findIndex((s) => s.shot_id === shot.shot_id);
  if (idx >= 0) {
    state.composition.shots[idx] = updated;
  }

  try {
    const res = await callTool('shot_edit', {
      composition_id: state.composition.composition_id,
      expected_revision: state.composition.revision,
      action: 'update',
      shot_id: updated.shot_id,
      shot: updated,
    });
    if (!res.offline && res.data) {
      if (res.data.composition) {
        applyCompositionToWorkspace(normalizeComposition(res.data), true);
      } else if (typeof res.data.revision === 'number') {
        state.composition.revision = res.data.revision;
      }
      hideConflictBanner();
      showToast(`Saved shot "${updated.title}" (rev ${state.composition.revision}).`, 'success');
    } else {
      state.composition.revision += 1;
      showToast(`Updated "${updated.title}" in preview mode.`, 'success');
    }
    if (player) player.setComposition(state.composition);
    renderAll();
  } catch (_err) {
    // Error handled in callTool
  }
}

function computeNextShotStartFrame(existingShots, newDurationSec) {
  const fps = Number(state.composition.fps) === 30 ? 30 : 60;
  const compDurationFrames = Math.max(
    1,
    Math.round((Number(state.composition.duration_sec) || 30) * fps)
  );
  const durFrames = Math.max(1, Math.round((Number(newDurationSec) || 3) * fps));
  let cursor = 0;
  let maxEnd = 0;
  for (const s of existingShots || []) {
    const sDur = Number.isInteger(s.duration_frames) && s.duration_frames >= 1
      ? s.duration_frames
      : Math.max(1, Math.round((Number(s.duration) || 3) * fps));
    const sStart = Number.isInteger(s.start_frame) && s.start_frame >= 0
      ? s.start_frame
      : cursor;
    const sEnd = sStart + sDur;
    if (sEnd > maxEnd) maxEnd = sEnd;
    cursor = Math.max(cursor + sDur, sEnd);
  }
  return Math.max(0, Math.min(maxEnd, compDurationFrames - durFrames));
}

async function handleAddRecipeShot(recipeId) {
  const newShot = createShotFromRecipe(recipeId, state.composition.shots.length + 1);
  newShot.start_frame = computeNextShotStartFrame(state.composition.shots, newShot.duration);
  state.composition.shots.push(newShot);
  state.selectedShotId = newShot.shot_id;

  try {
    const res = await callTool('shot_edit', {
      composition_id: state.composition.composition_id,
      expected_revision: state.composition.revision,
      action: 'add',
      shot: newShot,
    });
    if (!res.offline && res.data) {
      if (res.data.composition) {
        applyCompositionToWorkspace(normalizeComposition(res.data), true);
      } else if (typeof res.data.revision === 'number') {
        state.composition.revision = res.data.revision;
      }
      hideConflictBanner();
    } else {
      state.composition.revision += 1;
    }
    const tl = computeShotTimeline(state.composition.shots);
    const added = tl.shots.find((s) => s.shot_id === newShot.shot_id) || tl.shots[tl.shots.length - 1];
    if (player) {
      player.setComposition(state.composition);
      if (added) player.setTime(added.start + 0.05);
    }
    renderAll();
    showToast(`Added ${recipeMeta(recipeId).label} shot.`, 'success');
  } catch (_err) {
    // Revert optimistic append on server failure
    state.composition.shots = state.composition.shots.filter((s) => s.shot_id !== newShot.shot_id);
    ensureSelectedShot();
    renderAll();
  }
}

async function handleDuplicateShot() {
  const shot = getSelectedShot();
  if (!shot) return;
  const copy = {
    ...shot,
    shot_id: `shot_copy_${Date.now().toString(36)}`,
    title: `${shot.title} Copy`,
    start_frame: computeNextShotStartFrame(state.composition.shots, shot.duration),
    nodes: [...(shot.nodes || [])],
    camera: { ...(shot.camera || {}) },
    keyframes: (shot.keyframes || []).map((k, i) => ({ ...k, id: `kf_copy_${Date.now().toString(36)}_${i}` })),
  };
  state.composition.shots.push(copy);
  state.selectedShotId = copy.shot_id;

  try {
    const res = await callTool('shot_edit', {
      composition_id: state.composition.composition_id,
      expected_revision: state.composition.revision,
      action: 'add',
      shot: copy,
    });
    if (!res.offline && res.data) {
      if (res.data.composition) {
        applyCompositionToWorkspace(normalizeComposition(res.data), true);
      } else if (typeof res.data.revision === 'number') {
        state.composition.revision = res.data.revision;
      }
      hideConflictBanner();
    } else {
      state.composition.revision += 1;
    }
    if (player) player.setComposition(state.composition);
    renderAll();
    showToast(`Duplicated "${shot.title}".`, 'success');
  } catch (_err) {
    state.composition.shots = state.composition.shots.filter((s) => s.shot_id !== copy.shot_id);
    ensureSelectedShot();
    renderAll();
  }
}

async function handleDeleteShot() {
  const shot = getSelectedShot();
  if (!shot) return;
  if (state.composition.shots.length <= 1) {
    showToast('Keep at least one shot in the composition.', 'error');
    return;
  }
  const prevShots = [...state.composition.shots];
  state.composition.shots = state.composition.shots.filter((s) => s.shot_id !== shot.shot_id);
  ensureSelectedShot();

  try {
    const res = await callTool('shot_edit', {
      composition_id: state.composition.composition_id,
      expected_revision: state.composition.revision,
      action: 'delete',
      shot_id: shot.shot_id,
    });
    if (!res.offline && res.data) {
      if (res.data.composition) {
        applyCompositionToWorkspace(normalizeComposition(res.data), true);
      } else if (typeof res.data.revision === 'number') {
        state.composition.revision = res.data.revision;
      }
      hideConflictBanner();
    } else {
      state.composition.revision += 1;
    }
    if (player) player.setComposition(state.composition);
    renderAll();
    showToast(`Deleted "${shot.title}".`, 'success');
  } catch (_err) {
    state.composition.shots = prevShots;
    ensureSelectedShot();
    renderAll();
  }
}

async function handleReorderShot(fromIdx, toIdx) {
  const shots = state.composition.shots;
  if (toIdx < 0 || toIdx >= shots.length) return;
  const prevShots = [...shots];
  const [moved] = shots.splice(fromIdx, 1);
  shots.splice(toIdx, 0, moved);
  const order = shots.map((s) => s.shot_id);

  try {
    const res = await callTool('shot_edit', {
      composition_id: state.composition.composition_id,
      expected_revision: state.composition.revision,
      action: 'reorder',
      order,
    });
    if (!res.offline && res.data) {
      if (res.data.composition) {
        applyCompositionToWorkspace(normalizeComposition(res.data), true);
      } else if (typeof res.data.revision === 'number') {
        state.composition.revision = res.data.revision;
      }
      hideConflictBanner();
    } else {
      state.composition.revision += 1;
    }
    if (player) player.setComposition(state.composition);
    renderAll();
  } catch (_err) {
    state.composition.shots = prevShots;
    renderAll();
  }
}

function handleAddKeyframeAtPlayhead() {
  const shot = getSelectedShot();
  if (!shot) return;
  const tl = computeShotTimeline(state.composition.shots);
  const timed = tl.shots.find((s) => s.shot_id === shot.shot_id);
  const t = player ? player.currentTime : 0;
  let pct = 50;
  if (timed) {
    pct = Math.round(clamp((t - timed.start) / Math.max(0.01, timed.duration), 0, 1) * 100);
  }
  if (!Array.isArray(shot.keyframes)) shot.keyframes = [];
  shot.keyframes.push({
    id: `kf_${Date.now().toString(36)}`,
    time_pct: pct,
    property: 'cameraZoom',
    value: 1.06,
    easing: 'easeOutCubic',
  });
  renderKeyframeList(shot);
  renderTimeline();
  if (player) player.render();
  setStatusMessage(`Added keyframe cue at ${pct}% of "${shot.title}". Click Save Shot to persist.`);
}

function readBrandKitForm() {
  return {
    name: el('brand-name').value.trim() || 'Rocko Neon',
    colors: {
      background: el('brand-bg').value,
      surface: el('brand-surface').value,
      primary: el('brand-primary').value,
      secondary: el('brand-secondary').value,
      accent: el('brand-accent').value,
      text: el('brand-text').value,
    },
    fonts: {
      heading: el('brand-font-heading').value,
      body: el('brand-font-body').value,
      mono: 'ui-monospace, SFMono-Regular, Menlo, monospace',
    },
    safe_margin_pct: clamp(Number(el('brand-safe-margin').value) || 6, 2, 15),
    intro_style: el('brand-intro-style').value || 'kinetic_wipe',
    outro_style: 'clean_fade',
    logo_path: el('brand-logo-path').value.trim(),
  };
}

function previewLiveBrandEdit() {
  state.composition.brand_kit = readBrandKitForm();
  if (player) player.render();
}

async function handleSaveBrandKit(evt) {
  if (evt) evt.preventDefault();
  const brandKit = readBrandKitForm();
  if (brandKit.logo_path && isBlockedDrivePath(brandKit.logo_path)) {
    showToast('Logo path must stay off Windows drive letters and cannot contain "..".', 'error');
    return;
  }
  state.composition.brand_kit = brandKit;
  if (player) player.render();

  const payload = {
    name: brandKit.name,
    brand_kit: serializeBrandKitForBackend(brandKit),
  };
  if (state.composition.composition_id) {
    payload.composition_id = state.composition.composition_id;
    payload.expected_revision = state.composition.revision;
  }

  try {
    const res = await callTool('brand_kit_save', payload);
    if (!res.offline && res.data) {
      if (res.data.composition) {
        applyCompositionToWorkspace(normalizeComposition(res.data), true);
      } else if (typeof res.data.revision === 'number') {
        state.composition.revision = res.data.revision;
      }
      showToast(`Saved Brand Kit "${brandKit.name}".`, 'success');
    } else {
      showToast(`Applied Brand Kit "${brandKit.name}" locally.`, 'success');
    }
    renderHeader();
  } catch (_err) {
    // Handled by callTool
  }
}

function parseBeatMarkersInput() {
  const raw = el('beat-markers-text').value || '';
  return raw
    .split(/[\s,]+/)
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isFinite(n) && n >= 0)
    .sort((a, b) => a - b);
}

function handleGenerateBeatGrid() {
  const bpm = clamp(Number(el('beat-bpm').value) || 120, 40, 240);
  const offset = Math.max(0, Number(el('beat-offset').value) || 0);
  const total = computeShotTimeline(state.composition.shots).totalDuration;
  const beats = generateBeatGrid(bpm, total, offset);
  state.composition.beat_sync = {
    bpm,
    offset_sec: offset,
    source: el('beat-source').value || 'rocko-daw',
    beats,
  };
  renderBeatInspector();
  renderTimeline();
  if (player) player.render();
  setStatusMessage(`Generated ${beats.length} beat markers at ${bpm} BPM.`);
}

function handleTapTempo() {
  const now = Date.now();
  if (state.tapTimestamps.length > 0 && now - state.tapTimestamps[state.tapTimestamps.length - 1] > 2200) {
    state.tapTimestamps = [];
  }
  state.tapTimestamps.push(now);
  if (state.tapTimestamps.length > 6) {
    state.tapTimestamps.shift();
  }
  if (state.tapTimestamps.length >= 2) {
    let sum = 0;
    for (let i = 1; i < state.tapTimestamps.length; i += 1) {
      sum += state.tapTimestamps[i] - state.tapTimestamps[i - 1];
    }
    const avgMs = sum / (state.tapTimestamps.length - 1);
    const bpm = clamp(Math.round((60000 / avgMs) * 2) / 2, 40, 240);
    el('beat-bpm').value = String(bpm);
    handleGenerateBeatGrid();
  }
}

function snapShotsToBeats() {
  const beats = parseBeatMarkersInput();
  if (beats.length < 2) {
    showToast('Generate or paste beat markers before snapping cuts.', 'error');
    return;
  }
  const bpm = clamp(Number(el('beat-bpm').value) || 120, 40, 240);
  const beatDur = 60 / bpm;
  for (const shot of state.composition.shots) {
    const beatsCount = Math.max(2, Math.round(shot.duration / beatDur));
    shot.duration = Math.round(beatsCount * beatDur * 1000) / 1000;
  }
  if (player) player.setComposition(state.composition);
  renderAll();
  showToast('Snapped shot boundaries to beat grid.', 'success');
}

async function handleAttachBeatSync(evt) {
  if (evt) evt.preventDefault();
  const bpm = clamp(Number(el('beat-bpm').value) || 120, 40, 240);
  const offset = Math.max(0, Number(el('beat-offset').value) || 0);
  const source = el('beat-source').value || 'rocko-daw';
  const beats = parseBeatMarkersInput();

  state.composition.beat_sync = { bpm, offset_sec: offset, source, beats };
  renderTimeline();

  try {
    const maxDur = Number(state.composition.duration_sec) || computeShotTimeline(state.composition.shots).totalDuration;
    const boundedBeats = beats.filter((t) => Number.isFinite(t) && t >= 0 && t <= maxDur);
    const beatPayload = {
      composition_id: state.composition.composition_id,
      expected_revision: state.composition.revision,
      bpm,
      snap_cuts: false,
    };
    if (boundedBeats.length > 0) {
      beatPayload.timestamps = boundedBeats;
    }
    const res = await callTool('beat_sync_attach', beatPayload);
    if (!res.offline && res.data) {
      if (res.data.composition) {
        applyCompositionToWorkspace(normalizeComposition(res.data), true);
      } else if (typeof res.data.revision === 'number') {
        state.composition.revision = res.data.revision;
      }
      hideConflictBanner();
      showToast(`Attached ${beats.length} beat markers (${bpm} BPM).`, 'success');
    } else {
      showToast(`Applied ${beats.length} beat markers in preview mode.`, 'success');
    }
    renderHeader();
  } catch (_err) {
    // Handled in callTool
  }
}

function getValidatedOutputDir() {
  const dir = (el('export-output-dir').value || '').trim();
  if (!dir) {
    showToast('Enter an output directory off Windows drive letters.', 'error');
    return null;
  }
  if (isBlockedDrivePath(dir)) {
    showToast('Output directory must be under an allowed Linux path (never drive-letter or "..").', 'error');
    return null;
  }
  return dir;
}

async function handleExportHtmlMotion() {
  const outputDir = getValidatedOutputDir();
  if (!outputDir) return;
  try {
    const res = await callTool('export_html_motion', {
      composition_id: state.composition.composition_id,
      output_dir: outputDir,
    });
    if (!res.offline && res.data) {
      setPipelineOutput(res.data);
      showToast('Compiled self-contained HTML motion deliverable.', 'success');
    } else {
      const html = buildStandaloneHtmlMotion(state.composition);
      setPipelineOutput({
        mode: 'offline_preview',
        tool: 'export_html_motion',
        output_dir: outputDir,
        byte_size: html.length,
        note: 'Connect host bridge to write directly to disk, or click Download Local HTML.',
      });
      showToast('Preview HTML compiled (use Download Local HTML to save).', 'info');
    }
  } catch (_err) {
    // Handled in callTool
  }
}

function handleDownloadLocalHtml() {
  const html = buildStandaloneHtmlMotion(state.composition);
  const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  const slug = String(state.composition.name || 'motion')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '') || 'motion';
  link.href = url;
  link.download = `${slug}-motion.html`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 1500);
  setStatusMessage(`Downloaded offline deliverable "${slug}-motion.html" (${html.length} bytes).`);
  showToast(`Downloaded ${slug}-motion.html`, 'success');
}

async function handleRenderPlan() {
  const outputDir = getValidatedOutputDir();
  if (!outputDir) return;
  const backend = el('render-backend-select').value || 'ffmpeg';
  try {
    const res = await callTool('render_plan', {
      composition_id: state.composition.composition_id,
      output_dir: outputDir,
      backend,
    });
    if (!res.offline && res.data) {
      setPipelineOutput(res.data);
      showToast(`Generated ${backend} render plan.`, 'success');
    } else {
      setPipelineOutput({
        mode: 'offline_preview',
        tool: 'render_plan',
        composition_id: state.composition.composition_id,
        backend,
        resolution: `${state.composition.width}x${state.composition.height}`,
        fps: state.composition.fps,
        output_dir: outputDir,
      });
      showToast('Displayed preview render plan.', 'info');
    }
  } catch (_err) {
    // Handled in callTool
  }
}

async function handleVmeHandoff() {
  const outputDir = getValidatedOutputDir();
  if (!outputDir) return;
  try {
    const res = await callTool('vme_handoff', {
      composition_id: state.composition.composition_id,
      output_dir: outputDir,
    });
    if (!res.offline && res.data) {
      setPipelineOutput(res.data);
      showToast('Generated VME timeline & overlay handoff manifest.', 'success');
    } else {
      const timeline = computeShotTimeline(state.composition.shots);
      setPipelineOutput({
        mode: 'offline_preview',
        tool: 'vme_handoff',
        composition_id: state.composition.composition_id,
        output_dir: outputDir,
        duration_sec: timeline.totalDuration,
        fps: state.composition.fps,
        clips: timeline.shots.map((s) => ({
          shot_id: s.shot_id,
          title: s.title,
          recipe: s.recipe,
          start_sec: s.start,
          duration_sec: s.duration,
          alpha_overlay: s.recipe === 'lower_third',
        })),
      });
      showToast('Displayed preview VME handoff manifest.', 'info');
    }
  } catch (_err) {
    // Handled in callTool
  }
}

async function handlePreflight() {
  try {
    const res = await callTool('preflight', {
      composition_id: state.composition.composition_id,
    });
    if (!res.offline && res.data) {
      normalizeEngines(res.data);
      setPipelineOutput(res.data);
      showToast('Preflight check completed.', 'success');
    } else {
      const tl = computeShotTimeline(state.composition.shots);
      setPipelineOutput({
        mode: 'offline_preview',
        tool: 'preflight',
        ok: true,
        shot_count: tl.shots.length,
        total_duration_sec: tl.totalDuration,
        aspect_ratio: state.composition.aspect_ratio,
        fps: state.composition.fps,
        note: 'Connect host bridge to run server-side filesystem & engine preflight.',
      });
    }
  } catch (_err) {
    // Handled in callTool
  }
}

async function handleRuntimeProbe() {
  try {
    const res = await callTool('runtime_status', {});
    if (!res.offline && res.data) {
      const d = res.data;
      state.storageRoot = String(d.storage_root || d.data_dir || d.db_path || 'host storage');
      state.dbHealth = String(d.db_health || (d.ok ? 'healthy' : 'unknown'));
      normalizeEngines(d);
      setPipelineOutput(d);
      renderHeader();
      showToast('Refreshed runtime status and engine readiness.', 'success');
    } else {
      setPipelineOutput({
        mode: 'offline_preview',
        tool: 'runtime_status',
        app_id: APP_ID,
        version: '0.3.7',
        note: 'Host bridge not connected; read-only engine probes run via host.',
      });
    }
  } catch (_err) {
    // Handled in callTool
  }
}

function parseSrtTextLocal(rawText) {
  const cleaned = String(rawText || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').trim();
  if (!cleaned) return [];
  if (new TextEncoder().encode(cleaned).length > 40000) throw new Error('SRT exceeds 40000 bytes.');
  const blocks = cleaned.split(/\n(?:[ \t]*\n)+/);
  const tsRe = /^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})(?:\s+X1:\d+\s+X2:\d+\s+Y1:\d+\s+Y2:\d+)?$/;
  const cues = [];
  for (const block of blocks) {
    const lines = block.split('\n').map((l) => l.trim()).filter(Boolean);
    let m = null;
    let timeIdx = -1;
    for (let i = 0; i < Math.min(2, lines.length); i += 1) {
      const hit = lines[i].match(tsRe);
      if (hit) {
        m = hit;
        timeIdx = i;
        break;
      }
    }
    if (!m || (timeIdx && !/^\d+$/.test(lines[0])) || lines.slice(timeIdx + 1).some((line) => line.includes('-->'))
        || [m[2], m[3], m[6], m[7]].some((n) => Number(n) >= 60)) {
      throw new Error('Malformed SRT timing block.');
    }
    const start = Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) + Number(m[4]) / 1000;
    const end = Number(m[5]) * 3600 + Number(m[6]) * 60 + Number(m[7]) + Number(m[8]) / 1000;
    if (end <= start || end > 3600 || cues.length >= 500) throw new Error('Invalid SRT timestamps or cue limit exceeded.');
    cues.push({
      index: cues.length + 1,
      start_seconds: Math.round(start * 1000) / 1000,
      end_seconds: Math.round(end * 1000) / 1000,
      text: lines.slice(timeIdx + 1).join(' ').trim(),
    });
  }
  return cues;
}

function countWordsLocal(text) {
  const matches = String(text || '').replace(/<[^<>]+>/g, ' ').match(/[\p{L}\p{N}]+(?:['\u2019][\p{L}\p{N}]+)*/gu);
  return matches ? matches.length : 0;
}

function longestStaticSpan(shot, duration) {
  const tracks = new Map();
  for (const k of shot.keyframes || []) {
    if (!Number.isFinite(k?.value) || !['cameraZoom', 'zoom', 'titleY', 'opacity', 'rotation', 'accentSweep', 'x', 'y'].includes(k.property)) continue;
    if (!tracks.has(k.property)) tracks.set(k.property, new Map());
    tracks.get(k.property).set(clamp(k.time_pct ?? k.t ?? 0, 0, 100) * duration / 100, k.value);
  }
  const intervals = [];
  for (const track of tracks.values()) {
    const times = [...track.keys()].sort((a, b) => a - b);
    for (let i = 1; i < times.length; i += 1) {
      const a = times[i - 1], b = times[i];
      if (track.get(a) !== track.get(b)) intervals.push([a, b]);
    }
  }
  let cursor = 0, longest = 0;
  for (const [start, end] of intervals.sort((a, b) => a[0] - b[0])) {
    longest = Math.max(longest, start - cursor);
    cursor = Math.max(cursor, end);
  }
  return Math.round(Math.max(longest, duration - cursor) * 100) / 100;
}

function computeLocalPacingAudit(comp, opts) {
  const fps = Number(comp.fps) || 60;
  const maxWpm = clamp(Number(opts.max_wpm) || 185, 60, 400);
  const targetWpm = 150;
  const maxHold = clamp(Number(opts.max_static_hold_seconds) || 7.0, 1, 60);
  const maxDrift = clamp(Number(opts.max_sync_drift_seconds) || 0.35, 0.05, 10);
  const defTrans = clamp(Number(opts.default_transition_seconds) || 0, 0, 10);
  const cues = parseSrtTextLocal(opts.srt_text || '');
  const tl = computeShotTimeline(comp.shots || []);
  const beats = (comp.beat_sync && Array.isArray(comp.beat_sync.beats)) ? comp.beat_sync.beats : [];

  const issues = [];
  const adjustments = [];
  const perShot = [];
  let totalWords = 0;
  let peakWpm = 0;
  let rushedShots = 0;
  let staticHoldShots = 0;
  let transOverflows = 0;
  let syncIssues = 0;
  let maxDriftObs = 0;
  let previousTransition = 0;
  if (!tl.shots.length) issues.push({ code: 'no_shots', severity: 'critical', message: 'Composition has no shots to audit.' });
  const assigned = tl.shots.map(() => []);
  for (const cue of cues) {
    let best = 0;
    let index = -1;
    tl.shots.forEach((shot, idx) => {
      const overlap = Math.min(cue.end_seconds, shot.end) - Math.max(cue.start_seconds, shot.start);
      if (overlap > best) { best = overlap; index = idx; }
    });
    if (index >= 0) assigned[index].push(cue);
  }

  for (let i = 0; i < tl.shots.length; i += 1) {
    const shot = tl.shots[i];
    const sStart = shot.start;
    const sDur = shot.duration;
    const sEnd = shot.end;
    const flags = [];
    let shotDrift = 0;

    const overlappingCues = assigned[i];
    const copyText = overlappingCues.length > 0
      ? overlappingCues.map((q) => q.text).join(' ')
      : shot.narration ?? shot.caption ?? ([shot.headline, shot.subtitle].filter(Boolean).join(' ') || shot.title);
    const words = countWordsLocal(copyText);
    totalWords += words;
    const wpm = sDur > 0 ? Math.round((words / sDur) * 600) / 10 : 0;
    const rate = Math.max(wpm, ...overlappingCues.map((q) =>
      Math.round(countWordsLocal(q.text) * 600 / (q.end_seconds - q.start_seconds)) / 10));
    peakWpm = Math.max(peakWpm, rate);

    let suggestedDur = sDur;
    const reasons = [];
    let action = null;

    if (rate > maxWpm) {
      rushedShots += 1;
      flags.push('rushed_narration');
      const ideal = Math.round(Math.max(sDur + 0.5, (words / targetWpm) * 60) * 100) / 100;
      suggestedDur = Math.max(suggestedDur, ideal);
      reasons.push(`Narration peak is ${rate} WPM (>${maxWpm}); extend to ${ideal.toFixed(2)}s.`);
      action = 'extend_shot';
      issues.push({
        code: 'rushed_narration',
        severity: rate > maxWpm + 35 ? 'critical' : 'warning',
        shot_id: shot.shot_id,
        message: `Shot "${shot.title}" peaks at ${rate} WPM.`,
      });
    }

    const cam = shot.camera || {};
    const hasCamMotion = Math.abs((cam.zoom_to ?? 1) - (cam.zoom_from ?? 1)) >= 0.04 || Math.abs(cam.pan_x || 0) >= 2 || Math.abs(cam.pan_y || 0) >= 2;
    const staticSpan = hasCamMotion ? 0 : longestStaticSpan(shot, sDur);
    if (staticSpan > maxHold) {
      staticHoldShots += 1;
      flags.push('long_static_hold');
      const lastCueEnd = overlappingCues.length > 0
        ? Math.max(...overlappingCues.map((q) => q.end_seconds))
        : sStart;
      const floor = Math.max(
        words > 0 ? (words / targetWpm) * 60.0 : 0.0,
        Math.max(0.0, lastCueEnd - sStart),
      );
      const trimTarget = Math.round(Math.max(maxHold - 0.5, floor) * 100) / 100;
      if ((words === 0 || wpm <= targetWpm * 0.8) && trimTarget < sDur) {
        if (suggestedDur === sDur) {
          suggestedDur = Math.min(suggestedDur, trimTarget);
          action = action || 'trim_or_animate';
        }
      } else {
        action = action || 'add_visual_beat';
      }
      reasons.push(`Static hold of ${staticSpan.toFixed(2)}s (>${maxHold.toFixed(1)}s); add camera zoom or trim.`);
      issues.push({
        code: 'long_static_hold',
        severity: staticSpan > maxHold * 2 ? 'critical' : 'warning',
        shot_id: shot.shot_id,
        message: `Shot "${shot.title}" holds static for ${staticSpan.toFixed(2)}s.`,
      });
    }

    const transS = shot.transition_seconds ?? (Number.isInteger(shot.transition_frames) ? shot.transition_frames / fps : defTrans);
    const transitionLoad = previousTransition + transS;
    previousTransition = transS;
    let suggestedTrans = null;
    if (transitionLoad >= sDur) {
      transOverflows += 1;
      flags.push('transition_overflow');
      suggestedTrans = Math.round(Math.min(0.5, sDur * 0.25) * 100) / 100;
      suggestedDur = Math.max(suggestedDur, Math.round((transitionLoad + 1.0) * 100) / 100);
      reasons.push(`Transition total (${transitionLoad.toFixed(2)}s) >= shot (${sDur.toFixed(2)}s).`);
      action = 'cap_transition';
      issues.push({
        code: 'transition_overflow',
        severity: 'critical',
        shot_id: shot.shot_id,
        message: `Transition total (${transitionLoad.toFixed(2)}s) overflows "${shot.title}".`,
      });
    }

    if (overlappingCues.length > 0) {
      const cueStart = Math.min(...overlappingCues.map((q) => q.start_seconds));
      const cueEnd = Math.max(...overlappingCues.map((q) => q.end_seconds));
      const drift = Math.round(Math.max(Math.abs(cueStart - sStart), Math.max(0, cueEnd - sEnd)) * 100) / 100;
      if (drift > maxDrift) {
        shotDrift = Math.max(shotDrift, drift);
        maxDriftObs = Math.max(maxDriftObs, drift);
        syncIssues += 1;
        flags.push('audio_visual_sync_drift');
        if (cueEnd - sEnd > maxDrift) {
          suggestedDur = Math.max(suggestedDur, Math.round((cueEnd - sStart) * 100) / 100);
        }
        reasons.push(`SRT cue drifts ${drift.toFixed(2)}s from visual bounds.`);
        action = action || 'align_cut';
        issues.push({
          code: 'audio_visual_sync_drift',
          severity: drift > 1.5 ? 'critical' : 'warning',
          shot_id: shot.shot_id,
          message: `Audio cue drifts ${drift.toFixed(2)}s on "${shot.title}".`,
        });
      }
    }

    if (beats.length > 0 && i > 0) {
      const nearest = beats.reduce((best, b) => (Math.abs(b - sStart) < Math.abs(best - sStart) ? b : best), beats[0]);
      const bDrift = Math.round(Math.abs(sStart - nearest) * 100) / 100;
      if (bDrift > maxDrift) {
        shotDrift = Math.max(shotDrift, bDrift);
        maxDriftObs = Math.max(maxDriftObs, bDrift);
        syncIssues += 1;
        flags.push('beat_sync_drift');
        reasons.push(`Cut at ${sStart.toFixed(2)}s is ${bDrift.toFixed(2)}s off beat.`);
        action = action || 'align_cut';
        issues.push({
          code: 'beat_sync_drift',
          severity: 'warning',
          shot_id: shot.shot_id,
          message: `Cut drifts ${bDrift.toFixed(2)}s from nearest beat.`,
        });
      }
    }

    const st = flags.includes('transition_overflow') || issues.some((it) => it.shot_id === shot.shot_id && it.severity === 'critical')
      ? 'fail'
      : (flags.length > 0 ? 'warn' : 'ok');

    perShot.push({
      shot_id: shot.shot_id,
      title: shot.title,
      start_seconds: Math.round(sStart * 100) / 100,
      duration_seconds: Math.round(sDur * 100) / 100,
      duration_frames: Math.round(sDur * fps),
      word_count: words,
      wpm,
      max_static_span_seconds: staticSpan,
      transition_seconds: Math.round(transS * 100) / 100,
      sync_drift_seconds: shotDrift,
      status: st,
      flags,
    });

    if (reasons.length > 0) {
      const adj = {
        shot_id: shot.shot_id,
        title: shot.title,
        current_duration_seconds: Math.round(sDur * 100) / 100,
        suggested_duration_seconds: Math.round(suggestedDur * 100) / 100,
        delta_seconds: Math.round((suggestedDur - sDur) * 100) / 100,
        suggested_duration_frames: Math.max(1, Math.round(suggestedDur * fps)),
        action: action || 'adjust_timing',
        reason: reasons.join(' '),
      };
      if (suggestedTrans !== null) adj.suggested_transition_seconds = suggestedTrans;
      adjustments.push(adj);
    }
  }

  const critCount = issues.filter((it) => it.severity === 'critical').length;
  const warnCount = issues.filter((it) => it.severity === 'warning').length;
  const score = !tl.shots.length ? 0 : clamp(100 - critCount * 18 - warnCount * 9, 0, 100);
  const grade = score >= 90 ? 'A' : (score >= 80 ? 'B' : (score >= 70 ? 'C' : (score >= 55 ? 'D' : 'F')));
  const visualDuration = tl.shots.at(-1)?.end ?? 0;
  const overallWpm = visualDuration > 0 ? Math.round((totalWords / visualDuration) * 600) / 10 : 0;

  return {
    ok: true,
    composition_id: comp.composition_id,
    revision: comp.revision,
    fps,
    score,
    grade,
    ready: score >= 75 && critCount === 0,
    metrics: {
      shot_count: tl.shots.length,
      total_words: totalWords,
      overall_wpm: overallWpm,
      peak_wpm: peakWpm,
      rushed_shots: rushedShots,
      static_hold_shots: staticHoldShots,
      transition_overflows: transOverflows,
      sync_drift_issues: syncIssues,
      max_sync_drift_seconds: maxDriftObs,
      visual_duration_seconds: Math.round(visualDuration * 100) / 100,
      srt_cue_count: cues.length,
      critical_count: critCount,
      warning_count: warnCount,
    },
    per_shot: perShot,
    issues,
    adjustments,
  };
}

function renderPacingAudit(report) {
  const card = el('pacing-score-card');
  const valEl = el('pacing-score-val');
  const gradeEl = el('pacing-grade-pill');
  const readyEl = el('pacing-ready-pill');
  const sumEl = el('pacing-summary-line');
  const kpiGrid = el('pacing-kpi-grid');
  const shotTable = el('pacing-shot-table');
  const adjList = el('pacing-adjustments-list');
  const adjBadge = el('pacing-adj-count');
  if (!report || !card) return;

  const score = clamp(Math.round(Number(report.score) || 0), 0, 100);
  const ready = Boolean(report.ready);
  const m = report.metrics || {};

  card.className = `pacing-score-card ${score >= 85 && ready ? 'pacing-pass' : (score >= 60 ? 'pacing-warn' : 'pacing-fail')}`;
  if (valEl) valEl.textContent = String(score);
  if (gradeEl) gradeEl.textContent = `Grade ${report.grade || '--'}`;
  if (readyEl) {
    readyEl.textContent = ready ? 'Pacing OK' : 'Needs Tuning';
    readyEl.className = `pill ${ready ? 'pill-online' : 'pill-danger'}`;
  }
  if (sumEl) {
    sumEl.textContent = `${m.shot_count ?? 0} shots · ${m.total_words ?? 0} words · ${m.critical_count ?? 0} critical, ${m.warning_count ?? 0} warning`;
    if (m.details_truncated) sumEl.textContent += ' (partial details)';
  }

  if (kpiGrid) {
    const kpis = [
      ['Overall WPM', `${Number(m.overall_wpm ?? 0).toFixed(1)}`, Number(m.overall_wpm ?? 0) > Number(el('pacing-max-wpm')?.value || 185) ? 'kpi-warn' : 'kpi-ok'],
      ['Peak WPM', `${Number(m.peak_wpm ?? 0).toFixed(1)}`, Number(m.peak_wpm ?? 0) > Number(el('pacing-max-wpm')?.value || 185) ? 'kpi-fail' : 'kpi-ok'],
      ['Static Holds', String(m.static_hold_shots ?? 0), Number(m.static_hold_shots ?? 0) > 0 ? 'kpi-warn' : 'kpi-ok'],
      ['Max Sync Drift', `${Number(m.max_sync_drift_seconds ?? 0).toFixed(2)}s`, Number(m.max_sync_drift_seconds ?? 0) > Number(el('pacing-max-drift')?.value || 0.35) ? 'kpi-fail' : 'kpi-ok'],
    ];
    setChildren(
      kpiGrid,
      kpis.map(([lbl, val, cls]) => {
        const tile = makeEl('div', { className: 'pacing-kpi-tile' });
        setChildren(tile, [
          makeEl('span', { className: 'pacing-kpi-label', text: lbl }),
          makeEl('span', { className: `pacing-kpi-value tabular-nums ${cls}`, text: val }),
        ]);
        return tile;
      })
    );
  }

  const shots = Array.isArray(report.per_shot) ? report.per_shot : [];
  if (shotTable) {
    if (shots.length === 0) {
      setChildren(shotTable, [makeEl('div', { className: 'section-hint', text: 'No shots found in composition.' })]);
    } else {
      setChildren(
        shotTable,
        shots.map((s) => {
          const row = makeEl('div', { className: 'pacing-shot-row' });
          const top = makeEl('div', { className: 'pacing-shot-top' });
          const st = s.status === 'fail' ? 'fail' : (s.status === 'warn' ? 'warn' : 'ok');
          setChildren(top, [
            makeEl('span', { className: 'pacing-shot-title', text: `${s.title || s.shot_id}` }),
            makeEl('span', { className: `pacing-status-chip st-${st}`, text: st.toUpperCase() }),
          ]);

          const stats = makeEl('div', { className: 'pacing-shot-stats tabular-nums' });
          setChildren(stats, [
            makeEl('span', { text: `${Number(s.duration_seconds ?? 0).toFixed(1)}s` }),
            makeEl('span', { text: `${Number(s.wpm ?? 0).toFixed(0)} WPM` }),
            makeEl('span', { text: `H:${Number(s.max_static_span_seconds ?? 0).toFixed(1)}s` }),
            makeEl('span', { text: `D:${Number(s.sync_drift_seconds ?? 0).toFixed(2)}s` }),
          ]);

          const rowChildren = [top, stats];
          if (Array.isArray(s.flags) && s.flags.length > 0) {
            const flagWrap = makeEl('div', { className: 'pacing-shot-flags' });
            setChildren(
              flagWrap,
              s.flags.map((fl) => makeEl('span', { className: 'pacing-flag-tag', text: String(fl).replace(/_/g, ' ') }))
            );
            rowChildren.push(flagWrap);
          }

          setChildren(row, rowChildren);
          row.addEventListener('click', () => {
            state.selectedShotId = s.shot_id;
            if (player) {
              player.pause();
              player.setTime(Number(s.start_seconds) || 0);
            }
            renderShotSequence();
            renderShotInspector();
            renderTimeline();
          });
          return row;
        })
      );
    }
  }

  const adjustments = Array.isArray(report.adjustments) ? report.adjustments : [];
  if (adjBadge) adjBadge.textContent = String(adjustments.length);
  if (adjList) {
    if (adjustments.length === 0) {
      setChildren(adjList, [
        makeEl('div', { className: 'section-hint', text: report.issues?.[0]?.message || 'All shot durations, transitions, and sync cuts look balanced.' }),
      ]);
    } else {
      setChildren(
        adjList,
        adjustments.map((adj) => {
          const item = makeEl('div', { className: 'pacing-adj-card' });
          const head = makeEl('div', { className: 'pacing-adj-head' });
          const sign = Number(adj.delta_seconds) >= 0 ? '+' : '';
          setChildren(head, [
            makeEl('span', { className: 'pacing-shot-title', text: adj.title || adj.shot_id }),
            makeEl('span', {
              className: 'pacing-adj-delta tabular-nums',
              text: `${Number(adj.current_duration_seconds).toFixed(2)}s -> ${Number(adj.suggested_duration_seconds).toFixed(2)}s (${sign}${Number(adj.delta_seconds).toFixed(2)}s)`,
            }),
          ]);
          const reason = makeEl('div', { className: 'pacing-adj-reason', text: adj.reason || '' });
          const actions = makeEl('div', { className: 'form-actions' });
          const applyBtn = makeEl('button', {
            type: 'button',
            className: 'btn btn-ghost btn-sm',
            text: `Apply ${Number(adj.suggested_duration_seconds).toFixed(2)}s`,
          });
          applyBtn.disabled = state.readOnly || adj.suggested_duration_frames === Math.round(adj.current_duration_seconds * report.fps);
          applyBtn.addEventListener('click', () => handleApplyPacingAdjustment(adj, report));
          setChildren(actions, [applyBtn]);
          setChildren(item, [head, reason, actions]);
          return item;
        })
      );
    }
  }
}

async function handleApplyPacingAdjustment(adj, report) {
  const comp = state.composition;
  if (state.readOnly || comp.composition_id !== report.composition_id || comp.revision !== report.revision) {
    showToast('Run a new audit on the current editable composition.', 'error');
    return;
  }
  const target = comp.shots.find((s) => s.shot_id === adj.shot_id);
  if (!target) return;
  const newDur = adj.suggested_duration_frames / comp.fps;
  try {
    const res = await callTool('shot_edit', {
      composition_id: state.composition.composition_id,
      expected_revision: state.composition.revision,
      action: 'update',
      shot_id: target.shot_id,
      shot: { duration_frames: adj.suggested_duration_frames },
    });
    if (state.composition !== comp || comp.revision !== report.revision) return;
    if (res.data?.composition) {
      applyCompositionToWorkspace(normalizeComposition(res.data), true);
      hideConflictBanner();
    } else if (res.offline || typeof res.data?.revision === 'number') {
      target.duration = newDur;
      comp.revision = res.data?.revision ?? comp.revision + 1;
      if (player) player.setComposition(comp);
      renderAll();
    } else return;
    showToast('Adjusted "' + target.title + '" to ' + newDur.toFixed(2) + 's.', 'success');
    await handleRunPacingAudit();
  } catch (_err) {
    // Handled in callTool
  }
}

function handleLoadSampleSrt() {
  const srtBox = el('pacing-srt-input');
  if (!srtBox) return;
  const tl = computeShotTimeline(state.composition.shots || []);
  const fmt = (sec) => {
    const whole = Math.max(0, Math.floor(sec));
    const ms = Math.round((Math.max(0, sec) - whole) * 1000);
    const h = String(Math.floor(whole / 3600)).padStart(2, '0');
    const m = String(Math.floor((whole % 3600) / 60)).padStart(2, '0');
    const s = String(whole % 60).padStart(2, '0');
    return `${h}:${m}:${s},${String(ms).padStart(3, '0')}`;
  };
  const blocks = tl.shots.map((sh, i) => {
    const text = [sh.headline, sh.subtitle].filter(Boolean).join(' ') || sh.title || `Shot ${i + 1}`;
    return `${i + 1}\n${fmt(sh.start)} --> ${fmt(sh.end)}\n${text}`;
  });
  srtBox.value = blocks.join('\n\n');
  showToast(`Loaded ${blocks.length} SRT cue(s) from current shots.`, 'info');
}

async function handleRunPacingAudit() {
  const maxWpm = clamp(Number(el('pacing-max-wpm')?.value) || 185, 60, 400);
  const maxHold = clamp(Number(el('pacing-max-hold')?.value) || 7.0, 1, 60);
  const defTrans = clamp(Number(el('pacing-default-trans')?.value) || 0, 0, 10);
  const maxDrift = clamp(Number(el('pacing-max-drift')?.value) || 0.35, 0.05, 10);
  const srtText = (el('pacing-srt-input')?.value || '').trim();

  const payload = {
    composition_id: state.composition.composition_id,
    max_wpm: maxWpm,
    max_static_hold_seconds: maxHold,
    default_transition_seconds: defTrans,
    max_sync_drift_seconds: maxDrift,
  };
  if (srtText) {
    payload.srt_text = srtText;
  }

  try {
    const res = await callTool('pacing_audit', payload);
    if (!res.offline && res.data) {
      state.lastPacingAudit = res.data;
      renderPacingAudit(res.data);
      setPipelineOutput(res.data);
      showToast(`Pacing Audit: ${res.data.score}/100 (${res.data.grade}).`, res.data.ready ? 'success' : 'info');
      setStatusMessage(`Pacing audit completed: ${res.data.score}/100 (${res.data.grade}).`);
    } else {
      let localReport;
      try {
        localReport = computeLocalPacingAudit(state.composition, payload);
      } catch (err) {
        showToast(err.message, 'error');
        return;
      }
      state.lastPacingAudit = localReport;
      renderPacingAudit(localReport);
      setPipelineOutput(localReport);
      showToast(`Preview Pacing Audit: ${localReport.score}/100 (${localReport.grade}).`, localReport.ready ? 'success' : 'info');
      setStatusMessage(`Preview pacing audit: ${localReport.score}/100 (${localReport.grade}).`);
    }
  } catch (_err) {
    // Handled in callTool
  }
}

function openModal(title, contentNodes) {
  const backdrop = el('modal-backdrop');
  const titleEl = el('modal-title');
  const bodyEl = el('modal-body');
  if (!backdrop || !titleEl || !bodyEl) return;
  titleEl.textContent = title;
  setChildren(bodyEl, contentNodes);
  backdrop.classList.remove('hidden');
}

function closeModal() {
  const backdrop = el('modal-backdrop');
  if (backdrop) backdrop.classList.add('hidden');
}

function openNewCompositionModal() {
  const form = makeEl('form', { className: 'inspector-form' });

  const nameRow = makeEl('div', { className: 'form-row' });
  const nameLbl = makeEl('label', { text: 'Composition Name', attrs: { for: 'new-comp-name' } });
  const nameInput = makeEl('input', {
    className: 'text-input',
    type: 'text',
    value: 'Launch Video v1',
    attrs: { id: 'new-comp-name', required: 'true' },
  });
  setChildren(nameRow, [nameLbl, nameInput]);

  const grid = makeEl('div', { className: 'form-grid-2' });

  const ratioRow = makeEl('div', { className: 'form-row' });
  const ratioLbl = makeEl('label', { text: 'Aspect Ratio', attrs: { for: 'new-comp-ratio' } });
  const ratioSel = makeEl('select', { className: 'select-control', attrs: { id: 'new-comp-ratio' } });
  setChildren(
    ratioSel,
    Object.entries(ASPECT_PRESETS).map(([k, v]) => makeEl('option', { value: k, text: v.label }))
  );
  setChildren(ratioRow, [ratioLbl, ratioSel]);

  const fpsRow = makeEl('div', { className: 'form-row' });
  const fpsLbl = makeEl('label', { text: 'Frame Rate', attrs: { for: 'new-comp-fps' } });
  const fpsSel = makeEl('select', { className: 'select-control', attrs: { id: 'new-comp-fps' } });
  setChildren(fpsSel, [
    makeEl('option', { value: '60', text: '60 fps (Broadcast)' }),
    makeEl('option', { value: '30', text: '30 fps (Compact)' }),
  ]);
  setChildren(fpsRow, [fpsLbl, fpsSel]);
  setChildren(grid, [ratioRow, fpsRow]);

  const durRow = makeEl('div', { className: 'form-row' });
  const durLbl = makeEl('label', { text: 'Target Duration (seconds)', attrs: { for: 'new-comp-dur' } });
  const durInput = makeEl('input', {
    className: 'text-input',
    type: 'number',
    value: '21',
    attrs: { id: 'new-comp-dur', min: '3', max: '300', step: '1' },
  });
  setChildren(durRow, [durLbl, durInput]);

  const actions = makeEl('div', { className: 'form-actions' });
  const submitBtn = makeEl('button', { type: 'submit', className: 'btn btn-primary', text: 'Create Composition' });
  const cancelBtn = makeEl('button', { type: 'button', className: 'btn btn-ghost', text: 'Cancel' });
  cancelBtn.addEventListener('click', closeModal);
  setChildren(actions, [submitBtn, cancelBtn]);

  setChildren(form, [nameRow, grid, durRow, actions]);
  form.addEventListener('submit', async (evt) => {
    evt.preventDefault();
    const name = nameInput.value.trim() || 'Untitled Motion';
    const aspectRatio = ratioSel.value || '16:9';
    const fps = Number(fpsSel.value) === 30 ? 30 : 60;
    const durationSec = clamp(Number(durInput.value) || 21, 3, 300);
    const dims = ASPECT_PRESETS[aspectRatio] || ASPECT_PRESETS['16:9'];

    try {
      const res = await callTool('composition_create', {
        name,
        aspect_ratio: aspectRatio,
        width: dims.width,
        height: dims.height,
        fps,
        duration_seconds: durationSec,
        brand_kit: serializeBrandKitForBackend(state.composition.brand_kit),
      });
      if (!res.offline && res.data) {
        applyCompositionToWorkspace(normalizeComposition(res.data));
        showToast(`Created composition "${name}".`, 'success');
      } else {
        const local = createDefaultComposition();
        local.composition_id = `comp_${Date.now().toString(36)}`;
        local.name = name;
        local.aspect_ratio = aspectRatio;
        local.width = dims.width;
        local.height = dims.height;
        local.fps = fps;
        local.duration_sec = durationSec;
        applyCompositionToWorkspace(local);
        showToast(`Created preview composition "${name}".`, 'success');
      }
      closeModal();
    } catch (_err) {
      // Handled in callTool
    }
  });

  openModal('New Motion Composition', [form]);
}

function openBragFromRepoModal() {
  const form = makeEl('form', { className: 'inspector-form' });

  const info = makeEl('p', {
    className: 'section-hint',
    text: 'Scan an allowed local repository (README.md, rocko-app.json, screenshots) to draft a structured 30-60s launch video shot plan.',
  });

  const pathRow = makeEl('div', { className: 'form-row' });
  const pathLbl = makeEl('label', { text: 'Local Repository Path (allowed root)', attrs: { for: 'brag-repo-path' } });
  const pathInput = makeEl('input', {
    className: 'text-input mono',
    type: 'text',
    value: 'projects/my-app',
    attrs: { id: 'brag-repo-path', required: 'true', placeholder: 'Relative or allowed workspace path' },
  });
  setChildren(pathRow, [pathLbl, pathInput]);

  const nameRow = makeEl('div', { className: 'form-row' });
  const nameLbl = makeEl('label', { text: 'Draft Composition Name', attrs: { for: 'brag-comp-name' } });
  const nameInput = makeEl('input', {
    className: 'text-input',
    type: 'text',
    value: 'Repo Launch Reel',
    attrs: { id: 'brag-comp-name' },
  });
  setChildren(nameRow, [nameLbl, nameInput]);

  const grid = makeEl('div', { className: 'form-grid-2' });
  const ratioRow = makeEl('div', { className: 'form-row' });
  const ratioLbl = makeEl('label', { text: 'Aspect Ratio', attrs: { for: 'brag-ratio' } });
  const ratioSel = makeEl('select', { className: 'select-control', attrs: { id: 'brag-ratio' } });
  setChildren(
    ratioSel,
    Object.entries(ASPECT_PRESETS).map(([k, v]) => makeEl('option', { value: k, text: v.label }))
  );
  setChildren(ratioRow, [ratioLbl, ratioSel]);

  const durRow = makeEl('div', { className: 'form-row' });
  const durLbl = makeEl('label', { text: 'Duration (30-60s)', attrs: { for: 'brag-dur' } });
  const durInput = makeEl('input', {
    className: 'text-input',
    type: 'number',
    value: '36',
    attrs: { id: 'brag-dur', min: '30', max: '60', step: '1' },
  });
  setChildren(durRow, [durLbl, durInput]);
  setChildren(grid, [ratioRow, durRow]);

  const actions = makeEl('div', { className: 'form-actions' });
  const submitBtn = makeEl('button', { type: 'submit', className: 'btn btn-accent', text: 'Generate Launch Plan' });
  const cancelBtn = makeEl('button', { type: 'button', className: 'btn btn-ghost', text: 'Cancel' });
  cancelBtn.addEventListener('click', closeModal);
  setChildren(actions, [submitBtn, cancelBtn]);

  setChildren(form, [info, pathRow, nameRow, grid, actions]);

  form.addEventListener('submit', async (evt) => {
    evt.preventDefault();
    const repoPath = pathInput.value.trim();
    if (!repoPath || isBlockedDrivePath(repoPath)) {
      showToast('Enter a valid path within an allowed workspace root (no Windows drive paths or "..").', 'error');
      return;
    }
    const name = nameInput.value.trim() || 'Repo Launch Reel';
    const aspectRatio = ratioSel.value || '16:9';
    const durationSec = clamp(Number(durInput.value) || 36, 30, 60);

    try {
      const res = await callTool('brag_from_repo', {
        repo_path: repoPath,
        name,
        aspect_ratio: aspectRatio,
        fps: state.composition.fps,
        duration_seconds: durationSec,
      });
      if (!res.offline && res.data) {
        applyCompositionToWorkspace(normalizeComposition(res.data));
        setPipelineOutput(res.data);
        showToast(`Generated launch plan from ${repoPath}.`, 'success');
      } else {
        const draft = createDefaultComposition();
        draft.composition_id = `comp_brag_${Date.now().toString(36)}`;
        draft.name = name;
        draft.aspect_ratio = aspectRatio;
        const dims = ASPECT_PRESETS[aspectRatio] || ASPECT_PRESETS['16:9'];
        draft.width = dims.width;
        draft.height = dims.height;
        draft.shots[0].headline = name;
        draft.shots[0].subtitle = `Auto-drafted preview from ${repoPath}`;
        applyCompositionToWorkspace(draft);
        showToast('Drafted preview launch reel locally.', 'info');
      }
      closeModal();
    } catch (_err) {
      // Handled in callTool
    }
  });

  openModal('Brag From Repository', [form]);
}

async function loadCompositionById(compositionId) {
  if (!compositionId) return;
  try {
    const res = await callTool('composition_get', { composition_id: compositionId });
    if (!res.offline && res.data) {
      applyCompositionToWorkspace(normalizeComposition(res.data));
      hideConflictBanner();
      setStatusMessage(`Loaded "${state.composition.name}" (rev ${state.composition.revision}).`);
    }
  } catch (_err) {
    // Handled in callTool
  }
}

async function syncFromHost() {
  if (!state.connected) {
    renderAll();
    setStatusMessage('Offline preview mode active (host bridge not attached).');
    return;
  }
  setStatusMessage('Syncing runtime status and compositions...');
  try {
    const rt = await callTool('runtime_status', {});
    if (!rt.offline && rt.data) {
      state.storageRoot = String(rt.data.storage_root || rt.data.data_dir || rt.data.db_path || 'host storage');
      state.dbHealth = String(rt.data.db_health || (rt.data.ok ? 'healthy' : 'unknown'));
      normalizeEngines(rt.data);
    }
  } catch (_err) {
    // Continue trying composition_list
  }

  try {
    const listRes = await callTool('composition_list', {});
    if (!listRes.offline && listRes.data) {
      const items = listRes.data.compositions || listRes.data.items || [];
      if (Array.isArray(items) && items.length > 0) {
        state.compositions = items.map((c) => ({
          composition_id: String(c.composition_id || c.id),
          name: String(c.name || c.title || c.composition_id || c.id),
          aspect_ratio: c.aspect_ratio || '16:9',
          fps: Number(c.fps) || 60,
          revision: Number(c.revision) || 1,
        }));
        const targetId = state.compositions.some((c) => c.composition_id === state.composition.composition_id)
          ? state.composition.composition_id
          : state.compositions[0].composition_id;
        await loadCompositionById(targetId);
      } else {
        renderHeader();
      }
    }
  } catch (_err) {
    // Keep preview composition loaded
  }

  try {
    const pre = await callTool('preflight', { composition_id: state.composition.composition_id });
    if (!pre.offline && pre.data) {
      normalizeEngines(pre.data);
    }
  } catch (_err) {
    // Non-fatal during startup
  }

  renderHeader();
}

function jumpBeat(direction) {
  const beats = (state.composition.beat_sync && state.composition.beat_sync.beats) || [];
  if (beats.length === 0 || !player) return;
  const now = player.currentTime;
  if (direction > 0) {
    const next = beats.find((b) => b > now + 0.03);
    if (next !== undefined) {
      player.pause();
      player.setTime(next);
    }
  } else {
    for (let i = beats.length - 1; i >= 0; i -= 1) {
      if (beats[i] < now - 0.03) {
        player.pause();
        player.setTime(beats[i]);
        break;
      }
    }
  }
}

function bindTimelineScrubbing() {
  const ruler = el('timeline-ruler');
  if (!ruler) return;

  function scrubFromEvent(evt) {
    const rect = ruler.getBoundingClientRect();
    const x = Math.max(0, evt.clientX - rect.left);
    const sec = x / state.timelineZoomPxPerSec;
    if (player) {
      player.setTime(sec);
    }
  }

  ruler.addEventListener('pointerdown', (evt) => {
    state.isScrubbing = true;
    if (player) player.pause();
    if (typeof ruler.setPointerCapture === 'function') {
      ruler.setPointerCapture(evt.pointerId);
    }
    scrubFromEvent(evt);
  });

  ruler.addEventListener('pointermove', (evt) => {
    if (!state.isScrubbing) return;
    scrubFromEvent(evt);
  });

  ruler.addEventListener('pointerup', (evt) => {
    if (!state.isScrubbing) return;
    state.isScrubbing = false;
    if (typeof ruler.releasePointerCapture === 'function') {
      try {
        ruler.releasePointerCapture(evt.pointerId);
      } catch (_err) {
        // Ignore if already released
      }
    }
  });

  ruler.addEventListener('keydown', (evt) => {
    if (!player) return;
    if (evt.key === 'ArrowRight') {
      evt.preventDefault();
      player.stepFrames(evt.shiftKey ? 10 : 1);
    } else if (evt.key === 'ArrowLeft') {
      evt.preventDefault();
      player.stepFrames(evt.shiftKey ? -10 : -1);
    }
  });
}

function bindEvents() {
  el('composition-select').addEventListener('change', (evt) => {
    loadCompositionById(evt.target.value);
  });

  el('btn-new-comp').addEventListener('click', openNewCompositionModal);
  el('btn-brag-modal').addEventListener('click', openBragFromRepoModal);
  el('btn-refresh').addEventListener('click', () => syncFromHost());

  document.querySelectorAll('[data-ratio]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const ratio = btn.dataset.ratio;
      const preset = ASPECT_PRESETS[ratio];
      if (!preset) return;
      state.composition.aspect_ratio = ratio;
      state.composition.width = preset.width;
      state.composition.height = preset.height;
      if (player) {
        player.setComposition(state.composition);
        player.resizeToContainer(el('stage-viewport'));
      }
      renderHeader();
      setStatusMessage(`Switched preview stage to ${preset.label}.`);
    });
  });

  document.querySelectorAll('[data-fps]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const fps = Number(btn.dataset.fps) === 30 ? 30 : 60;
      state.composition.fps = fps;
      if (player) player.setComposition(state.composition);
      renderHeader();
      setStatusMessage(`Switched playback cadence to ${fps}fps.`);
    });
  });

  el('btn-safe-margins').addEventListener('click', (evt) => {
    const active = evt.currentTarget.classList.toggle('active');
    if (player) player.setSafeMargins(active);
  });

  el('btn-alpha-bg').addEventListener('click', (evt) => {
    const active = evt.currentTarget.classList.toggle('active');
    if (player) player.setAlphaPreview(active);
  });

  el('btn-theme').addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = next;
  });

  el('btn-conflict-reload').addEventListener('click', () => {
    hideConflictBanner();
    loadCompositionById(state.composition.composition_id);
  });
  el('btn-conflict-dismiss').addEventListener('click', hideConflictBanner);

  // Transport controls
  el('btn-play-pause').addEventListener('click', () => player && player.togglePlay());
  el('btn-jump-start').addEventListener('click', () => {
    if (player) {
      player.pause();
      player.setTime(0);
    }
  });
  el('btn-jump-end').addEventListener('click', () => {
    if (player) {
      player.pause();
      player.setTime(player.getTotalDuration());
    }
  });
  el('btn-step-back').addEventListener('click', () => player && player.stepFrames(-1));
  el('btn-step-forward').addEventListener('click', () => player && player.stepFrames(1));
  el('btn-loop').addEventListener('click', (evt) => {
    const active = evt.currentTarget.classList.toggle('active');
    if (player) player.setLoop(active);
  });
  el('btn-prev-beat').addEventListener('click', () => jumpBeat(-1));
  el('btn-next-beat').addEventListener('click', () => jumpBeat(1));
  el('timeline-zoom').addEventListener('input', (evt) => {
    state.timelineZoomPxPerSec = clamp(Number(evt.target.value) || 72, 36, 160);
    renderTimeline();
  });

  // Inspector tabs
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetTab = btn.dataset.tab;
      document.querySelectorAll('.tab-btn').forEach((b) => {
        const isTarget = b.dataset.tab === targetTab;
        b.classList.toggle('active', isTarget);
        b.setAttribute('aria-selected', isTarget ? 'true' : 'false');
      });
      document.querySelectorAll('.tab-pane').forEach((pane) => {
        pane.classList.toggle('active', pane.id === `tab-${targetTab}`);
      });
    });
  });

  // Shot form live preview & save
  el('shot-form').addEventListener('submit', handleSaveShot);
  el('shot-form').addEventListener('input', previewLiveShotEdit);
  el('shot-form').addEventListener('change', previewLiveShotEdit);
  el('btn-duplicate-shot').addEventListener('click', handleDuplicateShot);
  el('btn-delete-shot').addEventListener('click', handleDeleteShot);
  el('btn-add-keyframe').addEventListener('click', handleAddKeyframeAtPlayhead);

  // Brand kit live preview & save
  el('brand-form').addEventListener('submit', handleSaveBrandKit);
  el('brand-form').addEventListener('input', previewLiveBrandEdit);
  el('brand-form').addEventListener('change', previewLiveBrandEdit);

  // Beat-Sync controls
  el('btn-gen-beats').addEventListener('click', handleGenerateBeatGrid);
  el('btn-tap-tempo').addEventListener('click', handleTapTempo);
  el('btn-snap-cuts').addEventListener('click', snapShotsToBeats);
  el('beat-form').addEventListener('submit', handleAttachBeatSync);

  // Pacing & Narration Sync Audit controls
  const btnPacingRun = el('btn-pacing-run');
  if (btnPacingRun) btnPacingRun.addEventListener('click', handleRunPacingAudit);
  const btnSampleSrt = el('btn-pacing-sample-srt');
  if (btnSampleSrt) btnSampleSrt.addEventListener('click', handleLoadSampleSrt);
  const pacingForm = el('pacing-form');
  if (pacingForm) {
    pacingForm.addEventListener('submit', (evt) => {
      evt.preventDefault();
      handleRunPacingAudit();
    });
  }

  // Export, Render Engines, Render Plan, VME Handoff, Preflight, Runtime Probe
  el('btn-engines-refresh').addEventListener('click', handleRuntimeProbe);
  el('render-exec-backend').addEventListener('change', updateRaeaExtraVisibility);
  el('btn-render-execute').addEventListener('click', handleRenderExecute);
  el('btn-export-html').addEventListener('click', handleExportHtmlMotion);
  el('btn-download-html').addEventListener('click', handleDownloadLocalHtml);
  el('btn-render-plan').addEventListener('click', handleRenderPlan);
  el('btn-vme-handoff').addEventListener('click', handleVmeHandoff);
  el('btn-preflight').addEventListener('click', handlePreflight);
  el('btn-runtime-probe').addEventListener('click', handleRuntimeProbe);
  el('btn-clear-output').addEventListener('click', () => setPipelineOutput('Cleared.'));

  // Modal close
  el('btn-modal-close').addEventListener('click', closeModal);
  el('modal-backdrop').addEventListener('click', (evt) => {
    if (evt.target === el('modal-backdrop')) closeModal();
  });

  // Timeline scrubbing
  bindTimelineScrubbing();

  // Global studio keyboard shortcuts
  window.addEventListener('keydown', (evt) => {
    const tag = evt.target && evt.target.tagName ? evt.target.tagName.toLowerCase() : '';
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    if (evt.key === ' ') {
      evt.preventDefault();
      if (player) player.togglePlay();
    } else if (evt.key === ',') {
      evt.preventDefault();
      if (player) player.stepFrames(-1);
    } else if (evt.key === '.') {
      evt.preventDefault();
      if (player) player.stepFrames(1);
    } else if (evt.key === 'Home') {
      evt.preventDefault();
      if (player) {
        player.pause();
        player.setTime(0);
      }
    } else if (evt.key === 'End') {
      evt.preventDefault();
      if (player) {
        player.pause();
        player.setTime(player.getTotalDuration());
      }
    } else if (evt.key === '[') {
      evt.preventDefault();
      jumpBeat(-1);
    } else if (evt.key === ']') {
      evt.preventDefault();
      jumpBeat(1);
    } else if (evt.key === 'Escape') {
      closeModal();
    }
  });

  window.addEventListener('resize', () => {
    if (player) {
      player.resizeToContainer(el('stage-viewport'));
    }
  });
}

function initStudio() {
  state.selectedShotId = state.composition.shots[0] ? state.composition.shots[0].shot_id : null;
  state.compositions = [
    {
      composition_id: state.composition.composition_id,
      name: state.composition.name,
      aspect_ratio: state.composition.aspect_ratio,
      fps: state.composition.fps,
      revision: state.composition.revision,
    },
  ];

  player = new MotionPlayer(el('motion-canvas'), {
    onFrame: onPlayerFrame,
    onPlayState: onPlayStateChange,
  });
  player.setComposition(state.composition);

  renderRecipePicker();
  renderAll();
  bindEvents();

  player.resizeToContainer(el('stage-viewport'));
  player.play();

  bridge = connect(APP_ID, {
    onInit: (msg) => {
      state.connected = true;
      const payload = msg && typeof msg.payload === 'object' ? msg.payload : msg;
      state.readOnly = Boolean(payload && payload.read_only);
      renderHeader();
      syncFromHost();
    },
    onState: (msg) => {
      const payload = msg && typeof msg.payload === 'object' ? msg.payload : msg;
      if (payload && payload.composition) {
        applyCompositionToWorkspace(normalizeComposition(payload), true);
      } else if (state.connected) {
        loadCompositionById(state.composition.composition_id);
      }
    },
    onTheme: () => {
      if (player) player.render();
    },
    onViewport: () => {
      if (player) player.resizeToContainer(el('stage-viewport'));
    },
  });
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initStudio);
  } else {
    initStudio();
  }
}
