"""Regression tests for host sync, Windows safety, timeline invariants, pacing floor, and CSP."""

from __future__ import annotations

import gc
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from typing import Any
from unittest.mock import patch

APP_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = APP_ROOT / "rocko-app.json"
MAIN_PATH = APP_ROOT / "src" / "main.py"
CI_PATH = APP_ROOT / ".github" / "workflows" / "ci.yml"
UI_APP_JS = APP_ROOT / "ui" / "app.js"


def _load_main_module():
    src_dir = str(MAIN_PATH.parent)
    app_dir = str(APP_ROOT)
    for entry in (app_dir, src_dir):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    spec = importlib.util.spec_from_file_location("rocko_motion_studio_wave4_main", MAIN_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {MAIN_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestWave4MotionFixes(unittest.TestCase):
    """Focused regression tests for Motion Studio reliability, safety, and host sync."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.main_mod = _load_main_module()
        cls.backends_mod = cls.main_mod._backends

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tmp_wave4_motion_")
        self.root = Path(self._tmp.name)
        self.app_dir = self.root / "apps" / "rocko-motion-studio"
        self.data_dir = self.app_dir / "data"
        self.workspace_dir = self.root / "workspace"
        self.shared_dir = self.root / "apps" / "_shared_runtimes"
        for d in (self.data_dir, self.workspace_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._prev_shared = os.environ.get("ROCKO_SHARED_RUNTIMES_DIR")
        os.environ.pop("ROCKO_SHARED_RUNTIMES_DIR", None)

    def tearDown(self) -> None:
        if self._prev_shared is None:
            os.environ.pop("ROCKO_SHARED_RUNTIMES_DIR", None)
        else:
            os.environ["ROCKO_SHARED_RUNTIMES_DIR"] = self._prev_shared
        gc.collect()
        self._tmp.cleanup()

    def _ctx(self, **extra: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "state_root": str(self.app_dir),
            "data_dir": str(self.data_dir),
            "workspace_root": str(self.workspace_dir),
            "allowed_roots": [str(self.root)],
            "read_only": False,
        }
        base.update(extra)
        return base

    def _plant_legacy_raea_dir(self) -> Path:
        raea_root = self.shared_dir / "raea"
        raea_bin = raea_root / "bin" / "raea"
        raea_bin.parent.mkdir(parents=True, exist_ok=True)
        raea_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        self.backends_mod._atomic_write_json(
            raea_root / "install.json",
            {
                "schema_version": 1,
                "managed": True,
                "backend": "raea",
                "install_root": str(raea_root),
                "binary_path": str(raea_bin),
                "entrypoint_path": str(raea_bin),
                "version": "legacy",
            },
        )
        return raea_bin

    def test_db_path_derives_data_dir_and_bumps_app_state_on_all_mutating_and_render_tools(self) -> None:
        host_app = self.root / "host_apps" / "rocko-motion-studio"
        host_data = host_app / "data"
        host_data.mkdir(parents=True, exist_ok=True)
        host_db = host_data / "app.sqlite3"
        con = sqlite3.connect(str(host_db))
        try:
            con.execute(
                "CREATE TABLE app_state ("
                "id INTEGER PRIMARY KEY, state_json TEXT NOT NULL, "
                "state_revision INTEGER NOT NULL DEFAULT 1, "
                "updated_at_ns INTEGER NOT NULL, last_tool TEXT NOT NULL DEFAULT '')"
            )
            con.execute("INSERT INTO app_state VALUES (1, '{}', 1, 0, 'init')")
            con.commit()
        finally:
            con.close()

        host_ctx = {"app_id": "rocko-motion-studio", "db_path": str(host_db), "read_only": False}

        def _read_rev() -> tuple[int, str, str]:
            c = sqlite3.connect(str(host_db))
            try:
                row = c.execute("SELECT state_revision, state_json, last_tool FROM app_state WHERE id=1").fetchone()
                return int(row[0]), str(row[1]), str(row[2])
            finally:
                c.close()

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            st = self.main_mod.invoke("runtime_status", {}, host_ctx)
            self.assertTrue(st["ok"], st)
            self.assertEqual(Path(st["storage_root"]), host_data.absolute())
            self.assertEqual(Path(st["db_path"]), (host_data / "motion_studio.sqlite3").absolute())
            self.assertEqual(_read_rev()[0], 1)

            cr = self.main_mod.invoke("composition_create", {"name": "Host Synced", "fps": 60, "duration_seconds": 4}, host_ctx)
            self.assertTrue(cr["ok"], cr)
            rev_after_create, state_json, last_tool = _read_rev()
            self.assertEqual(rev_after_create, 2)
            self.assertEqual(last_tool, "composition_create")
            self.assertIn("motion", json.loads(state_json))

            ed = self.main_mod.invoke(
                "shot_edit",
                {
                    "composition_id": cr["composition_id"],
                    "expected_revision": cr["revision"],
                    "operation": "add",
                    "shot": {"shot_id": "s1", "title": "Intro", "duration_frames": 120},
                },
                host_ctx,
            )
            self.assertTrue(ed["ok"], ed)
            self.assertEqual(_read_rev()[0], 3)

            # Read-only composition_get does NOT bump
            gt = self.main_mod.invoke("composition_get", {"composition_id": cr["composition_id"]}, host_ctx)
            self.assertTrue(gt["ok"], gt)
            self.assertEqual(_read_rev()[0], 3)

            # export_html_motion and render_execute DO bump host app_state
            exp = self.main_mod.invoke("export_html_motion", {"composition_id": cr["composition_id"]}, host_ctx)
            self.assertTrue(exp["ok"], exp)
            self.assertEqual(_read_rev()[0], 4)

            with patch.object(self.backends_mod.shutil, "which", return_value=None):
                ren = self.main_mod.invoke(
                    "render_execute",
                    {"composition_id": cr["composition_id"], "backend": "rocko_motion", "quality": "draft"},
                    host_ctx,
                )
            self.assertTrue(ren["ok"], ren)
            self.assertEqual(_read_rev()[0], 5)
            self.assertEqual(_read_rev()[2], "render_execute")

            # Missing host db_path derives data_dir but NEVER creates host db file
            missing_host_db = self.root / "missing_host" / "data" / "app.sqlite3"
            missing_ctx = {"db_path": str(missing_host_db), "read_only": False}
            cr2 = self.main_mod.invoke("composition_create", {"name": "No Host DB"}, missing_ctx)
            self.assertTrue(cr2["ok"], cr2)
            self.assertTrue((missing_host_db.parent / "motion_studio.sqlite3").is_file())
            self.assertFalse(missing_host_db.exists(), "Must never create missing host db_path")
            gc.collect()

        self.assertEqual([w for w in caught if issubclass(w.category, ResourceWarning)], [])

    def test_validate_safe_path_windows_and_posix(self) -> None:
        if os.name == "nt":
            ok_path = self.backends_mod.validate_safe_path(str(self.data_dir / "exports"))
            self.assertEqual(ok_path, (self.data_dir / "exports").absolute())
            for bad in (
                "C:\\Windows\\Temp\\x",
                "c:/temp/x",
                "/mnt/c/Windows/Temp",
                "\\\\server\\share\\x",
                "//server/share/x",
                f"{self.data_dir}:ads_stream",
                "E:relative_path",
                f"{self.data_dir}\\..\\escape",
            ):
                with self.subTest(bad=bad):
                    with self.assertRaises(self.backends_mod.Problem):
                        self.backends_mod.validate_safe_path(bad)
        else:
            with self.assertRaises(self.backends_mod.Problem):
                self.backends_mod.validate_safe_path("E:\\foo\\bar")

    def test_beat_sync_snap_cuts_clamps_preceding_shot_and_preserves_reorder(self) -> None:
        cr = self.main_mod.invoke(
            "composition_create",
            {"name": "Snap Cuts Test", "fps": 60, "duration_seconds": 5},
            self._ctx(),
        )
        self.assertTrue(cr["ok"], cr)
        cid = cr["composition_id"]
        rev = cr["revision"]

        s1 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "operation": "add",
                "shot": {"shot_id": "s1", "title": "Opening", "start_frame": 0, "duration_frames": 100, "duration": 100 / 60},
            },
            self._ctx(),
        )
        self.assertTrue(s1["ok"], s1)
        s2 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": s1["revision"],
                "operation": "add",
                "shot": {"shot_id": "s2", "title": "Main", "start_frame": 100, "duration_frames": 200, "duration": 200 / 60},
            },
            self._ctx(),
        )
        self.assertTrue(s2["ok"], s2)

        snapped = self.main_mod.invoke(
            "beat_sync_attach",
            {
                "composition_id": cid,
                "expected_revision": s2["revision"],
                "bpm": 120,
                "timestamps": [0.0, 1.5, 3.0, 4.5],
                "snap_cuts": True,
            },
            self._ctx(),
        )
        self.assertTrue(snapped["ok"], snapped)
        shots = snapped["composition"]["shots"]
        self.assertEqual(shots[0]["start_frame"], 0)
        self.assertEqual(shots[0]["duration_frames"], 90)
        self.assertAlmostEqual(shots[0]["duration"], 1.5, places=4)
        self.assertEqual(shots[1]["start_frame"], 90)
        self.assertEqual(shots[1]["duration_frames"], 210)
        self.assertAlmostEqual(shots[1]["duration"], 3.5, places=4)

        reordered = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": snapped["revision"],
                "operation": "reorder",
                "order": ["s2", "s1"],
            },
            self._ctx(),
        )
        self.assertTrue(reordered["ok"], reordered)
        self.assertEqual([s["shot_id"] for s in reordered["composition"]["shots"]], ["s2", "s1"])

    def test_shot_edit_add_defaults_start_frame_to_tail_and_clamps_cleanly(self) -> None:
        cr = self.main_mod.invoke(
            "composition_create",
            {"name": "Sequential Add Test", "fps": 60, "duration_seconds": 10},
            self._ctx(),
        )
        self.assertTrue(cr["ok"], cr)
        cid = cr["composition_id"]
        rev = cr["revision"]

        a1 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "action": "add",
                "shot": {"shot_id": "a1", "title": "First", "duration": 3.0},
            },
            self._ctx(),
        )
        self.assertTrue(a1["ok"], a1)
        self.assertEqual(a1["composition"]["shots"][0]["start_frame"], 0)
        self.assertEqual(a1["composition"]["shots"][0]["duration_frames"], 180)

        a2 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": a1["revision"],
                "action": "add",
                "shot": {"shot_id": "a2", "title": "Second", "duration": 4.0},
            },
            self._ctx(),
        )
        self.assertTrue(a2["ok"], a2)
        self.assertEqual(a2["composition"]["shots"][1]["start_frame"], 180)
        self.assertEqual(a2["composition"]["shots"][1]["duration_frames"], 240)

        a3 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": a2["revision"],
                "action": "add",
                "shot": {"shot_id": "a3", "title": "Clamped Tail", "duration": 5.0},
            },
            self._ctx(),
        )
        self.assertTrue(a3["ok"], a3)
        self.assertEqual(a3["composition"]["shots"][2]["start_frame"], 300)
        self.assertEqual(a3["composition"]["shots"][2]["duration_frames"], 300)

        ui_text = UI_APP_JS.read_text(encoding="utf-8")
        self.assertIn("computeNextShotStartFrame", ui_text)

    def test_legacy_backend_remove_active_lock_blocks_and_dead_pid_lock_auto_cleans(self) -> None:
        raea_bin = self._plant_legacy_raea_dir()
        locks_dir = self.shared_dir / "_locks"
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            with self.backends_mod.active_render_lock(locks_dir, "raea", "live_job"):
                blocked = self.main_mod.invoke("backend_remove", {"backend": "raea"}, self._ctx())
                self.assertIs(blocked["ok"], False)
                self.assertEqual(blocked["status"], 409)
                self.assertEqual(blocked["code"], "backend_in_use")
                self.assertTrue(raea_bin.is_file())

            # Dead-PID stale lockfile is auto-cleaned and does not block cleanup
            dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
            dead_pid = dead_proc.pid
            dead_proc.wait()
            stale_lock = locks_dir / "raea.render.crashed_job.lock"
            stale_lock.write_text(json.dumps({"backend": "raea", "job_id": "crashed_job", "pid": dead_pid}), encoding="utf-8")

            rem_after = self.main_mod.invoke("backend_remove", {"backend": "raea"}, self._ctx())
            self.assertTrue(rem_after["ok"], rem_after)
            self.assertTrue(rem_after["removed"])
            self.assertEqual(rem_after["migrated_to"], "rocko_motion")
            self.assertFalse(stale_lock.exists())
            gc.collect()

        self.assertEqual([w for w in caught if issubclass(w.category, ResourceWarning)], [])

    def test_version_040_and_output_schema_budget(self) -> None:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "0.4.0")
        self.assertEqual(self.backends_mod.APP_VERSION, "0.4.0")
        self.assertIn("m['version'] == '0.4.0'", CI_PATH.read_text(encoding="utf-8"))
        for tool in manifest["tools"]:
            out_props = tool["output_schema"].get("properties") or {}
            self.assertLessEqual(
                len(out_props),
                32,
                f"Tool {tool['name']} output_schema exceeds 32 properties ({len(out_props)})",
            )

    def test_pacing_audit_static_hold_respects_narration_and_srt_floor(self) -> None:
        cr = self.main_mod.invoke(
            "composition_create",
            {"name": "Pacing Floor Test", "fps": 30, "duration_seconds": 36},
            self._ctx(),
        )
        self.assertTrue(cr["ok"], cr)
        cid, rev = cr["composition_id"], cr["revision"]

        s1 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "operation": "add",
                "shot": {
                    "shot_id": "s_narration_floor",
                    "title": "Narration Floor",
                    "start_frame": 0,
                    "duration_frames": 360,
                    "duration": 12.0,
                    "camera": {"zoom_from": 1.0, "zoom_to": 1.0},
                    "narration": " ".join(f"word{i}" for i in range(20)),
                },
            },
            self._ctx(),
        )
        self.assertTrue(s1["ok"], s1)

        s2 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": s1["revision"],
                "operation": "add",
                "shot": {
                    "shot_id": "s_srt_floor",
                    "title": "SRT Floor",
                    "start_frame": 360,
                    "duration_frames": 300,
                    "duration": 10.0,
                    "camera": {"zoom_from": 1.0, "zoom_to": 1.0},
                    "narration": "short cue",
                },
            },
            self._ctx(),
        )
        self.assertTrue(s2["ok"], s2)

        s3 = self.main_mod.invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": s2["revision"],
                "operation": "add",
                "shot": {
                    "shot_id": "s_silent",
                    "title": "",
                    "start_frame": 660,
                    "duration_frames": 300,
                    "duration": 10.0,
                    "camera": {"zoom_from": 1.0, "zoom_to": 1.0},
                    "narration": "",
                },
            },
            self._ctx(),
        )
        self.assertTrue(s3["ok"], s3)

        srt = (
            "1\n"
            "00:00:12,000 --> 00:00:22,000\n"
            "Steady pause with sustained audio cue.\n"
        )
        audit = self.main_mod.invoke(
            "pacing_audit",
            {
                "composition_id": cid,
                "srt_text": srt,
                "max_static_hold_seconds": 7.0,
                "target_wpm": 150.0,
            },
            self._ctx(),
        )
        self.assertTrue(audit["ok"], audit)
        adjs = {a["shot_id"]: a for a in audit["adjustments"]}

        self.assertEqual(adjs["s_narration_floor"]["action"], "trim_or_animate")
        self.assertEqual(adjs["s_narration_floor"]["suggested_duration_seconds"], 8.0)

        self.assertEqual(adjs["s_srt_floor"]["action"], "add_visual_beat")
        self.assertEqual(adjs["s_srt_floor"]["suggested_duration_seconds"], 10.0)

        self.assertEqual(adjs["s_silent"]["action"], "trim_or_animate")
        self.assertEqual(adjs["s_silent"]["suggested_duration_seconds"], 6.5)

        app_js = UI_APP_JS.read_text(encoding="utf-8")
        self.assertIn("const lastCueEnd =", app_js)
        self.assertIn("const trimTarget =", app_js)
        self.assertIn("action = action || 'add_visual_beat';", app_js)

    def test_locations_derives_ar_state_root_and_parent_workspaces_for_brag_from_repo(self) -> None:
        state_root = self.root / "ar_state"
        app_data = state_root / "apps" / "rocko-motion-studio" / "data"
        app_data.mkdir(parents=True, exist_ok=True)
        host_db = app_data / "app.sqlite3"
        ws_repo = state_root / "workspaces" / "demo-project"
        ws_repo.mkdir(parents=True, exist_ok=True)
        (ws_repo / "README.md").write_text("# Demo Project\nShip crisp motion reels.\n", encoding="utf-8")

        outside_repo = self.root / "outside_untrusted" / "repo"
        outside_repo.mkdir(parents=True, exist_ok=True)
        (outside_repo / "README.md").write_text("# Untrusted\n", encoding="utf-8")

        live_ctx = {"app_id": "rocko-motion-studio", "db_path": str(host_db), "read_only": False}
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AR_STATE_ROOT", None)
            ok_res = self.main_mod.invoke("brag_from_repo", {"repo_path": str(ws_repo)}, live_ctx)
            self.assertTrue(ok_res["ok"], ok_res)

            bad_res = self.main_mod.invoke("brag_from_repo", {"repo_path": str(outside_repo)}, live_ctx)
            self.assertFalse(bad_res["ok"])
            self.assertIn(bad_res["status"], (400, 403))

        env_state = self.root / "env_ar_state"
        env_repo = env_state / "workspaces" / "env-project"
        env_repo.mkdir(parents=True, exist_ok=True)
        (env_repo / "README.md").write_text("# Env Project\nPowered by AR_STATE_ROOT.\n", encoding="utf-8")
        other_data = self.root / "isolated_data"
        other_data.mkdir(parents=True, exist_ok=True)
        env_ctx = {"data_dir": str(other_data), "state_root": str(other_data), "read_only": False}
        with patch.dict(os.environ, {"AR_STATE_ROOT": str(env_state)}, clear=False):
            ok_env = self.main_mod.invoke("brag_from_repo", {"repo_path": str(env_repo)}, env_ctx)
            self.assertTrue(ok_env["ok"], ok_env)
            bad_env = self.main_mod.invoke("brag_from_repo", {"repo_path": str(outside_repo)}, env_ctx)
            self.assertFalse(bad_env["ok"])

    def test_index_html_strict_csp_and_zero_inline_code(self) -> None:
        html = (APP_ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('http-equiv="Content-Security-Policy"', html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("script-src 'self'", html)
        self.assertIn("style-src 'self'", html)
        self.assertNotIn("unsafe-inline", html)
        self.assertNotIn("unsafe-eval", html)
        self.assertIsNone(re.search(r"<style\b", html, re.I))
        self.assertIsNone(re.search(r"\bstyle\s*=", html, re.I))
        self.assertIsNone(re.search(r"\bon[a-z]+\s*=", html, re.I))
        self.assertIsNone(re.search(r"<script\b(?![^>]*\bsrc=)[^>]*>", html, re.I))


if __name__ == "__main__":
    unittest.main(verbosity=2)
