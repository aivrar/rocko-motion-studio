/**
 * Rocko Motion Studio — 60fps HTML5 Canvas Motion Graphics Runtime & Exporter.
 * Pure offline ES module: zero external URLs, zero CDN imports, zero DOM string injection.
 */

export const ASPECT_PRESETS = {
  '16:9': { label: '16:9 YouTube 1080p', width: 1920, height: 1080 },
  '9:16': { label: '9:16 Shorts / Reels', width: 1080, height: 1920 },
  '1:1': { label: '1:1 Square', width: 1080, height: 1080 },
};

export const BRAND_PRESETS = [
  {
    name: 'Rocko Neon',
    colors: {
      background: '#080d1a',
      surface: '#131d35',
      primary: '#38bdf8',
      secondary: '#a855f7',
      accent: '#22d3ee',
      text: '#f8fafc',
    },
    fonts: {
      heading: 'system-ui, -apple-system, Segoe UI, sans-serif',
      body: 'system-ui, -apple-system, Segoe UI, sans-serif',
      mono: 'ui-monospace, SFMono-Regular, Menlo, monospace',
    },
    safe_margin_pct: 6,
    intro_style: 'kinetic_wipe',
    outro_style: 'clean_fade',
    logo_path: '',
  },
  {
    name: 'Broadcast Obsidian',
    colors: {
      background: '#0b0b0f',
      surface: '#191a23',
      primary: '#f97316',
      secondary: '#ef4444',
      accent: '#fbbf24',
      text: '#fafafa',
    },
    fonts: {
      heading: 'Trebuchet MS, Verdana, sans-serif',
      body: 'system-ui, -apple-system, Segoe UI, sans-serif',
      mono: 'ui-monospace, SFMono-Regular, Menlo, monospace',
    },
    safe_margin_pct: 8,
    intro_style: 'radial_flash',
    outro_style: 'clean_fade',
    logo_path: '',
  },
  {
    name: 'Editorial Paper',
    colors: {
      background: '#f5f2eb',
      surface: '#ffffff',
      primary: '#0f172a',
      secondary: '#2563eb',
      accent: '#0d9488',
      text: '#111827',
    },
    fonts: {
      heading: 'Georgia, Cambria, serif',
      body: 'system-ui, -apple-system, Segoe UI, sans-serif',
      mono: 'ui-monospace, SFMono-Regular, Menlo, monospace',
    },
    safe_margin_pct: 7,
    intro_style: 'clean_fade',
    outro_style: 'clean_fade',
    logo_path: '',
  },
  {
    name: 'Synthwave Pulse',
    colors: {
      background: '#120826',
      surface: '#1f103d',
      primary: '#f43f5e',
      secondary: '#8b5cf6',
      accent: '#2dd4bf',
      text: '#fdf2f8',
    },
    fonts: {
      heading: 'ui-monospace, SFMono-Regular, Menlo, monospace',
      body: 'system-ui, -apple-system, Segoe UI, sans-serif',
      mono: 'ui-monospace, SFMono-Regular, Menlo, monospace',
    },
    safe_margin_pct: 6,
    intro_style: 'isometric_reveal',
    outro_style: 'radial_flash',
    logo_path: '',
  },
];

export const SHOT_RECIPES = [
  {
    recipe: 'product_launch',
    label: 'Product Launch / Brag',
    shortTag: 'Launch',
    color: '#0284c7',
    defaults: {
      title: 'Launch Hero',
      duration: 4.0,
      kicker: 'ROCKO APP v0.1.0',
      headline: 'Code-First Motion Graphics',
      subtitle: 'Build 60fps launch videos, explainers, and alpha overlays inside Agent Rocko.',
      nodes: ['60fps Canvas', 'SQLite Co-Drive', 'HTML5 Export', 'VME Ready'],
      easing: 'easeOutCubic',
      graph_mode: 'sine_wave',
      camera: { zoom_from: 0.94, zoom_to: 1.04, pan_x: 0, pan_y: 0 },
    },
  },
  {
    recipe: 'kinetic_typography',
    label: 'Kinetic Typography',
    shortTag: 'Type',
    color: '#7c3aed',
    defaults: {
      title: 'Kinetic Beat Hook',
      duration: 3.0,
      kicker: 'BEAT-SYNCED COPY',
      headline: 'SHIP FAST. ANIMATE CRISP.',
      subtitle: 'Zero-jitter spring typography locked to Rocko DAW and VME beats.',
      nodes: ['Spring Easing', 'Safe Margins', 'Beat Pulse'],
      easing: 'spring',
      graph_mode: 'sine_wave',
      camera: { zoom_from: 0.98, zoom_to: 1.08, pan_x: 0, pan_y: 0 },
    },
  },
  {
    recipe: 'feature_spotlight',
    label: 'Feature Spotlight',
    shortTag: 'Spotlight',
    color: '#0d9488',
    defaults: {
      title: 'Feature Callout',
      duration: 3.5,
      kicker: 'FEATURE SPOTLIGHT',
      headline: 'Deterministic Render Plans',
      subtitle: 'Generate verifiable FFmpeg, HyperFrames, and VME timeline manifests safely.',
      nodes: ['Zero Auto-Downloads', 'SHA-256 Receipts', 'Optimistic Rev Locks'],
      easing: 'easeOutExpo',
      graph_mode: 'bar_comparison',
      camera: { zoom_from: 0.97, zoom_to: 1.03, pan_x: 0, pan_y: 0 },
    },
  },
  {
    recipe: 'isometric_diagram',
    label: 'Isometric System Diagram',
    shortTag: 'Isometric',
    color: '#2563eb',
    defaults: {
      title: 'System Architecture',
      duration: 4.0,
      kicker: 'ISOMETRIC PIPELINE',
      headline: 'Repo to VME Composition',
      subtitle: 'Structured shot plans flow cleanly from repo scan to frame capture.',
      nodes: ['Repo Scan', 'Motion Engine', 'HTML Deliverable', 'VME Timeline'],
      easing: 'easeInOutCubic',
      graph_mode: 'sine_wave',
      camera: { zoom_from: 0.95, zoom_to: 1.05, pan_x: 0, pan_y: 0 },
    },
  },
  {
    recipe: 'math_graph',
    label: 'Math / Graph Explainer',
    shortTag: 'Graph',
    color: '#d97706',
    defaults: {
      title: 'Performance Curve',
      duration: 3.5,
      kicker: 'MANIMGX STYLE EXPLAINER',
      headline: 'Frame Pacing at 16.67ms',
      subtitle: 'Smooth parametric curves and real-time harmonic telemetry.',
      nodes: ['60 FPS', '0ms Jitter', '4K Ready'],
      easing: 'easeOutCubic',
      graph_mode: 'sine_wave',
      camera: { zoom_from: 0.98, zoom_to: 1.02, pan_x: 0, pan_y: 0 },
    },
  },
  {
    recipe: 'lower_third',
    label: 'Lower-Third / Bumper',
    shortTag: 'Overlay',
    color: '#db2777',
    defaults: {
      title: 'Broadcast Lower-Third',
      duration: 3.0,
      kicker: 'VME ALPHA OVERLAY',
      headline: 'Rocko Motion Studio',
      subtitle: 'Broadcast-safe chyron & intro bumper for native VME compositing',
      nodes: ['Alpha Safe', 'Title Safe 90%'],
      easing: 'easeOutBack',
      graph_mode: 'sine_wave',
      camera: { zoom_from: 1.0, zoom_to: 1.0, pan_x: 0, pan_y: 0 },
    },
  },
  {
    recipe: '3d_cinematic',
    label: '3D Cinematic Shot (Rocko 3D)',
    shortTag: '3D PBR',
    color: '#0891b2',
    defaults: {
      title: '3D Studio Turntable',
      duration: 4.0,
      kicker: 'ROCKO 3D NATIVE MIT',
      headline: 'Offscreen 3D Shaded Turntable',
      subtitle: 'Deterministic 3D turntable & PBR lighting preview rendered offline.',
      nodes: ['Turntable Rig', '3-Point Lighting', 'Zero External Deps'],
      easing: 'easeInOutCubic',
      graph_mode: 'sine_wave',
      camera: { zoom_from: 0.96, zoom_to: 1.06, pan_x: 0, pan_y: 0 },
    },
  },
];

