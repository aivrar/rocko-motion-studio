"""Wave 4 regression tests for Rocko Motion Studio security, portability, timeline, and reliability fixes."""

from __future__ import annotations

import gc
import importlib.util
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import warnings
from email.message import Message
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


class _FakeCloseableStream(io.BytesIO):
    msg = "Found"

    def __init__(self, data: bytes = b"") -> None:
        super().__init__(data)
        self.was_closed = False

    def close(self) -> None:
        self.was_closed = True
        super().close()


class TestWave4MotionFixes(unittest.TestCase):
    """Focused regression tests for Wave 4 Motion Studio fixes (zero ResourceWarnings)."""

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

    def _install_fake_raea(self) -> Path:
        raea_root = self.shared_dir / "raea"
        raea_bin = raea_root / "bin" / "raea"
        raea_bin.parent.mkdir(parents=True, exist_ok=True)
        raea_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(raea_bin, 0o755)
        self.backends_mod._atomic_write_json(
            raea_root / "install.json",
            {
                "schema_version": 1,
                "managed": True,
                "backend": "raea",
                "install_root": str(raea_root),
                "binary_path": str(raea_bin),
                "entrypoint_path": str(raea_bin),
                "version": "raea 0.5.0",
            },
        )
        return raea_bin

    # ------------------------------------------------------------------
    # Fix 1: Validate every HTTP redirect hop BEFORE fetching
    # ------------------------------------------------------------------
    def test_redirect_handler_blocks_disallowed_targets_before_fetch(self) -> None:
        handler = self.backends_mod._ValidatedRedirectHandler()
        orig_req = urllib.request.Request("https://github.com/shinyobjectz/raea/releases/download/v1/raea.tar.gz")
        headers = Message()

        # Disallowed hosts, scheme downgrade, and protocol-relative SSRF targets must raise BEFORE fetching
        bad_targets = [
            ("https://evil.example.com/payload.tar.gz", "disallowed_download_host"),
            ("http://github.com/downgrade.tar.gz", "unsafe_download_url"),
            ("//169.254.169.254/latest/meta-data/", "disallowed_download_host"),
            ("https://127.0.0.1/internal", "disallowed_download_host"),
            ("file:///etc/passwd", "unsafe_download_url"),
        ]
        for newurl, expected_code in bad_targets:
            with self.subTest(newurl=newurl):
                fp = _FakeCloseableStream(b"redirect body")
                with self.assertRaises(self.backends_mod.Problem) as ctx:
                    handler.redirect_request(orig_req, fp, 302, "Found", headers, newurl)
                self.assertEqual(ctx.exception.details.get("code"), expected_code)
                self.assertTrue(fp.was_closed, "Redirect response stream must be closed on rejection")

        # Allowlisted absolute and relative redirects pass validation
        fp_ok = _FakeCloseableStream(b"")
        try:
            next_req = handler.redirect_request(
                orig_req,
                fp_ok,
                302,
                "Found",
                headers,
                "https://objects.githubusercontent.com/github-production-release-asset/raea.tar.gz",
            )
            self.assertIsNotNone(next_req)
            self.assertIn("objects.githubusercontent.com", next_req.full_url)

            rel_req = handler.redirect_request(orig_req, fp_ok, 302, "Found", headers, "/shinyobjectz/raea/releases/v1")
            self.assertIsNotNone(rel_req)
            self.assertEqual(rel_req.full_url, "https://github.com/shinyobjectz/raea/releases/v1")
        finally:
            fp_ok.close()

    def test_http_get_bytes_never_fetches_disallowed_redirect_hop(self) -> None:
        fetched_urls: list[str] = []

        class _RedirectingHTTPSHandler(urllib.request.HTTPSHandler):
            def https_open(self, req):
                fetched_urls.append(req.full_url)
                if req.full_url.startswith("https://github.com/"):
                    hdrs = Message()
                    hdrs["Location"] = "https://evil.example.com/ssrf"
                    fp = _FakeCloseableStream(b"redirecting")
                    return urllib.response.addinfourl(fp, hdrs, req.full_url, code=302)
                raise AssertionError(f"Disallowed redirect target was fetched: {req.full_url}")

        real_build_opener = urllib.request.build_opener

        def _test_build_opener(*handlers):
            return real_build_opener(_RedirectingHTTPSHandler(), *handlers)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            with patch.object(urllib.request, "build_opener", side_effect=_test_build_opener):
                with self.assertRaises(self.backends_mod.Problem) as ctx:
                    self.backends_mod._http_get_bytes(
                        "https://github.com/shinyobjectz/raea/releases/download/v1/raea.tar.gz",
                        max_bytes=1024,
                    )
            gc.collect()

        self.assertEqual(ctx.exception.details.get("code"), "disallowed_download_host")
        self.assertEqual(len(fetched_urls), 1, f"Must stop before fetching redirect target: {fetched_urls}")
        self.assertEqual([w for w in caught if issubclass(w.category, ResourceWarning)], [])

        # Also verify allowlisted redirect succeeds end-to-end
        ok_urls: list[str] = []

        class _AllowlistedRedirectHTTPSHandler(urllib.request.HTTPSHandler):
            def https_open(self, req):
                ok_urls.append(req.full_url)
                if req.full_url.startswith("https://github.com/"):
                    hdrs = Message()
                    hdrs["Location"] = "https://objects.githubusercontent.com/assets/raea.tar.gz"
                    fp = _FakeCloseableStream(b"")
                    return urllib.response.addinfourl(fp, hdrs, req.full_url, code=302)
                hdrs = Message()
                fp = _FakeCloseableStream(b"ARCHIVE_BYTES")
                fp.msg = "OK"
                return urllib.response.addinfourl(fp, hdrs, req.full_url, code=200)

        with warnings.catch_warnings(record=True) as caught_ok:
            warnings.simplefilter("always", ResourceWarning)
            with patch.object(
                urllib.request,
                "build_opener",
                side_effect=lambda *handlers: real_build_opener(_AllowlistedRedirectHTTPSHandler(), *handlers),
            ):
                payload = self.backends_mod._http_get_bytes(
                    "https://github.com/shinyobjectz/raea/releases/download/v1/raea.tar.gz",
                    max_bytes=1024,
                )
            gc.collect()

        self.assertEqual(payload, b"ARCHIVE_BYTES")
        self.assertEqual(len(ok_urls), 2)
        self.assertEqual([w for w in caught_ok if issubclass(w.category, ResourceWarning)], [])

    # ------------------------------------------------------------------
    # Fix 2: ctx["db_path"] sync, app_state.state_revision, Windows path & Scripts/python.exe
    # ------------------------------------------------------------------
    def test_db_path_derives_data_dir_and_bumps_app_state_revision(self) -> None:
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

        # Host context passes ONLY db_path + read_only (just like rocko_apps_venv.py)
        host_ctx = {"app_id": "rocko-motion-studio", "db_path": str(host_db), "read_only": False}

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            st = self.main_mod.invoke("runtime_status", {}, host_ctx)
            self.assertTrue(st["ok"], st)
            self.assertEqual(Path(st["storage_root"]), host_data.absolute())
            self.assertEqual(Path(st["db_path"]), (host_data / "motion_studio.sqlite3").absolute())

            # Read-only calls must NOT bump state_revision
            def _read_rev() -> tuple[int, str, str]:
                c = sqlite3.connect(str(host_db))
                try:
                    row = c.execute("SELECT state_revision, state_json, last_tool FROM app_state WHERE id=1").fetchone()
                    return int(row[0]), str(row[1]), str(row[2])
                finally:
                    c.close()

            self.assertEqual(_read_rev()[0], 1)

            cr = self.main_mod.invoke("composition_create", {"name": "Host Synced", "fps": 60, "duration_seconds": 10}, host_ctx)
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

            # Composition get does not bump
            gt = self.main_mod.invoke("composition_get", {"composition_id": cr["composition_id"]}, host_ctx)
            self.assertTrue(gt["ok"], gt)
            self.assertEqual(_read_rev()[0], 3)

            # Non-existent db_path derives data_dir but NEVER creates the host DB file
            missing_host_db = self.root / "missing_host" / "data" / "app.sqlite3"
            missing_ctx = {"db_path": str(missing_host_db), "read_only": False}
            cr2 = self.main_mod.invoke("composition_create", {"name": "No Host DB"}, missing_ctx)
            self.assertTrue(cr2["ok"], cr2)
            self.assertTrue((missing_host_db.parent / "motion_studio.sqlite3").is_file())
            self.assertFalse(missing_host_db.exists(), "Must never create missing host db_path")
            gc.collect()

        self.assertEqual([w for w in caught if issubclass(w.category, ResourceWarning)], [])

    def test_validate_safe_path_windows_and_venv_scripts_python(self) -> None:
        # On native Windows, non-C: paths work while C:, UNC, ADS, drive-relative, and traversal are rejected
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
            # On POSIX, Windows drive letters remain rejected
            with self.assertRaises(self.backends_mod.Problem):
                self.backends_mod.validate_safe_path("E:\\foo\\bar")

        # _resolve_venv_python supports both Scripts/python.exe and bin/python
        venv_win = self.root / "venv_win"
        (venv_win / "Scripts").mkdir(parents=True, exist_ok=True)
        win_py = venv_win / "Scripts" / "python.exe"
        win_py.write_bytes(b"MZ")
        self.assertEqual(self.backends_mod._resolve_venv_python(venv_win), win_py.absolute())

        venv_posix = self.root / "venv_posix"
        (venv_posix / "bin").mkdir(parents=True, exist_ok=True)
        posix_py = venv_posix / "bin" / "python"
        posix_py.write_text("#!/bin/sh\n", encoding="utf-8")
        self.assertEqual(self.backends_mod._resolve_venv_python(venv_posix), posix_py.absolute())

    # ------------------------------------------------------------------
    # Fix 3: beat_sync_attach(snap_cuts=True) overlap clamp & shot_edit(add) default start_frame
    # ------------------------------------------------------------------
    def test_beat_sync_snap_cuts_clamps_preceding_shot_and_preserves_reorder(self) -> None:
        cr = self.main_mod.invoke(
            "composition_create",
            {"name": "Snap Cuts Test", "fps": 60, "duration_seconds": 5},
            self._ctx(),
        )
        self.assertTrue(cr["ok"], cr)
        cid = cr["composition_id"]
        rev = cr["revision"]

        # Two contiguous shots filling the entire 300-frame timeline: [0, 100) and [100, 300)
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

        # Beat at 1.5s (frame 90) snaps s2 start from 100 -> 90; s1 must clamp to 90 frames (not stay 100!)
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
        self.assertLessEqual(
            sum(s["duration_frames"] for s in shots),
            snapped["composition"]["duration_frames"],
        )

        # Reordering after snap_cuts=True must now succeed cleanly!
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
        self.assertEqual(reordered["composition"]["shots"][0]["start_frame"], 0)
        self.assertEqual(reordered["composition"]["shots"][1]["start_frame"], 210)

    def test_shot_edit_add_defaults_start_frame_to_tail_and_clamps_cleanly(self) -> None:
        cr = self.main_mod.invoke(
            "composition_create",
            {"name": "Sequential Add Test", "fps": 60, "duration_seconds": 10},
            self._ctx(),
        )
        self.assertTrue(cr["ok"], cr)
        cid = cr["composition_id"]
        rev = cr["revision"]

        # Add Shot 1 (omitting start_frame): starts at 0, 180 frames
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

        # Add Shot 2 (omitting start_frame): must append at frame 180 (not 0!)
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

        # Add Shot 3 (omitting start_frame, duration 5s = 300 frames, tail is 420, comp is 600):
        # Clamped cleanly to 600 - 300 = 300 instead of failing or resetting to 0!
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

        # UI app.js computes start_frame in handleAddRecipeShot & handleDuplicateShot
        ui_text = UI_APP_JS.read_text(encoding="utf-8")
        self.assertIn("computeNextShotStartFrame", ui_text)
        self.assertIn("newShot.start_frame = computeNextShotStartFrame", ui_text)
        self.assertIn("start_frame: computeNextShotStartFrame", ui_text)

    # ------------------------------------------------------------------
    # Fix 4: ASHEN_RENDER_SCRIPT EGL fallback & active-run lock vs backend_remove/reinstall
    # ------------------------------------------------------------------
    def test_ashen_render_script_tries_egl_before_default_context(self) -> None:
        script = self.backends_mod.ASHEN_RENDER_SCRIPT
        egl_pos = script.find('create_standalone_context(backend="egl")')
        fallback_pos = script.find("create_standalone_context()")
        self.assertGreater(egl_pos, 0, "ASHEN_RENDER_SCRIPT must try backend='egl'")
        self.assertGreater(fallback_pos, egl_pos, "Default create_standalone_context() must be fallback after EGL")

    def test_render_execute_active_lock_blocks_remove_and_force_reinstall(self) -> None:
        raea_bin = self._install_fake_raea()
        cr = self.main_mod.invoke(
            "composition_create",
            {"name": "Active Lock Render", "fps": 60, "duration_seconds": 2},
            self._ctx(),
        )
        self.assertTrue(cr["ok"], cr)
        cid = cr["composition_id"]

        mid_render_results: dict[str, dict[str, Any]] = {}

        def fake_raea_run(argv, **kwargs):
            # While render_execute is actively running, backend_remove and backend_install(force=True) MUST return 409!
            mid_render_results["remove"] = self.main_mod.invoke(
                "backend_remove", {"backend": "raea"}, self._ctx()
            )
            mid_render_results["reinstall"] = self.main_mod.invoke(
                "backend_install",
                {"backend": "raea", "accept_license": True, "force": True},
                self._ctx(),
            )
            out_path = Path(argv[argv.index("-o") + 1])
            out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42ACTIVE_LOCK_MP4")
            return subprocess.CompletedProcess(argv, 0, stdout="rendered\n", stderr="")

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            with (
                patch.object(self.main_mod.shutil, "which", return_value=None),
                patch.object(self.backends_mod.subprocess, "run", side_effect=fake_raea_run),
            ):
                ren = self.main_mod.invoke(
                    "render_execute",
                    {"composition_id": cid, "backend": "raea"},
                    self._ctx(),
                )
            self.assertTrue(ren["ok"], ren)
            self.assertIs(mid_render_results["remove"]["ok"], False)
            self.assertEqual(mid_render_results["remove"]["status"], 409)
            self.assertEqual(mid_render_results["remove"]["code"], "backend_in_use")
            self.assertIs(mid_render_results["reinstall"]["ok"], False)
            self.assertEqual(mid_render_results["reinstall"]["status"], 409)
            self.assertEqual(mid_render_results["reinstall"]["code"], "backend_in_use")
            self.assertTrue(raea_bin.is_file(), "Runtime binary must remain intact during active render")

            # After render finishes, lockfile is released and cleaned up; backend_remove now succeeds
            locks_dir = self.shared_dir / "_locks"
            leftover = list(locks_dir.glob("raea.render.*.lock"))
            self.assertEqual(leftover, [], f"Stale render lockfiles left behind: {leftover}")

            # Verify a crashed dead-PID render lockfile is auto-cleaned and does not wedge backend_remove
            dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
            dead_pid = dead_proc.pid
            dead_proc.wait()
            stale_lock = locks_dir / "raea.render.crashed_job.lock"
            stale_lock.write_text(json.dumps({"backend": "raea", "job_id": "crashed_job", "pid": dead_pid}), encoding="utf-8")

            rem_after = self.main_mod.invoke("backend_remove", {"backend": "raea"}, self._ctx())
            self.assertTrue(rem_after["ok"], rem_after)
            self.assertTrue(rem_after["removed"])
            self.assertFalse(stale_lock.exists())
            gc.collect()

        self.assertEqual([w for w in caught if issubclass(w.category, ResourceWarning)], [])

    # ------------------------------------------------------------------
    # Version & schema budget contract (0.3.7, <= 32 output_schema properties)
    # ------------------------------------------------------------------
    def test_version_035_and_output_schema_budget(self) -> None:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "0.3.7")
        self.assertEqual(self.backends_mod.APP_VERSION, "0.3.7")
        self.assertIn("m['version'] == '0.3.7'", CI_PATH.read_text(encoding="utf-8"))
        for tool in manifest["tools"]:
            out_props = tool["output_schema"].get("properties") or {}
            self.assertLessEqual(
                len(out_props),
                32,
                f"Tool {tool['name']} output_schema exceeds 32 properties ({len(out_props)})",
            )

    # ------------------------------------------------------------------
    # Wave 10 regressions: Opus R3-#1, W10-A BUG-3, Opus R3-#14
    # ------------------------------------------------------------------
    def test_wave10_pacing_audit_static_hold_respects_narration_and_srt_floor(self) -> None:
        cr = self.main_mod.invoke(
            "composition_create",
            {"name": "Pacing Floor Test", "fps": 30, "duration_seconds": 36},
            self._ctx(),
        )
        self.assertTrue(cr["ok"], cr)
        cid, rev = cr["composition_id"], cr["revision"]

        # Shot 1: 12s static hold with 20 words (100 WPM <= 0.8*150) -> floor=8.0s > max_static_hold-0.5 (6.5s)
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

        # Shot 2: 10s static hold with SRT cue ending at 22.0s (full 10s) -> trim_target >= s_dur -> add_visual_beat!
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

        # Shot 3: 10s silent static hold -> trims cleanly to 6.5s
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

        # Shot 1 trims to floor=8.0s (NOT 6.5s which would rush WPM above target_wpm!)
        self.assertEqual(adjs["s_narration_floor"]["action"], "trim_or_animate")
        self.assertEqual(adjs["s_narration_floor"]["suggested_duration_seconds"], 8.0)

        # Shot 2 cannot trim below cue end (10.0s >= 10.0s) -> add_visual_beat, duration unchanged!
        self.assertEqual(adjs["s_srt_floor"]["action"], "add_visual_beat")
        self.assertEqual(adjs["s_srt_floor"]["suggested_duration_seconds"], 10.0)

        # Shot 3 silent -> trims cleanly to 6.5s
        self.assertEqual(adjs["s_silent"]["action"], "trim_or_animate")
        self.assertEqual(adjs["s_silent"]["suggested_duration_seconds"], 6.5)

        # Verify UI ui/app.js local pacing audit mirrors the exact floor & add_visual_beat contract
        app_js = UI_APP_JS.read_text(encoding="utf-8")
        self.assertIn("const lastCueEnd =", app_js)
        self.assertIn("const trimTarget =", app_js)
        self.assertIn("action = action || 'add_visual_beat';", app_js)

    def test_wave10_locations_derives_ar_state_root_and_parent_workspaces_for_brag_from_repo(self) -> None:
        # Real host layout: <AR_STATE_ROOT>/apps/rocko-motion-studio/data/app.sqlite3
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

        # 1) Derived via data.parent.parent.parent / "workspaces" (host passes ONLY db_path)
        live_ctx = {"app_id": "rocko-motion-studio", "db_path": str(host_db), "read_only": False}
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AR_STATE_ROOT", None)
            ok_res = self.main_mod.invoke("brag_from_repo", {"repo_path": str(ws_repo)}, live_ctx)
            self.assertTrue(ok_res["ok"], ok_res)

            # Arbitrary outside path remains blocked
            bad_res = self.main_mod.invoke("brag_from_repo", {"repo_path": str(outside_repo)}, live_ctx)
            self.assertFalse(bad_res["ok"])
            self.assertIn(bad_res["status"], (400, 403))

        # 2) Derived via AR_STATE_ROOT env var when data dir is separate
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

    def test_wave10_index_html_strict_csp_and_zero_inline_code(self) -> None:
        html = (APP_ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('http-equiv="Content-Security-Policy"', html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("script-src 'self'", html)
        self.assertIn("style-src 'self'", html)
        self.assertNotIn("unsafe-inline", html)
        self.assertNotIn("unsafe-eval", html)
        import re as _re
        self.assertIsNone(_re.search(r"<style\b", html, _re.I))
        self.assertIsNone(_re.search(r"\bstyle\s*=", html, _re.I))
        self.assertIsNone(_re.search(r"\bon[a-z]+\s*=", html, _re.I))
        self.assertIsNone(_re.search(r"<script\b(?![^>]*\bsrc=)[^>]*>", html, _re.I))


if __name__ == "__main__":
    unittest.main(verbosity=2)
