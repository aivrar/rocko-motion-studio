"""Comprehensive tests for v0.4.0 Native MIT renderers, legacy alias routing, RAM & Windows PID safety."""

from __future__ import annotations

import gc
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

APP_ROOT = Path(__file__).resolve().parent.parent
MAIN_PATH = APP_ROOT / "src" / "main.py"
MANIFEST_PATH = APP_ROOT / "rocko-app.json"
MAX_RESPONSE_BYTES = 36_000

FORBIDDEN_INDIE_REFS = (
    "shinyobjectz/raea",
    "nkieswetter/ashen-engine",
    "anomalyco/bloodshot",
    "OpenMontageInc/OpenMontage",
    "FSL-1.1-ALv2",
    "AGPL-3.0",
)


def _load_main_module():
    src_dir = str(MAIN_PATH.parent)
    app_dir = str(APP_ROOT)
    for entry in (app_dir, src_dir):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    spec = importlib.util.spec_from_file_location("rocko_motion_studio_native_main", MAIN_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {MAIN_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestNativeMITRenderersAndSafety(unittest.TestCase):
    """Tests for rocko_motion, rocko_3d, rocko_montage, rocko_capture, aliases, page cache & PID safety."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.main_mod = _load_main_module()
        cls.backends_mod = cls.main_mod._backends

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tmp_motion_v040_")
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

    def _ctx(self, *, read_only: bool = False) -> dict[str, Any]:
        return {
            "state_root": str(self.app_dir),
            "data_dir": str(self.data_dir),
            "workspace_root": str(self.workspace_dir),
            "allowed_roots": [str(self.root)],
            "read_only": read_only,
        }

    def _invoke(self, tool: str, args: dict[str, Any] | None = None, *, read_only: bool = False) -> dict[str, Any]:
        res = self.main_mod.invoke(tool, {} if args is None else args, self._ctx(read_only=read_only))
        self.assertLess(len(json.dumps(res).encode("utf-8")), MAX_RESPONSE_BYTES)
        return res

    def _create_sample_comp(self, name: str = "Native Render Reel") -> tuple[str, int]:
        cr = self._invoke(
            "composition_create",
            {
                "name": name,
                "aspect_ratio": "16:9",
                "fps": 30,
                "duration_seconds": 4,
                "brand_kit": {
                    "name": "Rocko Neon",
                    "colors": ["#080d1a", "#f8fafc", "#38bdf8", "#a855f7", "#22d3ee", "#131d35"],
                    "font": "system-ui",
                },
            },
        )
        self.assertTrue(cr["ok"], cr)
        cid = cr["composition_id"]
        s1 = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": cr["revision"],
                "operation": "add",
                "shot": {
                    "shot_id": "intro",
                    "title": "Launch Intro",
                    "recipe": "product_launch",
                    "headline": "Native MIT Motion",
                    "subtitle": "Zero external downloads",
                    "start_frame": 0,
                    "duration_frames": 60,
                    "nodes": ["Fast", "MIT", "Offline"],
                    "layers": [{"type": "text", "text": "Native MIT Motion"}],
                },
            },
        )
        self.assertTrue(s1["ok"], s1)
        s2 = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": s1["revision"],
                "operation": "add",
                "shot": {
                    "shot_id": "lower",
                    "title": "Lower Third",
                    "recipe": "lower_third",
                    "headline": "Rocko Motion Studio",
                    "start_frame": 60,
                    "duration_frames": 60,
                },
            },
        )
        self.assertTrue(s2["ok"], s2)
        return cid, s2["revision"]

    def test_zero_external_indie_urls_or_licenses_across_code_manifest_ui_docs(self) -> None:
        targets = [
            MANIFEST_PATH,
            APP_ROOT / "README.md",
            APP_ROOT / "docs" / "SKILL.md",
            APP_ROOT / "src" / "main.py",
            APP_ROOT / "src" / "backends.py",
            APP_ROOT / "src" / "native_renderers.py",
        ]
        targets.extend(p for p in (APP_ROOT / "ui").iterdir() if p.is_file())
        for path in targets:
            text = path.read_text(encoding="utf-8")
            for forbidden in FORBIDDEN_INDIE_REFS:
                self.assertNotIn(forbidden, text, f"{path.name} must not contain {forbidden}")
        # src/ must not import urllib (zero network downloaders)
        for py in (APP_ROOT / "src").glob("*.py"):
            self.assertNotIn("urllib", py.read_text(encoding="utf-8"), f"{py.name} must not import urllib")

        # Manifest has no network permission and fits within 64 KiB
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertLessEqual(MANIFEST_PATH.stat().st_size, 65536)
        self.assertNotIn("network", manifest["permissions"])
        for tool in manifest["tools"]:
            self.assertNotIn("network", tool.get("permissions", []))

    def test_all_four_native_renderers_without_ffmpeg_honest_fallbacks(self) -> None:
        cid, _ = self._create_sample_comp("Offline Pure Stdlib Render")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            with patch.object(self.backends_mod.shutil, "which", return_value=None):
                for backend, expected_fmt in (
                    ("rocko_motion", "png_sequence"),
                    ("rocko_3d", "png_sequence"),
                    ("rocko_montage", "png_sequence"),
                    ("rocko_capture", "storyboard_png"),
                ):
                    with self.subTest(backend=backend):
                        res = self._invoke(
                            "render_execute",
                            {"composition_id": cid, "backend": backend, "quality": "draft", "output_name": "out.mp4"},
                        )
                        self.assertTrue(res["ok"], res)
                        self.assertEqual(res["backend"], backend)
                        self.assertTrue(res["native"])
                        self.assertEqual(res["output_format"], expected_fmt)
                        self.assertFalse(res["mp4_encoded"])
                        self.assertEqual(res["fallback_reason"], "ffmpeg_unavailable")
                        self.assertTrue(res["renderer_used"])
                        self.assertGreater(res["frame_count"], 0)
                        self.assertGreater(res["size_bytes"], 0)
                        out_path = Path(res["output_path"])
                        self.assertTrue(out_path.is_file())
                        self.assertTrue(out_path.is_relative_to(self.data_dir / "renders"))
                        self.assertEqual(out_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
                        self.assertEqual(res["license_disclosure"], {"engine": backend, "license": "MIT", "native": True})
                        self.assertNotIn("migrated_from", res)
            gc.collect()
        self.assertEqual([w for w in caught if issubclass(w.category, ResourceWarning)], [])

    def test_all_four_native_renderers_with_ffmpeg_encode_and_formats(self) -> None:
        cid, _ = self._create_sample_comp("FFmpeg Native Render")
        fake_ffmpeg = self.root / "fake_ffmpeg"
        fake_ffmpeg.write_text("#!/bin/sh\n", encoding="utf-8")
        fake_ffprobe = self.root / "fake_ffprobe"
        fake_ffprobe.write_text("#!/bin/sh\n", encoding="utf-8")
        seen_cmds: list[list[str]] = []

        def fake_run(argv, **kwargs):
            seen_cmds.append(list(argv))
            if argv[0] == str(fake_ffmpeg):
                out_file = Path(argv[-1])
                out_file.write_bytes(b"\x00\x00\x00\x18ftypmp42NATIVE_MIT_VIDEO")
                return subprocess.CompletedProcess(argv, 0, stdout="encoded\n", stderr="")
            if argv[0] == str(fake_ffprobe):
                return subprocess.CompletedProcess(argv, 0, stdout="4.000\n", stderr="")
            raise AssertionError(f"Unexpected cmd: {argv}")

        with (
            patch.object(
                self.backends_mod.shutil,
                "which",
                side_effect=lambda k: {"ffmpeg": str(fake_ffmpeg), "ffprobe": str(fake_ffprobe)}.get(k),
            ),
            patch.object(self.backends_mod.subprocess, "run", side_effect=fake_run),
        ):
            for backend, out_name, expected_fmt in (
                ("rocko_motion", "spot.mp4", "mp4"),
                ("rocko_3d", "turntable.webm", "webm"),
                ("rocko_montage", "assembly.mp4", "mp4"),
                ("rocko_capture", "preview.gif", "gif"),
            ):
                with self.subTest(backend=backend, out_name=out_name):
                    res = self._invoke(
                        "render_execute",
                        {"composition_id": cid, "backend": backend, "quality": "draft", "output_name": out_name},
                    )
                    self.assertTrue(res["ok"], res)
                    self.assertEqual(res["output_format"], expected_fmt)
                    self.assertEqual(res["mp4_encoded"], expected_fmt == "mp4")
                    self.assertTrue(res["duration_measured"])
                    self.assertEqual(res["duration_seconds"], 4.0)
                    self.assertTrue(Path(res["output_path"]).is_file())
                    frames_dir = Path(res["frames_dir"])
                    if backend in ("rocko_motion", "rocko_3d", "rocko_montage"):
                        leftover = list(frames_dir.glob("*.png")) if frames_dir.is_dir() else []
                        self.assertEqual(
                            leftover,
                            [],
                            f"{backend} should clean intermediate PNG frames after verified {expected_fmt} encode",
                        )
                        if backend in ("rocko_motion", "rocko_montage"):
                            self.assertTrue(Path(res["storyboard_path"]).is_file())
                    else:
                        # rocko_capture keeps keyframe PNG sequence + storyboard
                        self.assertTrue(frames_dir.is_dir())
                        self.assertGreater(len(list(frames_dir.glob("*.png"))), 0)

            # Montage filtergraph uses xfade for multi-shot compositions
            montage_cmds = [cmd for cmd in seen_cmds if "xfade=transition=fade" in " ".join(cmd)]
            self.assertGreaterEqual(len(montage_cmds), 1)

            # Direct .png output on rocko_capture produces storyboard PNG without needing ffmpeg
            png_res = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "rocko_capture", "quality": "draft", "output_name": "contact.png"},
            )
            self.assertTrue(png_res["ok"], png_res)
            self.assertEqual(png_res["output_format"], "png")
            self.assertEqual(Path(png_res["output_path"]).read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_rocko_motion_quality_presets_and_run_check_with_tsx_source(self) -> None:
        cid, _ = self._create_sample_comp("Quality & Check Test")
        with patch.object(self.backends_mod.shutil, "which", return_value=None):
            for preset in ("draft", "high", "master"):
                res = self._invoke(
                    "render_execute",
                    {
                        "composition_id": cid,
                        "backend": "rocko_motion",
                        "quality": preset,
                        "run_check": True,
                        "tsx_source": "export default function Edit() { return null; }\n",
                    },
                )
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["quality"], preset)
                self.assertTrue(res["check_result"]["passed"])
                self.assertTrue((Path(res["job_dir"]) / "edit.tsx").is_file())

            # Malformed TSX rejected cleanly with 422 when run_check=True
            bad_tsx = self._invoke(
                "render_execute",
                {
                    "composition_id": cid,
                    "backend": "rocko_motion",
                    "quality": "draft",
                    "run_check": True,
                    "tsx_source": "export default function Broken( { return null;",
                },
            )
            self.assertIs(bad_tsx["ok"], False)
            self.assertEqual(bad_tsx["status"], 422)
            self.assertEqual(bad_tsx["code"], "check_failed")

            # Invalid quality rejected with 400
            bad_q = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "rocko_motion", "quality": "ultra"},
            )
            self.assertIs(bad_q["ok"], False)
            self.assertEqual(bad_q["status"], 400)
            self.assertEqual(bad_q["code"], "invalid_quality")

    def test_legacy_alias_routing_refused_install_and_safe_remove_cleanup(self) -> None:
        cid, _ = self._create_sample_comp("Legacy Alias Test")
        aliases = {
            "raea": "rocko_motion",
            "ashen_core": "rocko_3d",
            "openmontage": "rocko_montage",
            "bloodshot": "rocko_capture",
        }

        # 1. discover_backend maps legacy aliases with migrated_from
        for legacy, canonical in aliases.items():
            info = self.backends_mod.discover_backend(legacy, self.data_dir)
            self.assertEqual(info["backend"], canonical)
            self.assertEqual(info["migrated_from"], legacy)
            self.assertTrue(info["native"])
            self.assertTrue(info["ready"])

        # 2. render_execute routes legacy names to native MIT renderers with migrated_from
        with patch.object(self.backends_mod.shutil, "which", return_value=None):
            for legacy, canonical in aliases.items():
                res = self._invoke(
                    "render_execute",
                    {"composition_id": cid, "backend": legacy, "quality": "draft"},
                )
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["backend"], canonical)
                self.assertEqual(res["migrated_from"], legacy)
                self.assertTrue(res["native"])

        # 3. backend_install refuses legacy downloads (410) with zero subprocess calls,
        #    and confirms native MIT engines are built-in & ready
        with patch.object(self.backends_mod.subprocess, "run", side_effect=AssertionError("Must not run subprocess")):
            for legacy, canonical in aliases.items():
                refused = self._invoke("backend_install", {"backend": legacy, "accept_license": True})
                self.assertIs(refused["ok"], False)
                self.assertEqual(refused["status"], 410)
                self.assertEqual(refused["code"], "legacy_backend_replaced")
                self.assertEqual(refused["backend"], canonical)
                self.assertEqual(refused["migrated_from"], legacy)
                self.assertTrue(refused["ready"])

            for canonical in aliases.values():
                ok_native = self._invoke("backend_install", {"backend": canonical})
                self.assertTrue(ok_native["ok"], ok_native)
                self.assertTrue(ok_native["native"])
                self.assertTrue(ok_native["ready"])
                self.assertEqual(ok_native["license"], "MIT")

                # Built-in native engines cannot be removed
                prot = self._invoke("backend_remove", {"backend": canonical})
                self.assertIs(prot["ok"], False)
                self.assertEqual(prot["status"], 409)
                self.assertEqual(prot["code"], "builtin_engine_protected")

        # 4. backend_remove safely cleans up leftover managed legacy dirs on disk
        for legacy, canonical, is_shared in (
            ("raea", "rocko_motion", True),
            ("ashen_core", "rocko_3d", True),
            ("bloodshot", "rocko_capture", False),
            ("openmontage", "rocko_montage", False),
        ):
            base = self.shared_dir if is_shared else (self.data_dir / "runtime")
            lroot = base / legacy
            lbin = lroot / "bin" / legacy
            lbin.parent.mkdir(parents=True, exist_ok=True)
            lbin.write_text("#!/bin/sh\n", encoding="utf-8")
            self.backends_mod._atomic_write_json(
                lroot / "install.json",
                {
                    "schema_version": 1,
                    "managed": True,
                    "backend": legacy,
                    "install_root": str(lroot),
                    "entrypoint_path": str(lbin),
                },
            )
            rem = self._invoke("backend_remove", {"backend": legacy})
            self.assertTrue(rem["ok"], rem)
            self.assertTrue(rem["removed"])
            self.assertEqual(rem["migrated_to"], canonical)
            self.assertFalse(lroot.exists())

        # Unverified directory without install.json is protected (409)
        unverified = self.data_dir / "runtime" / "bloodshot"
        unverified.mkdir(parents=True, exist_ok=True)
        (unverified / "keep.txt").write_text("user data", encoding="utf-8")
        rem_unv = self._invoke("backend_remove", {"backend": "bloodshot"})
        self.assertIs(rem_unv["ok"], False)
        self.assertEqual(rem_unv["status"], 409)
        self.assertEqual(rem_unv["code"], "unverified_install_directory")
        self.assertTrue((unverified / "keep.txt").exists())

        # PATH-discovered binary is protected (409)
        fake_path_bin = self.root / "bin_raea"
        fake_path_bin.write_text("#!/bin/sh\n", encoding="utf-8")
        with patch.object(self.backends_mod.shutil, "which", side_effect=lambda k: str(fake_path_bin) if k == "raea" else None):
            rem_path = self._invoke("backend_remove", {"backend": "raea"})
            self.assertIs(rem_path["ok"], False)
            self.assertEqual(rem_path["status"], 409)
            self.assertEqual(rem_path["code"], "path_install_protected")

        # read_only=True blocks render_execute, backend_install, backend_remove
        for tool_name, payload in (
            ("backend_install", {"backend": "rocko_motion"}),
            ("backend_remove", {"backend": "raea"}),
            ("render_execute", {"composition_id": cid, "backend": "rocko_motion"}),
        ):
            ro = self._invoke(tool_name, payload, read_only=True)
            self.assertIs(ro["ok"], False)
            self.assertEqual(ro["status"], 403)

    def test_posix_fadv_dontneed_page_cache_eviction(self) -> None:
        small_file = self.root / "small.bin"
        small_file.write_bytes(b"tiny")
        big_file = self.root / "big.bin"
        big_file.write_bytes(b"\x00" * (4 * 1024 * 1024 + 128))

        calls: list[tuple[int, int, int, int]] = []

        def fake_fadvise(fd: int, offset: int, length: int, advice: int) -> None:
            calls.append((fd, offset, length, advice))

        with (
            patch.object(os, "posix_fadvise", side_effect=fake_fadvise, create=True),
            patch.object(os, "POSIX_FADV_DONTNEED", 4, create=True),
        ):
            # Below 4 MiB threshold -> skipped
            self.assertFalse(self.backends_mod._evict_page_cache(small_file))
            self.assertEqual(calls, [])

            # >= 4 MiB -> calls posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED)
            self.assertTrue(self.backends_mod._evict_page_cache(big_file))
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1:], (0, 0, 4))

            # Streamed SHA-256 also triggers page-cache eviction on large file
            size, digest = self.backends_mod._sha256_file_streamed(big_file)
            self.assertEqual(size, 4 * 1024 * 1024 + 128)
            self.assertEqual(len(digest), 64)
            self.assertEqual(len(calls), 2)

            # OSError inside posix_fadvise is swallowed safely
            with patch.object(os, "posix_fadvise", side_effect=OSError("unsupported fs"), create=True):
                self.assertFalse(self.backends_mod._evict_page_cache(big_file))

    def test_windows_pid_is_alive_never_calls_os_kill_and_handles_access_denied(self) -> None:
        fake_kernel32 = MagicMock()

        def _make_win_dll(name: str, use_last_error: bool = False):
            self.assertEqual(name.lower(), "kernel32")
            self.assertTrue(use_last_error, "ctypes.WinDLL must set use_last_error=True")
            return fake_kernel32

        with (
            patch.object(self.backends_mod.os, "name", "nt"),
            patch.object(self.backends_mod.os, "kill", side_effect=AssertionError("os.kill MUST NEVER be called on Windows!")),
            patch.object(self.backends_mod.ctypes, "WinDLL", side_effect=_make_win_dll, create=True),
            patch.object(self.backends_mod.ctypes, "set_last_error", MagicMock(), create=True),
        ):
            # Case 1: OpenProcess returns NULL with ERROR_ACCESS_DENIED (5) -> alive (True)
            fake_kernel32.OpenProcess.return_value = 0
            with patch.object(self.backends_mod.ctypes, "get_last_error", return_value=5, create=True):
                self.assertTrue(self.backends_mod._pid_is_alive(4242))

            # Case 2: OpenProcess returns NULL with ERROR_INVALID_PARAMETER (87) -> dead (False)
            with patch.object(self.backends_mod.ctypes, "get_last_error", return_value=87, create=True):
                self.assertFalse(self.backends_mod._pid_is_alive(4242))

            # Case 3: OpenProcess returns valid handle + STILL_ACTIVE (259) -> alive (True)
            fake_kernel32.OpenProcess.return_value = 1234

            def _set_still_active(_handle, code_ptr):
                code_ptr._obj.value = 259
                return 1

            fake_kernel32.GetExitCodeProcess.side_effect = _set_still_active
            self.assertTrue(self.backends_mod._pid_is_alive(4242))
            fake_kernel32.CloseHandle.assert_called_with(1234)

            # Case 4: Exited process (exit code 0) -> dead (False)
            def _set_exited(_handle, code_ptr):
                code_ptr._obj.value = 0
                return 1

            fake_kernel32.GetExitCodeProcess.side_effect = _set_exited
            self.assertFalse(self.backends_mod._pid_is_alive(4242))

    def test_prune_stale_locks_and_tmp_cleans_dead_pid_and_aged_tmp(self) -> None:
        locks_dir = self.data_dir / "runtime" / "_locks"
        locks_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = self.data_dir / "_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_pid = dead_proc.pid
        dead_proc.wait()

        dead_lock = locks_dir / "rocko_motion.render.deadjob.lock"
        dead_lock.write_text(json.dumps({"pid": dead_pid}), encoding="utf-8")

        live_lock = locks_dir / "rocko_motion.render.livejob.lock"
        live_lock.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")

        old_tmp = tmp_dir / "stale_stage"
        old_tmp.mkdir()
        old_time = time.time() - (25 * 3600)
        os.utime(old_tmp, (old_time, old_time))

        fresh_tmp = tmp_dir / "fresh_stage"
        fresh_tmp.mkdir()

        cleaned = self.backends_mod.prune_stale_locks_and_tmp(self.data_dir)
        self.assertGreaterEqual(cleaned, 2)
        self.assertFalse(dead_lock.exists())
        self.assertTrue(live_lock.exists())
        self.assertFalse(old_tmp.exists())
        self.assertTrue(fresh_tmp.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
