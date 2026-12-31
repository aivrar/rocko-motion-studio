"""Pure-stdlib unittest suite for Rocko Motion Studio (rocko-motion-studio)."""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import inspect
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import warnings
from unittest.mock import patch
from pathlib import Path
from typing import Any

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
        self.assertEqual(manifest.get("version"), "0.3.7")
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
        self.assertIn("Render Engines (1-Click Install &amp; Render)", html)
        self.assertIn("Render Video Now", html)
        self.assertIn("Upfront License Notice", html)
        for engine_label in ("Raea", "Ashen Engine", "Bloodshot", "OpenMontage"):
            self.assertIn(engine_label, app_js)
        for tool_name in ("backend_install", "backend_remove", "render_execute", "pacing_audit"):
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

    def test_external_handoffs(self):
        expected = {
            "ashen_core": ("nkieswetter/ashen-engine", "Apache-2.0"),
            "raea": ("shinyobjectz/raea", "FSL-1.1-ALv2"),
            "openmontage": ("OpenMontageInc/OpenMontage", "AGPL-3.0"),
            "bloodshot": ("anomalyco/bloodshot", "MIT"),
        }
        legacy = ["hyperframes", "ffmpeg", "manimgx"]
        schema = self.tools_by_name["render_plan"]["properties"]["backend"]
        self.assertCountEqual(schema["enum"], [*legacy, *expected])
        with patch.object(self.main_mod.shutil, "which", side_effect=lambda key: key == "raea"):
            status = self._invoke("runtime_status", read_only=True)
        self.assertEqual(status["version"], "0.3.7")
        recipe = "3D Cinematic Shot (Ashen Core)"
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
        for backend in legacy:
            self.assertEqual(self._invoke("render_plan", dict(args, backend=backend)), default)
        for backend, (repo, license_id) in expected.items():
            with self.subTest(backend=backend):
                self.assertIs(status["render_backends"][backend], backend == "raea")
                meta = status["external_renderers"][backend]
                self.assertEqual((meta["repo"], meta["license"]), (repo, license_id))
                request = dict(args, backend=backend)
                result = self._invoke("render_plan", request)
                self.assertEqual(result, self._invoke("render_plan", request))
                plan = result["plan"]
                self.assertEqual(json.loads(_read_text(Path(result["path"]))), plan)
                self.assertEqual(plan["backend"], backend)
                self.assertEqual(plan["mode"], "external_handoff")
                self.assertEqual(plan["parameters"]["shots"][0]["recipe"], recipe)
                self.assertEqual(plan["parameters"]["shots"][0]["duration_frames"], 42)
                self.assertEqual(plan["planned_output"]["path"], str(self.render_dir / f"{backend}.mp4"))
                self.assertFalse(Path(plan["planned_output"]["path"]).exists())
                disclosure = dict(repo=repo, license=license_id)
                if backend == "ashen_core":
                    disclosure["copyright"] = "Copyright 2026 Nick"
                self.assertEqual(plan["license_disclosure"], disclosure)
                self.assertEqual(result["license_disclosure"], disclosure)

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


def _make_tar_gz_bytes(entries: list[tuple[str, bytes | str, str]]) -> bytes:
    """Build an in-memory .tar.gz archive.

    Each entry is (name, content_or_linktarget, kind) where kind is 'file', 'exec', 'dir', 'symlink', or 'hardlink'.
    """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data, kind in entries:
            info = tarfile.TarInfo(name=name)
            if kind == "dir":
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tf.addfile(info)
            elif kind == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = str(data)
                tf.addfile(info)
            elif kind == "hardlink":
                info.type = tarfile.LNKTYPE
                info.linkname = str(data)
                tf.addfile(info)
            else:
                raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
                info.type = tarfile.REGTYPE
                info.size = len(raw)
                info.mode = 0o755 if kind == "exec" else 0o644
                tf.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


class _MockHTTPResponse:
    def __init__(self, payload: bytes, url: str) -> None:
        self._stream = io.BytesIO(payload)
        self._url = url

    def read(self, n: int = -1) -> bytes:
        return self._stream.read(n)

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> "_MockHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._stream.close()


