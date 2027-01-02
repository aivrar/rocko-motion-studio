import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import {
  APP_ID,
  BRIDGE_PROTOCOL,
  BridgeError,
  isValidRequestId,
  unwrapResponse,
  utf8ByteLength,
} from '../ui/bridge.js';
import {
  SHOT_RECIPES,
  buildStandaloneHtmlMotion,
  computeShotTimeline,
  createDefaultComposition,
  createShotFromRecipe,
  evaluateKeyframes,
  findActiveShot,
  formatTimecode,
} from '../ui/player.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const APP_ROOT = path.resolve(__dirname, '..');
const UI_DIR = path.join(APP_ROOT, 'ui');
const MANIFEST_PATH = path.join(APP_ROOT, 'rocko-app.json');

const FORBIDDEN_INDIE_REFS = [
  'shinyobjectz/raea',
  'nkieswetter/ashen-engine',
  'anomalyco/bloodshot',
  'OpenMontageInc/OpenMontage',
  'FSL-1.1-ALv2',
  'AGPL-3.0',
];

test('rocko-app.json satisfies schema, v0.4.0, zero pip bloat, and <= 64 KiB cap', () => {
  const raw = fs.readFileSync(MANIFEST_PATH);
  assert.ok(raw.length <= 65536, `rocko-app.json (${raw.length} bytes) exceeds 65536-byte host cap`);
  const manifest = JSON.parse(raw.toString('utf8'));
  assert.equal(manifest.app_id, 'rocko-motion-studio');
  assert.equal(manifest.version, '0.4.0');
  assert.equal(manifest.tier, 2);
  assert.equal(manifest.isolate_from_shared, true);
  assert.deepEqual(manifest.python.requirements, []);
  assert.equal(manifest.python.allow_source_builds, false);
  assert.ok(!manifest.permissions.includes('network'), 'manifest must not request network permission');
  assert.equal(manifest.tools.length, 16);

  const renderExec = manifest.tools.find((t) => t.name === 'render_execute');
  assert.ok(renderExec, 'render_execute tool missing');
  for (const engine of ['rocko_motion', 'rocko_3d', 'rocko_montage', 'rocko_capture']) {
    assert.ok(
      renderExec.input_schema.properties.backend.enum.includes(engine),
      `render_execute missing native engine ${engine}`
    );
  }
});

