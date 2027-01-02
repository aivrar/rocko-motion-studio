"""Pure-stdlib unittest suite for Rocko Motion Studio (rocko-motion-studio)."""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import inspect
import json
import os
import re
import shutil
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
BACKENDS_PATH = APP_ROOT / "src" / "backends.py"
UI_DIR = APP_ROOT / "ui"

REQUIRED_TOOLS = (
    "composition_list",
    "composition_create",
    "composition_get",
    "shot_edit",
    "brand_kit_save",
    "brag_from_repo",
    "beat_sync_attach",
    "export_html_motion",
    "render_plan",
    "vme_handoff",
    "preflight",
    "runtime_status",
)

V030_NEW_TOOLS = (
    "backend_install",
    "backend_remove",
    "render_execute",
    "pacing_audit",
)

ALL_REQUIRED_TOOLS = REQUIRED_TOOLS + V030_NEW_TOOLS

FORBIDDEN_SCHEMA_KEYWORDS = frozenset(
    {"minLength", "maxLength", "minItems", "maxItems", "pattern"}
)

MAX_RESPONSE_BYTES = 36_000


def _read_text(path: Path) -> str:
    with path.open("r", encoding="utf-8") as fh:
        return fh.read()


def _sha256_file(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _load_manifest() -> dict[str, Any]:
    with MANIFEST_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _find_forbidden_schema_keywords(node: Any, path: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            cur = f"{path}.{key}" if path else str(key)
            if key in FORBIDDEN_SCHEMA_KEYWORDS:
                hits.append(cur)
            hits.extend(_find_forbidden_schema_keywords(value, cur))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            hits.extend(_find_forbidden_schema_keywords(item, f"{path}[{idx}]"))
    return hits


def _extract_status(result: dict[str, Any]) -> int | None:
    status = result.get("status")
    if isinstance(status, int) and not isinstance(status, bool):
        return status
    err = result.get("error")
    if isinstance(err, dict):
        err_status = err.get("status")
        if isinstance(err_status, int) and not isinstance(err_status, bool):
            return err_status
    return None


def _extract_composition_id(result: dict[str, Any]) -> str | None:
    if isinstance(result.get("composition_id"), str) and result["composition_id"]:
        return result["composition_id"]
    comp = result.get("composition")
    if isinstance(comp, dict):
        for key in ("composition_id", "id"):
            val = comp.get(key)
            if isinstance(val, str) and val:
                return val
    return None


def _extract_revision(result: dict[str, Any]) -> int | None:
    rev = result.get("revision")
    if isinstance(rev, int) and not isinstance(rev, bool):
        return rev
    comp = result.get("composition")
    if isinstance(comp, dict):
        comp_rev = comp.get("revision")
        if isinstance(comp_rev, int) and not isinstance(comp_rev, bool):
            return comp_rev
    return None


def _coerce_for_schema(value: Any, prop_schema: dict[str, Any]) -> Any:
    if not isinstance(prop_schema, dict):
        return value
    enum_vals = prop_schema.get("enum")
    if isinstance(enum_vals, list) and enum_vals:
        if value in enum_vals:
            return value
        if isinstance(value, str):
            low = value.lower()
            for candidate in enum_vals:
                if isinstance(candidate, str) and low in candidate.lower():
                    return candidate
        return enum_vals[0]

    schema_type = prop_schema.get("type")
    if isinstance(schema_type, list):
        schema_type = next((t for t in schema_type if t != "null"), schema_type[0])

    if schema_type == "integer":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return int(value)
        return 1
    if schema_type == "number":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return 1.0
    if schema_type == "boolean":
        return bool(value)
    if schema_type == "string":
        if isinstance(value, str):
            return value
        if isinstance(value, dict) and "width" in value and "height" in value:
            return f"{value['width']}x{value['height']}"
        return str(value)
    if schema_type == "object":
        if isinstance(value, dict):
            nested_props = prop_schema.get("properties")
            if isinstance(nested_props, dict):
                filtered: dict[str, Any] = {}
                for k, v in value.items():
                    if k in nested_props:
                        filtered[k] = _coerce_for_schema(v, nested_props[k])
                for req_key in prop_schema.get("required", []):
                    if req_key not in filtered and req_key in nested_props:
                        filtered[req_key] = _synthesize_default(req_key, nested_props[req_key])
                return filtered
            return value
        return _synthesize_default("obj", prop_schema)
    if schema_type == "array":
        items_schema = prop_schema.get("items")
        if isinstance(value, list):
            if isinstance(items_schema, dict):
                return [_coerce_for_schema(item, items_schema) for item in value]
            return value
        if isinstance(items_schema, dict):
            return [_coerce_for_schema(value, items_schema)]
        return [value]
    return value


def _synthesize_default(name: str, prop_schema: dict[str, Any]) -> Any:
    if not isinstance(prop_schema, dict):
        return name
    enum_vals = prop_schema.get("enum")
    if isinstance(enum_vals, list) and enum_vals:
        return enum_vals[0]
    schema_type = prop_schema.get("type")
    if isinstance(schema_type, list):
        schema_type = next((t for t in schema_type if t != "null"), schema_type[0])
    if schema_type == "string":
        return f"test_{name}"
    if schema_type == "integer":
        return 1
    if schema_type == "number":
        return 1.0
    if schema_type == "boolean":
        return False
    if schema_type == "array":
        return []
    if schema_type == "object":
        nested_props = prop_schema.get("properties") or {}
        out: dict[str, Any] = {}
        for req_key in prop_schema.get("required", []):
            if req_key in nested_props:
                out[req_key] = _synthesize_default(req_key, nested_props[req_key])
        return out
    return None


def _build_args(
    tool_schema: dict[str, Any],
    explicit: dict[str, Any],
    aliases: list[tuple[tuple[str, ...], Any]] | None = None,
) -> dict[str, Any]:
    props = tool_schema.get("properties") or {}
    built: dict[str, Any] = {}
    for key, val in explicit.items():
        if key in props:
            built[key] = _coerce_for_schema(val, props[key])
    for names, val in aliases or []:
        for candidate in names:
            if candidate in props and candidate not in built:
                built[candidate] = _coerce_for_schema(val, props[candidate])
                break
    for req_key in tool_schema.get("required", []):
        if req_key not in built and req_key in props:
            built[req_key] = _synthesize_default(req_key, props[req_key])
    return built


def _load_main_module():
    if not MAIN_PATH.is_file():
        raise FileNotFoundError(f"Missing backend entrypoint: {MAIN_PATH}")
    src_dir = str(MAIN_PATH.parent)
    app_dir = str(APP_ROOT)
    for entry in (app_dir, src_dir):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    spec = importlib.util.spec_from_file_location("rocko_motion_studio_main", MAIN_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not create module spec for {MAIN_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestDocsAndStaticContracts(unittest.TestCase):
    """Static verification of LICENSE, docs, manifest, UI, and backend safety rules."""

    def test_license_is_mit(self) -> None:
        license_path = APP_ROOT / "LICENSE"
        self.assertTrue(license_path.is_file(), "LICENSE file must exist")
        text = _read_text(license_path)
        self.assertIn("MIT License", text)
        self.assertIn("Permission is hereby granted, free of charge", text)

    def test_readme_and_skill_document_all_tools(self) -> None:
        readme_path = APP_ROOT / "README.md"
        skill_path = APP_ROOT / "docs" / "SKILL.md"
        self.assertTrue(readme_path.is_file(), "README.md must exist")
        self.assertTrue(skill_path.is_file(), "docs/SKILL.md must exist")
        readme = _read_text(readme_path)
        skill = _read_text(skill_path)
        for tool_name in REQUIRED_TOOLS:
            self.assertIn(tool_name, readme, f"README.md missing tool {tool_name}")
        for tool_name in ALL_REQUIRED_TOOLS:
            self.assertIn(tool_name, skill, f"docs/SKILL.md missing tool {tool_name}")

    def test_manifest_contract(self) -> None:
        self.assertTrue(MANIFEST_PATH.is_file(), "rocko-app.json must exist")
        manifest = _load_manifest()

        app_id = manifest.get("id") or manifest.get("app_id")
        self.assertEqual(app_id, "rocko-motion-studio")
        self.assertEqual(manifest.get("name"), "Rocko Motion Studio")
        self.assertEqual(manifest.get("version"), "0.4.0")
        self.assertLessEqual(MANIFEST_PATH.stat().st_size, 65536, "rocko-app.json must be <= 64 KiB")
        self.assertNotIn("network", manifest.get("permissions", []))
        if "license" in manifest:
            self.assertEqual(manifest["license"], "MIT")
        self.assertEqual(manifest.get("tier"), 2)
        self.assertIs(manifest.get("isolate_from_shared"), True)
        self.assertEqual(manifest.get("uses_rocko_components"), [])

        py_cfg = manifest.get("python")
        self.assertIsInstance(py_cfg, dict)
        self.assertEqual(py_cfg.get("entrypoint"), "src/main.py")
        self.assertEqual(py_cfg.get("requirements"), [])
        self.assertIs(py_cfg.get("allow_source_builds"), False)

        ui_cfg = manifest.get("ui")
        self.assertIsInstance(ui_cfg, dict)
        ui_entry = ui_cfg.get("entry") or ui_cfg.get("entrypoint")
        self.assertEqual(ui_entry, "ui/index.html")

        tools = manifest.get("tools")
        self.assertIsInstance(tools, list)
        tool_names = [t.get("name") for t in tools if isinstance(t, dict)]
        for required in ALL_REQUIRED_TOOLS:
            self.assertIn(required, tool_names, f"Manifest missing tool: {required}")

        for tool in tools:
            schema = tool.get("input_schema")
            self.assertIsInstance(schema, dict, f"Tool {tool.get('name')} missing input_schema")
            self.assertEqual(schema.get("type"), "object")
            self.assertIs(
                schema.get("additionalProperties"),
                False,
                f"Tool {tool.get('name')} must set additionalProperties: false",
            )
            props = schema.get("properties") or {}
            self.assertLessEqual(
                len(props),
                32,
                f"Tool {tool.get('name')} exceeds 32 top-level input properties ({len(props)})",
            )

        def check_schema(node, *, allow_open: bool, depth: int = 0):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    if allow_open:
                        self.assertIsInstance(node.get("additionalProperties"), bool)
                    else:
                        self.assertIs(node.get("additionalProperties"), False)
                for child in (node.get("properties") or {}).values():
                    check_schema(child, allow_open=allow_open, depth=depth + 1)
                if "items" in node:
                    check_schema(node["items"], allow_open=allow_open, depth=depth + 1)

        for tool in tools:
            check_schema(tool["input_schema"], allow_open=False, depth=0)
            check_schema(tool["output_schema"], allow_open=True, depth=0)
        self.assertEqual(len(tools), 16)
        forbidden_hits = _find_forbidden_schema_keywords(tools)
        self.assertEqual(
            forbidden_hits,
            [],
            f"Unsupported JSON Schema keywords found in manifest: {forbidden_hits}",
        )

    def test_ui_files_and_bridge_contract(self) -> None:
        required_ui = ("index.html", "styles.css", "bridge.js", "player.js", "app.js")
        for filename in required_ui:
            self.assertTrue(
                (UI_DIR / filename).is_file(),
                f"Expected UI file missing: ui/{filename}",
            )

        bridge_src = _read_text(UI_DIR / "bridge.js")
        self.assertIn("rocko-app-bridge", bridge_src)
        self.assertIn("arguments", bridge_src)
        self.assertNotRegex(
            bridge_src,
            r"\bargs\s*:",
            "bridge.js must send 'arguments', not 'args'",
        )

        cdn_pattern = re.compile(
            r"""(?:src|href)\s*=\s*["']https?://|@import\s+["']https?://|url\(\s*["']?https?://""",
            re.IGNORECASE,
        )
        for ui_file in sorted(UI_DIR.iterdir()):
            if not ui_file.is_file():
                continue
            text = _read_text(ui_file)
            self.assertIsNone(
                cdn_pattern.search(text),
                f"External CDN/URL reference found in ui/{ui_file.name}",
            )
            if ui_file.suffix == ".js":
                self.assertNotIn("innerHTML", text, f"innerHTML forbidden in ui/{ui_file.name}")
                self.assertNotIn("outerHTML", text, f"outerHTML forbidden in ui/{ui_file.name}")
                self.assertNotRegex(
                    text,
                    r"\beval\s*\(",
                    f"eval() forbidden in ui/{ui_file.name}",
                )
                self.assertNotRegex(
                    text,
                    r"\bnew\s+Function\b",
                    f"new Function forbidden in ui/{ui_file.name}",
                )
                self.assertNotRegex(
                    text,
                    r"\bfetch\s*\(",
                    f"fetch() forbidden in ui/{ui_file.name}",
                )
                if "replaceChildren(" in text:
                    self.assertIn(
                        "filter(Boolean)",
                        text,
                        f"ui/{ui_file.name} uses replaceChildren() without .filter(Boolean)",
                    )

    def test_backend_static_safety(self) -> None:
        src_dir = APP_ROOT / "src"
        self.assertTrue(MAIN_PATH.is_file(), "src/main.py must exist")
        for py_file in sorted(src_dir.rglob("*.py")):
            text = _read_text(py_file)
            self.assertNotIn("shell=True", text, f"shell=True forbidden in {py_file.name}")
            self.assertNotIn(
                "app.sqlite3",
                text,
                f"Backend must not touch data/app.sqlite3 ({py_file.name})",
            )
            self.assertNotRegex(
                text,
                r"""['"]/mnt/[ceCE](?:['"/])|['"][A-Za-z]:\\\\|r['"][A-Za-z]:\\""",
                f"Hard-coded Windows drive/mount path found in {py_file.name}",
            )

    @unittest.skipUnless(shutil.which("node"), "Node required for UI behavior checks")
    def test_pacing_preview_and_rejected_adjustment(self):
        js = _read_text(UI_DIR / "app.js")
        player = _read_text(UI_DIR / "player.js")
        script = (
            "const assert = require('node:assert/strict');\n"
            "const clamp = (v, min, max) => Math.min(max, Math.max(min, v));\n"
            + player[player.index("function computeShotTimeline"):player.index("export function findActiveShot")]
            + js[js.index("function parseSrtTextLocal"):js.index("function renderPacingAudit")]
            + js[js.index("async function handleApplyPacingAdjustment"):js.index("function handleLoadSampleSrt")
                 if "function handleLoadSampleSrt" in js else js.index("async function handleRunPacingAudit")]
            + r"""
            const a = {shot_id:'a', duration:1, narration:'', title:'Label', transition_frames:30};
            const b = {shot_id:'b', duration:1, narration:'', transition_seconds:0};
            const comp = {composition_id:'c', revision:1, fps:30, shots:[a,b]};
            const state = {composition:comp};
            const audit = computeLocalPacingAudit(comp, {});
            assert.equal(audit.metrics.total_words, 0);
            assert.equal(audit.metrics.transition_overflows, 2);
            assert.equal(computeLocalPacingAudit({shots:[]}, {}).score, 0);
            assert.throws(() => parseSrtTextLocal('00:00:00,000 --> 00:00:60,000'));
            const cues = '00:00:00,000 --> 00:00:00,100\none two\n \n00:00:00,900 --> 00:00:01,300\nthree';
            const m = computeLocalPacingAudit(comp, {srt_text:cues}).metrics;
            assert.equal(m.total_words, 3);
            assert.equal(m.peak_wpm, 1200);
            assert.equal(longestStaticSpan({keyframes:[0,100].map(t =>
              ({property:'cameraZoom',time_pct:t,value:t}))}, 10), 0);
            let request;
            async function callTool(name, payload) { request = payload; throw Error('409'); }
            handleApplyPacingAdjustment(audit.adjustments[0], audit).then(() => {
              assert.equal(request.shot.duration_frames, 60);
              assert.equal(comp.shots[0].duration, 1);
              assert.equal(comp.revision, 1);
            });
            """
        )
        result = subprocess.run(["node", "-"], input=script, text=True, encoding="utf8", capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ui_render_engines_section_and_csp_hygiene(self) -> None:
        html = _read_text(UI_DIR / "index.html")
        app_js = _read_text(UI_DIR / "app.js")
        self.assertIn("Native MIT Render Engines (Built-In)", html)
        self.assertIn("Render Video Now", html)
        self.assertIn("100% Native MIT", html)
        for engine_label in ("Rocko Motion", "Rocko 3D", "Rocko Montage", "Rocko Capture"):
            self.assertIn(engine_label, app_js)
        for tool_name in ("render_execute", "pacing_audit"):
            self.assertIn(tool_name, app_js)
        self.assertIn("Pacing &amp; Narration Sync Audit", html)
        self.assertIn("tabular-nums", html)
        for ui_file in sorted(UI_DIR.iterdir()):
            if not ui_file.is_file():
                continue
            txt = _read_text(ui_file)
            for forbidden in ("innerHTML", "eval(", "new Function", "fetch(", "http://", "https://"):
                self.assertNotIn(forbidden, txt, f"ui/{ui_file.name} must not contain {forbidden}")
            self.assertNotIn("/mnt/e", txt, f"ui/{ui_file.name} must not hard-code /mnt/e")
            self.assertNotIn("/mnt/c", txt, f"ui/{ui_file.name} must not hard-code /mnt/c")

    def test_no_ai_attribution_trailers(self) -> None:
        attribution_re = re.compile(
            r"(?i)(co-authored-by\s*:|generated\s+by\s+(?:claude|chatgpt|gpt|gemini|openai|anthropic|copilot))"
        )
        targets: list[Path] = [
            APP_ROOT / "README.md",
            APP_ROOT / "LICENSE",
            APP_ROOT / "docs" / "SKILL.md",
            MANIFEST_PATH,
        ]
        for folder in (APP_ROOT / "src", UI_DIR):
            if folder.is_dir():
                targets.extend(
                    p for p in folder.rglob("*")
                    if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() not in {".pyc", ".png", ".jpg", ".jpeg", ".gif", ".ico"}
                )
        for path in targets:
            if not path.is_file():
                continue
            text = _read_text(path)
            self.assertIsNone(
                attribution_re.search(text),
                f"AI attribution trailer found in {path.relative_to(APP_ROOT)}",
            )


class TestBackendWorkflowsAndContracts(unittest.TestCase):
    """End-to-end tool, workflow, export, boundary, read-only, and resource tests."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = _load_manifest()
        cls.tools_by_name = {
            t["name"]: t["input_schema"]
            for t in cls.manifest.get("tools", [])
            if isinstance(t, dict) and "name" in t
        }
        cls.main_mod = _load_main_module()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tmp_test_motion_")
        self.sandbox_dir = Path(self._tmp.name)
        self.data_dir = self.sandbox_dir / "data"
        self.workspace_dir = self.sandbox_dir / "workspace"
        self.export_dir = self.sandbox_dir / "exports"
        self.render_dir = self.sandbox_dir / "renders"
        self.vme_dir = self.sandbox_dir / "vme"
        for d in (
            self.data_dir,
            self.workspace_dir,
            self.export_dir,
            self.render_dir,
            self.vme_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        gc.collect()
        self._tmp.cleanup()

    def _context(self, *, read_only: bool = False) -> dict[str, Any]:
        return {
            "data_dir": str(self.data_dir),
            "app_data_dir": str(self.data_dir),
            "storage_dir": str(self.data_dir),
            "workspace_dir": str(self.workspace_dir),
            "workspace_root": str(self.workspace_dir),
            "allowed_roots": [str(self.sandbox_dir)],
            "read_only": read_only,
        }

    def _invoke(
        self,
        tool: str,
        arguments: dict[str, Any] | None = None,
        *,
        read_only: bool = False,
    ) -> dict[str, Any]:
        res = self.main_mod.invoke(
            tool,
            {} if arguments is None else arguments,
            self._context(read_only=read_only),
        )
        self.assertIsInstance(res, dict, f"{tool} must return a dict")
        self.assertIn("ok", res, f"{tool} response missing 'ok'")
        self.assertIsInstance(res["ok"], bool, f"{tool} 'ok' must be bool")
        encoded_len = len(json.dumps(res, ensure_ascii=False).encode("utf-8"))
        self.assertLess(
            encoded_len,
            MAX_RESPONSE_BYTES,
            f"{tool} response exceeded {MAX_RESPONSE_BYTES} UTF-8 bytes ({encoded_len})",
        )
        return res

    def _assert_error_response(
        self, res: dict[str, Any], *, expected_status: int | None = None
    ) -> None:
        self.assertIs(res.get("ok"), False, f"Expected failure response, got: {res}")
        self.assertTrue(res.get("error"), f"Failure response missing 'error': {res}")
        status = _extract_status(res)
        self.assertIsInstance(status, int, f"Failure response missing numeric status: {res}")
        if expected_status is not None:
            self.assertEqual(status, expected_status, f"Expected status {expected_status}, got: {res}")
        else:
            self.assertGreaterEqual(status, 400)
            self.assertLess(status, 600)

    def _create_sample_composition(self, name: str = "Launch Reel") -> tuple[str, int, dict[str, Any]]:
        schema = self.tools_by_name["composition_create"]
        args = _build_args(
            schema,
            {"name": name},
            aliases=[
                (("aspect_ratio", "aspect"), "16:9"),
                (("fps", "frame_rate"), 60),
                (("duration_seconds", "duration_sec", "duration"), 30),
                (("width",), 1920),
                (("height",), 1080),
                (("resolution",), {"width": 1920, "height": 1080}),
                (("recipe", "template", "shot_recipe"), "product_launch"),
            ],
        )
        res = self._invoke("composition_create", args)
        self.assertIs(res["ok"], True, f"composition_create failed: {res}")
        comp_id = _extract_composition_id(res)
        rev = _extract_revision(res)
        self.assertTrue(comp_id, f"composition_create missing composition_id: {res}")
        self.assertIsInstance(rev, int, f"composition_create missing integer revision: {res}")
        self.assertGreaterEqual(rev, 1)
        return comp_id, rev, res

    def _make_shot_edit_args(
        self, comp_id: str, expected_revision: int, title: str = "Hero Intro"
    ) -> dict[str, Any]:
        schema = self.tools_by_name["shot_edit"]
        shot_obj = {
            "shot_id": "shot_hero_1",
            "id": "shot_hero_1",
            "title": title,
            "name": title,
            "recipe": "kinetic_typography",
            "kind": "kinetic_typography",
            "type": "kinetic_typography",
            "start_seconds": 0.0,
            "start_sec": 0.0,
            "duration_seconds": 5.0,
            "duration_sec": 5.0,
            "duration": 5.0,
            "text": "Ship Faster with Rocko",
            "headline": "Ship Faster with Rocko",
            "easing": "ease_out_cubic",
            "zoom": 1.1,
            "layers": [{"id": "layer_1", "type": "text", "text": title}],
        }
        return _build_args(
            schema,
            {
                "composition_id": comp_id,
                "expected_revision": expected_revision,
            },
            aliases=[
                (("action", "op", "operation"), "add"),
                (("shot",), shot_obj),
                (("shots",), [shot_obj]),
                (("title", "name"), title),
                (("duration_seconds", "duration_sec", "duration"), 5.0),
                (("easing",), "ease_out_cubic"),
            ],
        )

    def test_invoke_signature_exact_three_args(self) -> None:
        self.assertTrue(hasattr(self.main_mod, "invoke"), "src/main.py must define invoke")
        sig = inspect.signature(self.main_mod.invoke)
        params = list(sig.parameters.values())
        self.assertEqual(len(params), 3, f"invoke must take 3 args, got: {sig}")
        self.assertIs(params[2].default, None, "3rd arg context must default to None")

    def test_runtime_status_and_composition_list(self) -> None:
        status_res = self._invoke("runtime_status", {})
        self.assertIs(status_res["ok"], True, f"runtime_status failed: {status_res}")
        serialized = json.dumps(status_res)
        self.assertNotRegex(serialized, r"[Cc]:\\", "runtime_status must not point to C:")

        list_res = self._invoke("composition_list", {})
        self.assertIs(list_res["ok"], True, f"composition_list failed: {list_res}")

    def test_composition_lifecycle_and_revision_conflict(self) -> None:
        comp_id, rev1, create_res = self._create_sample_composition("Product Explainer")
        self.assertIsInstance(create_res.get("composition"), dict)

        get_res = self._invoke("composition_get", {"composition_id": comp_id})
        self.assertIs(get_res["ok"], True, f"composition_get failed: {get_res}")
        self.assertIsInstance(get_res.get("composition"), dict)
        self.assertEqual(_extract_revision(get_res), rev1)

        edit_args = self._make_shot_edit_args(comp_id, rev1, title="Opening Hook")
        edit_res = self._invoke("shot_edit", edit_args)
        self.assertIs(edit_res["ok"], True, f"shot_edit failed: {edit_res}")
        rev2 = _extract_revision(edit_res)
        self.assertIsInstance(rev2, int)
        self.assertGreater(rev2, rev1, "shot_edit must increment revision")

        stale_args = self._make_shot_edit_args(comp_id, rev1, title="Stale Edit")
        conflict_res = self._invoke("shot_edit", stale_args)
        self._assert_error_response(conflict_res, expected_status=409)

        list_res = self._invoke("composition_list", {})
        self.assertIs(list_res["ok"], True)
        self.assertIn(comp_id, json.dumps(list_res))

    def test_brand_kit_save(self) -> None:
        schema = self.tools_by_name["brand_kit_save"]
        args = _build_args(
            schema,
            {"name": "Rocko Dark Neon"},
            aliases=[
                (("brand_kit_id", "kit_id", "id"), "rocko_dark_neon"),
                (("primary_color", "accent_color"), "#00E5FF"),
                (("background_color", "bg_color"), "#0B1020"),
                (("text_color",), "#F8FAFC"),
                (("colors", "palette"), {"primary": "#00E5FF", "background": "#0B1020", "text": "#F8FAFC"}),
                (("font_family", "font"), "Inter, system-ui, sans-serif"),
                (("fonts", "typography"), {"heading": "Inter", "body": "Inter"}),
                (("intro_style",), "kinetic_fade"),
                (("outro_style",), "logo_lockup"),
            ],
        )
        res = self._invoke("brand_kit_save", args)
        self.assertIs(res["ok"], True, f"brand_kit_save failed: {res}")

    def test_brag_from_repo_read_only_scan(self) -> None:
        sample_repo = self.workspace_dir / "demo-app"
        sample_repo.mkdir(parents=True, exist_ok=True)
        readme_file = sample_repo / "README.md"
        manifest_file = sample_repo / "rocko-app.json"
        readme_file.write_text(
            "# Demo Rocket App\n\nFast offline analytics and live canvas dashboards.\n",
            encoding="utf-8",
        )
        manifest_file.write_text(
            json.dumps(
                {
                    "id": "demo-rocket-app",
                    "name": "Demo Rocket App",
                    "version": "0.1.0",
                    "license": "MIT",
                }
            ),
            encoding="utf-8",
        )
        readme_hash_before = _sha256_file(readme_file)
        manifest_hash_before = _sha256_file(manifest_file)

        schema = self.tools_by_name["brag_from_repo"]
        args = _build_args(
            schema,
            {"name": "Demo Rocket Launch"},
            aliases=[
                (("repo_path", "repo_dir", "path", "source_dir", "directory", "target_path"), str(sample_repo)),
                (("duration_seconds", "duration_sec", "duration"), 45),
                (("fps",), 60),
                (("aspect_ratio",), "16:9"),
            ],
        )
        res = self._invoke("brag_from_repo", args)
        self.assertIs(res["ok"], True, f"brag_from_repo failed: {res}")
        self.assertEqual(
            _sha256_file(readme_file),
            readme_hash_before,
            "brag_from_repo must not modify scanned README.md",
        )
        self.assertEqual(
            _sha256_file(manifest_file),
            manifest_hash_before,
            "brag_from_repo must not modify scanned rocko-app.json",
        )

    def test_beat_sync_attach_and_preflight(self) -> None:
        comp_id, rev, _ = self._create_sample_composition("Beat Synced Spot")
        edit_res = self._invoke("shot_edit", self._make_shot_edit_args(comp_id, rev))
        self.assertIs(edit_res["ok"], True)
        rev = _extract_revision(edit_res) or rev

        beat_schema = self.tools_by_name["beat_sync_attach"]
        beat_props = beat_schema.get("properties") or {}
        beat_key = next(
            (
                k
                for k in ("beats", "beat_timestamps", "beat_times", "beat_grid", "markers", "cues")
                if k in beat_props
            ),
            None,
        )
        beat_value: Any = [0.0, 0.5, 1.0, 1.5, 2.0]
        if beat_key is not None:
            items_schema = beat_props[beat_key].get("items") or {}
            if items_schema.get("type") == "object":
                beat_value = [
                    {"time": 0.0, "time_seconds": 0.0, "timestamp": 0.0, "label": "bar_1"},
                    {"time": 0.5, "time_seconds": 0.5, "timestamp": 0.5, "label": "beat_2"},
                ]
        beat_args = _build_args(
            beat_schema,
            {
                "composition_id": comp_id,
                "expected_revision": rev,
            },
            aliases=[
                (("bpm",), 120),
                (("beats", "beat_timestamps", "beat_times", "beat_grid", "markers", "cues"), beat_value),
                (("source",), "rocko_daw"),
            ],
        )
        beat_res = self._invoke("beat_sync_attach", beat_args)
        self.assertIs(beat_res["ok"], True, f"beat_sync_attach failed: {beat_res}")

        preflight_args = _build_args(
            self.tools_by_name["preflight"],
            {"composition_id": comp_id},
        )
        preflight_res = self._invoke("preflight", preflight_args)
        self.assertIs(preflight_res["ok"], True, f"preflight failed: {preflight_res}")

    def test_export_html_motion_self_contained(self) -> None:
        comp_id, rev, _ = self._create_sample_composition("HTML Motion Export")
        edit_res = self._invoke("shot_edit", self._make_shot_edit_args(comp_id, rev))
        self.assertIs(edit_res["ok"], True)

        export_args = _build_args(
            self.tools_by_name["export_html_motion"],
            {
                "composition_id": comp_id,
                "output_dir": str(self.export_dir),
            },
        )
        export_res = self._invoke("export_html_motion", export_args)
        self.assertIs(export_res["ok"], True, f"export_html_motion failed: {export_res}")

        html_path: Path | None = None
        for key in ("output_path", "html_path", "file_path", "export_path", "path"):
            val = export_res.get(key)
            if isinstance(val, str) and val.endswith(".html") and Path(val).is_file():
                html_path = Path(val)
                break
        if html_path is None:
            found = sorted(self.export_dir.rglob("*.html"))
            if found:
                html_path = found[0]
        self.assertIsNotNone(
            html_path,
            f"Expected exported .html file in {self.export_dir}, got response: {export_res}",
        )
        html_text = _read_text(html_path)
        self.assertGreater(len(html_text), 100, "Exported HTML deliverable is unexpectedly short")
        self.assertIn("<html", html_text.lower())
        self.assertNotRegex(
            html_text,
            r"""(?:src|href)\s*=\s*["']https?://""",
            "Exported HTML motion deliverable must be zero-CDN",
        )
        self.assertNotRegex(html_text, r"\beval\s*\(", "Exported HTML must not use eval()")
        self.assertNotRegex(html_text, r"\bnew\s+Function\b", "Exported HTML must not use new Function")

    def test_native_render_plans_and_legacy_alias_routing(self):
        native_engines = ("rocko_motion", "rocko_3d", "rocko_montage", "rocko_capture")
        legacy_aliases = {
            "raea": "rocko_motion",
            "ashen_core": "rocko_3d",
            "openmontage": "rocko_montage",
            "bloodshot": "rocko_capture",
        }
        pipeline_targets = ["hyperframes", "ffmpeg", "manimgx"]
        schema = self.tools_by_name["render_plan"]["properties"]["backend"]
        self.assertCountEqual(schema["enum"], [*pipeline_targets, *native_engines, *legacy_aliases])

        status = self._invoke("runtime_status", read_only=True)
        self.assertEqual(status["version"], "0.4.0")
        recipe = "3D Cinematic Shot (Rocko 3D)"
        self.assertEqual(self._invoke("composition_list")["templates"], [
            "Product Launch / Brag", "Kinetic Typography", "Feature Spotlight",
            "Isometric System Diagram", "Math/Graph Explainer", "Lower-Third / Bumper", recipe])

        cid, rev, _ = self._create_sample_composition()
        edit = self._invoke("shot_edit", dict(composition_id=cid, expected_revision=rev,
                                              shot=dict(recipe=recipe, duration_frames=42)))
        self.assertTrue(edit["ok"], edit)
        args = dict(composition_id=cid, output_dir=str(self.render_dir))
        self._assert_error_response(self._invoke("render_plan", dict(args, backend="unknown")))
        self.assertFalse(list(self.render_dir.iterdir()))

        default = self._invoke("render_plan", args)
        self.assertEqual(default["plan"]["frame_capture"]["engine"], "hyperframes")
        self.assertEqual(default["plan"]["ffmpeg_argv"][0], "ffmpeg")
        self.assertIn("manimgx", default["plan"])
        for backend in pipeline_targets:
            self.assertEqual(self._invoke("render_plan", dict(args, backend=backend)), default)

        for engine in native_engines:
            with self.subTest(engine=engine):
                self.assertIs(status["render_backends"][engine], True)
                meta = status["native_renderers"][engine]
                self.assertEqual(meta["license"], "MIT")
                self.assertIs(meta["native"], True)
                self.assertIs(meta["ready"], True)
                request = dict(args, backend=engine)
                result = self._invoke("render_plan", request)
                self.assertEqual(result, self._invoke("render_plan", request))
                plan = result["plan"]
                self.assertEqual(json.loads(_read_text(Path(result["path"]))), plan)
                self.assertEqual(plan["backend"], engine)
                self.assertEqual(plan["mode"], "native_mit")
                self.assertTrue(plan["native"])
                self.assertEqual(plan["parameters"]["shots"][0]["recipe"], recipe)
                self.assertEqual(plan["parameters"]["shots"][0]["duration_frames"], 42)
                self.assertEqual(plan["planned_output"]["path"], str(self.render_dir / f"{engine}.mp4"))
                self.assertFalse(Path(plan["planned_output"]["path"]).exists())
                self.assertEqual(plan["license_disclosure"], {"engine": engine, "license": "MIT", "native": True})
                self.assertNotIn("migrated_from", result)

        for legacy_name, canonical in legacy_aliases.items():
            with self.subTest(legacy=legacy_name):
                res = self._invoke("render_plan", dict(args, backend=legacy_name))
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["backend"], canonical)
                self.assertEqual(res["migrated_from"], legacy_name)
                self.assertEqual(res["plan"]["backend"], canonical)
                self.assertEqual(res["plan"]["migrated_from"], legacy_name)

    def test_render_plan_and_vme_handoff(self) -> None:
        comp_id, rev, _ = self._create_sample_composition("Render & VME Composition")
        edit_res = self._invoke("shot_edit", self._make_shot_edit_args(comp_id, rev))
        self.assertIs(edit_res["ok"], True)

        render_args = _build_args(
            self.tools_by_name["render_plan"],
            {
                "composition_id": comp_id,
                "output_dir": str(self.render_dir),
            },
            aliases=[
                (("backend", "engine", "renderer"), "ffmpeg"),
                (("format",), "mp4"),
            ],
        )
        render_res = self._invoke("render_plan", render_args)
        self.assertIs(render_res["ok"], True, f"render_plan failed: {render_res}")
        self.assertNotRegex(
            json.dumps(render_res),
            r"[Cc]:[\\/]",
            "render_plan must not target C:",
        )

        vme_args = _build_args(
            self.tools_by_name["vme_handoff"],
            {
                "composition_id": comp_id,
                "output_dir": str(self.vme_dir),
            },
        )
        vme_res = self._invoke("vme_handoff", vme_args)
        self.assertIs(vme_res["ok"], True, f"vme_handoff failed: {vme_res}")
        self.assertNotRegex(
            json.dumps(vme_res),
            r"[Cc]:[\\/]",
            "vme_handoff must not target C:",
        )

    def test_read_only_mode_blocks_writes(self) -> None:
        comp_id, rev, _ = self._create_sample_composition("Read-Only Guard Test")

        # Read-only tools must succeed when read_only=True
        for ro_tool, ro_args in (
            ("runtime_status", {}),
            ("composition_list", {}),
            ("composition_get", {"composition_id": comp_id}),
            ("preflight", _build_args(self.tools_by_name["preflight"], {"composition_id": comp_id})),
        ):
            res = self._invoke(ro_tool, ro_args, read_only=True)
            self.assertIs(res["ok"], True, f"Read-only tool {ro_tool} failed in read_only mode: {res}")

        # Write tools must be rejected when read_only=True
        ro_export_dir = self.sandbox_dir / "ro_exports"
        ro_export_dir.mkdir(parents=True, exist_ok=True)
        write_calls = [
            (
                "composition_create",
                _build_args(self.tools_by_name["composition_create"], {"name": "Blocked Create"}),
            ),
            (
                "shot_edit",
                self._make_shot_edit_args(comp_id, rev, title="Blocked Shot"),
            ),
            (
                "brand_kit_save",
                _build_args(self.tools_by_name["brand_kit_save"], {"name": "Blocked Kit"}),
            ),
            (
                "export_html_motion",
                _build_args(
                    self.tools_by_name["export_html_motion"],
                    {"composition_id": comp_id, "output_dir": str(ro_export_dir)},
                ),
            ),
        ]
        for tool_name, args in write_calls:
            res = self._invoke(tool_name, args, read_only=True)
            self._assert_error_response(res)

        self.assertEqual(
            list(ro_export_dir.iterdir()),
            [],
            "read_only=True must not write files into output_dir",
        )

    def test_boundary_and_path_containment(self) -> None:
        # Unknown tool
        unknown_res = self._invoke("nonexistent_motion_tool", {})
        self._assert_error_response(unknown_res)

        # Missing composition
        missing_res = self._invoke("composition_get", {"composition_id": "comp_does_not_exist_999"})
        self._assert_error_response(missing_res)

        comp_id, _, _ = self._create_sample_composition("Boundary Path Test")

        # Disallowed C: drive, path traversal, and .git targets on export_html_motion
        bad_dirs = [
            r"C:\Windows\Temp\rocko_motion_blocked",
            str(self.sandbox_dir / ".." / ".." / "outside_escape"),
            str(self.sandbox_dir / ".git" / "hooks"),
        ]
        for bad_dir in bad_dirs:
            args = _build_args(
                self.tools_by_name["export_html_motion"],
                {"composition_id": comp_id, "output_dir": bad_dir},
            )
            res = self._invoke("export_html_motion", args)
            self._assert_error_response(res)

        # Symlink escape pointing outside allowed roots
        symlink_escape = self.workspace_dir / "escape_link"
        try:
            os.symlink("/etc", symlink_escape)
        except OSError:
            symlink_escape = None

        if symlink_escape is not None:
            brag_args = _build_args(
                self.tools_by_name["brag_from_repo"],
                {"name": "Symlink Escape"},
                aliases=[
                    (("repo_path", "repo_dir", "path", "source_dir", "directory", "target_path"), str(symlink_escape)),
                ],
            )
            res = self._invoke("brag_from_repo", brag_args)
            self._assert_error_response(res)

    def test_sqlite_isolation_and_zero_resource_warnings(self) -> None:
        host_db = APP_ROOT / "data" / "app.sqlite3"
        existed_before = host_db.exists()
        mtime_before = host_db.stat().st_mtime_ns if existed_before else None
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ResourceWarning)
            comp_id, rev, _ = self._create_sample_composition("Resource Hygiene Reel")
            self._invoke("composition_get", {"composition_id": comp_id})
            self._invoke("shot_edit", self._make_shot_edit_args(comp_id, rev))
            self._invoke("composition_list", {})
            self._invoke("runtime_status", {})
            gc.collect()

        resource_warnings = [w for w in caught if issubclass(w.category, ResourceWarning)]
        self.assertEqual(
            resource_warnings,
            [],
            f"Unclosed SQLite connections or file handles detected: {[str(w.message) for w in resource_warnings]}",
        )
        self.assertFalse(
            (self.data_dir / "app.sqlite3").exists(),
            "Must never create data/app.sqlite3",
        )
        if existed_before:
            self.assertEqual(
                host_db.stat().st_mtime_ns,
                mtime_before,
                "Must never modify pre-existing APP_ROOT/data/app.sqlite3",
            )
        else:
            self.assertFalse(
                host_db.exists(),
                "Must never create APP_ROOT/data/app.sqlite3",
            )

    def _audit_shots(self, *shots, **options):
        comp = dict(composition_id="test", revision=1, fps=30, shots=list(shots))
        return self.main_mod.pacing_audit(comp, options)

    def test_pacing_srt_malformed_and_precision(self):
        parse = self.main_mod._parse_srt_cues
        cue = "1\n00:00:00,000 --> 00:00:01,000\nHi"
        self.assertEqual(len(parse("\ufeff" + cue + "\r\n \r\n" + cue)), 2)
        for bad in ("bad", cue.replace("01,000", "60,000"), cue.replace("01,000", "01,0000"),
                    cue.replace("01,000", "00,000"), cue + "\n" + cue):
            with self.subTest(bad=bad), self.assertRaises(self.main_mod.Problem):
                parse(cue + "\n\n" + bad)
        with self.assertRaises(self.main_mod.Problem):
            parse((cue + "\n\n") * 501)
        for item in (dict(start_seconds=0, end_seconds=0.0001, text="Hi"), dict(start_seconds=0, end_seconds=1)):
            with self.assertRaises(self.main_mod.Problem):
                self._audit_shots(srt_cues=[item])

    def test_pacing_fastest_cue_and_explicit_silence(self):
        shot = dict(shot_id="a", title="Internal label", narration="   ", start_frame=0, duration_frames=120)
        self.assertEqual(self._audit_shots(shot)["metrics"]["total_words"], 0)
        with self.assertRaises(self.main_mod.Problem):
            self._audit_shots(dict(shot, duration_frames=0))
        cues = "00:00:00,000 --> 00:00:00,500\none two\n\n00:00:00,500 --> 00:00:00,600\ncaf\u00e9 l\u2019art three"
        for frames in (30, 120):
            m = self._audit_shots(dict(shot, duration_frames=frames), srt_text=cues)["metrics"]
            self.assertEqual((m["total_words"], m["peak_wpm"], m["rushed_shots"]), (5, 1800, 1))

    def test_pacing_interpolated_motion_and_flat_tail(self):
        for end, span in ((100, 0), (30, 7), (20, 8)):
            keys = [dict(property="cameraZoom", time_pct=t, value=v) for t, v in ((0, 1), (end, 2), (100, 2))]
            audit = self._audit_shots(dict(shot_id="a", start_frame=0, duration_frames=300, keyframes=keys))
            self.assertEqual(audit["per_shot"][0]["max_static_span_seconds"], span)
            self.assertEqual(audit["metrics"]["static_hold_shots"], int(span > 7))

    def test_pacing_incoming_transition_and_single_frame_cap(self):
        a = dict(shot_id="a", start_frame=0, duration_frames=60, transition_seconds=1)
        b = dict(shot_id="b", start_frame=60, duration_frames=30, transition_seconds=0)
        report = self._audit_shots(a, b)
        self.assertEqual(report["metrics"]["transition_overflows"], 1)
        self.assertEqual(report["issues"][0]["metric_value"], 1)
        tiny = self._audit_shots(dict(a, duration_frames=1))
        self.assertLess(tiny["adjustments"][0]["suggested_transition_seconds"], 1 / 30)

    def test_pacing_large_report_preserves_totals(self):
        shots = [dict(shot_id=str(i), title="Testing a very fast shot", start_frame=i * 10,
                      duration_frames=10) for i in range(40)]
        report = self._audit_shots(*shots)
        self.main_mod.check_size(dict(ok=True, **report))
        self.assertEqual(report["metrics"]["rushed_shots"], 40)
        self.assertTrue(report["metrics"]["details_truncated"])

    def test_pacing_audit_clean_and_read_only(self) -> None:
        comp_id, rev, _ = self._create_sample_composition("Well Paced Reel")
        s1 = self._invoke(
            "shot_edit",
            {
                "composition_id": comp_id,
                "expected_revision": rev,
                "operation": "add",
                "shot": {
                    "shot_id": "intro",
                    "title": "Intro",
                    "start_frame": 0,
                    "duration_frames": 240,
                    "narration": "Build crisp launch videos directly from code in sixty frames per second.",
                    "transition_seconds": 0.4,
                    "camera": {"zoom_from": 0.95, "zoom_to": 1.05},
                },
            },
        )
        self.assertTrue(s1["ok"], s1)
        s2 = self._invoke(
            "shot_edit",
            {
                "composition_id": comp_id,
                "expected_revision": s1["revision"],
                "operation": "add",
                "shot": {
                    "shot_id": "demo",
                    "title": "Live Demo",
                    "start_frame": 240,
                    "duration_frames": 240,
                    "narration": "Preview edits instantly and export zero CDN HTML motion packages.",
                    "transition_seconds": 0.4,
                    "camera": {"zoom_from": 1.0, "zoom_to": 1.08},
                },
            },
        )
        self.assertTrue(s2["ok"], s2)

        audit = self._invoke("pacing_audit", {"composition_id": comp_id}, read_only=True)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["ready"])
        self.assertEqual(audit["score"], 100)
        self.assertEqual(audit["grade"], "A")
        self.assertEqual(audit["metrics"]["rushed_shots"], 0)
        self.assertEqual(audit["metrics"]["static_hold_shots"], 0)
        self.assertEqual(audit["metrics"]["transition_overflows"], 0)
        self.assertEqual(audit["metrics"]["sync_drift_issues"], 0)
        self.assertEqual(len(audit["per_shot"]), 2)
        self.assertEqual(audit["adjustments"], [])

    def test_pacing_audit_flags_rushed_static_hold_transition_overflow_and_sync_drift(self) -> None:
        comp_id, rev, _ = self._create_sample_composition("Pacing Issues Reel")
        # Empty composition returns score=0, ready=False with no_shots issue
        empty_audit = self._invoke("pacing_audit", {"composition_id": comp_id}, read_only=True)
        self.assertTrue(empty_audit["ok"], empty_audit)
        self.assertFalse(empty_audit["ready"])
        self.assertEqual(empty_audit["score"], 0)
        self.assertEqual(empty_audit["issues"][0]["code"], "no_shots")

        # Shot 1: 2.0s with 11 words -> 330 WPM (rushed >185), plus transition 2.5s >= 2.0s (overflow!)
        s1 = self._invoke(
            "shot_edit",
            {
                "composition_id": comp_id,
                "expected_revision": rev,
                "operation": "add",
                "shot": {
                    "shot_id": "fast-shot",
                    "title": "Rushed Hook",
                    "start_frame": 0,
                    "duration_frames": 120,
                    "transition_seconds": 2.5,
                    "camera": {"zoom_from": 1.0, "zoom_to": 1.0},
                    "layers": [
                        {
                            "id": "l1",
                            "type": "text",
                            "text": "One two three four five six seven eight nine ten eleven",
                        }
                    ],
                },
            },
        )
        self.assertTrue(s1["ok"], s1)
        # Shot 2: 9.0s completely static (no camera zoom, no keyframes) -> long static hold (>7.0s)
        s2 = self._invoke(
            "shot_edit",
            {
                "composition_id": comp_id,
                "expected_revision": s1["revision"],
                "operation": "add",
                "shot": {
                    "shot_id": "static-shot",
                    "title": "Long Static Hold",
                    "start_frame": 120,
                    "duration_frames": 540,
                    "camera": {"zoom_from": 1.0, "zoom_to": 1.0},
                    "layers": [{"id": "l2", "type": "text", "text": "Static diagram slide"}],
                },
            },
        )
        self.assertTrue(s2["ok"], s2)

        # Attach beats that do not align with the 2.0s cut (beat at 1.4s -> 0.6s drift > 0.35s)
        beats = self._invoke(
            "beat_sync_attach",
            {
                "composition_id": comp_id,
                "expected_revision": s2["revision"],
                "bpm": 120,
                "timestamps": [0.0, 1.4, 3.0],
                "snap_cuts": False,
            },
        )
        self.assertTrue(beats["ok"], beats)

        # Supply SRT where cue #1 rushes + straddles the 2.0s cut and cue #2 runs past 11.0s visual end!
        srt_text = (
            "1\n"
            "00:00:00,000 --> 00:00:02,800\n"
            "Rapid fire launch narration packing way too many spoken words across the first visual cut boundary.\n\n"
            "2\n"
            "00:00:03,000 --> 00:00:12,500\n"
            "And this closing caption continues past the end of the visual sequence.\n"
        )
        res = self._invoke(
            "pacing_audit",
            {"composition_id": comp_id, "srt_text": srt_text},
            read_only=True,
        )
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["ready"])
        self.assertLess(res["score"], 60)
        codes = {issue["code"] for issue in res["issues"]}
        self.assertIn("rushed_narration", codes)
        self.assertIn("long_static_hold", codes)
        self.assertIn("transition_overflow", codes)
        self.assertIn("audio_visual_sync_drift", codes)
        self.assertIn("beat_sync_drift", codes)
        self.assertIn("audio_outlives_visual", codes)
        self.assertGreaterEqual(res["metrics"]["rushed_shots"], 1)
        self.assertEqual(res["metrics"]["static_hold_shots"], 1)
        self.assertEqual(res["metrics"]["transition_overflows"], 1)
        self.assertGreaterEqual(res["metrics"]["sync_drift_issues"], 2)
        self.assertGreaterEqual(len(res["adjustments"]), 2)

        # Verify structured srt_cues & shot_narrations also work and invalid SRT rejects cleanly (400)
        structured = self._invoke(
            "pacing_audit",
            {
                "composition_id": comp_id,
                "srt_cues": [
                    {"start_seconds": 0.0, "end_seconds": 2.0, "text": "Clean four word intro.", "shot_id": "fast-shot"}
                ],
                "shot_narrations": [
                    {"shot_id": "fast-shot", "text": "Short line", "transition_seconds": 0.25}
                ],
            },
            read_only=True,
        )
        self.assertTrue(structured["ok"], structured)
        self.assertEqual(structured["metrics"]["transition_overflows"], 0)

        bad_srt = self._invoke(
            "pacing_audit",
            {"composition_id": comp_id, "srt_text": "not valid srt timestamps"},
            read_only=True,
        )
        self._assert_error_response(bad_srt, expected_status=400)

class TestUiShotEditCompatibility(unittest.TestCase):
    def test_ui_recipe_shot_edit_camera_and_string_nodes(self):
        spec = importlib.util.spec_from_file_location("rms_main_ui_compat", str(MAIN_PATH))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            ctx = {
                "app_data_dir": td,
                "storage_dir": td,
                "workspace_dir": td,
                "workspace_root": td,
                "allowed_roots": [td],
                "read_only": False,
            }
            cr = mod.invoke("composition_create", {"name": "UI Compat", "width": 1920, "height": 1080, "fps": 60, "duration_seconds": 16}, ctx)
            self.assertTrue(cr.get("ok"), cr)
            comp = cr.get("composition") or cr.get("result") or cr
            cid = comp.get("composition_id") or cr.get("composition_id")
            rev = comp.get("revision") or cr.get("revision") or 1
            res = mod.invoke("shot_edit", {
                "composition_id": cid,
                "operation": "add",
                "expected_revision": rev,
                "shot": {
                    "shot_id": "shot_ui_1",
                    "recipe": "product_launch",
                    "title": "Launch Hero",
                    "duration": 4,
                    "kicker": "ROCKO APP",
                    "headline": "Ship Fast",
                    "subtitle": "Clean 60fps canvas.",
                    "nodes": ["60fps Canvas", "SQLite Co-Drive"],
                    "easing": "easeOutCubic",
                    "graph_mode": "harmonic",
                    "camera": {"zoom_from": 0.94, "zoom_to": 1.04, "pan_x": 0, "pan_y": 0},
                    "keyframes": [{"id": "kf_0", "time_pct": 0, "property": "opacity", "value": 0, "easing": "easeOutCubic"}],
                },
            }, ctx)
            self.assertTrue(res.get("ok"), res)
            shots = (res.get("composition") or res).get("shots") or []
            self.assertEqual(shots[-1]["nodes"][0]["label"], "60fps Canvas")
            self.assertEqual(shots[-1]["duration_frames"], 240)
            rev2 = res["revision"]
            upd = mod.invoke("shot_edit", {
                "composition_id": cid,
                "operation": "update",
                "expected_revision": rev2,
                "shot_id": "shot_ui_1",
                "shot": {"duration": 5.5},
            }, ctx)
            self.assertTrue(upd.get("ok"), upd)
            self.assertEqual(upd["composition"]["shots"][-1]["duration_frames"], 330)


class TestUiPayloadAndPathRegressions(unittest.TestCase):
    """Regression tests for UI payloads, SQLite WAL, portable runtime overrides, and cwd independence."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.main_mod = _load_main_module()
        cls.backends_mod = cls.main_mod._backends

    def test_ui_payloads_brand_kit_beats_and_output_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rms03_ui_") as td:
            root = Path(td)
            data_dir = root / "data"
            ws_dir = root / "workspace"
            repo_dir = ws_dir / "demo_repo"
            repo_dir.mkdir(parents=True, exist_ok=True)
            (repo_dir / "README.md").write_text("# Demo App\n## Fast\n", encoding="utf-8")
            (repo_dir / "rocko-app.json").write_text("{truncated json", encoding="utf-8")
            ctx = {
                "state_root": str(root),
                "data_dir": str(data_dir),
                "workspace_root": str(ws_dir),
                "allowed_roots": [str(root), str(data_dir), str(ws_dir)],
                "read_only": False,
            }
            bad_bk = self.main_mod.invoke("brand_kit_save", {"name": "Oops"}, ctx)
            self.assertIs(bad_bk["ok"], False)
            self.assertEqual(bad_bk["status"], 400)

            bk_payload = {
                "name": "Rocko Neon",
                "colors": ["#080d1a", "#f8fafc", "#38bdf8", "#a855f7", "#22d3ee", "#131d35"],
                "font": "system-ui, sans-serif",
                "fonts": ["system-ui, sans-serif", "system-ui, sans-serif", "ui-monospace, monospace"],
                "safe_margin": 6,
                "intro_style": "kinetic_wipe",
                "outro_style": "clean_fade",
            }
            cr = self.main_mod.invoke("composition_create", {
                "name": "Launch Video v1",
                "aspect_ratio": "16:9",
                "width": 1920,
                "height": 1080,
                "fps": 60,
                "duration_seconds": 21,
                "brand_kit": bk_payload,
            }, ctx)
            self.assertTrue(cr["ok"], cr)
            cid = cr["composition_id"]

            bks = self.main_mod.invoke("brand_kit_save", {
                "name": "Rocko Neon",
                "brand_kit": bk_payload,
                "composition_id": cid,
                "expected_revision": cr["revision"],
            }, ctx)
            self.assertTrue(bks["ok"], bks)

            bs = self.main_mod.invoke("beat_sync_attach", {
                "composition_id": cid,
                "expected_revision": bks["revision"],
                "bpm": 120,
                "timestamps": [0.0, 0.5, 1.0, 1.5],
                "snap_cuts": False,
            }, ctx)
            self.assertTrue(bs["ok"], bs)
            cues = bs["composition"]["beat_cues"]
            self.assertEqual([round(c["time_seconds"], 2) for c in cues], [0.0, 0.5, 1.0, 1.5])

            brag = self.main_mod.invoke("brag_from_repo", {
                "repo_path": str(repo_dir),
                "name": "Repo Launch Reel",
                "aspect_ratio": "16:9",
                "fps": 60,
                "duration_seconds": 36,
            }, ctx)
            self.assertTrue(brag["ok"], brag)

            rp = self.main_mod.invoke("render_plan", {
                "composition_id": cid,
                "output_dir": "exports",
                "backend": "rocko_motion",
            }, ctx)
            self.assertTrue(rp["ok"], rp)
            self.assertIsInstance(rp["plan"]["planned_output"], dict)

            db_path = data_dir / "motion_studio.sqlite3"
            with self.main_mod.database(db_path, False) as db:
                jm = db.execute("PRAGMA journal_mode").fetchone()[0]
                bt = db.execute("PRAGMA busy_timeout").fetchone()[0]
            self.assertEqual(str(jm).lower(), "wal")
            self.assertEqual(bt, 30000)

    def test_contained_relative_path_independent_of_cwd(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rms06_cwd_") as td:
            root = Path(td)
            data_dir = root / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            dot_cwd = root / ".hidden_cwd"
            dot_cwd.mkdir(parents=True, exist_ok=True)
            prev_cwd = os.getcwd()
            try:
                os.chdir(dot_cwd)
                resolved = self.main_mod.contained("exports/out", [root, data_dir], data_dir)
                self.assertEqual(resolved, (data_dir / "exports" / "out").absolute())
            finally:
                os.chdir(prev_cwd)

    def test_portable_shared_runtime_override_security(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rms_shared_") as td:
            root = Path(td)
            data_dir = root / "apps" / "rocko-motion-studio" / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            self.assertEqual(
                self.backends_mod.resolve_shared_runtimes_dir(data_dir),
                (root / "apps" / "_shared_runtimes").absolute(),
            )
            for bad in ("C:\\shared_runtimes", "/mnt/c/Users/shared", "relative/shared"):
                with patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": bad}):
                    res = self.main_mod.invoke("runtime_status", {}, {"data_dir": str(data_dir), "read_only": True})
                    self.assertIs(res["ok"], False, f"Override {bad} must be rejected")


if __name__ == "__main__":
    unittest.main(verbosity=2)