export function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

export function lerp(a, b, t) {
  return a + (b - a) * t;
}

export const EASINGS = {
  linear: (t) => clamp(t, 0, 1),
  easeOutCubic: (t) => {
    const x = clamp(t, 0, 1);
    return 1 - Math.pow(1 - x, 3);
  },
  easeInOutCubic: (t) => {
    const x = clamp(t, 0, 1);
    return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
  },
  easeOutExpo: (t) => {
    const x = clamp(t, 0, 1);
    return x >= 1 ? 1 : 1 - Math.pow(2, -10 * x);
  },
  easeOutBack: (t) => {
    const x = clamp(t, 0, 1);
    const c1 = 1.70158;
    const c3 = c1 + 1;
    return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
  },
  spring: (t) => {
    const x = clamp(t, 0, 1);
    if (x === 0 || x === 1) return x;
    return 1 - Math.exp(-7.5 * x) * Math.cos(14 * x);
  },
};

export function evaluateEasing(name, t) {
  const fn = EASINGS[name] || EASINGS.easeOutCubic;
  return fn(t);
}

export function evaluateKeyframes(keyframes, progress, defaults = {}) {
  const out = {
    cameraZoom: defaults.cameraZoom ?? 1,
    titleY: defaults.titleY ?? 0,
    opacity: defaults.opacity ?? 1,
    rotation: defaults.rotation ?? 0,
    accentSweep: defaults.accentSweep ?? progress,
  };
  if (!Array.isArray(keyframes) || keyframes.length === 0) {
    return out;
  }

  const byProp = new Map();
  for (const kf of keyframes) {
    if (!kf || typeof kf.property !== 'string') continue;
    const pct = clamp(Number(kf.time_pct ?? 0), 0, 100) / 100;
    const val = Number(kf.value);
    if (!Number.isFinite(val)) continue;
    if (!byProp.has(kf.property)) byProp.set(kf.property, []);
    byProp.get(kf.property).push({
      t: pct,
      value: val,
      easing: kf.easing || 'easeOutCubic',
    });
  }

  for (const [prop, points] of byProp.entries()) {
    points.sort((a, b) => a.t - b.t);
    if (progress <= points[0].t) {
      out[prop] = points[0].value;
      continue;
    }
    const last = points[points.length - 1];
    if (progress >= last.t) {
      out[prop] = last.value;
      continue;
    }
    for (let i = 0; i < points.length - 1; i += 1) {
      const a = points[i];
      const b = points[i + 1];
      if (progress >= a.t && progress <= b.t) {
        const span = Math.max(0.0001, b.t - a.t);
        const segT = evaluateEasing(b.easing, (progress - a.t) / span);
        out[prop] = lerp(a.value, b.value, segT);
        break;
      }
    }
  }
  return out;
}

export function computeShotTimeline(shots) {
  let cursor = 0;
  const list = Array.isArray(shots) ? shots : [];
  const timed = list.map((shot, idx) => {
    const duration = Math.max(0.5, Number(shot.duration ?? 3.5));
    const start = cursor;
    const end = start + duration;
    cursor = end;
    return {
      ...shot,
      index: idx,
      start,
      end,
      duration,
    };
  });
  return {
    shots: timed,
    totalDuration: Math.max(1, cursor),
  };
}

export function findActiveShot(timedShots, timeSec) {
  if (!Array.isArray(timedShots) || timedShots.length === 0) {
    return null;
  }
  const t = Math.max(0, Number(timeSec) || 0);
  for (let i = 0; i < timedShots.length; i += 1) {
    const s = timedShots[i];
    if (t >= s.start && (t < s.end || i === timedShots.length - 1)) {
      const localTime = clamp(t - s.start, 0, s.duration);
      return {
        shot: s,
        index: i,
        localTime,
        progress: clamp(localTime / Math.max(0.001, s.duration), 0, 1),
      };
    }
  }
  const last = timedShots[timedShots.length - 1];
  return {
    shot: last,
    index: timedShots.length - 1,
    localTime: last.duration,
    progress: 1,
  };
}

