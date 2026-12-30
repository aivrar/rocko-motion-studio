"""Wave 3 regression tests for Rocko Motion Studio schema alignment and path security."""

from __future__ import annotations

import gc
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

APP_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = APP_ROOT / "rocko-app.json"
MAIN_PATH = APP_ROOT / "src" / "main.py"

FORBIDDEN_SCHEMA_KEYWORDS = frozenset(
    {"minLength", "maxLength", "minItems", "maxItems", "pattern"}
)


def _load_manifest() -> dict[str, Any]:
    with MANIFEST_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _load_main_module():
    src_dir = str(MAIN_PATH.parent)
    app_dir = str(APP_ROOT)
    for entry in (app_dir, src_dir):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    spec = importlib.util.spec_from_file_location("rocko_motion_studio_wave3_main", MAIN_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {MAIN_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _find_forbidden_keywords(node: Any, path: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            cur = f"{path}.{k}" if path else str(k)
            if k in FORBIDDEN_SCHEMA_KEYWORDS:
                hits.append(cur)
            hits.extend(_find_forbidden_keywords(v, cur))
    elif isinstance(node, list):
        for i, item in enumerate(node):
            hits.extend(_find_forbidden_keywords(item, f"{path}[{i}]"))
    return hits


class TestWave3SchemaAlignment(unittest.TestCase):
    """Verify rocko-app.json schemas match runtime handlers across all 15 tools."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = _load_manifest()
        cls.tools = {t["name"]: t for t in cls.manifest["tools"]}
        cls.main_mod = _load_main_module()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tmp_wave3_schema_")
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.workspace_dir = self.root / "workspace"
        self.exports_dir = self.root / "exports"
        for d in (self.data_dir, self.workspace_dir, self.exports_dir):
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

    def _ctx(self) -> dict[str, Any]:
        return {
            "state_root": str(self.root),
            "data_dir": str(self.data_dir),
            "workspace_root": str(self.workspace_dir),
            "allowed_roots": [str(self.root)],
            "read_only": False,
        }

    def _invoke(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        res = self.main_mod.invoke(tool, args, self._ctx())
        self.assertIsInstance(res, dict)
        self._assert_output_matches_schema(tool, res)
        return res

    def _assert_output_matches_schema(self, tool: str, res: dict[str, Any]) -> None:
        schema = self.tools[tool]["output_schema"]
        props = schema.get("properties") or {}
        for req in schema.get("required", []):
            self.assertIn(req, res, f"{tool} response missing required key {req!r}: {res}")
        if schema.get("additionalProperties") is False:
            extra = set(res.keys()) - set(props.keys())
            self.assertEqual(extra, set(), f"{tool} returned undeclared output keys {extra}: {res}")

    def test_manifest_has_no_forbidden_keywords_and_all_15_tools(self) -> None:
        self.assertEqual(len(self.tools), 15)
        self.assertEqual(_find_forbidden_keywords(self.manifest["tools"]), [])
        for name, tool in self.tools.items():
            self.assertIs(
                tool["input_schema"].get("additionalProperties"),
                False,
                f"{name} input_schema must set additionalProperties=false",
            )

    def test_composition_create_and_brag_from_repo_fps_enum_and_bounds(self) -> None:
        for tool_name in ("composition_create", "brag_from_repo"):
            props = self.tools[tool_name]["input_schema"]["properties"]
            self.assertEqual(props["fps"], {"type": "integer", "enum": [30, 60]})
            self.assertEqual(
                props["aspect_ratio"],
                {"type": "string", "enum": ["16:9", "9:16", "1:1"]},
            )
            self.assertEqual(props["width"], {"type": "integer", "minimum": 1, "maximum": 8192})
            self.assertEqual(props["height"], {"type": "integer", "minimum": 1, "maximum": 8192})
            res_props = props["resolution"]["properties"]
            self.assertEqual(res_props["width"], {"type": "integer", "minimum": 1, "maximum": 8192})
            self.assertEqual(res_props["height"], {"type": "integer", "minimum": 1, "maximum": 8192})

        cc_props = self.tools["composition_create"]["input_schema"]["properties"]
        self.assertEqual(cc_props["duration"]["maximum"], 3600)
        self.assertEqual(cc_props["duration_seconds"]["maximum"], 3600)

        brag_props = self.tools["brag_from_repo"]["input_schema"]["properties"]
        self.assertEqual(brag_props["duration"], {"type": "number", "minimum": 30, "maximum": 60})
        self.assertEqual(brag_props["duration_seconds"], {"type": "number", "minimum": 30, "maximum": 60})

    def test_other_tool_schema_enums_and_bounds(self) -> None:
        list_props = self.tools["composition_list"]["input_schema"]["properties"]
        self.assertEqual(list_props["offset"], {"type": "integer", "minimum": 0})

        shot_props = self.tools["shot_edit"]["input_schema"]["properties"]
        self.assertEqual(shot_props["expected_revision"]["minimum"], 1)
        self.assertEqual(shot_props["operation"]["enum"], ["add", "update", "delete", "reorder"])
        self.assertEqual(shot_props["action"]["enum"], ["add", "update", "delete", "reorder"])
        self.assertEqual(shot_props["index"]["minimum"], 0)
        inner_shot = shot_props["shot"]["properties"]
        self.assertEqual(inner_shot["start_frame"]["minimum"], 0)
        self.assertEqual(inner_shot["duration_frames"]["minimum"], 1)
        self.assertEqual(inner_shot["start_seconds"], {"type": "number", "minimum": 0, "maximum": 3600})
        self.assertEqual(inner_shot["duration_seconds"], {"type": "number", "minimum": 0, "maximum": 3600})
        self.assertEqual(inner_shot["duration"], {"type": "number", "minimum": 0, "maximum": 3600})

        beat_props = self.tools["beat_sync_attach"]["input_schema"]["properties"]
        self.assertEqual(beat_props["expected_revision"]["minimum"], 1)
        self.assertEqual(beat_props["bpm"], {"type": "number", "minimum": 1, "maximum": 600})
        self.assertEqual(beat_props["timestamps"]["items"], {"type": "number", "minimum": 0, "maximum": 3600})
        self.assertEqual(beat_props["beat_grid"]["items"], {"type": "number", "minimum": 0, "maximum": 3600})

        install_props = self.tools["backend_install"]["input_schema"]["properties"]
        self.assertEqual(install_props["timeout_seconds"], {"type": "integer", "minimum": 10, "maximum": 600})

        exec_props = self.tools["render_execute"]["input_schema"]["properties"]
        self.assertEqual(exec_props["timeout_seconds"], {"type": "integer", "minimum": 5, "maximum": 600})
        self.assertEqual(exec_props["expected_revision"]["minimum"], 1)
        exec_out_schema = self.tools["render_execute"]["output_schema"]
        self.assertLessEqual(len(exec_out_schema["properties"]), 32)
        self.assertTrue(exec_out_schema.get("additionalProperties"))

        for rev_tool in ("brand_kit_save", "export_html_motion", "render_plan", "vme_handoff"):
            self.assertEqual(
                self.tools[rev_tool]["input_schema"]["properties"]["expected_revision"]["minimum"],
                1,
                f"{rev_tool} expected_revision must have minimum 1",
            )

    def test_fps_handler_rejects_invalid_and_accepts_30_and_60(self) -> None:
        repo = self.workspace_dir / "sample_repo"
        repo.mkdir(parents=True, exist_ok=True)
        (repo / "README.md").write_text("# Sample App\n## Fast\n", encoding="utf-8")

        for valid_fps in (30, 60):
            res = self._invoke("composition_create", {"name": f"Comp {valid_fps}", "fps": valid_fps})
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["composition"]["fps"], valid_fps)

            brag = self._invoke(
                "brag_from_repo",
                {"repo_path": str(repo), "fps": valid_fps, "duration": 35},
            )
            self.assertTrue(brag["ok"], brag)
            self.assertEqual(brag["composition"]["fps"], valid_fps)
            self.assertEqual(brag["composition"]["duration_seconds"], 35.0)

        for bad_fps in (0, -30, 24, 25, 29.97, 48, 120, True, False, "60", None):
            with self.subTest(bad_fps=bad_fps):
                res = self._invoke("composition_create", {"name": "Bad FPS", "fps": bad_fps})
                self.assertIs(res["ok"], False)
                self.assertEqual(res["status"], 400)
                self.assertIn("FPS must be 30 or 60", res["error"])

                brag_bad = self._invoke(
                    "brag_from_repo",
                    {"repo_path": str(repo), "fps": bad_fps},
                )
                self.assertIs(brag_bad["ok"], False)
                self.assertEqual(brag_bad["status"], 400)
                self.assertIn("FPS must be 30 or 60", brag_bad["error"])

    def test_audited_handler_bounds_and_type_checks(self) -> None:
        # Invalid aspect_ratio, dimensions, duration
        bad_aspect = self._invoke("composition_create", {"aspect_ratio": "4:3"})
        self.assertIs(bad_aspect["ok"], False)
        self.assertEqual(bad_aspect["status"], 400)

        for dims in ({"width": 0}, {"height": 9000}, {"width": -10}, {"resolution": {"width": 0, "height": 1080}}):
            r = self._invoke("composition_create", dims)
            self.assertIs(r["ok"], False)
            self.assertEqual(r["status"], 400)

        for dur in (0, -1, 3601, float("nan"), float("inf")):
            r = self._invoke("composition_create", {"duration_seconds": dur})
            self.assertIs(r["ok"], False)
            self.assertEqual(r["status"], 400)

        # brag_from_repo duration bounds (30..60) for both duration and duration_seconds
        repo = self.workspace_dir / "dur_repo"
        repo.mkdir(parents=True, exist_ok=True)
        (repo / "README.md").write_text("# Duration Repo\n", encoding="utf-8")
        for bad_dur in (10, 29.5, 61, -5):
            for key in ("duration", "duration_seconds"):
                r = self._invoke("brag_from_repo", {"repo_path": str(repo), key: bad_dur})
                self.assertIs(r["ok"], False)
                self.assertEqual(r["status"], 400)

        # Missing repo_path returns clean 400
        no_repo = self._invoke("brag_from_repo", {"name": "Missing Repo"})
        self.assertIs(no_repo["ok"], False)
        self.assertEqual(no_repo["status"], 400)

        # composition_list negative offset
        neg_off = self._invoke("composition_list", {"offset": -1})
        self.assertIs(neg_off["ok"], False)
        self.assertEqual(neg_off["status"], 400)

        # Malformed non-string composition_id / brand_name return 400 (never 500 sqlite3.InterfaceError)
        for bad_id in (["bad"], {"a": 1}, 123, "", "   "):
            r_get = self._invoke("composition_get", {"composition_id": bad_id})
            self.assertIs(r_get["ok"], False)
            self.assertEqual(r_get["status"], 400)

            r_exec = self._invoke("render_execute", {"composition_id": bad_id, "backend": "raea"})
            self.assertIs(r_exec["ok"], False)
            self.assertEqual(r_exec["status"], 400)

        r_bn = self._invoke("composition_create", {"name": "Bad Brand Name", "brand_name": ["nope"]})
        self.assertIs(r_bn["ok"], False)
        self.assertEqual(r_bn["status"], 400)

        # Create composition for shot_edit and beat_sync_attach boundary tests
        created = self._invoke("composition_create", {"name": "Bounds Comp", "fps": 60, "duration_seconds": 10})
        self.assertTrue(created["ok"], created)
        cid = created["composition_id"]
        rev = created["revision"]

        # Invalid shot_edit operation
        bad_op = self._invoke(
            "shot_edit",
            {"composition_id": cid, "expected_revision": rev, "operation": "teleport"},
        )
        self.assertIs(bad_op["ok"], False)
        self.assertEqual(bad_op["status"], 400)

        # Add shot, then reorder without index gives clean 400
        added = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "operation": "add",
                "shot": {"shot_id": "s1", "title": "First", "start_frame": 0, "duration_frames": 60},
            },
        )
        self.assertTrue(added["ok"], added)
        rev = added["revision"]

        bad_reorder = self._invoke(
            "shot_edit",
            {"composition_id": cid, "expected_revision": rev, "operation": "reorder", "shot_id": "s1"},
        )
        self.assertIs(bad_reorder["ok"], False)
        self.assertEqual(bad_reorder["status"], 400)
        self.assertIn("Invalid shot index", bad_reorder["error"])

        # beat_sync_attach invalid bpm and non-bool snap_cuts
        bad_bpm = self._invoke(
            "beat_sync_attach",
            {"composition_id": cid, "expected_revision": rev, "bpm": 0},
        )
        self.assertIs(bad_bpm["ok"], False)
        self.assertEqual(bad_bpm["status"], 400)

        bad_snap = self._invoke(
            "beat_sync_attach",
            {"composition_id": cid, "expected_revision": rev, "bpm": 120, "snap_cuts": "yes"},
        )
        self.assertIs(bad_snap["ok"], False)
        self.assertEqual(bad_snap["status"], 400)


class TestWave3SecurityAndPathContainment(unittest.TestCase):
    """Regression tests for C: drive blocks, path traversal, and symlink escapes."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.main_mod = _load_main_module()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tmp_wave3_sec_")
        self.root = Path(self._tmp.name)
        self.sandbox = self.root / "sandbox"
        self.outside = self.root / "outside"
        self.data_dir = self.sandbox / "data"
        self.workspace_dir = self.sandbox / "workspace"
        self.exports_dir = self.sandbox / "exports"
        for d in (self.data_dir, self.workspace_dir, self.exports_dir, self.outside):
            d.mkdir(parents=True, exist_ok=True)
        (self.outside / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")
        (self.outside / "secret.png").write_bytes(b"\x89PNG\r\n\x1a\nOUTSIDE")
        self._prev_env = {
            k: os.environ.get(k)
            for k in ("ROCKO_SHARED_RUNTIMES_DIR", "ROCKO_APP_DATA_DIR", "ROCKO_APP_STATE_ROOT")
        }
        for k in self._prev_env:
            os.environ.pop(k, None)

    def tearDown(self) -> None:
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        gc.collect()
        self._tmp.cleanup()

    def _ctx(self) -> dict[str, Any]:
        return {
            "state_root": str(self.sandbox),
            "data_dir": str(self.data_dir),
            "workspace_root": str(self.workspace_dir),
            "allowed_roots": [str(self.sandbox)],
            "read_only": False,
        }

    def _invoke(self, tool: str, args: dict[str, Any], ctx: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.main_mod.invoke(tool, args, self._ctx() if ctx is None else ctx)

    def _create_comp(self) -> tuple[str, int]:
        res = self._invoke("composition_create", {"name": "Security Comp", "fps": 60, "duration_seconds": 10})
        self.assertTrue(res["ok"], res)
        return res["composition_id"], res["revision"]

    def test_c_drive_variants_rejected_across_all_path_surfaces(self) -> None:
        cid, rev = self._create_comp()
        c_drive_paths = [
            "C:\\Windows\\Temp\\rocko_escape",
            "c:\\Users\\Public\\rocko_escape",
            "C:/Windows/Temp/rocko_escape",
            "c:/temp/out",
            "/mnt/c/Windows/Temp",
            "/mnt/C/Users/Public",
            "//mnt/c/Windows/Temp",
            "///mnt/c/Windows/Temp",
            "/cygdrive/c/Users/Public",
            "//cygdrive/c/Users/Public",
            "/c/Windows/Temp",
            "//c/Windows/Temp",
        ]
        for bad_path in c_drive_paths:
            with self.subTest(bad_path=bad_path):
                # export_html_motion / render_plan / vme_handoff output_dir
                for export_tool in ("export_html_motion", "render_plan", "vme_handoff"):
                    r = self._invoke(export_tool, {"composition_id": cid, "output_dir": bad_path})
                    self.assertIs(r["ok"], False, f"{export_tool} allowed {bad_path}: {r}")
                    self.assertEqual(r["status"], 400)

                # brag_from_repo repo_path
                r_brag = self._invoke("brag_from_repo", {"repo_path": bad_path})
                self.assertIs(r_brag["ok"], False, f"brag_from_repo allowed {bad_path}: {r_brag}")
                self.assertEqual(r_brag["status"], 400)

                # brand_kit.logo_path on composition_create and brand_kit_save
                r_cc = self._invoke("composition_create", {"name": "Bad Logo", "brand_kit": {"logo_path": bad_path}})
                self.assertIs(r_cc["ok"], False, f"composition_create logo_path allowed {bad_path}: {r_cc}")
                self.assertEqual(r_cc["status"], 400)

                r_bk = self._invoke("brand_kit_save", {"brand_kit": {"name": "Bad", "logo_path": bad_path}})
                self.assertIs(r_bk["ok"], False, f"brand_kit_save logo_path allowed {bad_path}: {r_bk}")
                self.assertEqual(r_bk["status"], 400)

                # shot_edit layer src
                r_shot = self._invoke(
                    "shot_edit",
                    {
                        "composition_id": cid,
                        "expected_revision": rev,
                        "operation": "add",
                        "shot": {
                            "shot_id": "bad_layer",
                            "start_frame": 0,
                            "duration_frames": 60,
                            "layers": [{"type": "image", "src": bad_path}],
                        },
                    },
                )
                self.assertIs(r_shot["ok"], False, f"shot_edit layer src allowed {bad_path}: {r_shot}")
                self.assertEqual(r_shot["status"], 400)

                # Context / env overrides
                r_ctx = self._invoke("runtime_status", {}, ctx={"data_dir": bad_path, "state_root": str(self.sandbox)})
                self.assertIs(r_ctx["ok"], False, f"data_dir ctx allowed {bad_path}: {r_ctx}")
                self.assertEqual(r_ctx["status"], 400)

                with patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": bad_path}):
                    r_env = self._invoke("runtime_status", {})
                    self.assertIs(r_env["ok"], False, f"ROCKO_SHARED_RUNTIMES_DIR allowed {bad_path}: {r_env}")
                    self.assertEqual(r_env["status"], 400)

    def test_traversal_out_of_root_and_malformed_paths_rejected(self) -> None:
        cid, rev = self._create_comp()
        bad_paths = [
            "../outside",
            "exports/../../outside",
            str(self.sandbox / ".." / "outside"),
            str(self.outside),
            str(self.outside / "secret.png"),
            "//server/share/out",
            "   ",
            "exports\nevil",
            "exports/.hidden",
            "credentials/token.png",
            "secrets/key.png",
        ]
        for bad_path in bad_paths:
            with self.subTest(bad_path=bad_path):
                r_exp = self._invoke("export_html_motion", {"composition_id": cid, "output_dir": bad_path})
                self.assertIs(r_exp["ok"], False, f"export_html_motion allowed {bad_path!r}: {r_exp}")
                self.assertIn(r_exp["status"], (400, 403))

                r_brag = self._invoke("brag_from_repo", {"repo_path": bad_path})
                self.assertIs(r_brag["ok"], False, f"brag_from_repo allowed {bad_path!r}: {r_brag}")
                self.assertIn(r_brag["status"], (400, 403))

                r_bk = self._invoke("brand_kit_save", {"brand_kit": {"name": "Bad", "logo_path": bad_path}})
                self.assertIs(r_bk["ok"], False, f"brand_kit_save allowed {bad_path!r}: {r_bk}")
                self.assertIn(r_bk["status"], (400, 403))

                r_shot = self._invoke(
                    "shot_edit",
                    {
                        "composition_id": cid,
                        "expected_revision": rev,
                        "operation": "add",
                        "shot": {
                            "shot_id": "bad_src",
                            "start_frame": 0,
                            "duration_frames": 60,
                            "layers": [{"type": "image", "src": bad_path}],
                        },
                    },
                )
                self.assertIs(r_shot["ok"], False, f"shot_edit allowed {bad_path!r}: {r_shot}")
                self.assertIn(r_shot["status"], (400, 403))

        # Non-string falsy logo_path / layer src (e.g. False) must also be rejected
        r_bool_logo = self._invoke("brand_kit_save", {"brand_kit": {"name": "BoolLogo", "logo_path": False}})
        self.assertIs(r_bool_logo["ok"], False)
        self.assertEqual(r_bool_logo["status"], 400)

        r_bool_src = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "operation": "add",
                "shot": {
                    "shot_id": "bool_src",
                    "start_frame": 0,
                    "duration_frames": 60,
                    "layers": [{"type": "image", "src": False}],
                },
            },
        )
        self.assertIs(r_bool_src["ok"], False)
        self.assertEqual(r_bool_src["status"], 400)

        # Existing regular file passed as output_dir returns clean 400 (not 500)
        file_as_dir = self.exports_dir / "not_a_dir.txt"
        file_as_dir.write_text("file", encoding="utf-8")
        r_file_dir = self._invoke("export_html_motion", {"composition_id": cid, "output_dir": str(file_as_dir)})
        self.assertIs(r_file_dir["ok"], False)
        self.assertEqual(r_file_dir["status"], 400)

    def test_symlink_escapes_rejected_across_repo_export_logo_and_layer_src(self) -> None:
        cid, rev = self._create_comp()

        # 1. Symlinked directory pointing outside sandbox
        sym_dir = self.workspace_dir / "sym_outside"
        try:
            os.symlink(self.outside, sym_dir)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Unprivileged Windows lacks symlink privilege (WinError 1314)")
            raise

        r_exp = self._invoke("export_html_motion", {"composition_id": cid, "output_dir": str(sym_dir)})
        self.assertIs(r_exp["ok"], False)
        self.assertEqual(r_exp["status"], 400)

        r_exp_child = self._invoke("export_html_motion", {"composition_id": cid, "output_dir": str(sym_dir / "sub")})
        self.assertIs(r_exp_child["ok"], False)
        self.assertEqual(r_exp_child["status"], 400)

        r_brag = self._invoke("brag_from_repo", {"repo_path": str(sym_dir)})
        self.assertIs(r_brag["ok"], False)
        self.assertEqual(r_brag["status"], 400)

        # 2. Dangling symlink as output_dir
        dangling_out = self.workspace_dir / "dangling_out"
        os.symlink(self.outside / "nonexistent_dir", dangling_out)
        r_dangling = self._invoke("export_html_motion", {"composition_id": cid, "output_dir": str(dangling_out)})
        self.assertIs(r_dangling["ok"], False)
        self.assertEqual(r_dangling["status"], 400)

        # 3. Symlinked logo_path and layer src
        sym_img = self.workspace_dir / "sym_logo.png"
        os.symlink(self.outside / "secret.png", sym_img)

        r_logo = self._invoke("brand_kit_save", {"brand_kit": {"name": "SymLogo", "logo_path": str(sym_img)}})
        self.assertIs(r_logo["ok"], False)
        self.assertEqual(r_logo["status"], 400)

        r_src = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "operation": "add",
                "shot": {
                    "shot_id": "sym_layer",
                    "start_frame": 0,
                    "duration_frames": 60,
                    "layers": [{"type": "image", "src": str(sym_img)}],
                },
            },
        )
        self.assertIs(r_src["ok"], False)
        self.assertEqual(r_src["status"], 400)

        # 4. Repo with symlinked README.md or screenshots dir rejected; hidden dot-image skipped
        evil_repo = self.workspace_dir / "evil_repo"
        evil_repo.mkdir(parents=True, exist_ok=True)
        os.symlink(self.outside / "secret.txt", evil_repo / "README.md")
        r_evil_readme = self._invoke("brag_from_repo", {"repo_path": str(evil_repo)})
        self.assertIs(r_evil_readme["ok"], False)
        self.assertEqual(r_evil_readme["status"], 400)

        evil_shots_repo = self.workspace_dir / "evil_shots_repo"
        evil_shots_repo.mkdir(parents=True, exist_ok=True)
        (evil_shots_repo / "README.md").write_text("# Clean\n", encoding="utf-8")
        os.symlink(self.outside, evil_shots_repo / "screenshots")
        r_evil_shots = self._invoke("brag_from_repo", {"repo_path": str(evil_shots_repo)})
        self.assertIs(r_evil_shots["ok"], False)
        self.assertEqual(r_evil_shots["status"], 400)

        # Hidden dot-image and symlinked image inside repo are never included in screenshots
        dot_repo = self.workspace_dir / "dot_repo"
        dot_repo.mkdir(parents=True, exist_ok=True)
        (dot_repo / "README.md").write_text("# Dot Repo\n", encoding="utf-8")
        (dot_repo / ".hidden.png").write_bytes(b"\x89PNG\r\n\x1a\nHIDDEN")
        os.symlink(self.outside / "secret.png", dot_repo / "link.png")
        (dot_repo / "visible.png").write_bytes(b"\x89PNG\r\n\x1a\nVISIBLE")
        r_dot = self._invoke("brag_from_repo", {"repo_path": str(dot_repo)})
        self.assertTrue(r_dot["ok"], r_dot)
        self.assertEqual(r_dot["composition"]["screenshots"], [str(dot_repo / "visible.png")])

    def test_render_execute_output_name_traversal_and_c_drive_rejected(self) -> None:
        cid, _ = self._create_comp()
        bad_names = [
            "../evil.mp4",
            "sub/evil.mp4",
            "C:\\evil.mp4",
            "C:/evil.mp4",
            "/mnt/c/evil.mp4",
            ".hidden.mp4",
            "foo..bar.mp4",
            "",
            "   ",
        ]
        for bad_name in bad_names:
            with self.subTest(output_name=bad_name):
                r = self._invoke(
                    "render_execute",
                    {"composition_id": cid, "backend": "raea", "output_name": bad_name},
                )
                self.assertIs(r["ok"], False, f"render_execute allowed output_name={bad_name!r}: {r}")
                self.assertEqual(r["status"], 400)

    def test_happy_path_full_workflow_and_no_c_drive_defaults(self) -> None:
        logo_file = self.workspace_dir / "brand_logo.png"
        logo_file.write_bytes(b"\x89PNG\r\n\x1a\nLOGO")
        layer_img = self.workspace_dir / "hero_slide.png"
        layer_img.write_bytes(b"\x89PNG\r\n\x1a\nSLIDE")

        # Save brand kit
        bk = self._invoke(
            "brand_kit_save",
            {
                "name": "Wave3 Brand",
                "brand_kit": {
                    "name": "Wave3 Brand",
                    "colors": ["#090d16", "#f8fafc", "#38bdf8"],
                    "font": "system-ui",
                    "logo_path": str(logo_file),
                },
            },
        )
        self.assertTrue(bk["ok"], bk)

        # Create composition referencing saved brand_name at 30fps and 9:16
        cr = self._invoke(
            "composition_create",
            {
                "name": "Wave 3 Vertical Spot",
                "aspect_ratio": "9:16",
                "fps": 30,
                "duration_seconds": 12,
                "brand_name": "Wave3 Brand",
            },
        )
        self.assertTrue(cr["ok"], cr)
        cid = cr["composition_id"]
        rev = cr["revision"]
        self.assertEqual(cr["composition"]["fps"], 30)
        self.assertEqual(cr["composition"]["resolution"], [1080, 1920])
        self.assertEqual(cr["composition"]["brand_kit"]["logo_path"], str(logo_file))

        # Add two shots with valid in-root layer src, reorder them, then beat-sync
        s1 = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "operation": "add",
                "shot": {
                    "shot_id": "intro",
                    "title": "Intro",
                    "start_frame": 0,
                    "duration_frames": 90,
                    "layers": [{"id": "l1", "type": "image", "src": str(layer_img)}],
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
                    "shot_id": "outro",
                    "title": "Outro",
                    "start_frame": 90,
                    "duration_frames": 90,
                    "layers": [{"id": "l2", "type": "text", "text": "Done"}],
                },
            },
        )
        self.assertTrue(s2["ok"], s2)

        reordered = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": s2["revision"],
                "operation": "reorder",
                "order": ["outro", "intro"],
            },
        )
        self.assertTrue(reordered["ok"], reordered)
        self.assertEqual([s["shot_id"] for s in reordered["composition"]["shots"]], ["outro", "intro"])

        beats = self._invoke(
            "beat_sync_attach",
            {
                "composition_id": cid,
                "expected_revision": reordered["revision"],
                "bpm": 120,
                "timestamps": [0.0, 1.5, 3.0, 6.0],
                "snap_cuts": True,
            },
        )
        self.assertTrue(beats["ok"], beats)

        pf = self._invoke("preflight", {"composition_id": cid})
        self.assertTrue(pf["ok"], pf)
        self.assertTrue(pf["ready"], pf)

        # Default export_html_motion, render_plan, vme_handoff write inside data_dir (never C:)
        for tool_name in ("export_html_motion", "render_plan", "vme_handoff"):
            out = self._invoke(tool_name, {"composition_id": cid})
            self.assertTrue(out["ok"], f"{tool_name} failed: {out}")
            out_path = Path(out["output_path"])
            self.assertTrue(out_path.is_file())
            self.assertTrue(out_path.is_relative_to(self.data_dir))
            self.assertNotIn("C:", str(out_path).upper())


if __name__ == "__main__":
    unittest.main(verbosity=2)