class TestV030PortableBackendsAndRenderExecute(unittest.TestCase):
    """Comprehensive offline tests for v0.3.0 portable runtimes, installs, removal, and live rendering."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.main_mod = _load_main_module()
        cls.backends_mod = cls.main_mod._backends

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tmp_motion_v030_")
        self.root = Path(self._tmp.name)
        self.app_dir = self.root / "apps" / "rocko-motion-studio"
        self.data_dir = self.app_dir / "data"
        self.workspace_dir = self.root / "workspace"
        self.shared_dir = self.root / "apps" / "_shared_runtimes"
        for d in (self.data_dir, self.workspace_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._prev_shared_env = os.environ.get("ROCKO_SHARED_RUNTIMES_DIR")
        os.environ.pop("ROCKO_SHARED_RUNTIMES_DIR", None)

    def tearDown(self) -> None:
        if self._prev_shared_env is None:
            os.environ.pop("ROCKO_SHARED_RUNTIMES_DIR", None)
        else:
            os.environ["ROCKO_SHARED_RUNTIMES_DIR"] = self._prev_shared_env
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

    def _create_comp(self, name: str = "Launch Spot") -> tuple[str, int]:
        res = self._invoke(
            "composition_create",
            {"name": name, "aspect_ratio": "16:9", "fps": 60, "duration_seconds": 4},
        )
        self.assertTrue(res["ok"], res)
        cid = res["composition_id"]
        rev = res["revision"]
        edit = self._invoke(
            "shot_edit",
            {
                "composition_id": cid,
                "expected_revision": rev,
                "operation": "add",
                "shot": {
                    "shot_id": "hero",
                    "title": "Hero Reveal",
                    "recipe": "3D Cinematic Shot (Ashen Core)",
                    "start_frame": 0,
                    "duration_frames": 120,
                    "layers": [{"type": "text", "text": "Rocko Motion v0.3.0"}],
                },
            },
        )
        self.assertTrue(edit["ok"], edit)
        return cid, edit["revision"]

    def test_portable_shared_runtime_formula_and_override_security(self) -> None:
        # Default derived formula: data_dir.parent.parent / "_shared_runtimes"
        resolved = self.backends_mod.resolve_shared_runtimes_dir(self.data_dir)
        self.assertEqual(resolved, self.shared_dir.absolute())

        # Valid absolute override
        custom_shared = self.root / "custom_shared"
        with patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": str(custom_shared)}):
            self.assertEqual(
                self.backends_mod.resolve_shared_runtimes_dir(self.data_dir),
                custom_shared.absolute(),
            )
            st = self._invoke("runtime_status", {}, read_only=True)
            self.assertTrue(st["ok"], st)
            self.assertEqual(st["shared_runtimes_dir"], str(custom_shared.absolute()))
            self.assertEqual(st["local_runtimes_dir"], str((self.data_dir / "runtime").absolute()))

        # Invalid overrides must be rejected (C:, /mnt/c, relative, traversal, symlink)
        sym_override = self.root / "symlink_shared"
        bad_overrides = [
            r"C:\shared_runtimes",
            "/mnt/c/Users/shared",
            "/cygdrive/c/shared",
            "relative/shared",
            str(self.root / ".." / "escape"),
        ]
        try:
            os.symlink(str(self.workspace_dir), sym_override)
            bad_overrides.append(str(sym_override))
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
        for bad in bad_overrides:
            with self.subTest(override=bad):
                with patch.dict(os.environ, {"ROCKO_SHARED_RUNTIMES_DIR": bad}):
                    res = self._invoke("runtime_status", {}, read_only=True)
                    self.assertIs(res["ok"], False, f"Override {bad} should have been rejected")

    def test_path_safety_rejects_mnt_c_and_symlink_which_results(self) -> None:
        # Caller-supplied allowed_roots outside APP_ROOT works cleanly
        cid, _ = self._create_comp("Portable Root Test")
        ext_out = self.root / "caller_exports"
        ext_out.mkdir(parents=True, exist_ok=True)
        exp = self._invoke("export_html_motion", {"composition_id": cid, "output_dir": str(ext_out)})
        self.assertTrue(exp["ok"], exp)

        # /mnt/c rejected on exports
        bad_exp = self._invoke("export_html_motion", {"composition_id": cid, "output_dir": "/mnt/c/Windows/Temp"})
        self.assertIs(bad_exp["ok"], False)

        # Symlink returned by shutil.which is rejected as not ready
        real_bin = self.root / "real_raea"
        real_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        sym_bin = self.root / "sym_raea"
        symlink_created = False
        try:
            os.symlink(real_bin, sym_bin)
            symlink_created = True
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
        if symlink_created:
            with patch.object(self.main_mod.shutil, "which", side_effect=lambda name: str(sym_bin) if name == "raea" else None):
                st = self._invoke("runtime_status", {}, read_only=True)
                self.assertTrue(st["ok"], st)
                self.assertIs(st["render_backends"]["raea"], False)
                self.assertIs(st["external_renderers"]["raea"]["ready"], False)
                self.assertIn("path_rejected", st["external_renderers"]["raea"])

    def test_license_gate_requires_literal_true_before_any_io(self) -> None:
        with (
            patch.object(self.backends_mod.urllib.request, "urlopen", side_effect=AssertionError("Network called without license")),
            patch.object(self.backends_mod.subprocess, "run", side_effect=AssertionError("Subprocess called without license")),
        ):
            for backend in ("raea", "ashen_core", "bloodshot", "openmontage"):
                for bad_accept in (None, False, "true", "True", 1, [True]):
                    args: dict[str, Any] = {"backend": backend}
                    if bad_accept is not None:
                        args["accept_license"] = bad_accept
                    res = self._invoke("backend_install", args)
                    self.assertIs(res["ok"], False, f"{backend} with {bad_accept!r} must fail")
                    self.assertEqual(res.get("status"), 403)
                    self.assertEqual(res.get("code"), "license_required")
                    self.assertIn("https://github.com/", res.get("upstream_url", ""))
                    self.assertTrue(res.get("license"))
                    self.assertTrue(res.get("license_text"))
                    self.assertTrue(res.get("attribution"))

    def test_archive_extraction_rejects_symlinks_hardlinks_and_traversal(self) -> None:
        dest = self.root / "extract_test"
        bad_archives = {
            "symlink": [("raea", "/etc/passwd", "symlink")],
            "hardlink": [("a", b"hi", "file"), ("b", "a", "hardlink")],
            "traversal": [("../escape", b"bad", "file")],
            "absolute": [("/etc/evil", b"bad", "file")],
            "dotdir": [(".git/hooks/pre-commit", b"bad", "exec")],
        }
        for label_name, entries in bad_archives.items():
            with self.subTest(case=label_name):
                tar_bytes = _make_tar_gz_bytes(entries)
                with self.assertRaises(self.backends_mod.Problem) as ctx:
                    self.backends_mod.safe_extract_tar_gz(tar_bytes, dest / label_name)
                self.assertEqual(ctx.exception.details.get("code"), "unsafe_archive_entry")

    def test_checksum_association_and_sha256_mismatch(self) -> None:
        archive_name = "raea-v0.4.0-linux-x86_64.tar.gz"
        good_digest = "a" * 64
        # Exact per-asset bare digest accepted
        self.assertEqual(
            self.backends_mod.extract_expected_sha256(f"{good_digest}\n", archive_name, f"{archive_name}.sha256"),
            good_digest,
        )
        # Matching entry in SHA256SUMS accepted
        sums = f"{'b' * 64}  other.tar.gz\n{good_digest}  {archive_name}\n"
        self.assertEqual(
            self.backends_mod.extract_expected_sha256(sums, archive_name, "SHA256SUMS"),
            good_digest,
        )
        # Bare digest in generic SHA256SUMS rejected
        with self.assertRaises(self.backends_mod.Problem) as ctx1:
            self.backends_mod.extract_expected_sha256(good_digest, archive_name, "SHA256SUMS")
        self.assertEqual(ctx1.exception.details.get("code"), "checksum_association_mismatch")

        # Mismatched filename inside .sha256 rejected
        with self.assertRaises(self.backends_mod.Problem) as ctx2:
            self.backends_mod.extract_expected_sha256(
                f"{good_digest}  different-archive.tar.gz\n",
                archive_name,
                f"{archive_name}.sha256",
            )
        self.assertEqual(ctx2.exception.details.get("code"), "checksum_association_mismatch")

        # SHA-256 verification rejects tampered bytes
        with self.assertRaises(self.backends_mod.Problem) as ctx3:
            self.backends_mod.verify_sha256(b"tampered", good_digest)
        self.assertEqual(ctx3.exception.details.get("code"), "sha256_mismatch")

        # Disallowed download host rejected
        with self.assertRaises(self.backends_mod.Problem) as ctx4:
            self.backends_mod._validate_download_url("https://evil.example.com/raea.tar.gz")
        self.assertEqual(ctx4.exception.details.get("code"), "disallowed_download_host")

    def test_raea_install_dedup_rollback_status_and_shared_remove(self) -> None:
        archive_name = "raea-0.5.0-linux-x86_64.tar.gz"
        archive_bytes = _make_tar_gz_bytes([("raea-0.5.0/raea", b"#!/bin/sh\necho raea 0.5.0\n", "exec")])
        archive_sha = hashlib.sha256(archive_bytes).hexdigest()
        release_json = json.dumps({
            "tag_name": "v0.5.0",
            "assets": [
                {
                    "name": archive_name,
                    "browser_download_url": f"https://github.com/shinyobjectz/raea/releases/download/v0.5.0/{archive_name}",
                },
                {
                    "name": f"{archive_name}.sha256",
                    "browser_download_url": f"https://github.com/shinyobjectz/raea/releases/download/v0.5.0/{archive_name}.sha256",
                },
            ],
        }).encode("utf-8")
        checksum_bytes = f"{archive_sha}  {archive_name}\n".encode("utf-8")

        http_calls: list[str] = []

        def fake_urlopen(req, timeout=60):
            url = req.full_url
            http_calls.append(url)
            if url.endswith("/releases/latest"):
                return _MockHTTPResponse(release_json, url)
            if url.endswith(".sha256"):
                return _MockHTTPResponse(checksum_bytes, url)
            if url.endswith(".tar.gz"):
                return _MockHTTPResponse(archive_bytes, url)
            raise AssertionError(f"Unexpected URL: {url}")

        def fake_run(argv, **kwargs):
            if "--version" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="raea 0.5.0\n", stderr="")
            if "--help" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="Usage: raea render <file> -o <out>\n", stderr="")
            raise AssertionError(f"Unexpected subprocess: {argv}")

        with (
            warnings.catch_warnings(record=True) as caught,
            patch.object(self.backends_mod.urllib.request, "urlopen", side_effect=fake_urlopen),
            patch.object(self.backends_mod.subprocess, "run", side_effect=fake_run),
        ):
            warnings.simplefilter("always", ResourceWarning)
            res = self._invoke("backend_install", {"backend": "raea", "accept_license": True})
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["installed"])
            self.assertFalse(res["already_installed"])
            self.assertTrue(res["shared_runtime"])
            self.assertEqual(res["shared_apps"], ["rocko-motion-studio", "rocko-game-studio"])
            self.assertEqual(res["sha256"], archive_sha)
            expected_bin = self.shared_dir / "raea" / "bin" / "raea"
            self.assertEqual(res["installed_path"], str(expected_bin))
            self.assertTrue(expected_bin.is_file())
            self.assertTrue(os.access(expected_bin, os.X_OK))
            self.assertTrue((self.shared_dir / "raea" / "install.json").is_file())
            self.assertEqual(len(http_calls), 3)

            # Second install reuses existing verified shared install with zero extra HTTP calls
            res2 = self._invoke("backend_install", {"backend": "raea", "accept_license": True})
            self.assertTrue(res2["ok"], res2)
            self.assertTrue(res2["already_installed"])
            self.assertTrue(res2["reused"])
            self.assertEqual(len(http_calls), 3)

            # runtime_status discovers shared raea
            st = self._invoke("runtime_status", {}, read_only=True)
            self.assertTrue(st["render_backends"]["raea"])
            self.assertEqual(st["external_renderers"]["raea"]["source"], "shared")
            self.assertTrue(st["external_renderers"]["raea"]["managed"])
            self.assertEqual(st["external_renderers"]["raea"]["installed_path"], str(expected_bin))

            # Rollback check: failing forced reinstall preserves working v0.5.0 install
            with patch.object(
                self.backends_mod.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(["raea"], 1, stdout="", stderr="broken binary"),
            ):
                bad_reinstall = self._invoke("backend_install", {"backend": "raea", "accept_license": True, "force": True})
                self.assertIs(bad_reinstall["ok"], False)
                self.assertEqual(bad_reinstall.get("code"), "smoke_check_failed")
            self.assertTrue(expected_bin.is_file(), "Previous working install must survive failed upgrade")

            # Remove managed shared install surfaces sibling app impact
            rem = self._invoke("backend_remove", {"backend": "raea"})
            self.assertTrue(rem["ok"], rem)
            self.assertTrue(rem["removed"])
            self.assertTrue(rem["shared_runtime"])
            self.assertIn("rocko-game-studio", rem["affected_apps"])
            self.assertIn("rocko-game-studio", rem["shared_impact_warning"])
            self.assertFalse((self.shared_dir / "raea").exists())

            gc.collect()
            res_warnings = [w for w in caught if issubclass(w.category, ResourceWarning)]
            self.assertEqual(res_warnings, [], f"ResourceWarnings: {res_warnings}")

    def test_remove_never_deletes_path_or_unverified_dirs_and_read_only_blocks_admin(self) -> None:
        # PATH install protected
        fake_path_bin = self.root / "bin_raea"
        fake_path_bin.write_text("#!/bin/sh\necho path\n", encoding="utf-8")
        with patch.object(self.main_mod.shutil, "which", side_effect=lambda k: str(fake_path_bin) if k == "raea" else None):
            rem = self._invoke("backend_remove", {"backend": "raea"})
            self.assertIs(rem["ok"], False)
            self.assertEqual(rem.get("status"), 409)
            self.assertEqual(rem.get("code"), "path_install_protected")
            self.assertTrue(fake_path_bin.exists())

        # Unverified directory without install.json protected
        unverified = self.data_dir / "runtime" / "bloodshot"
        unverified.mkdir(parents=True, exist_ok=True)
        (unverified / "keep.txt").write_text("user data", encoding="utf-8")
        rem2 = self._invoke("backend_remove", {"backend": "bloodshot"})
        self.assertIs(rem2["ok"], False)
        self.assertEqual(rem2.get("status"), 409)
        self.assertEqual(rem2.get("code"), "unverified_install_directory")
        self.assertTrue((unverified / "keep.txt").exists())

        # read_only=True blocks install, remove, and render_execute
        cid, _ = self._create_comp("RO Check")
        for tool_name, payload in (
            ("backend_install", {"backend": "raea", "accept_license": True}),
            ("backend_remove", {"backend": "raea"}),
            ("render_execute", {"composition_id": cid, "backend": "raea"}),
        ):
            r = self._invoke(tool_name, payload, read_only=True)
            self.assertIs(r["ok"], False)
            self.assertEqual(r.get("status"), 403)

    def test_ashen_core_install_venv_at_final_path_and_render_with_and_without_ffmpeg(self) -> None:
        final_root = self.shared_dir / "ashen_core"
        venv_targets: list[str] = []

        def fake_install_run(argv, **kwargs):
            if argv[0].endswith("git") and "clone" in argv:
                clone_dest = Path(argv[-1])
                clone_dest.mkdir(parents=True, exist_ok=True)
                (clone_dest / "pyproject.toml").write_text("[project]\nname='ashen-core'\n", encoding="utf-8")
                (clone_dest / "NOTICE").write_text("Copyright 2026 Nick\n", encoding="utf-8")
                (clone_dest / "LICENSE").write_text("Apache-2.0\n", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0, stdout="cloned\n", stderr="")
            if "-m" in argv and "venv" in argv:
                vdir = Path(argv[-1])
                venv_targets.append(str(vdir))
                (vdir / "bin").mkdir(parents=True, exist_ok=True)
                py = vdir / "bin" / "python"
                py.write_text("#!/bin/sh\necho python\n", encoding="utf-8")
                os.chmod(py, 0o755)
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
            if "-m" in argv and "pip" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="Successfully installed\n", stderr="")
            if "-c" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout='{"ashen_module":"ashen_core","moderngl":"5.12"}\n', stderr="")
            raise AssertionError(f"Unexpected install cmd: {argv}")

        fake_git = self.root / "fake_git"
        fake_git.write_text("#!/bin/sh\n", encoding="utf-8")
        with (
            patch.object(self.main_mod.shutil, "which", side_effect=lambda k: str(fake_git) if k == "git" else None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=fake_install_run),
        ):
            inst = self._invoke("backend_install", {"backend": "ashen_core", "accept_license": True})
            self.assertTrue(inst["ok"], inst)
            self.assertTrue(inst["shared_runtime"])
            self.assertEqual(inst["shared_apps"], ["rocko-motion-studio", "rocko-3d-studio"])
            # Venv was created directly at its final canonical path (never relocated after creation)
            self.assertEqual(venv_targets, [str(final_root / "venv")])
            self.assertTrue(any(p.endswith("NOTICE") for p in inst["notice_files"]))

        cid, _ = self._create_comp("3D Ashen Shot")
        fake_ffmpeg = self.root / "fake_ffmpeg"
        fake_ffmpeg.write_text("#!/bin/sh\n", encoding="utf-8")
        fake_ffprobe = self.root / "fake_ffprobe"
        fake_ffprobe.write_text("#!/bin/sh\n", encoding="utf-8")

        def fake_render_run(argv, **kwargs):
            if argv[0] == str(final_root / "venv" / "bin" / "python"):
                frames_dir = Path(argv[3])
                frames_dir.mkdir(parents=True, exist_ok=True)
                (frames_dir / "frame_000000.png").write_bytes(b"\x89PNG\r\n\x1a\nFRAME0")
                (frames_dir / "frame_000001.png").write_bytes(b"\x89PNG\r\n\x1a\nFRAME1")
                return subprocess.CompletedProcess(argv, 0, stdout='{"frame_count":2}\n', stderr="")
            if argv[0] == str(fake_ffmpeg):
                out_mp4 = Path(argv[-1])
                out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42ASHEN_VIDEO")
                return subprocess.CompletedProcess(argv, 0, stdout="encoded\n", stderr="")
            if argv[0] == str(fake_ffprobe):
                return subprocess.CompletedProcess(argv, 0, stdout="4.000\n", stderr="")
            raise AssertionError(f"Unexpected render cmd: {argv}")

        # Case 1: With ffmpeg + ffprobe available -> verified MP4 + measured duration
        with (
            patch.object(
                self.main_mod.shutil,
                "which",
                side_effect=lambda k: {"ffmpeg": str(fake_ffmpeg), "ffprobe": str(fake_ffprobe)}.get(k),
            ),
            patch.object(self.backends_mod.subprocess, "run", side_effect=fake_render_run),
        ):
            r_mp4 = self._invoke("render_execute", {"composition_id": cid, "backend": "ashen_core", "output_name": "scene3d.mp4"})
            self.assertTrue(r_mp4["ok"], r_mp4)
            self.assertEqual(r_mp4["output_format"], "mp4")
            self.assertTrue(r_mp4["mp4_encoded"])
            self.assertEqual(r_mp4["frame_count"], 2)
            self.assertTrue(r_mp4["duration_measured"])
            self.assertEqual(r_mp4["duration_seconds"], 4.0)
            self.assertTrue(Path(r_mp4["output_path"]).is_file())
            self.assertTrue(Path(r_mp4["output_path"]).is_relative_to(self.data_dir / "renders"))

        # Case 2: Without ffmpeg -> honest PNG frame sequence fallback (no fabricated MP4)
        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=fake_render_run),
        ):
            r_png = self._invoke("render_execute", {"composition_id": cid, "backend": "ashen_core"})
            self.assertTrue(r_png["ok"], r_png)
            self.assertEqual(r_png["output_format"], "png_sequence")
            self.assertFalse(r_png["mp4_encoded"])
            self.assertEqual(r_png["fallback_reason"], "ffmpeg_unavailable")
            self.assertEqual(r_png["frame_count"], 2)
            self.assertTrue(Path(r_png["output_path"]).suffix == ".png")

    def test_raea_render_execute_generated_tsx_custom_tsx_and_check(self) -> None:
        # Install managed raea receipt + fake binary directly via verified helper structure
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

        cid, _ = self._create_comp("Raea Kinetic Launch")
        calls: list[list[str]] = []

        def fake_raea_run(argv, **kwargs):
            calls.append(list(argv))
            if argv[1] == "check":
                return subprocess.CompletedProcess(argv, 0, stdout="check ok\n", stderr="")
            if argv[1] == "render":
                out_path = Path(argv[argv.index("-o") + 1])
                out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42RAEA_MP4_DATA")
                return subprocess.CompletedProcess(argv, 0, stdout="rendered 240 frames\n", stderr="")
            raise AssertionError(f"Unexpected cmd: {argv}")

        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=fake_raea_run),
        ):
            res = self._invoke(
                "render_execute",
                {
                    "composition_id": cid,
                    "backend": "raea",
                    "output_name": "launch.mp4",
                    "run_check": True,
                },
            )
            self.assertTrue(res["ok"], res)
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][1], "check")
            self.assertEqual(calls[1][1], "render")
            self.assertTrue(res["check_result"]["passed"])
            job_dir = Path(res["job_dir"])
            self.assertTrue((job_dir / "package.json").is_file())
            edit_tsx = (job_dir / "edit.tsx").read_text(encoding="utf-8")
            self.assertIn("Rocko Motion v0.3.0", edit_tsx)
            self.assertIn("export default function Edit", edit_tsx)

            # Custom tsx_source overrides generated edit.tsx
            custom_tsx = "export default function CustomEdit() { return null; }\n"
            res_custom = self._invoke(
                "render_execute",
                {
                    "composition_id": cid,
                    "backend": "raea",
                    "output_name": "custom.mp4",
                    "tsx_source": custom_tsx,
                },
            )
            self.assertTrue(res_custom["ok"], res_custom)
            self.assertEqual(
                (Path(res_custom["job_dir"]) / "edit.tsx").read_text(encoding="utf-8"),
                custom_tsx,
            )

        # Failed raea check stops render before executing render command
        with patch.object(
            self.backends_mod.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["raea", "check"], 2, stdout="", stderr="TS2322 type error"),
        ):
            bad = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "raea", "run_check": True},
            )
            self.assertIs(bad["ok"], False)
            self.assertEqual(bad.get("code"), "raea_check_failed")

    def test_bloodshot_and_openmontage_honest_cli_verification_and_timeout(self) -> None:
        cid, _ = self._create_comp("Film & Montage Spot")

        # 1. Bloodshot install (local runtime) + verified render + unverified CLI rejection
        bs_archive = "bloodshot-0.2.0-linux-x64.tar.gz"
        bs_bytes = _make_tar_gz_bytes([("bloodshot", b"#!/bin/sh\necho bs\n", "exec")])
        bs_sha = hashlib.sha256(bs_bytes).hexdigest()
        bs_release = json.dumps({
            "tag_name": "v0.2.0",
            "assets": [
                {"name": bs_archive, "browser_download_url": f"https://github.com/anomalyco/bloodshot/releases/download/v0.2.0/{bs_archive}"},
                {"name": f"{bs_archive}.sha256", "browser_download_url": f"https://github.com/anomalyco/bloodshot/releases/download/v0.2.0/{bs_archive}.sha256"},
            ],
        }).encode("utf-8")

        def bs_urlopen(req, timeout=60):
            url = req.full_url
            if url.endswith("/releases/latest"):
                return _MockHTTPResponse(bs_release, url)
            if url.endswith(".sha256"):
                return _MockHTTPResponse(f"{bs_sha}  {bs_archive}\n".encode("utf-8"), url)
            return _MockHTTPResponse(bs_bytes, url)

        def bs_run(argv, **kwargs):
            if "--version" in argv:
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="unknown flag")
            if "--help" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="Usage: bloodshot render <spec> -o <output>\n", stderr="")
            if "render" in argv:
                out_path = Path(argv[argv.index("-o") + 1])
                out_path.write_bytes(b"BLOODSHOT_MP4_OUTPUT")
                return subprocess.CompletedProcess(argv, 0, stdout="A" * 8000, stderr="")
            raise AssertionError(f"Unexpected cmd: {argv}")

        with (
            patch.object(self.backends_mod.urllib.request, "urlopen", side_effect=bs_urlopen),
            patch.object(self.backends_mod.subprocess, "run", side_effect=bs_run),
            patch.object(self.main_mod.shutil, "which", return_value=None),
        ):
            inst = self._invoke("backend_install", {"backend": "bloodshot", "accept_license": True})
            self.assertTrue(inst["ok"], inst)
            self.assertFalse(inst["shared_runtime"])
            self.assertTrue(Path(inst["install_root"]).is_relative_to(self.data_dir / "runtime"))

            ren = self._invoke("render_execute", {"composition_id": cid, "backend": "bloodshot"})
            self.assertTrue(ren["ok"], ren)
            self.assertTrue(ren["logs_truncated"])
            self.assertTrue(Path(ren["output_path"]).is_file())

        # Unverified CLI contract: binary --help does not advertise render/output -> fails honestly (501)
        with patch.object(
            self.backends_mod.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["bloodshot", "--help"], 0, stdout="Bloodshot helper (no render command)\n", stderr=""),
        ):
            unverified = self._invoke("render_execute", {"composition_id": cid, "backend": "bloodshot"})
            self.assertIs(unverified["ok"], False)
            self.assertEqual(unverified.get("status"), 501)
            self.assertEqual(unverified.get("code"), "unverified_cli_contract")

        # 2. OpenMontage install (local runtime) + verified CLI + timeout handling
        fake_git = self.root / "fake_git_om"
        fake_git.write_text("#!/bin/sh\n", encoding="utf-8")

        def om_install_run(argv, **kwargs):
            if argv[0] == str(fake_git) and "clone" in argv:
                dest = Path(argv[-1])
                dest.mkdir(parents=True, exist_ok=True)
                (dest / "requirements.txt").write_text("pydantic\n", encoding="utf-8")
                (dest / "LICENSE").write_text("AGPL-3.0\n", encoding="utf-8")
                return subprocess.CompletedProcess(argv, 0, stdout="ok\n", stderr="")
            if "-m" in argv and "venv" in argv:
                vdir = Path(argv[-1])
                (vdir / "bin").mkdir(parents=True, exist_ok=True)
                py = vdir / "bin" / "python"
                py.write_text("#!/bin/sh\n", encoding="utf-8")
                os.chmod(py, 0o755)
                cli = vdir / "bin" / "openmontage"
                cli.write_text("#!/bin/sh\n", encoding="utf-8")
                os.chmod(cli, 0o755)
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
            if "-m" in argv and "pip" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="installed\n", stderr="")
            if "--help" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="Usage: openmontage run <manifest> --output <file>\n", stderr="")
            raise AssertionError(f"Unexpected om install cmd: {argv}")

        with (
            patch.object(self.main_mod.shutil, "which", side_effect=lambda k: str(fake_git) if k == "git" else None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=om_install_run),
        ):
            om_inst = self._invoke("backend_install", {"backend": "openmontage", "accept_license": True})
            self.assertTrue(om_inst["ok"], om_inst)
            self.assertFalse(om_inst["shared_runtime"])

        def om_render_run(argv, **kwargs):
            if "--help" in argv:
                return subprocess.CompletedProcess(argv, 0, stdout="Usage: openmontage run <manifest> --output <file>\n", stderr="")
            if "run" in argv:
                out_path = Path(argv[argv.index("--output") + 1])
                out_path.write_bytes(b"OPENMONTAGE_MP4_OUTPUT")
                return subprocess.CompletedProcess(argv, 0, stdout="pipeline complete\n", stderr="")
            raise AssertionError(f"Unexpected om render cmd: {argv}")

        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=om_render_run),
        ):
            om_ren = self._invoke("render_execute", {"composition_id": cid, "backend": "openmontage"})
            self.assertTrue(om_ren["ok"], om_ren)
            self.assertTrue(Path(om_ren["output_path"]).is_file())

        # Timeout returns 504 with bounded logs
        with patch.object(
            self.backends_mod.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(cmd=["openmontage"], timeout=5, output="partial out", stderr="hung"),
        ):
            timed = self._invoke("render_execute", {"composition_id": cid, "backend": "openmontage", "timeout_seconds": 5})
            self.assertIs(timed["ok"], False)
            self.assertEqual(timed.get("status"), 504)
            self.assertEqual(timed.get("code"), "subprocess_timeout")

    def test_render_rejects_symlink_output_and_cross_process_lock_is_exclusive(self) -> None:
        # Verify engine_lock holds a real OS-level exclusive lock
        locks_dir = self.shared_dir / "_locks"
        with self.backends_mod.engine_lock(locks_dir, "raea") as lock_path:
            fd2 = os.open(str(lock_path), os.O_RDWR)
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd2, 0, os.SEEK_SET)
                    with self.assertRaises(OSError):
                        msvcrt.locking(fd2, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd2)

        # Verify render_execute rejects symlink output created by a backend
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
        cid, _ = self._create_comp("Symlink Output Guard")

        probe_link = self.root / "probe_sym_cap"
        try:
            os.symlink(str(raea_bin), probe_link)
            probe_link.unlink(missing_ok=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                return
            raise

        def symlink_writer(argv, **kwargs):
            out_path = Path(argv[argv.index("-o") + 1])
            os.symlink("/etc/hosts", out_path)
            return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=symlink_writer),
        ):
            res = self._invoke("render_execute", {"composition_id": cid, "backend": "raea"})
            self.assertIs(res["ok"], False)
            self.assertIn("Symbolic links", res["error"])

    def test_raea_quality_flag_default_presets_and_validation(self) -> None:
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
        cid, _ = self._create_comp("Raea Quality Test")
        seen_cmds: list[list[str]] = []

        def fake_raea_run(argv, **kwargs):
            seen_cmds.append(list(argv))
            out_path = Path(argv[argv.index("-o") + 1])
            out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42QUALITY_MP4")
            return subprocess.CompletedProcess(argv, 0, stdout="ok\n", stderr="")

        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=fake_raea_run),
        ):
            # Default quality must be "high" and passed via --quality high
            res_default = self._invoke("render_execute", {"composition_id": cid, "backend": "raea"})
            self.assertTrue(res_default["ok"], res_default)
            self.assertEqual(res_default["quality"], "high")
            q_idx = seen_cmds[-1].index("--quality")
            self.assertEqual(seen_cmds[-1][q_idx + 1], "high")

            # Explicit presets draft and master forwarded accurately
            for preset in ("draft", "master"):
                res_q = self._invoke(
                    "render_execute",
                    {"composition_id": cid, "backend": "raea", "quality": preset},
                )
                self.assertTrue(res_q["ok"], res_q)
                self.assertEqual(res_q["quality"], preset)
                q_idx = seen_cmds[-1].index("--quality")
                self.assertEqual(seen_cmds[-1][q_idx + 1], preset)

            # Invalid quality rejected with 400 before invoking raea
            prev_count = len(seen_cmds)
            bad_q = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "raea", "quality": "ultra"},
            )
            self.assertIs(bad_q["ok"], False)
            self.assertEqual(bad_q.get("status"), 400)
            self.assertEqual(bad_q.get("code"), "invalid_quality")
            self.assertEqual(len(seen_cmds), prev_count)

    def test_raea_floor_warning_recovery_vs_strict_run_check_and_diagnostics(self) -> None:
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
        cid, _ = self._create_comp("Raea Floor Test")

        def floor_only_fail(argv, **kwargs):
            if argv[1] == "check":
                return subprocess.CompletedProcess(argv, 0, stdout="check ok\n", stderr="")
            out_path = Path(argv[argv.index("-o") + 1])
            out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42FLOOR_WARNING_MP4")
            out_path.with_suffix(".floor.json").write_text(
                json.dumps(
                    {
                        "raea": "0.2.0",
                        "findings": [
                            {
                                "id": "blotching#12ab34",
                                "source": "blotching",
                                "severity": "error",
                                "where": {"frames": [10, 11]},
                                "what": "dark gradient banding detected on background",
                                "fix": "use --quality high or master",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            out_path.with_suffix(".check.json").write_text(
                json.dumps(
                    {
                        "object": "goal.check.file",
                        "v": 2,
                        "at": "render",
                        "file": out_path.name,
                        "passed": False,
                        "checks": ["frames", "floor", "render"],
                        "findings": [
                            {
                                "id": "floor.blotching#12ab34",
                                "source": "floor.blotching",
                                "severity": "error",
                                "where": {"frames": [10, 11]},
                                "what": "dark gradient banding detected on background",
                                "fix": "use --quality high or master",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="floor.blotching failed\n")

        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=floor_only_fail),
        ):
            # 1. run_check=False + valid non-empty MP4 + floor-only non-zero exit -> succeeds with floor_diagnostics
            recovered = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "raea", "output_name": "grad.mp4", "run_check": False},
            )
            self.assertTrue(recovered["ok"], recovered)
            self.assertTrue(Path(recovered["output_path"]).is_file())
            self.assertEqual(len(recovered["floor_diagnostics"]["findings"]), 1)
            self.assertEqual(recovered["floor_diagnostics"]["findings"][0]["source"], "floor.blotching")
            self.assertIn("dark gradient banding", recovered["floor_diagnostics"]["summary"])
            self.assertEqual(recovered["floor_diagnostics"]["returncode"], 1)
            self.assertIs(recovered["floor_diagnostics"]["passed"], False)

            # 2. run_check=True stays STRICT -> fails with 422 and clear floor JSON diagnostics
            strict_fail = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "raea", "output_name": "strict.mp4", "run_check": True},
            )
            self.assertIs(strict_fail["ok"], False)
            self.assertEqual(strict_fail.get("status"), 422)
            self.assertEqual(strict_fail.get("code"), "raea_floor_failed")
            self.assertIn("floor.blotching", strict_fail["error"])
            self.assertIn("dark gradient banding", strict_fail["error"])
            self.assertEqual(strict_fail["floor_diagnostics"]["findings"][0]["source"], "floor.blotching")

        # 3. Non-floor error in check.json fails even when run_check=False and MP4 exists, with diagnostics attached
        def mixed_error_fail(argv, **kwargs):
            out_path = Path(argv[argv.index("-o") + 1])
            out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42MIXED_ERR_MP4")
            out_path.with_suffix(".check.json").write_text(
                json.dumps(
                    {
                        "object": "goal.check.file",
                        "v": 2,
                        "at": "render",
                        "passed": False,
                        "findings": [
                            {
                                "id": "render.missing-asset#1",
                                "source": "render.missing-asset",
                                "severity": "error",
                                "what": "missing video clip",
                            },
                            {
                                "id": "floor.blotching#2",
                                "source": "floor.blotching",
                                "severity": "warn",
                                "what": "slight banding",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="render error")

        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=mixed_error_fail),
        ):
            mixed = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "raea", "run_check": False},
            )
            self.assertIs(mixed["ok"], False)
            self.assertEqual(mixed.get("status"), 502)
            self.assertEqual(mixed.get("code"), "render_failed")
            self.assertIn("missing video clip", mixed["error"])
            self.assertIn("floor_diagnostics", mixed)

        # 4. Floor JSON failure WITHOUT a written MP4 fails with clear floor diagnostics
        def no_mp4_floor_fail(argv, **kwargs):
            out_path = Path(argv[argv.index("-o") + 1])
            out_path.with_suffix(".floor.json").write_text(
                json.dumps(
                    {
                        "raea": "0.2.0",
                        "findings": [
                            {"id": "frozen#1", "source": "frozen", "severity": "error", "what": "nothing changes for 10.0 s"}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="floor check failed")

        with (
            patch.object(self.main_mod.shutil, "which", return_value=None),
            patch.object(self.backends_mod.subprocess, "run", side_effect=no_mp4_floor_fail),
        ):
            no_mp4 = self._invoke(
                "render_execute",
                {"composition_id": cid, "backend": "raea", "run_check": False},
            )
            self.assertIs(no_mp4["ok"], False)
            self.assertEqual(no_mp4.get("code"), "raea_floor_failed")
            self.assertIn("floor.frozen", no_mp4["error"])
            self.assertEqual(no_mp4["floor_diagnostics"]["findings"][0]["source"], "floor.frozen")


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
            # Updating duration in seconds updates duration_frames instead of keeping stale value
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


class TestAuditFixesV033(unittest.TestCase):
    """Regression tests for v0.3.3 security, contract, and storage fixes (RMS-01..07, RMS-14)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.main_mod = _load_main_module()
        cls.backends_mod = cls.main_mod._backends

    def _build_tar_gz(self, entries: list[tuple[str, str, bytes | str]]) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            for kind, name, payload in entries:
                info = tarfile.TarInfo(name=name)
                if kind == "file":
                    raw = payload if isinstance(payload, bytes) else payload.encode("utf-8")
                    info.type = tarfile.REGTYPE
                    info.size = len(raw)
                    tf.addfile(info, io.BytesIO(raw))
                elif kind == "dir":
                    info.type = tarfile.DIRTYPE
                    tf.addfile(info)
                elif kind == "symlink":
                    info.type = tarfile.SYMTYPE
                    info.linkname = str(payload)
                    tf.addfile(info)
        return buf.getvalue()

    def test_rms01_chained_symlink_tar_slip_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rms01_tar_") as td:
            probe_target = Path(td) / "probe_t"
            probe_target.write_text("ok", encoding="utf-8")
            probe_link = Path(td) / "probe_l"
            try:
                os.symlink(probe_target, probe_link)
                probe_link.unlink(missing_ok=True)
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314:
                    self.skipTest("Unprivileged Windows lacks symlink privilege (WinError 1314)")
                raise
            dest1 = Path(td) / "out1"
            # Attack 1: parent symlink chain a/b/c -> ../.. + a/b/c/escape -> ../../etc/passwd
            evil1 = self._build_tar_gz([
                ("symlink", "a/b/c", "../.."),
                ("symlink", "a/b/c/escape", "../../etc/passwd"),
            ])
            with self.assertRaises(self.backends_mod.Problem) as ctx1:
                self.backends_mod.safe_extract_tar_gz(evil1, dest1, allow_internal_symlinks=True)
            self.assertEqual(ctx1.exception.details.get("code"), "unsafe_archive_entry")
            self.assertFalse((dest1 / "escape").is_symlink())

            # Attack 2: target traversal through sibling symlink without symlink parent
            dest2 = Path(td) / "out2"
            evil2 = self._build_tar_gz([
                ("symlink", "a/b/c", "../.."),
                ("symlink", "a/b/x", "c/../../etc/passwd"),
            ])
            with self.assertRaises(self.backends_mod.Problem) as ctx2:
                self.backends_mod.safe_extract_tar_gz(evil2, dest2, allow_internal_symlinks=True)
            self.assertEqual(ctx2.exception.details.get("code"), "unsafe_archive_entry")
            self.assertFalse((dest2 / "a" / "b" / "x").is_symlink())

            # Attack 3: reverse order directory collision
            dest3 = Path(td) / "out3"
            evil3 = self._build_tar_gz([
                ("symlink", "a/b/c/leaf", ".."),
                ("symlink", "a/b/c", "../.."),
            ])
            with self.assertRaises(self.backends_mod.Problem) as ctx3:
                self.backends_mod.safe_extract_tar_gz(evil3, dest3, allow_internal_symlinks=True)
            self.assertEqual(ctx3.exception.details.get("code"), "unsafe_archive_entry")

            # Valid internal symlink (e.g. shared library soname) still succeeds
            dest4 = Path(td) / "out4"
            good = self._build_tar_gz([
                ("file", "lib/libfoo.so.1.0", b"ELF"),
                ("symlink", "lib/libfoo.so.1", "libfoo.so.1.0"),
                ("symlink", "lib/libfoo.so", "libfoo.so.1"),
            ])
            extracted = self.backends_mod.safe_extract_tar_gz(good, dest4, allow_internal_symlinks=True)
            self.assertEqual(len(extracted), 1)
            self.assertTrue((dest4 / "lib" / "libfoo.so").is_symlink())
            self.assertEqual((dest4 / "lib" / "libfoo.so").resolve(), (dest4 / "lib" / "libfoo.so.1.0").resolve())

    def test_rms02_network_permission_declared(self) -> None:
        manifest = _load_manifest()
        self.assertIn("network", manifest["permissions"])
        install_tool = next(t for t in manifest["tools"] if t["name"] == "backend_install")
        self.assertIn("network", install_tool["permissions"])

    def test_rms03_04_05_ui_payloads_brand_kit_beats_and_output_contract(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rms03_ui_") as td:
            root = Path(td)
            data_dir = root / "data"
            ws_dir = root / "workspace"
            repo_dir = ws_dir / "demo_repo"
            repo_dir.mkdir(parents=True, exist_ok=True)
            (repo_dir / "README.md").write_text("# Demo App\n## Fast\n", encoding="utf-8")
            # Malformed rocko-app.json should not crash brag_from_repo (RMS-10)
            (repo_dir / "rocko-app.json").write_text("{truncated json", encoding="utf-8")
            ctx = {
                "state_root": str(root),
                "data_dir": str(data_dir),
                "workspace_root": str(ws_dir),
                "allowed_roots": [str(root), str(data_dir), str(ws_dir)],
                "read_only": False,
            }
            # Missing brand_kit returns clean 400 (not KeyError)
            bad_bk = self.main_mod.invoke("brand_kit_save", {"name": "Oops"}, ctx)
            self.assertIs(bad_bk["ok"], False)
            self.assertEqual(bad_bk["status"], 400)
            self.assertIsInstance(bad_bk["error"], str)

            # UI-aligned composition_create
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

            # UI-aligned brand_kit_save
            bks = self.main_mod.invoke("brand_kit_save", {
                "name": "Rocko Neon",
                "brand_kit": bk_payload,
                "composition_id": cid,
                "expected_revision": cr["revision"],
            }, ctx)
            self.assertTrue(bks["ok"], bks)

            # UI-aligned beat_sync_attach with timestamps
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

            # UI-aligned brag_from_repo
            brag = self.main_mod.invoke("brag_from_repo", {
                "repo_path": str(repo_dir),
                "name": "Repo Launch Reel",
                "aspect_ratio": "16:9",
                "fps": 60,
                "duration_seconds": 36,
            }, ctx)
            self.assertTrue(brag["ok"], brag)

            # UI-aligned render_plan (no fps field, planned_output is dict)
            rp = self.main_mod.invoke("render_plan", {
                "composition_id": cid,
                "output_dir": "exports",
                "backend": "raea",
            }, ctx)
            self.assertTrue(rp["ok"], rp)
            self.assertIsInstance(rp["plan"]["planned_output"], dict)

            # SQLite WAL + busy_timeout check
            db_path = data_dir / "motion_studio.sqlite3"
            with self.main_mod.database(db_path, False) as db:
                jm = db.execute("PRAGMA journal_mode").fetchone()[0]
                bt = db.execute("PRAGMA busy_timeout").fetchone()[0]
            self.assertEqual(str(jm).lower(), "wal")
            self.assertEqual(bt, 30000)

    def test_rms06_contained_relative_path_independent_of_cwd(self) -> None:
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

    def test_rms07_git_venv_scopes_pip_cache_and_tmp_off_c(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rms07_pip_") as td:
            root = Path(td)
            data_dir = root / "apps" / "rocko-motion-studio" / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            fake_git = root / "fake_git"
            fake_git.write_text("#!/bin/sh\n", encoding="utf-8")
            pip_calls: list[tuple[list[str], dict[str, str] | None]] = []

            def fake_run(argv, **kwargs):
                if argv[0] == str(fake_git) and "clone" in argv:
                    dest = Path(argv[-1])
                    dest.mkdir(parents=True, exist_ok=True)
                    (dest / "pyproject.toml").write_text("[project]\nname='ashen-core'\n", encoding="utf-8")
                    (dest / "LICENSE").write_text("Apache-2.0\n", encoding="utf-8")
                    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
                if "-m" in argv and "venv" in argv:
                    vdir = Path(argv[-1])
                    (vdir / "bin").mkdir(parents=True, exist_ok=True)
                    py = vdir / "bin" / "python"
                    py.write_text("#!/bin/sh\n", encoding="utf-8")
                    os.chmod(py, 0o755)
                    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
                if "-m" in argv and "pip" in argv:
                    pip_calls.append((list(argv), kwargs.get("env")))
                    return subprocess.CompletedProcess(argv, 0, stdout="ok\n", stderr="")
                if "-c" in argv:
                    return subprocess.CompletedProcess(argv, 0, stdout='{"ashen_module":"ashen_core"}\n', stderr="")
                raise AssertionError(f"Unexpected cmd: {argv}")

            with (
                patch.object(self.main_mod.shutil, "which", side_effect=lambda k: str(fake_git) if k == "git" else None),
                patch.object(self.backends_mod.subprocess, "run", side_effect=fake_run),
            ):
                res = self.backends_mod.install_backend("ashen_core", accept_license=True, data_dir=data_dir)
            self.assertTrue(res["installed"])
            # RMS-05: git_venv backend omits None release_tag and sha256
            self.assertNotIn("release_tag", res)
            self.assertNotIn("sha256", res)
            self.assertEqual(len(pip_calls), 1)
            pip_argv, pip_env = pip_calls[0]
            self.assertIn("--no-cache-dir", pip_argv)
            self.assertIsInstance(pip_env, dict)
            expected_prefix = str(data_dir / "_tmp")
            for var in ("TMPDIR", "TEMP", "TMP", "PIP_CACHE_DIR", "XDG_CACHE_HOME"):
                self.assertTrue(
                    pip_env[var].startswith(expected_prefix),
                    f"{var}={pip_env[var]!r} not under {expected_prefix!r}",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)