export function formatTimecode(timeSec, fps = 60) {
  const safeFps = Math.max(1, Math.round(Number(fps) || 60));
  const clamped = Math.max(0, Number(timeSec) || 0);
  const totalFrames = Math.floor(clamped * safeFps + 0.0001);
  const frames = totalFrames % safeFps;
  const totalSeconds = Math.floor(totalFrames / safeFps);
  const seconds = totalSeconds % 60;
  const minutes = Math.floor(totalSeconds / 60);
  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(minutes)}:${pad(seconds)}:${pad(frames)}`;
}

export function generateBeatGrid(bpm, durationSec, offsetSec = 0) {
  const safeBpm = clamp(Number(bpm) || 120, 40, 240);
  const step = 60 / safeBpm;
  const start = Math.max(0, Number(offsetSec) || 0);
  const end = Math.max(1, Number(durationSec) || 18);
  const beats = [];
  for (let t = start; t <= end + 0.001; t += step) {
    beats.push(Math.round(t * 1000) / 1000);
    if (beats.length >= 256) break;
  }
  return beats;
}

export function createShotFromRecipe(recipeId, seqNum = 1) {
  const spec = SHOT_RECIPES.find((r) => r.recipe === recipeId) || SHOT_RECIPES[0];
  const d = spec.defaults;
  return {
    shot_id: `shot_${recipeId}_${Date.now().toString(36)}_${seqNum}`,
    recipe: spec.recipe,
    title: d.title,
    duration: d.duration,
    kicker: d.kicker,
    headline: d.headline,
    subtitle: d.subtitle,
    nodes: [...d.nodes],
    easing: d.easing,
    graph_mode: d.graph_mode,
    camera: { ...d.camera },
    keyframes: [
      { id: `kf_${seqNum}_1`, time_pct: 0, property: 'opacity', value: 0, easing: 'easeOutCubic' },
      { id: `kf_${seqNum}_2`, time_pct: 15, property: 'opacity', value: 1, easing: 'easeOutCubic' },
      { id: `kf_${seqNum}_3`, time_pct: 92, property: 'opacity', value: 1, easing: 'linear' },
      { id: `kf_${seqNum}_4`, time_pct: 100, property: 'opacity', value: 0.92, easing: 'easeOutCubic' },
    ],
  };
}

export function createDefaultComposition() {
  const shots = [
    createShotFromRecipe('product_launch', 1),
    createShotFromRecipe('kinetic_typography', 2),
    createShotFromRecipe('isometric_diagram', 3),
    createShotFromRecipe('math_graph', 4),
    createShotFromRecipe('feature_spotlight', 5),
    createShotFromRecipe('lower_third', 6),
  ];
  const totalDur = shots.reduce((acc, s) => acc + s.duration, 0);
  const brand = BRAND_PRESETS[0];
  return {
    composition_id: 'comp_demo_launch',
    name: 'Rocko Launch Reel',
    aspect_ratio: '16:9',
    width: 1920,
    height: 1080,
    fps: 60,
    duration_sec: totalDur,
    revision: 1,
    brand_kit: {
      name: brand.name,
      colors: { ...brand.colors },
      fonts: { ...brand.fonts },
      safe_margin_pct: brand.safe_margin_pct,
      intro_style: brand.intro_style,
      outro_style: brand.outro_style,
      logo_path: brand.logo_path,
    },
    beat_sync: {
      bpm: 120,
      offset_sec: 0,
      source: 'rocko-daw',
      beats: generateBeatGrid(120, totalDur, 0),
    },
    shots,
  };
}

function getBeatIntensity(beats, timeSec) {
  if (!Array.isArray(beats) || beats.length === 0) return 0;
  let nearest = Infinity;
  for (let i = 0; i < beats.length; i += 1) {
    const diff = timeSec - beats[i];
    if (diff >= 0 && diff < nearest) {
      nearest = diff;
    }
  }
  if (nearest > 0.24) return 0;
  return Math.pow(1 - nearest / 0.24, 2);
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  if (!(w > 0 && h > 0)) return;
  const radius = Math.max(0, Math.min(Number(r) || 0, w / 2, h / 2));
  ctx.moveTo(x + radius, y);
  ctx.arcTo(x + w, y, x + w, y + h, radius);
  ctx.arcTo(x + w, y + h, x, y + h, radius);
  ctx.arcTo(x, y + h, x, y, radius);
  ctx.arcTo(x, y, x + w, y, radius);
  ctx.closePath();
}

function drawWrappedText(ctx, text, x, y, maxWidth, lineHeight, align = 'left') {
  const words = String(text || '').split(/\s+/).filter(Boolean);
  if (words.length === 0) return 0;
  ctx.textAlign = align;
  let line = '';
  let lines = 0;
  for (let i = 0; i < words.length; i += 1) {
    const test = line ? `${line} ${words[i]}` : words[i];
    if (ctx.measureText(test).width > maxWidth && line) {
      ctx.fillText(line, x, y + lines * lineHeight);
      line = words[i];
      lines += 1;
    } else {
      line = test;
    }
  }
  if (line) {
    ctx.fillText(line, x, y + lines * lineHeight);
    lines += 1;
  }
  return lines;
}

function drawAlphaChecker(ctx, w, h) {
  const cell = Math.max(16, Math.round(Math.min(w, h) / 36));
  for (let y = 0; y < h; y += cell) {
    for (let x = 0; x < w; x += cell) {
      const dark = ((x / cell) + (y / cell)) % 2 === 0;
      ctx.fillStyle = dark ? '#1a2234' : '#263149';
      ctx.fillRect(x, y, cell, cell);
    }
  }
}

function drawBackdrop(ctx, w, h, brand, progress, beatPulse, recipe, alphaPreview) {
  if (alphaPreview && recipe === 'lower_third') {
    drawAlphaChecker(ctx, w, h);
    return;
  }
  if (alphaPreview) {
    drawAlphaChecker(ctx, w, h);
    ctx.save();
    ctx.globalAlpha = 0.72;
  }
  const c = brand.colors;
  const bgGrad = ctx.createLinearGradient(0, 0, w, h);
  bgGrad.addColorStop(0, c.background);
  bgGrad.addColorStop(1, c.surface);
  ctx.fillStyle = bgGrad;
  ctx.fillRect(0, 0, w, h);

  // Subtle radial brand glow reacting to progress and beat
  const gx = w * (0.28 + 0.44 * Math.sin(progress * Math.PI));
  const gy = h * (0.32 + 0.16 * Math.cos(progress * Math.PI * 2));
  const rad = Math.max(w, h) * (0.48 + beatPulse * 0.08);
  const orb = ctx.createRadialGradient(gx, gy, 10, gx, gy, rad);
  orb.addColorStop(0, `${c.primary}38`);
  orb.addColorStop(0.55, `${c.secondary}18`);
  orb.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = orb;
  ctx.fillRect(0, 0, w, h);

  // Crisp subtle broadcast grid
  const step = Math.round(Math.min(w, h) / 14);
  ctx.strokeStyle = `${c.text}0d`;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = step; x < w; x += step) {
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h);
  }
  for (let y = step; y < h; y += step) {
    ctx.moveTo(0, y);
    ctx.lineTo(w, y);
  }
  ctx.stroke();

  if (alphaPreview) {
    ctx.restore();
  }
}

function drawProductLaunch(ctx, w, h, shot, brand, eased, progress, beatPulse) {
  const c = brand.colors;
  const minDim = Math.min(w, h);
  const isPortrait = h > w;
  const cx = w * 0.5;
  const topY = isPortrait ? h * 0.16 : h * 0.19;

  // Kicker pill
  const pillSlide = lerp(30, 0, eased);
  ctx.save();
  ctx.globalAlpha = clamp(progress * 5, 0, 1);
  ctx.font = `700 ${Math.round(minDim * 0.024)}px ${brand.fonts.mono}`;
  const kickerText = (shot.kicker || 'LAUNCH').toUpperCase();
  const kickerW = ctx.measureText(kickerText).width + minDim * 0.06;
  const pillH = minDim * 0.052;
  drawRoundedRect(ctx, cx - kickerW / 2, topY + pillSlide - pillH / 2, kickerW, pillH, pillH / 2);
  ctx.fillStyle = `${c.primary}26`;
  ctx.fill();
  ctx.strokeStyle = c.primary;
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.fillStyle = c.accent;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(kickerText, cx, topY + pillSlide);
  ctx.restore();

  // Headline
  const headY = topY + minDim * 0.12 + lerp(48, 0, eased);
  ctx.save();
  ctx.fillStyle = c.text;
  ctx.font = `800 ${Math.round(minDim * (isPortrait ? 0.072 : 0.082))}px ${brand.fonts.heading}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  drawWrappedText(ctx, shot.headline || shot.title, cx, headY, w * 0.82, minDim * 0.092, 'center');

  // Subtitle
  ctx.fillStyle = `${c.text}cc`;
  ctx.font = `500 ${Math.round(minDim * 0.032)}px ${brand.fonts.body}`;
  drawWrappedText(
    ctx,
    shot.subtitle || '',
    cx,
    headY + minDim * 0.18,
    w * 0.76,
    minDim * 0.046,
    'center'
  );
  ctx.restore();

  // Showcase card with animated feature chips
  const cardW = w * (isPortrait ? 0.84 : 0.72);
  const cardH = h * (isPortrait ? 0.34 : 0.32);
  const cardX = cx - cardW / 2;
  const cardY = h * (isPortrait ? 0.54 : 0.56) + lerp(60, 0, eased);

  ctx.save();
  drawRoundedRect(ctx, cardX, cardY, cardW, cardH, 18);
  ctx.fillStyle = `${c.surface}e8`;
  ctx.fill();
  ctx.strokeStyle = beatPulse > 0.25 ? c.accent : `${c.primary}88`;
  ctx.lineWidth = 2 + beatPulse * 2;
  ctx.stroke();

  // Window header dots
  const dotY = cardY + 24;
  [c.primary, c.secondary, c.accent].forEach((col, i) => {
    ctx.beginPath();
    ctx.arc(cardX + 26 + i * 20, dotY, 6, 0, Math.PI * 2);
    ctx.fillStyle = col;
    ctx.fill();
  });

  // Feature cards inside showcase
  const nodes = Array.isArray(shot.nodes) && shot.nodes.length > 0
    ? shot.nodes.slice(0, 4)
    : ['60fps Canvas', 'SQLite Co-Drive', 'HTML5 Export', 'VME Ready'];
  const cols = isPortrait ? 2 : nodes.length;
  const gap = 16;
  const innerPad = 24;
  const boxW = (cardW - innerPad * 2 - gap * (cols - 1)) / cols;
  const boxH = isPortrait ? (cardH - 84) / 2 : cardH - 80;

  nodes.forEach((label, idx) => {
    const colIdx = idx % cols;
    const rowIdx = Math.floor(idx / cols);
    const stagger = evaluateEasing('easeOutBack', clamp((progress - idx * 0.08) * 2.2, 0, 1));
    const bx = cardX + innerPad + colIdx * (boxW + gap);
    const by = cardY + 54 + rowIdx * (boxH + 12) + lerp(24, 0, stagger);

    ctx.save();
    ctx.globalAlpha = clamp(stagger, 0, 1);
    drawRoundedRect(ctx, bx, by, boxW, boxH - 4, 12);
    ctx.fillStyle = `${c.background}dd`;
    ctx.fill();
    ctx.strokeStyle = `${c.primary}55`;
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Accent bar
    ctx.fillStyle = idx % 2 === 0 ? c.primary : c.secondary;
    ctx.fillRect(bx + 14, by + 16, Math.max(24, (boxW - 28) * stagger), 5);

    ctx.fillStyle = c.text;
    ctx.font = `700 ${Math.round(minDim * 0.028)}px ${brand.fonts.heading}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    drawWrappedText(ctx, label, bx + 14, by + 34, boxW - 28, minDim * 0.036, 'left');
    ctx.restore();
  });
  ctx.restore();
}

function drawKineticTypography(ctx, w, h, shot, brand, eased, progress, beatPulse) {
  const c = brand.colors;
  const minDim = Math.min(w, h);
  const words = String(shot.headline || 'SHIP CRISP MOTION')
    .split(/\s+/)
    .filter(Boolean);

  // Diagonal sweep ribbon
  ctx.save();
  ctx.translate(w * 0.5, h * 0.5);
  ctx.rotate(-0.08);
  const barW = w * 1.3 * eased;
  const barH = minDim * (0.24 + beatPulse * 0.03);
  ctx.fillStyle = `${c.primary}1e`;
  ctx.fillRect(-barW / 2, -barH / 2, barW, barH);
  ctx.fillStyle = c.accent;
  ctx.fillRect(-barW / 2, -barH / 2, barW, 4);
  ctx.fillRect(-barW / 2, barH / 2 - 4, barW, 4);
  ctx.restore();

  // Staggered spring words
  const fontSize = Math.round(minDim * (words.length > 4 ? 0.088 : 0.115));
  const lineH = fontSize * 1.12;
  const startY = h * 0.5 - ((words.length - 1) * lineH) * 0.5;

  words.forEach((word, idx) => {
    const localP = clamp((progress - idx * 0.09) * 2.5, 0, 1);
    const pop = evaluateEasing('spring', localP);
    const y = startY + idx * lineH + lerp(70, 0, pop);
    const scale = lerp(0.76, 1 + beatPulse * 0.04, pop);

    ctx.save();
    ctx.translate(w * 0.5, y);
    ctx.scale(scale, scale);
    ctx.globalAlpha = clamp(localP * 3, 0, 1);
    ctx.font = `900 ${fontSize}px ${brand.fonts.heading}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = idx % 2 === 1 ? c.primary : c.text;
    ctx.fillText(word.toUpperCase(), 0, 0);
    ctx.restore();
  });

  // Bottom ticker subtitle
  ctx.save();
  ctx.globalAlpha = clamp((progress - 0.25) * 3, 0, 1);
  ctx.fillStyle = c.accent;
  ctx.font = `600 ${Math.round(minDim * 0.028)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(shot.subtitle || shot.kicker || '', w * 0.5, h * 0.84);
  ctx.restore();
}

function drawFeatureSpotlight(ctx, w, h, shot, brand, eased, progress, beatPulse) {
  const c = brand.colors;
  const minDim = Math.min(w, h);
  const isPortrait = h > w;
  const pad = w * 0.08;

  const leftX = pad;
  const leftW = isPortrait ? w - pad * 2 : w * 0.44;
  const leftY = isPortrait ? h * 0.14 : h * 0.24;

  // Kicker
  ctx.save();
  ctx.fillStyle = c.accent;
  ctx.font = `700 ${Math.round(minDim * 0.025)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText((shot.kicker || 'SPOTLIGHT').toUpperCase(), leftX, leftY);

  // Headline
  ctx.fillStyle = c.text;
  ctx.font = `800 ${Math.round(minDim * 0.068)}px ${brand.fonts.heading}`;
  drawWrappedText(ctx, shot.headline || shot.title, leftX, leftY + minDim * 0.055, leftW, minDim * 0.078, 'left');

  // Subtitle
  ctx.fillStyle = `${c.text}cc`;
  ctx.font = `500 ${Math.round(minDim * 0.03)}px ${brand.fonts.body}`;
  drawWrappedText(ctx, shot.subtitle || '', leftX, leftY + minDim * 0.24, leftW, minDim * 0.044, 'left');
  ctx.restore();

  // Spotlight visual card
  const cardX = isPortrait ? pad : w * 0.55;
  const cardY = isPortrait ? h * 0.46 : h * 0.2;
  const cardW = isPortrait ? w - pad * 2 : w * 0.37;
  const cardH = isPortrait ? h * 0.4 : h * 0.6;

  ctx.save();
  drawRoundedRect(ctx, cardX, cardY, cardW, cardH, 20);
  ctx.fillStyle = `${c.surface}ee`;
  ctx.fill();
  ctx.strokeStyle = c.primary;
  ctx.lineWidth = 2.5;
  ctx.stroke();

  // Pulsing highlight ring
  const ringX = cardX + cardW * 0.5;
  const ringY = cardY + cardH * 0.28;
  const baseR = minDim * 0.08;
  ctx.beginPath();
  ctx.arc(ringX, ringY, baseR + beatPulse * 14, 0, Math.PI * 2);
  ctx.strokeStyle = `${c.accent}77`;
  ctx.lineWidth = 4;
  ctx.stroke();

  ctx.beginPath();
  ctx.arc(ringX, ringY, baseR * 0.72, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * eased);
  ctx.strokeStyle = c.primary;
  ctx.lineWidth = 8;
  ctx.stroke();

  ctx.fillStyle = c.text;
  ctx.font = `800 ${Math.round(minDim * 0.036)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(`${Math.round(eased * 100)}%`, ringX, ringY);

  // Bullets
  const bullets = Array.isArray(shot.nodes) && shot.nodes.length > 0
    ? shot.nodes.slice(0, 4)
    : ['Offline Safe', 'Optimistic Lock', '60fps Output'];
  bullets.forEach((item, idx) => {
    const p = evaluateEasing('easeOutCubic', clamp((progress - 0.15 - idx * 0.12) * 2.5, 0, 1));
    const iy = cardY + cardH * 0.52 + idx * (minDim * 0.068);
    ctx.save();
    ctx.globalAlpha = p;
    ctx.fillStyle = idx % 2 === 0 ? c.primary : c.secondary;
    ctx.beginPath();
    ctx.arc(cardX + 30, iy + 8, 6, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = c.text;
    ctx.font = `600 ${Math.round(minDim * 0.028)}px ${brand.fonts.body}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(item, cardX + 48 + lerp(18, 0, p), iy + 8);
    ctx.restore();
  });
  ctx.restore();
}