test('ui/index.html enforces strict CSP with zero inline scripts, styles, handlers, or CDNs', () => {
  const html = fs.readFileSync(path.join(UI_DIR, 'index.html'), 'utf8');
  assert.match(html, /http-equiv="Content-Security-Policy"/i);
  assert.ok(html.includes("default-src 'none'"));
  assert.ok(html.includes("script-src 'self'"));
  assert.ok(html.includes("style-src 'self'"));
  assert.ok(!html.includes('unsafe-inline'));
  assert.ok(!html.includes('unsafe-eval'));
  assert.doesNotMatch(html, /<style\b/i);
  assert.doesNotMatch(html, /\bstyle\s*=/i);
  assert.doesNotMatch(html, /\bon[a-z]+\s*=/i);
  assert.doesNotMatch(html, /<script\b(?![^>]*\bsrc=)[^>]*>/i);
  assert.doesNotMatch(html, /https?:\/\//i);
});

test('all UI JS files pass node --check and enforce DOM/CSP safety', () => {
  const uiFiles = fs.readdirSync(UI_DIR).filter((f) => fs.statSync(path.join(UI_DIR, f)).isFile());
  for (const filename of uiFiles) {
    const full = path.join(UI_DIR, filename);
    const text = fs.readFileSync(full, 'utf8');
    for (const forbidden of ['innerHTML', 'outerHTML', 'eval(', 'new Function', 'fetch(', 'http://', 'https://']) {
      assert.ok(!text.includes(forbidden), `ui/${filename} must not contain ${forbidden}`);
    }
    for (const ref of FORBIDDEN_INDIE_REFS) {
      assert.ok(!text.includes(ref), `ui/${filename} must not reference removed third-party repo/license ${ref}`);
    }
    if (filename.endsWith('.js')) {
      execFileSync(process.execPath, ['--check', full], { stdio: 'pipe' });
      if (text.includes('replaceChildren(')) {
        assert.ok(text.includes('filter(Boolean)'), `ui/${filename} must filter(Boolean) before replaceChildren`);
      }
    }
  }
});

test('UI exposes all 4 native MIT engines and live onState auto-sync contract', () => {
  const html = fs.readFileSync(path.join(UI_DIR, 'index.html'), 'utf8');
  const appJs = fs.readFileSync(path.join(UI_DIR, 'app.js'), 'utf8');
  const bridgeJs = fs.readFileSync(path.join(UI_DIR, 'bridge.js'), 'utf8');

  for (const engineId of ['rocko_motion', 'rocko_3d', 'rocko_montage', 'rocko_capture']) {
    assert.ok(html.includes(engineId), `index.html missing native engine ${engineId}`);
    assert.ok(appJs.includes(engineId), `app.js missing native engine ${engineId}`);
  }
  assert.ok(html.includes('Native MIT Render Engines'));
  assert.ok(html.includes('render-exec-quality'));
  assert.ok(bridgeJs.includes('host.state.changed'));
  assert.ok(appJs.includes('onState:'));
  assert.ok(appJs.includes('handleLiveStateSync'));
  assert.ok(appJs.includes('flushPendingLiveSync'));
  assert.ok(appJs.includes('isUserEditingForm'));
  assert.ok(appJs.includes('pendingLiveSync'));
  assert.ok(appJs.includes('shotFormDirty'));
  assert.ok(appJs.includes('focusout'));
  assert.ok(appJs.includes('pointerup'));
  assert.ok(appJs.includes("version: '0.4.0'"));
});

test('live-sync defers without dropping events while scrubbing, editing, or shotFormDirty and flushes cleanly', () => {
  const appJs = fs.readFileSync(path.join(UI_DIR, 'app.js'), 'utf8');
  const startIdx = appJs.indexOf('function isUserEditingForm()');
  const endIdx = appJs.indexOf('function initStudio()');
  assert.ok(startIdx > 0 && endIdx > startIdx, 'live-sync functions must exist in ui/app.js');
  const syncSrc = appJs.slice(startIdx, endIdx);

  const script = `
    const assert = require('node:assert/strict');
    let activeTag = 'body';
    global.document = { get activeElement() { return { tagName: activeTag }; } };
    const applied = [];
    let callCount = 0;
    const state = {
      connected: true,
      isScrubbing: false,
      syncInFlight: false,
      shotFormDirty: false,
      pendingLiveSync: false,
      pendingLiveSyncMsg: null,
      compositions: [],
      composition: { composition_id: 'c1', revision: 1 },
    };
    const normalizeComposition = (x) => x.composition;
    const applyCompositionToWorkspace = (c) => { state.composition = c; state.shotFormDirty = false; applied.push(c.revision); };
    const hideConflictBanner = () => {};
    const renderHeader = () => {};
    async function callTool(tool) {
      callCount += 1;
      if (tool === 'composition_list') return { offline: false, data: { compositions: [{ composition_id: 'c1', revision: 3 }] } };
      return { offline: false, data: { composition: { composition_id: 'c1', revision: 3 } } };
    }
    ${syncSrc}
    (async () => {
      // 1. Scrubbing defers into pendingLiveSync instead of dropping
      state.isScrubbing = true;
      await handleLiveStateSync({ payload: { composition: { composition_id: 'c1', revision: 2 } } });
      assert.equal(state.pendingLiveSync, true);
      assert.deepEqual(applied, []);
      // Release scrub -> flush applies queued composition
      state.isScrubbing = false;
      flushPendingLiveSync();
      assert.equal(state.pendingLiveSync, false);
      assert.deepEqual(applied, [2]);

      // 2. Unsaved shotFormDirty protects local preview edit until cleared
      state.shotFormDirty = true;
      await handleLiveStateSync({ payload: { composition: { composition_id: 'c1', revision: 3 } } });
      assert.equal(state.pendingLiveSync, true);
      assert.deepEqual(applied, [2]);
      // Focusout while still dirty must NOT overwrite unsaved edits
      flushPendingLiveSync();
      assert.deepEqual(applied, [2]);
      // Clearing shotFormDirty (e.g. save/switch/revert) flushes cleanly
      state.shotFormDirty = false;
      flushPendingLiveSync();
      assert.deepEqual(applied, [2, 3]);

      // 3. Active input focus defers, focusout flushes
      activeTag = 'INPUT';
      await handleLiveStateSync({ payload: { composition: { composition_id: 'c1', revision: 4 } } });
      assert.equal(state.pendingLiveSync, true);
      assert.deepEqual(applied, [2, 3]);
      activeTag = 'BODY';
      flushPendingLiveSync();
      assert.deepEqual(applied, [2, 3, 4]);
    })().catch((e) => { console.error(e); process.exit(1); });
  `;
  execFileSync(process.execPath, ['-e', script], { stdio: 'pipe' });
});

test('zero removed third-party indie repo references in src, manifest, and docs', () => {
  const filesToCheck = [
    MANIFEST_PATH,
    path.join(APP_ROOT, 'README.md'),
    path.join(APP_ROOT, 'docs', 'SKILL.md'),
    path.join(APP_ROOT, 'src', 'main.py'),
    path.join(APP_ROOT, 'src', 'backends.py'),
    path.join(APP_ROOT, 'src', 'native_renderers.py'),
  ];
  for (const filePath of filesToCheck) {
    const text = fs.readFileSync(filePath, 'utf8');
    for (const ref of FORBIDDEN_INDIE_REFS) {
      assert.ok(!text.includes(ref), `${path.basename(filePath)} contains forbidden ref ${ref}`);
    }
  }
});

test('player.js timeline, 3D recipe, keyframe evaluation, and standalone HTML export', () => {
  assert.ok(SHOT_RECIPES.some((r) => r.recipe === '3d_cinematic'), '3d_cinematic recipe missing');
  const shot3d = createShotFromRecipe('3d_cinematic', 1);
  assert.equal(shot3d.recipe, '3d_cinematic');

  const comp = createDefaultComposition();
  comp.shots.push(shot3d);
  const tl = computeShotTimeline(comp.shots);
  assert.equal(tl.shots.length, comp.shots.length);
  assert.ok(tl.totalDuration > 10);

  const active = findActiveShot(tl.shots, 1.0);
  assert.ok(active && active.shot);
  assert.equal(formatTimecode(65.5, 60), '01:05:30');

  const kf = evaluateKeyframes(
    [
      { time_pct: 0, property: 'cameraZoom', value: 1.0, easing: 'linear' },
      { time_pct: 100, property: 'cameraZoom', value: 1.5, easing: 'linear' },
    ],
    0.5
  );
  assert.ok(Math.abs(kf.cameraZoom - 1.25) < 1e-6);

  const html = buildStandaloneHtmlMotion(comp);
  assert.ok(html.includes('<!DOCTYPE html>'));
  assert.ok(!/https?:\/\//i.test(html), 'standalone HTML export must be zero-CDN');
});

test('bridge.js protocol constants, request_id validation, and unwrapResponse', () => {
  assert.equal(APP_ID, 'rocko-motion-studio');
  assert.equal(BRIDGE_PROTOCOL, 'rocko-app-bridge');
  assert.equal(isValidRequestId('req_abc123.1-ok'), true);
  assert.equal(isValidRequestId('bad id with spaces'), false);
  assert.equal(utf8ByteLength('rocko'), 5);

  const flat = unwrapResponse({ ok: true, revision: 3 });
  assert.equal(flat.revision, 3);
  const nested = unwrapResponse({ ok: true, result: { ok: true, revision: 4 } });
  assert.equal(nested.revision, 4);
  assert.throws(
    () => unwrapResponse({ ok: false, error: 'Revision conflict', status: 409, current_revision: 5 }),
    (err) => err instanceof BridgeError && err.isRevisionConflict && err.currentRevision === 5
  );
});