function drawIsoBox(ctx, cx, cy, sizeX, sizeY, depth, topCol, leftCol, rightCol, label, textCol, font) {
  const hw = sizeX * 0.5;
  const hh = sizeY * 0.5;

  // Top face
  ctx.beginPath();
  ctx.moveTo(cx, cy - hh);
  ctx.lineTo(cx + hw, cy);
  ctx.lineTo(cx, cy + hh);
  ctx.lineTo(cx - hw, cy);
  ctx.closePath();
  ctx.fillStyle = topCol;
  ctx.fill();

  // Left face
  ctx.beginPath();
  ctx.moveTo(cx - hw, cy);
  ctx.lineTo(cx, cy + hh);
  ctx.lineTo(cx, cy + hh + depth);
  ctx.lineTo(cx - hw, cy + depth);
  ctx.closePath();
  ctx.fillStyle = leftCol;
  ctx.fill();

  // Right face
  ctx.beginPath();
  ctx.moveTo(cx + hw, cy);
  ctx.lineTo(cx, cy + hh);
  ctx.lineTo(cx, cy + hh + depth);
  ctx.lineTo(cx + hw, cy + depth);
  ctx.closePath();
  ctx.fillStyle = rightCol;
  ctx.fill();

  ctx.fillStyle = textCol;
  ctx.font = font;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(label, cx, cy);
}

function drawIsometricDiagram(ctx, w, h, shot, brand, eased, progress, beatPulse) {
  const c = brand.colors;
  const minDim = Math.min(w, h);

  // Header
  ctx.save();
  ctx.fillStyle = c.accent;
  ctx.font = `700 ${Math.round(minDim * 0.024)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'center';
  ctx.fillText((shot.kicker || 'ISOMETRIC DIAGRAM').toUpperCase(), w * 0.5, h * 0.11);

  ctx.fillStyle = c.text;
  ctx.font = `800 ${Math.round(minDim * 0.056)}px ${brand.fonts.heading}`;
  ctx.fillText(shot.headline || shot.title, w * 0.5, h * 0.175);
  ctx.restore();

  const nodes = Array.isArray(shot.nodes) && shot.nodes.length > 0
    ? shot.nodes.slice(0, 4)
    : ['Source', 'Engine', 'Export', 'VME'];
  const count = nodes.length;
  const pts = nodes.map((label, idx) => {
    const frac = count === 1 ? 0.5 : idx / (count - 1);
    const x = lerp(w * 0.2, w * 0.8, frac);
    const y = h * 0.52 + (idx % 2 === 0 ? -h * 0.09 : h * 0.09);
    return { label, x, y };
  });

  // Animated isometric connectors + traveling data packets
  for (let i = 0; i < pts.length - 1; i += 1) {
    const a = pts[i];
    const b = pts[i + 1];
    ctx.save();
    ctx.strokeStyle = `${c.primary}99`;
    ctx.lineWidth = 4;
    ctx.setLineDash([10, 8]);
    ctx.lineDashOffset = -progress * 120;
    ctx.beginPath();
    ctx.moveTo(a.x, a.y + 18);
    ctx.lineTo(b.x, b.y + 18);
    ctx.stroke();

    // Glowing data packet
    const pktT = (progress * 2.4 + i * 0.25) % 1;
    const px = lerp(a.x, b.x, pktT);
    const py = lerp(a.y + 18, b.y + 18, pktT);
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.arc(px, py, 8 + beatPulse * 4, 0, Math.PI * 2);
    ctx.fillStyle = c.accent;
    ctx.fill();
    ctx.restore();
  }

  // Draw isometric 3D blocks
  const boxW = Math.min(w * 0.22, minDim * 0.28);
  const boxH = boxW * 0.52;
  const depth = boxH * 0.52;
  const font = `700 ${Math.round(minDim * 0.023)}px ${brand.fonts.heading}`;

  pts.forEach((pt, idx) => {
    const localP = evaluateEasing('easeOutBack', clamp((progress - idx * 0.1) * 2.2, 0, 1));
    const lift = lerp(65, 0, localP) - Math.sin(progress * Math.PI * 2 + idx) * 6;
    const isAlt = idx % 2 === 1;
    ctx.save();
    ctx.globalAlpha = clamp(localP, 0, 1);
    drawIsoBox(
      ctx,
      pt.x,
      pt.y + lift,
      boxW,
      boxH,
      depth,
      isAlt ? c.secondary : c.primary,
      c.surface,
      c.background,
      pt.label,
      '#ffffff',
      font
    );
    ctx.restore();
  });

  // Caption
  ctx.save();
  ctx.fillStyle = `${c.text}cc`;
  ctx.font = `500 ${Math.round(minDim * 0.028)}px ${brand.fonts.body}`;
  ctx.textAlign = 'center';
  drawWrappedText(ctx, shot.subtitle || '', w * 0.5, h * 0.84, w * 0.78, minDim * 0.04, 'center');
  ctx.restore();
}

function drawMathGraph(ctx, w, h, shot, brand, eased, progress, beatPulse) {
  const c = brand.colors;
  const minDim = Math.min(w, h);
  const mode = shot.graph_mode || 'sine_wave';

  // Header
  ctx.save();
  ctx.fillStyle = c.accent;
  ctx.font = `700 ${Math.round(minDim * 0.024)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'left';
  ctx.fillText((shot.kicker || 'MATH / GRAPH EXPLAINER').toUpperCase(), w * 0.09, h * 0.11);

  ctx.fillStyle = c.text;
  ctx.font = `800 ${Math.round(minDim * 0.056)}px ${brand.fonts.heading}`;
  ctx.fillText(shot.headline || shot.title, w * 0.09, h * 0.18);
  ctx.restore();

  // Plot frame
  const plotX = w * 0.1;
  const plotY = h * 0.27;
  const plotW = w * 0.8;
  const plotH = h * 0.5;

  ctx.save();
  drawRoundedRect(ctx, plotX, plotY, plotW, plotH, 14);
  ctx.fillStyle = `${c.surface}cc`;
  ctx.fill();
  ctx.strokeStyle = `${c.primary}55`;
  ctx.lineWidth = 2;
  ctx.stroke();

  // Axes
  const originX = plotX + 44;
  const originY = plotY + plotH - 40;
  const axisW = plotW - 76;
  const axisH = plotH - 76;

  ctx.strokeStyle = `${c.text}55`;
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(originX, plotY + 26);
  ctx.lineTo(originX, originY);
  ctx.lineTo(originX + axisW, originY);
  ctx.stroke();

  if (mode === 'bar_comparison') {
    const labels = Array.isArray(shot.nodes) && shot.nodes.length > 0
      ? shot.nodes.slice(0, 4)
      : ['Canvas', 'SQLite', 'HTML5', 'VME'];
    const values = [0.68, 0.82, 0.91, 0.98];
    const barGap = 24;
    const barW = (axisW - barGap * (labels.length + 1)) / labels.length;
    labels.forEach((lbl, idx) => {
      const p = evaluateEasing('easeOutExpo', clamp((progress - idx * 0.08) * 2, 0, 1));
      const bh = axisH * values[idx % values.length] * p;
      const bx = originX + barGap + idx * (barW + barGap);
      const by = originY - bh;
      drawRoundedRect(ctx, bx, by, barW, Math.max(4, bh), 8);
      ctx.fillStyle = idx % 2 === 0 ? c.primary : c.secondary;
      ctx.fill();
      ctx.fillStyle = c.text;
      ctx.font = `700 ${Math.round(minDim * 0.022)}px ${brand.fonts.mono}`;
      ctx.textAlign = 'center';
      ctx.fillText(lbl, bx + barW / 2, originY + 22);
    });
  } else {
    const samples = 120;
    const maxSample = Math.max(2, Math.floor(samples * eased));
    const evalY = (u) => {
      if (mode === 'growth_curve') {
        return 1 / (1 + Math.exp(-8 * (u - 0.5)));
      }
      if (mode === 'fourier_pulse') {
        const y = 0.5 + 0.28 * Math.sin(u * Math.PI * 4) + 0.14 * Math.sin(u * Math.PI * 12);
        return clamp(y, 0.06, 0.94);
      }
      return 0.5 + 0.36 * Math.sin(u * Math.PI * 4 + progress * 2.5);
    };

    // Area fill under curve
    ctx.beginPath();
    ctx.moveTo(originX, originY);
    for (let i = 0; i <= maxSample; i += 1) {
      const u = i / samples;
      const x = originX + u * axisW;
      const y = originY - evalY(u) * axisH;
      ctx.lineTo(x, y);
    }
    ctx.lineTo(originX + (maxSample / samples) * axisW, originY);
    ctx.closePath();
    ctx.fillStyle = `${c.primary}28`;
    ctx.fill();

    // Curve stroke
    ctx.beginPath();
    for (let i = 0; i <= maxSample; i += 1) {
      const u = i / samples;
      const x = originX + u * axisW;
      const y = originY - evalY(u) * axisH;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = c.primary;
    ctx.lineWidth = 5;
    ctx.stroke();

    // Leading dot
    const leadU = maxSample / samples;
    const leadX = originX + leadU * axisW;
    const leadY = originY - evalY(leadU) * axisH;
    ctx.beginPath();
    ctx.arc(leadX, leadY, 9 + beatPulse * 4, 0, Math.PI * 2);
    ctx.fillStyle = c.accent;
    ctx.fill();
  }
  ctx.restore();

  // Equation / subtitle readout
  ctx.save();
  ctx.fillStyle = `${c.text}cc`;
  ctx.font = `600 ${Math.round(minDim * 0.026)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'left';
  ctx.fillText(shot.subtitle || 'f(t) = smoothstep(0, 1, t)', plotX, h * 0.85);
  ctx.restore();
}

function drawLowerThird(ctx, w, h, shot, brand, eased, progress, beatPulse) {
  const c = brand.colors;
  const minDim = Math.min(w, h);
  const marginPct = clamp(Number(brand.safe_margin_pct ?? 6), 2, 15) / 100;
  const safeX = w * marginPct;
  const safeBottom = h * (1 - marginPct);
  const boxH = minDim * 0.165;
  const boxW = Math.min(w * (1 - marginPct * 2), minDim * 0.96);
  const boxY = safeBottom - boxH;

  // Slide in and hold
  const exitFactor = progress > 0.88 ? 1 - (progress - 0.88) / 0.12 : 1;
  const reveal = eased * clamp(exitFactor, 0, 1);
  const slideX = lerp(-boxW * 0.35, 0, reveal);

  ctx.save();
  ctx.globalAlpha = clamp(reveal * 1.4, 0, 1);
  ctx.translate(slideX, 0);

  // Main chyron backing
  drawRoundedRect(ctx, safeX, boxY, boxW, boxH, 12);
  ctx.fillStyle = `${c.surface}f2`;
  ctx.fill();
  ctx.strokeStyle = `${c.primary}99`;
  ctx.lineWidth = 2;
  ctx.stroke();

  // Left vertical accent stripe
  const stripeW = 10 + beatPulse * 4;
  drawRoundedRect(ctx, safeX, boxY, stripeW, boxH, 6);
  ctx.fillStyle = c.primary;
  ctx.fill();

  // Kicker badge
  ctx.fillStyle = c.accent;
  ctx.font = `700 ${Math.round(minDim * 0.022)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText((shot.kicker || 'OVERLAY').toUpperCase(), safeX + 28, boxY + 18);

  // Headline
  ctx.fillStyle = c.text;
  ctx.font = `800 ${Math.round(minDim * 0.046)}px ${brand.fonts.heading}`;
  ctx.fillText(shot.headline || shot.title, safeX + 28, boxY + boxH * 0.33);

  // Subtitle
  ctx.fillStyle = `${c.text}cc`;
  ctx.font = `500 ${Math.round(minDim * 0.025)}px ${brand.fonts.body}`;
  ctx.fillText(shot.subtitle || '', safeX + 28, boxY + boxH * 0.69);
  ctx.restore();
}

function draw3DCinematic(ctx, w, h, shot, brand, eased, progress, beatPulse) {
  const c = brand.colors;
  const minDim = Math.min(w, h);
  const cx = w * 0.5;
  const cy = h * 0.5;
  const angle = progress * Math.PI * 2;
  const radius = minDim * (0.2 + beatPulse * 0.015);

  // Perspective turntable rings
  ctx.save();
  ctx.strokeStyle = `${c.primary}55`;
  ctx.lineWidth = 2;
  for (let r = 1; r <= 3; r += 1) {
    ctx.beginPath();
    ctx.ellipse(cx, cy + radius * 0.82, radius * (0.55 + r * 0.38), radius * (0.14 + r * 0.08), 0, 0, Math.PI * 2);
    ctx.stroke();
  }

  // Shaded rotating octahedral facets
  const topPt = { x: cx, y: cy - radius * 1.05 };
  const botPt = { x: cx, y: cy + radius * 0.82 };
  const ringPts = [];
  for (let i = 0; i < 4; i += 1) {
    const a = angle + (i * Math.PI) / 2;
    ringPts.push({
      x: cx + Math.cos(a) * radius * 0.95,
      y: cy - radius * 0.08 + Math.sin(a) * radius * 0.28,
      z: Math.sin(a),
    });
  }
  const facets = [];
  for (let i = 0; i < 4; i += 1) {
    const p1 = ringPts[i];
    const p2 = ringPts[(i + 1) % 4];
    const depth = (p1.z + p2.z) * 0.5;
    facets.push({ p1, p2, depth, top: true, idx: i });
    facets.push({ p1, p2, depth: depth - 0.01, top: false, idx: i });
  }
  facets.sort((a, b) => a.depth - b.depth);
  for (const f of facets) {
    ctx.beginPath();
    ctx.moveTo(f.top ? topPt.x : botPt.x, f.top ? topPt.y : botPt.y);
    ctx.lineTo(f.p1.x, f.p1.y);
    ctx.lineTo(f.p2.x, f.p2.y);
    ctx.closePath();
    ctx.fillStyle = f.idx % 2 === 0 ? c.primary : c.secondary;
    ctx.globalAlpha = f.top ? 0.82 : 0.58;
    ctx.fill();
    ctx.strokeStyle = c.accent;
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
  ctx.restore();

  // Studio caption header
  ctx.save();
  ctx.fillStyle = c.accent;
  ctx.font = `700 ${Math.round(minDim * 0.024)}px ${brand.fonts.mono}`;
  ctx.textAlign = 'center';
  ctx.fillText((shot.kicker || 'ROCKO 3D').toUpperCase(), cx, h * 0.11);
  ctx.fillStyle = c.text;
  ctx.font = `800 ${Math.round(minDim * 0.05)}px ${brand.fonts.heading}`;
  ctx.fillText(shot.headline || shot.title, cx, h * 0.87 + lerp(16, 0, eased));
  ctx.restore();
}

function drawSafeMargins(ctx, w, h, brand) {
  const pct = clamp(Number(brand.safe_margin_pct ?? 6), 2, 15) / 100;
  const actionX = w * (pct * 0.6);
  const actionY = h * (pct * 0.6);
  const titleX = w * pct;
  const titleY = h * pct;

  ctx.save();
  ctx.setLineDash([8, 6]);
  ctx.lineWidth = 1.5;

  // Action safe
  ctx.strokeStyle = 'rgba(56, 189, 248, 0.45)';
  ctx.strokeRect(actionX, actionY, w - actionX * 2, h - actionY * 2);

  // Title safe
  ctx.strokeStyle = 'rgba(245, 158, 11, 0.55)';
  ctx.strokeRect(titleX, titleY, w - titleX * 2, h - titleY * 2);

  // Center crosshair
  ctx.setLineDash([]);
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.25)';
  ctx.beginPath();
  ctx.moveTo(w * 0.5 - 14, h * 0.5);
  ctx.lineTo(w * 0.5 + 14, h * 0.5);
  ctx.moveTo(w * 0.5, h * 0.5 - 14);
  ctx.lineTo(w * 0.5, h * 0.5 + 14);
  ctx.stroke();

  ctx.fillStyle = 'rgba(245, 158, 11, 0.8)';
  ctx.font = '600 14px ui-monospace, monospace';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText(`TITLE SAFE ${Math.round((1 - pct * 2) * 100)}%`, titleX + 8, titleY + 6);
  ctx.restore();
}

export function renderCompositionFrame(ctx, width, height, composition, timeSec, options = {}) {
  const brand = composition.brand_kit || BRAND_PRESETS[0];
  const timeline = computeShotTimeline(composition.shots || []);
  const active = findActiveShot(timeline.shots, timeSec);
  const beats = composition.beat_sync && Array.isArray(composition.beat_sync.beats)
    ? composition.beat_sync.beats
    : [];
  const beatPulse = getBeatIntensity(beats, timeSec);
  const recipe = active ? active.shot.recipe : 'product_launch';

  ctx.save();
  ctx.clearRect(0, 0, width, height);
  drawBackdrop(ctx, width, height, brand, active ? active.progress : 0, beatPulse, recipe, Boolean(options.alphaPreview));

  if (active) {
    const { shot, progress } = active;
    const eased = evaluateEasing(shot.easing || 'easeOutCubic', progress);
    const cam = shot.camera || {};
    const baseZoom = lerp(Number(cam.zoom_from ?? 1), Number(cam.zoom_to ?? 1), eased);
    const kfState = evaluateKeyframes(shot.keyframes, progress, {
      cameraZoom: baseZoom,
      titleY: 0,
      opacity: 1,
      rotation: 0,
      accentSweep: eased,
    });

    ctx.save();
    ctx.globalAlpha = clamp(kfState.opacity, 0, 1);
    ctx.translate(width * 0.5 + Number(cam.pan_x ?? 0), height * 0.5 + Number(cam.pan_y ?? 0) + kfState.titleY);
    ctx.rotate((kfState.rotation * Math.PI) / 180);
    ctx.scale(kfState.cameraZoom, kfState.cameraZoom);
    ctx.translate(-width * 0.5, -height * 0.5);

    if (shot.recipe === 'kinetic_typography') {
      drawKineticTypography(ctx, width, height, shot, brand, eased, progress, beatPulse);
    } else if (shot.recipe === 'feature_spotlight') {
      drawFeatureSpotlight(ctx, width, height, shot, brand, eased, progress, beatPulse);
    } else if (shot.recipe === 'isometric_diagram') {
      drawIsometricDiagram(ctx, width, height, shot, brand, eased, progress, beatPulse);
    } else if (shot.recipe === 'math_graph') {
      drawMathGraph(ctx, width, height, shot, brand, eased, progress, beatPulse);
    } else if (shot.recipe === 'lower_third') {
      drawLowerThird(ctx, width, height, shot, brand, eased, progress, beatPulse);
    } else if (shot.recipe === '3d_cinematic' || String(shot.recipe || '').toLowerCase().includes('3d')) {
      draw3DCinematic(ctx, width, height, shot, brand, eased, progress, beatPulse);
    } else {
      drawProductLaunch(ctx, width, height, shot, brand, eased, progress, beatPulse);
    }
    ctx.restore();
  }

  if (options.showSafeMargins) {
    drawSafeMargins(ctx, width, height, brand);
  }

  // Beat pulse corner LED
  if (beatPulse > 0.08) {
    ctx.save();
    ctx.beginPath();
    ctx.arc(width - 26, 26, 7 + beatPulse * 4, 0, Math.PI * 2);
    ctx.fillStyle = brand.colors.accent || '#22d3ee';
    ctx.globalAlpha = clamp(beatPulse, 0, 1);
    ctx.fill();
    ctx.restore();
  }

  ctx.restore();
  return {
    timeline,
    active,
    beatPulse,
  };
}

export class MotionPlayer {
  constructor(canvas, callbacks = {}) {
    this.canvas = canvas;
    this.ctx = canvas ? canvas.getContext('2d') : null;
    this.callbacks = callbacks;
    this.composition = createDefaultComposition();
    this.currentTime = 0;
    this.playing = false;
    this.loop = true;
    this.showSafeMargins = true;
    this.alphaPreview = false;
    this.rafId = null;
    this.lastFrameTs = 0;
    this.fpsAccum = 0;
    this.fpsFrames = 0;
    this.measuredFps = 60;
    this.renderWidth = 1280;
    this.renderHeight = 720;
    this._tick = this._tick.bind(this);
  }

  getTotalDuration() {
    return computeShotTimeline(this.composition.shots || []).totalDuration;
  }

  setComposition(composition) {
    this.composition = composition;
    const total = this.getTotalDuration();
    this.currentTime = clamp(this.currentTime, 0, total);
    this.render();
  }

  setSafeMargins(enabled) {
    this.showSafeMargins = Boolean(enabled);
    this.render();
  }

  setAlphaPreview(enabled) {
    this.alphaPreview = Boolean(enabled);
    this.render();
  }

  setLoop(enabled) {
    this.loop = Boolean(enabled);
  }

  resizeToContainer(containerEl) {
    if (!this.canvas || !containerEl) return;
    const rect = containerEl.getBoundingClientRect();
    const availW = Math.max(240, rect.width - 28);
    const availH = Math.max(160, rect.height - 28);
    const targetW = Number(this.composition.width) || 1920;
    const targetH = Number(this.composition.height) || 1080;
    const aspect = targetW / targetH;

    let cssW = availW;
    let cssH = cssW / aspect;
    if (cssH > availH) {
      cssH = availH;
      cssW = cssH * aspect;
    }

    const dpr = typeof window !== 'undefined' ? Math.min(2, window.devicePixelRatio || 1) : 1;
    const pixelW = Math.max(320, Math.round(cssW * dpr));
    const pixelH = Math.max(180, Math.round(cssH * dpr));

    this.canvas.style.width = `${Math.round(cssW)}px`;
    this.canvas.style.height = `${Math.round(cssH)}px`;
    if (this.canvas.width !== pixelW || this.canvas.height !== pixelH) {
      this.canvas.width = pixelW;
      this.canvas.height = pixelH;
    }
    this.renderWidth = pixelW;
    this.renderHeight = pixelH;
    this.render();
  }

  setTime(timeSec) {
    const total = this.getTotalDuration();
    this.currentTime = clamp(Number(timeSec) || 0, 0, total);
    this.render();
  }

  stepFrames(deltaFrames) {
    const fps = Math.max(1, Number(this.composition.fps) || 60);
    this.pause();
    this.setTime(this.currentTime + deltaFrames / fps);
  }

  play() {
    if (this.playing) return;
    if (this.currentTime >= this.getTotalDuration() - 0.01) {
      this.currentTime = 0;
    }
    this.playing = true;
    this.lastFrameTs = typeof performance !== 'undefined' ? performance.now() : Date.now();
    this._schedule();
    if (typeof this.callbacks.onPlayState === 'function') {
      this.callbacks.onPlayState(true);
    }
  }

  pause() {
    if (!this.playing) return;
    this.playing = false;
    if (this.rafId !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (typeof this.callbacks.onPlayState === 'function') {
      this.callbacks.onPlayState(false);
    }
  }

  togglePlay() {
    if (this.playing) {
      this.pause();
    } else {
      this.play();
    }
  }

  _schedule() {
    if (!this.playing) return;
    if (typeof requestAnimationFrame === 'function') {
      this.rafId = requestAnimationFrame(this._tick);
    }
  }

  _tick(nowTs) {
    if (!this.playing) return;
    const dtMs = clamp(nowTs - this.lastFrameTs, 0, 100);
    this.lastFrameTs = nowTs;

    this.fpsAccum += dtMs;
    this.fpsFrames += 1;
    if (this.fpsAccum >= 400) {
      this.measuredFps = Math.round((this.fpsFrames * 1000) / Math.max(1, this.fpsAccum) * 10) / 10;
      this.fpsAccum = 0;
      this.fpsFrames = 0;
    }

    const total = this.getTotalDuration();
    this.currentTime += dtMs / 1000;
    if (this.currentTime >= total) {
      if (this.loop) {
        this.currentTime = this.currentTime % Math.max(0.1, total);
      } else {
        this.currentTime = total;
        this.render();
        this.pause();
        return;
      }
    }

    this.render();
    this._schedule();
  }

  render() {
    if (!this.ctx) return;
    const info = renderCompositionFrame(
      this.ctx,
      this.canvas.width || this.renderWidth,
      this.canvas.height || this.renderHeight,
      this.composition,
      this.currentTime,
      {
        showSafeMargins: this.showSafeMargins,
        alphaPreview: this.alphaPreview,
      }
    );
    if (typeof this.callbacks.onFrame === 'function') {
      this.callbacks.onFrame({
        currentTime: this.currentTime,
        totalDuration: info.timeline.totalDuration,
        activeShot: info.active ? info.active.shot : null,
        measuredFps: this.measuredFps,
      });
    }
  }

  destroy() {
    this.pause();
  }
}

/**
 * Compiles a self-contained, zero-CDN, single-file HTML5 Canvas playback deliverable.
 * Safe for Playwright/HyperFrames frame capture or standalone offline browser playback.
 */
export function buildStandaloneHtmlMotion(composition) {
  const safeJson = JSON.stringify(composition).replace(/</g, '\\u003c').replace(/>/g, '\\u003e');
  const title = String(composition.name || 'Rocko Motion Deliverable').replace(/[<>&\x22]/g, '');
  const closeScript = '<' + '/script>';

  return [
    '<!DOCTYPE html>',
    '<html lang="en">',
    '<head>',
    '<meta charset="UTF-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
    `<title>${title} — Rocko Motion Deliverable</title>`,
    '<style>',
    'html,body{margin:0;padding:0;width:100%;height:100%;background:#060911;color:#f8fafc;font-family:system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;overflow:hidden}',
    'canvas{max-width:96vw;max-height:84vh;border-radius:10px;box-shadow:0 16px 40px rgba(0,0,0,0.55);background:#080d1a}',
    '.bar{margin-top:12px;display:flex;gap:10px;align-items:center;font-size:12px}',
    'button{background:#38bdf8;color:#04131d;border:none;border-radius:6px;padding:6px 12px;font-weight:700;cursor:pointer}',
    'input[type=range]{width:280px}',
    '</style>',
    '</head>',
    '<body>',
    `<canvas id="stage" width="${Number(composition.width) || 1920}" height="${Number(composition.height) || 1080}"></canvas>`,
    '<div class="bar">',
    '<button id="toggle" type="button">Pause</button>',
    '<input id="scrubber" type="range" min="0" max="1000" value="0">',
    '<span id="tc">00:00</span>',
    '</div>',
    '<script>',
    `const COMP = ${safeJson};`,
    'const canvas = document.getElementById("stage");',
    'const ctx = canvas.getContext("2d");',
    'const btn = document.getElementById("toggle");',
    'const scrub = document.getElementById("scrubber");',
    'const tc = document.getElementById("tc");',
    'let cursor = 0;',
    'const shots = (COMP.shots || []).map((s) => { const d = Math.max(0.5, Number(s.duration || 3.5)); const o = { ...s, start: cursor, end: cursor + d, duration: d }; cursor += d; return o; });',
    'const total = Math.max(1, cursor);',
    'let time = 0, playing = true, lastTs = performance.now();',
    'function ease(t){ const x = Math.max(0, Math.min(1, t)); return 1 - Math.pow(1 - x, 3); }',
    'function drawFrame(t){',
    '  const w = canvas.width, h = canvas.height;',
    '  const c = (COMP.brand_kit && COMP.brand_kit.colors) || { background:"#080d1a", surface:"#131d35", primary:"#38bdf8", secondary:"#a855f7", accent:"#22d3ee", text:"#f8fafc" };',
    '  const g = ctx.createLinearGradient(0,0,w,h); g.addColorStop(0, c.background); g.addColorStop(1, c.surface);',
    '  ctx.fillStyle = g; ctx.fillRect(0,0,w,h);',
    '  const shot = shots.find((s, i) => t >= s.start && (t < s.end || i === shots.length - 1)) || shots[0];',
    '  if (!shot) return;',
    '  const p = Math.max(0, Math.min(1, (t - shot.start) / Math.max(0.001, shot.duration)));',
    '  const e = ease(p);',
    '  ctx.save(); ctx.textAlign = "center";',
    '  ctx.fillStyle = c.accent; ctx.font = "700 " + Math.round(Math.min(w,h)*0.026) + "px ui-monospace, monospace";',
    '  ctx.fillText(String(shot.kicker || shot.recipe || "").toUpperCase(), w*0.5, h*0.34);',
    '  ctx.fillStyle = c.text; ctx.font = "800 " + Math.round(Math.min(w,h)*0.075) + "px system-ui, sans-serif";',
    '  ctx.fillText(String(shot.headline || shot.title || ""), w*0.5, h*0.47 + (1 - e) * 40);',
    '  ctx.fillStyle = c.primary; ctx.fillRect(w*0.25, h*0.56, w*0.5*e, 6);',
    '  ctx.fillStyle = c.text; ctx.globalAlpha = 0.85; ctx.font = "500 " + Math.round(Math.min(w,h)*0.032) + "px system-ui, sans-serif";',
    '  ctx.fillText(String(shot.subtitle || ""), w*0.5, h*0.64);',
    '  ctx.restore();',
    '  scrub.value = String(Math.round((t / total) * 1000));',
    '  tc.textContent = t.toFixed(2) + "s / " + total.toFixed(2) + "s";',
    '}',
    'window.__ROCKO_SEEK__ = function(sec){ playing = false; time = Math.max(0, Math.min(total, Number(sec) || 0)); drawFrame(time); };',
    'btn.addEventListener("click", () => { playing = !playing; btn.textContent = playing ? "Pause" : "Play"; lastTs = performance.now(); });',
    'scrub.addEventListener("input", () => { playing = false; btn.textContent = "Play"; time = (Number(scrub.value)/1000)*total; drawFrame(time); });',
    'function loop(now){ const dt = Math.min(0.1, (now - lastTs)/1000); lastTs = now; if (playing) { time = (time + dt) % total; } drawFrame(time); requestAnimationFrame(loop); }',
    'requestAnimationFrame(loop);',
    closeScript,
    '</body>',
    '</html>',
  ].join('\n');
}
