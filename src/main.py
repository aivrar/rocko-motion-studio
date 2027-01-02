"""Local motion composition tools. All timeline boundaries use integer frames."""
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

try:
    from . import backends as _backends
except ImportError:
    _SRC_DIR = str(Path(__file__).resolve().parent)
    if _SRC_DIR not in sys.path:
        sys.path.insert(0, _SRC_DIR)
    import backends as _backends

APP = Path(__file__).resolve().parents[1]
APP_VERSION = _backends.APP_VERSION
Problem = _backends.Problem
RECIPES = [
    "Product Launch / Brag",
    "Kinetic Typography",
    "Feature Spotlight",
    "Isometric System Diagram",
    "Math/Graph Explainer",
    "Lower-Third / Bumper",
    "3D Cinematic Shot (Rocko 3D)",
]
NATIVE = _backends.NATIVE_ENGINE_SUMMARY
LEGACY_ALIASES = _backends.LEGACY_BACKEND_ALIASES
READ = {"composition_list", "composition_get", "preflight", "runtime_status", "pacing_audit"}
EXPORT = {"export_html_motion", "render_plan", "vme_handoff"}
EDIT = {"composition_create", "brag_from_repo", "brand_kit_save", "shot_edit", "beat_sync_attach"}
RUNTIME_ADMIN = {"backend_install", "backend_remove"}
RENDER_EXEC = {"render_execute"}
MUTATING_TOOLS = EDIT | EXPORT | RUNTIME_ADMIN | RENDER_EXEC
ALL_TOOLS = READ | MUTATING_TOOLS


def encoded(obj):
    return json.dumps(obj, allow_nan=False, sort_keys=True).encode()


RESPONSE_LIMIT = 35000


def check_size(result):
    if len(encoded(result)) >= RESPONSE_LIMIT:
        raise Problem("Composition exceeds the response budget", 413)
    return result


def _is_c_drive_path(raw, parts=()):
    return _backends._is_windows_c_drive(raw, parts)


def safe(path):
    if isinstance(path, bool) or not isinstance(path, (str, os.PathLike)):
        raise Problem("Unsafe path", 400)
    raw = os.fspath(path)
    if not isinstance(raw, str) or not raw.strip() or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise Problem("Unsafe path", 400)
    raw_p = Path(raw)
    if _is_c_drive_path(raw, raw_p.parts):
        raise Problem("C: drive paths are restricted", 400)
    if raw.startswith("//") or (os.name == "nt" and raw.startswith("\\\\")):
        raise Problem("Unsafe path", 400)
    resolved = _backends.validate_safe_path(raw)
    if _is_c_drive_path(str(resolved), resolved.parts):
        raise Problem("C: drive paths are restricted", 400)
    real_resolved = Path(os.path.realpath(str(resolved)))
    if os.name == "nt":
        if os.path.normcase(str(real_resolved)) != os.path.normcase(str(resolved)):
            raise Problem("Symbolic links are restricted", 400)
    elif real_resolved != resolved:
        raise Problem("Symbolic links are restricted", 400)
    return resolved


def _resolve_host_db(ctx):
    raw_db = ctx.get("db_path")
    if raw_db is None or raw_db == "":
        return None
    return safe(raw_db)


def locations(ctx):
    host_db = _resolve_host_db(ctx)
    base_raw = (
        ctx.get("state_root")
        or os.getenv("ROCKO_APP_STATE_ROOT")
        or (host_db.parent.parent if host_db is not None else APP)
    )
    base = safe(base_raw)
    data_raw = (
        ctx.get("data_dir")
        or ctx.get("app_data_dir")
        or ctx.get("storage_dir")
        or (host_db.parent if host_db is not None else None)
        or os.getenv("ROCKO_APP_DATA_DIR")
        or (base / "data")
    )
    data = safe(data_raw)
    shared_override = os.environ.get("ROCKO_SHARED_RUNTIMES_DIR")
    if shared_override is not None and shared_override.strip() != "":
        raw_shared = shared_override.strip()
        if _is_c_drive_path(raw_shared, Path(raw_shared).parts):
            raise Problem("C: drive paths are restricted", 400)
        if not Path(raw_shared).is_absolute():
            raise Problem("ROCKO_SHARED_RUNTIMES_DIR must be an absolute safe path", 400)
        safe(raw_shared)
    roots = [base, data]
    for key in ("workspace_root", "workspace_dir"):
        val = ctx.get(key)
        if val:
            root = safe(val)
            if root not in roots:
                roots.append(root)
    extra_roots = ctx.get("allowed_roots")
    if isinstance(extra_roots, (list, tuple)):
        for entry in extra_roots:
            if entry:
                root = safe(entry)
                if root not in roots:
                    roots.append(root)
    derived_workspaces = []
    ar_state_root = os.getenv("AR_STATE_ROOT")
    if ar_state_root and ar_state_root.strip():
        derived_workspaces.append(Path(ar_state_root.strip()) / "workspaces")
    if len(data.parents) >= 3:
        derived_workspaces.append(data.parent.parent.parent / "workspaces")
    for candidate in derived_workspaces:
        try:
            if candidate.is_dir() and not candidate.is_symlink():
                ws_root = safe(candidate)
                if ws_root not in roots:
                    roots.append(ws_root)
        except (Problem, OSError):
            pass
    return safe(data / "motion_studio.sqlite3"), roots


def _bump_host_state(host_db, motion_db_path, tool_name):
    if host_db is None or host_db == motion_db_path or not host_db.is_file() or host_db.is_symlink():
        return
    hdb = sqlite3.connect(host_db.as_uri() + "?mode=rw", uri=True, timeout=30.0)
    try:
        hdb.execute("PRAGMA busy_timeout=30000")
        has_tbl = hdb.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_state'"
        ).fetchone()
        if not has_tbl:
            return
        cols = {row[1] for row in hdb.execute("PRAGMA table_info(app_state)").fetchall()}
        now_ns = time.time_ns()
        hdb.execute("BEGIN IMMEDIATE")
        row = hdb.execute("SELECT state_json FROM app_state WHERE id=1").fetchone()
        if row is None:
            st = {"motion": {"last": tool_name, "at_ns": now_ns}}
            if "last_tool" in cols:
                hdb.execute(
                    "INSERT INTO app_state(id, state_json, state_revision, updated_at_ns, last_tool) "
                    "VALUES (1, ?, 1, ?, ?)",
                    (json.dumps(st), now_ns, tool_name),
                )
            else:
                hdb.execute(
                    "INSERT INTO app_state(id, state_json, state_revision, updated_at_ns) "
                    "VALUES (1, ?, 1, ?)",
                    (json.dumps(st), now_ns),
                )
        else:
            try:
                st = json.loads(row[0] or "{}")
            except (ValueError, TypeError):
                st = {}
            if not isinstance(st, dict):
                st = {}
            st["motion"] = {"last": tool_name, "at_ns": now_ns}
            if "last_tool" in cols:
                hdb.execute(
                    "UPDATE app_state SET state_json=?, state_revision=state_revision+1, "
                    "updated_at_ns=?, last_tool=? WHERE id=1",
                    (json.dumps(st), now_ns, tool_name),
                )
            else:
                hdb.execute(
                    "UPDATE app_state SET state_json=?, state_revision=state_revision+1, "
                    "updated_at_ns=? WHERE id=1",
                    (json.dumps(st), now_ns),
                )
        hdb.commit()
    except sqlite3.Error:
        if hdb.in_transaction:
            hdb.rollback()
    finally:
        hdb.close()


def contained(value, roots, base):
    if isinstance(value, bool) or not isinstance(value, (str, os.PathLike)):
        raise Problem("Unsafe path", 400)
    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw.strip() or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise Problem("Unsafe path", 400)
    raw_p = Path(raw)
    if _is_c_drive_path(raw, raw_p.parts):
        raise Problem("C: drive paths are restricted", 400)
    if os.name == "nt":
        if raw.startswith("//") or raw.startswith("\\\\") or "\x00" in raw:
            raise Problem("Unsafe path", 400)
        colon_idx = raw.find(":")
        if colon_idx != -1 and (
            colon_idx != 1
            or not raw[0].isascii()
            or not raw[0].isalpha()
            or raw[0].lower() == "c"
            or ":" in raw[2:]
            or len(raw) < 3
            or raw[2] not in ("\\", "/")
        ):
            raise Problem("Unsafe path", 400)
        if any(seg == ".." for seg in re.split(r"[/\\]", raw)):
            raise Problem("Path traversal is restricted", 400)
    else:
        if raw.startswith("//") or any(c in raw for c in ("\\", ":", "\x00")):
            raise Problem("Unsafe path", 400)
        if any(seg == ".." for seg in raw.split("/")):
            raise Problem("Path traversal is restricted", 400)
    if any(x.startswith(".") or x.lower() in {"credentials", "secrets"} for x in raw_p.parts):
        raise Problem("Restricted path", 400)
    candidate = raw_p if raw_p.is_absolute() else (Path(base) / raw_p)
    p = safe(candidate)
    if not any(p.is_relative_to(root) for root in roots):
        raise Problem("Path outside permitted roots", 403)
    return p


@contextmanager
def database(path, write):
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(
        path.as_uri() + ("?mode=rwc" if write else "?mode=ro"),
        uri=True,
        timeout=30.0,
    )
    try:
        db.execute("PRAGMA busy_timeout=30000")
        if write:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS compositions(id TEXT PRIMARY KEY, body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS brands(name TEXT PRIMARY KEY, body TEXT NOT NULL)")
        yield db
        if write:
            db.commit()
    except Exception:
        if write and db.in_transaction:
            db.rollback()
        raise
    finally:
        db.close()


def engines(data_dir=None):
    if data_dir is not None:
        render_map, _ = _backends.discover_all_engines(data_dir)
        return render_map
    result = {}
    for key in ("ffmpeg", "playwright", "hyperframes", "openmotion", "manimgx", "effectcraft"):
        found, _, _ = _backends.safe_which(key)
        result[key] = found
    for key in NATIVE:
        result[key] = True
    return result


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise Problem(f"Expected number between {low} and {high}")
    return value


def label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 240:
        raise Problem("Expected nonempty text up to 240 characters")
    return value


def brand(value, roots):
    if not isinstance(value, dict):
        raise Problem("Expected brand_kit object")
    kit = dict(value)
    if "logo_path" in kit and kit["logo_path"] != "":
        kit["logo_path"] = str(contained(kit["logo_path"], roots, roots[0]))
    return kit


def create(a, roots):
    aspect = a.get("aspect_ratio", "16:9")
    sizes = {"16:9": [1920, 1080], "9:16": [1080, 1920], "1:1": [1080, 1080]}
    size = a.get("resolution", sizes.get(aspect))
    if isinstance(size, dict):
        size = [size.get("width"), size.get("height")]
    if isinstance(size, str):
        size = [int(i) for i in size.lower().split("x")]
    if aspect not in sizes or not isinstance(size, list) or len(size) != 2:
        raise Problem("Invalid aspect ratio or resolution")
    w, h = a.get("width", size[0]), a.get("height", size[1])
    if any(type(i) is not int or not 1 <= i <= 8192 for i in (w, h)):
        raise Problem("Invalid pixel dimensions")
    fps = a.get("fps", 60)
    if type(fps) is not int or fps not in (30, 60):
        raise Problem("FPS must be 30 or 60")
    duration = number(a.get("duration_seconds", a.get("duration", 30)), 1 / fps, 3600)
    cid = a.get("composition_id", uuid.uuid4().hex)
    if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid):
        raise Problem("Invalid composition_id")
    return dict(
        composition_id=cid,
        name=label(a.get("name", "Untitled composition")),
        revision=1,
        fps=fps,
        width=w,
        height=h,
        resolution=[w, h],
        aspect_ratio=aspect,
        duration_seconds=round(duration * fps) / fps,
        duration_frames=round(duration * fps),
        brand_kit=brand(a.get("brand_kit", {}), roots),
        shots=[],
        beat_cues=[],
    )


def scan(a, roots):
    if "repo_path" not in a:
        raise Problem("repo_path is required", 400)
    repo = contained(a["repo_path"], roots, roots[0])
    if not repo.is_dir():
        raise Problem("Repository directory missing", 404)
    title, headings, images = repo.name, [], []
    for name in ("rocko-app.json", "README.md"):
        p = safe(repo / name)
        if p.is_file():
            with p.open("rb") as stream:
                excerpt = stream.read(65536).decode("utf-8", "replace")
            if name.endswith(".json"):
                try:
                    parsed = json.loads(excerpt)
                except (ValueError, TypeError):
                    parsed = None
                if isinstance(parsed, dict) and isinstance(parsed.get("name"), str) and parsed["name"].strip():
                    title = parsed["name"]
            else:
                headings = [
                    line.strip("# ")[:160]
                    for line in excerpt.splitlines()
                    if line.startswith("#")
                ][:4]
    for folder in (repo, safe(repo / "screenshots")):
        if folder.is_dir():
            for p in sorted(folder.iterdir()):
                if (
                    not p.name.startswith(".")
                    and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                    and not p.is_symlink()
                    and p.is_file()
                ):
                    images.append(str(contained(p, roots, roots[0])))
                    if len(images) == 6:
                        break
            if len(images) == 6:
                break
    c = create(
        {
            **a,
            "name": a.get("name", title),
            "duration_seconds": number(a.get("duration_seconds", a.get("duration", 45)), 30, 60),
        },
        roots,
    )
    captions = [title, *(headings or ["Features", "In action"]), "Get started"]
    for i, caption in enumerate(captions):
        start = i * c["duration_frames"] // len(captions)
        end = (i + 1) * c["duration_frames"] // len(captions)
        c["shots"].append(
            dict(
                shot_id=f"shot-{i + 1}",
                title=caption,
                start_frame=start,
                duration_frames=end - start,
                layers=[dict(type="text", text=caption)],
            )
        )
    c["screenshots"] = images
    return c


def _sync_shot_time_fields(shot, fps):
    if "start_seconds" in shot:
        shot["start_seconds"] = shot["start_frame"] / fps
    if "duration" in shot:
        shot["duration"] = shot["duration_frames"] / fps
    if "duration_seconds" in shot:
        shot["duration_seconds"] = shot["duration_frames"] / fps


def edit_shot(c, a):
    shots = c["shots"]
    op = a.get("operation", a.get("action", "add"))
    patch = a.get("shot", {})
    if not isinstance(patch, dict):
        raise Problem("Expected shot object")
    sid = label(a.get("shot_id") or patch.get("shot_id") or patch.get("id") or uuid.uuid4().hex)
    old = next((s for s in shots if s["shot_id"] == sid), None)
    if op == "reorder":
        order = a.get("order")
        if order is None and old is not None:
            at = a.get("index")
            if type(at) is not int or not 0 <= at < len(shots):
                raise Problem("Invalid shot index")
            shots.remove(old)
            shots.insert(at, old)
        elif isinstance(order, list) and sorted(order) == sorted(s["shot_id"] for s in shots):
            by_id = {s["shot_id"]: s for s in shots}
            shots[:] = [by_id[k] for k in order]
        else:
            raise Problem("Order must include each shot once")
        cursor = 0
        for shot in shots:
            shot["start_frame"] = cursor
            _sync_shot_time_fields(shot, c["fps"])
            cursor += shot["duration_frames"]
        if cursor > c["duration_frames"]:
            raise Problem("Reordered shots exceed timeline")
        return
    if op == "add" and old:
        raise Problem("Duplicate shot", 409)
    if op in ("delete", "update") and old is None:
        raise Problem("Unknown shot", 404)
    if op == "delete":
        shots.remove(old)
        return
    if op not in ("add", "update"):
        raise Problem("Unknown shot operation")
    shot = {**(old or {}), **patch, "shot_id": sid}
    if "duration_frames" in patch:
        duration = patch["duration_frames"]
    elif "duration_seconds" in patch:
        duration = round(number(patch["duration_seconds"], 0, 3600) * c["fps"])
    elif "duration" in patch:
        duration = round(number(patch["duration"], 0, 3600) * c["fps"])
    elif old is not None and "duration_frames" in old:
        duration = old["duration_frames"]
    else:
        duration = round(number(min(3, c["duration_seconds"]), 0, 3600) * c["fps"])
    if "start_frame" in patch:
        start = patch["start_frame"]
    elif "start_seconds" in patch:
        start = round(number(patch["start_seconds"], 0, 3600) * c["fps"])
    elif old is not None and "start_frame" in old:
        start = old["start_frame"]
    else:
        tail = max((s["start_frame"] + s["duration_frames"] for s in shots), default=0)
        if type(duration) is int and duration >= 1:
            start = max(0, min(tail, c["duration_frames"] - duration))
        else:
            start = max(0, min(tail, c["duration_frames"]))
    if (
        type(start) is not int
        or type(duration) is not int
        or start < 0
        or duration < 1
        or start + duration > c["duration_frames"]
    ):
        raise Problem("Shot exceeds composition bounds")
    shot.update(start_frame=start, duration_frames=duration)
    _sync_shot_time_fields(shot, c["fps"])
    if "nodes" in shot and isinstance(shot["nodes"], list):
        shot["nodes"] = [({"label": x} if isinstance(x, str) else x) for x in shot["nodes"]]
    for field in ("layers", "keyframes", "nodes"):
        if not isinstance(shot.get(field, []), list) or not all(isinstance(x, dict) for x in shot.get(field, [])):
            raise Problem(f"Invalid {field}")
    if old is None:
        shots.append(shot)
    else:
        shots[shots.index(old)] = shot


def attach(c, a):
    times = a.get("timestamps", a.get("beat_grid"))
    bpm = number(a.get("bpm", 120), 1, 600)
    if times is None:
        count = math.ceil(c["duration_seconds"] * bpm / 60)
        if count > 1200:
            raise Problem("Beat grid exceeds capacity", 413)
        times = [i * 60 / bpm for i in range(count)]
    if not isinstance(times, list):
        raise Problem("Expected timestamp array")
    if "snap_cuts" in a and type(a["snap_cuts"]) is not bool:
        raise Problem("snap_cuts must be a boolean", 400)
    frames = sorted({round(number(t, 0, c["duration_seconds"]) * c["fps"]) for t in times})
    if a.get("snap_cuts") and frames:
        from bisect import bisect_left

        ordered = [s for _, s in sorted(enumerate(c["shots"]), key=lambda item: (item[1]["start_frame"], item[0]))]
        prev = None
        for shot in ordered:
            start = shot["start_frame"]
            end = start + shot["duration_frames"]
            pos = bisect_left(frames, start)
            nearby = frames[max(0, pos - 1) : pos + 1]
            snapped = min(nearby, key=lambda f: (abs(f - start), f))
            if prev is not None and snapped <= prev["start_frame"]:
                valid_nearby = [f for f in nearby if prev["start_frame"] < f < end]
                snapped = min(valid_nearby, key=lambda f: (abs(f - start), f)) if valid_nearby else start
            if snapped < end:
                if prev is not None:
                    prev_end = prev["start_frame"] + prev["duration_frames"]
                    if snapped < prev_end:
                        new_prev_dur = snapped - prev["start_frame"]
                        if new_prev_dur >= 1:
                            prev["duration_frames"] = new_prev_dur
                            _sync_shot_time_fields(prev, c["fps"])
                        else:
                            snapped = start
                if snapped < end:
                    shot.update(start_frame=snapped, duration_frames=end - snapped)
                    _sync_shot_time_fields(shot, c["fps"])
            prev = shot
    c["bpm"] = bpm
    c["beat_cues"] = [dict(frame=f, time_seconds=f / c["fps"]) for f in frames]


def preflight(c, roots, data_dir=None):
    issues = []

    def inspect(obj):
        if isinstance(obj, list):
            for item in obj:
                inspect(item)
        if isinstance(obj, dict):
            for k, v in obj.items():
                if (k.endswith("_path") or k == "src") and v not in (None, ""):
                    if not contained(v, roots, roots[0]).is_file():
                        issues.append(f"Missing asset: {str(v)[:200]}")
                else:
                    inspect(v)

    inspect(c)
    for s in c["shots"]:
        if (
            s["start_frame"] < 0
            or s["duration_frames"] < 1
            or s["start_frame"] + s["duration_frames"] > c["duration_frames"]
        ):
            issues.append("Shot outside timeline")
    return dict(ready=not issues, issues=issues[:40], render_backends=engines(data_dir))


_WORD_RE = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)*")
_HTML_TAG_RE = re.compile(r"<[^<>]+>")
_SRT_TIME_RE = re.compile(
    r"^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})(?:\s+X1:\d+\s+X2:\d+\s+Y1:\d+\s+Y2:\d+)?$"
)


def _srt_ts_to_seconds(h, m, s, ms):
    if int(m) >= 60 or int(s) >= 60:
        raise Problem("SRT cue has invalid timestamps", 400)
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def _count_words(text):
    cleaned = _HTML_TAG_RE.sub(" ", str(text or ""))
    return len(_WORD_RE.findall(cleaned))


def _parse_srt_cues(srt_text):
    if not isinstance(srt_text, str):
        raise Problem("srt_text must be a string", 400)
    if len(srt_text.encode("utf-8")) > 40_000:
        raise Problem("srt_text exceeds 40000 bytes", 413)
    raw = srt_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return []
    blocks = re.split(r"\n(?:[ \t]*\n)+", raw)
    cues = []
    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        time_idx = -1
        match = None
        for idx, line in enumerate(lines[:2]):
            m = _SRT_TIME_RE.match(line)
            if m:
                time_idx = idx
                match = m
                break
        if match is None or (time_idx and not lines[0].isdigit()) or any(
            "-->" in line for line in lines[time_idx + 1:]
        ):
            raise Problem("Malformed SRT timing block", 400)
        start_s = _srt_ts_to_seconds(*match.groups()[:4])
        end_s = _srt_ts_to_seconds(*match.groups()[4:])
        if end_s <= start_s or end_s > 3600.0:
            raise Problem("SRT cue has invalid timestamps", 400)
        cue_text = " ".join(lines[time_idx + 1 :]).strip()
        cues.append({
            "index": len(cues) + 1,
            "start_seconds": round(start_s, 3),
            "end_seconds": round(end_s, 3),
            "text": cue_text,
            "shot_id": None,
        })
        if len(cues) > 500:
            raise Problem("SRT exceeds 500 cue limit", 400)
    return cues


def _normalize_srt_cues(raw_cues):
    if not isinstance(raw_cues, list):
        raise Problem("srt_cues must be an array", 400)
    if len(raw_cues) > 500:
        raise Problem("srt_cues exceeds 500 cue limit", 400)
    cues = []
    for idx, entry in enumerate(raw_cues, 1):
        if not isinstance(entry, dict):
            raise Problem("Each srt_cues item must be an object", 400)
        start_s = float(number(entry.get("start_seconds"), 0, 3600))
        end_s = float(number(entry.get("end_seconds"), 0, 3600))
        if round(end_s, 3) <= round(start_s, 3):
            raise Problem("SRT cue end_seconds must exceed start_seconds", 400)
        text = entry.get("text")
        if not isinstance(text, str):
            raise Problem("SRT cue text must be a string", 400)
        shot_id = entry.get("shot_id")
        if shot_id is not None and not isinstance(shot_id, str):
            raise Problem("SRT cue shot_id must be a string", 400)
        cues.append({
            "index": idx,
            "start_seconds": round(start_s, 3),
            "end_seconds": round(end_s, 3),
            "text": text.strip(),
            "shot_id": shot_id,
        })
    cues.sort(key=lambda item: (item["start_seconds"], item["end_seconds"]))
    return cues


def _shot_visual_change_span(shot, duration_s, fps):
    camera = shot.get("camera")
    has_camera_motion = False
    if isinstance(camera, dict):
        zf = camera.get("zoom_from", 1.0)
        zt = camera.get("zoom_to", 1.0)
        px = camera.get("pan_x", 0.0)
        py = camera.get("pan_y", 0.0)
        if (
            (isinstance(zf, (int, float)) and isinstance(zt, (int, float)) and abs(zt - zf) >= 0.04)
            or (isinstance(px, (int, float)) and abs(px) >= 2)
            or (isinstance(py, (int, float)) and abs(py) >= 2)
        ):
            has_camera_motion = True

    if has_camera_motion:
        return True, 0.0

    # Interpolation changes the picture throughout each nonconstant segment.
    tracks = {}
    for kf in shot.get("keyframes", []):
        if not isinstance(kf, dict) or type(kf.get("value")) not in (int, float):
            continue
        prop = kf.get("property")
        if prop not in ("cameraZoom", "zoom", "titleY", "opacity", "rotation", "accentSweep", "x", "y"):
            continue
        pct = kf.get("time_pct", kf.get("t", 0))
        if type(kf.get("frame")) in (int, float):
            t = kf["frame"] / fps
        elif type(pct) in (int, float):
            t = duration_s * min(100, max(0, pct)) / 100
        else:
            continue
        if 0 <= t <= duration_s:
            tracks.setdefault(prop, {})[t] = kf["value"]

    intervals = []
    for track in tracks.values():
        times = sorted(track)
        intervals.extend((a, b) for a, b in zip(times, times[1:]) if track[a] != track[b])
    cursor = longest = 0.0
    for start, end in sorted(intervals):
        longest = max(longest, start - cursor)
        cursor = max(cursor, end)
    return bool(intervals), round(max(longest, duration_s - cursor), 2)


def _shot_text_from_doc(shot):
    if isinstance(shot.get("narration"), str):
        return shot["narration"].strip(), "narration"
    if isinstance(shot.get("caption"), str) and shot["caption"].strip():
        return shot["caption"].strip(), "narration"
    layer_parts = []
    for layer in shot.get("layers", []):
        if isinstance(layer, dict) and isinstance(layer.get("text"), str) and layer["text"].strip():
            layer_parts.append(layer["text"].strip())
    if layer_parts:
        return " ".join(layer_parts), "layers"
    copy_parts = [
        shot[k].strip()
        for k in ("headline", "subtitle")
        if isinstance(shot.get(k), str) and shot[k].strip()
    ]
    if copy_parts:
        return " ".join(copy_parts), "copy"
    if isinstance(shot.get("title"), str) and shot["title"].strip():
        return shot["title"].strip(), "copy"
    return "", "none"


def pacing_audit(c, a):
    fps = c["fps"]
    max_wpm = float(number(a.get("max_wpm", 185.0), 60, 400))
    target_wpm = float(number(a.get("target_wpm", 150.0), 60, 300))
    max_static_hold = float(number(a.get("max_static_hold_seconds", 7.0), 1.0, 60.0))
    max_sync_drift = float(number(a.get("max_sync_drift_seconds", 0.35), 0.05, 10.0))
    default_trans = float(number(a.get("default_transition_seconds", 0.0), 0.0, 10.0))

    cues = []
    if "srt_text" in a and a["srt_text"] is not None:
        cues.extend(_parse_srt_cues(a["srt_text"]))
    if "srt_cues" in a and a["srt_cues"] is not None:
        cues.extend(_normalize_srt_cues(a["srt_cues"]))
    cues.sort(key=lambda item: (item["start_seconds"], item["end_seconds"]))

    overrides = {}
    if "shot_narrations" in a and a["shot_narrations"] is not None:
        raw_ov = a["shot_narrations"]
        if not isinstance(raw_ov, list) or len(raw_ov) > 256:
            raise Problem("shot_narrations must be an array of at most 256 entries", 400)
        for item in raw_ov:
            if not isinstance(item, dict) or not isinstance(item.get("shot_id"), str) or not item["shot_id"].strip():
                raise Problem("Each shot_narrations entry requires shot_id", 400)
            ov = {}
            if "text" in item:
                if not isinstance(item["text"], str):
                    raise Problem("shot_narrations text must be a string", 400)
                ov["text"] = item["text"].strip()
            if "transition_seconds" in item:
                ov["transition_seconds"] = float(number(item["transition_seconds"], 0.0, 30.0))
            overrides[item["shot_id"]] = ov

    ordered_shots = [
        shot for _, shot in sorted(enumerate(c.get("shots", [])), key=lambda pair: (pair[1]["start_frame"], pair[0]))
    ]
    issues = []
    adjustments = []
    per_shot = []

    if not ordered_shots:
        issues.append({
            "code": "no_shots",
            "severity": "critical",
            "shot_id": "",
            "message": "Composition has no shots to audit.",
            "metric_value": 0.0,
            "threshold": 1.0,
            "suggestion": "Add at least one shot via shot_edit before running pacing_audit.",
        })
        return {
            "composition_id": c["composition_id"],
            "revision": c["revision"],
            "fps": fps,
            "score": 0,
            "grade": "F",
            "ready": False,
            "metrics": {
                "shot_count": 0,
                "total_words": 0,
                "overall_wpm": 0.0,
                "peak_wpm": 0.0,
                "rushed_shots": 0,
                "static_hold_shots": 0,
                "transition_overflows": 0,
                "sync_drift_issues": 0,
                "max_sync_drift_seconds": 0.0,
                "visual_duration_seconds": 0.0,
                "narration_duration_seconds": round(max((q["end_seconds"] for q in cues), default=0.0), 2),
                "srt_cue_count": len(cues),
                "critical_count": 1,
                "warning_count": 0,
            },
            "per_shot": [],
            "issues": issues,
            "adjustments": [],
            "thresholds": {
                "max_wpm": max_wpm,
                "target_wpm": target_wpm,
                "max_static_hold_seconds": max_static_hold,
                "max_sync_drift_seconds": max_sync_drift,
                "default_transition_seconds": default_trans,
            },
        }

    # Map SRT cues to shots by explicit shot_id or maximum temporal overlap
    shot_windows = []
    for shot in ordered_shots:
        if shot["duration_frames"] <= 0:
            raise Problem("Shot duration must be positive", 400)
        s_start = shot["start_frame"] / fps
        s_dur = shot["duration_frames"] / fps
        shot_windows.append((shot, s_start, s_start + s_dur, s_dur))

    cues_by_shot = {shot["shot_id"]: [] for shot in ordered_shots}
    straddle_flags = []
    for cue in cues:
        cs, ce = cue["start_seconds"], cue["end_seconds"]
        if cue.get("shot_id") and cue["shot_id"] in cues_by_shot:
            cues_by_shot[cue["shot_id"]].append(cue)
        else:
            best_sid = None
            best_overlap = 0.0
            for shot, ws, we, _ in shot_windows:
                overlap = max(0.0, min(ce, we) - max(cs, ws))
                if overlap > best_overlap:
                    best_overlap = overlap
                    best_sid = shot["shot_id"]
            if best_sid is not None and best_overlap > 0.0:
                cues_by_shot[best_sid].append(cue)

        # Detect audio cues bleeding across a visual cut boundary
        for idx in range(len(shot_windows) - 1):
            cut_t = shot_windows[idx][2]
            before = cut_t - cs
            after = ce - cut_t
            if before > max_sync_drift and after > max_sync_drift:
                drift_val = round(min(before, after), 2)
                straddle_flags.append((shot_windows[idx][0]["shot_id"], cut_t, drift_val, cue["index"]))

    beat_times = [
        float(b["time_seconds"])
        for b in c.get("beat_cues", [])
        if isinstance(b, dict) and isinstance(b.get("time_seconds"), (int, float))
    ]

    total_words = 0
    total_visual_s = 0.0
    peak_wpm = 0.0
    rushed_shots = 0
    static_hold_shots = 0
    transition_overflows = 0
    sync_drift_issues = 0
    max_drift_observed = 0.0
    prev_trans_s = 0.0

    for shot_idx, (shot, s_start, s_end, s_dur) in enumerate(shot_windows):
        sid = shot["shot_id"]
        title = str(shot.get("title") or sid)
        total_visual_s += s_dur
        flags = []
        shot_drift = 0.0

        ov = overrides.get(sid, {})
        shot_cues = cues_by_shot.get(sid, [])
        if "text" in ov:
            narration_text, text_source = ov["text"], "override"
        elif shot_cues:
            narration_text = " ".join(q["text"] for q in shot_cues if q["text"]).strip()
            text_source = "srt"
        else:
            narration_text, text_source = _shot_text_from_doc(shot)

        word_count = _count_words(narration_text)
        total_words += word_count
        wpm = round((word_count / s_dur) * 60.0, 1) if s_dur > 0 else 0.0
        peak_wpm = max(peak_wpm, wpm)

        # 1. Rushed narration check (> max_wpm)
        suggested_dur = s_dur
        adj_reasons = []
        adj_action = None
        if word_count > 0 and wpm > max_wpm:
            rushed_shots += 1
            flags.append("rushed_narration")
            sev = "critical" if wpm > max_wpm + 35.0 else "warning"
            ideal_dur = round(max(s_dur + 0.5, (word_count / target_wpm) * 60.0), 2)
            suggested_dur = max(suggested_dur, ideal_dur)
            adj_reasons.append(f"Narration is {wpm} WPM (>{max_wpm:.0f} WPM); extend to ~{ideal_dur:.2f}s for {target_wpm:.0f} WPM.")
            adj_action = "extend_shot"
            issues.append({
                "code": "rushed_narration",
                "severity": sev,
                "shot_id": sid,
                "message": f"Shot '{title}' narration runs at {wpm} WPM ({word_count} words in {s_dur:.2f}s), exceeding {max_wpm:.0f} WPM.",
                "metric_value": wpm,
                "threshold": max_wpm,
                "suggestion": f"Extend shot to {ideal_dur:.2f}s ({round(ideal_dur * fps)}f) or trim copy to <= {int(s_dur * target_wpm / 60)} words.",
            })
        # Report the fastest cue once per shot, even when the shot itself rushes.
        fastest = None
        for q in shot_cues:
            q_dur = q["end_seconds"] - q["start_seconds"]
            q_words = _count_words(q["text"])
            q_wpm = round(q_words * 60 / q_dur, 1)
            if fastest is None or q_wpm > fastest[0]:
                fastest = (q_wpm, q, q_words, q_dur)
        if fastest:
            peak_wpm = max(peak_wpm, fastest[0])
        if fastest and fastest[0] > max_wpm and wpm <= max_wpm:
            q_wpm, q, q_words, q_dur = fastest
            rushed_shots += 1
            flags.append("rushed_narration")
            sev = "critical" if q_wpm > max_wpm + 35.0 else "warning"
            ideal_q_dur = round((q_words / target_wpm) * 60.0, 2)
            extra = max(0.25, ideal_q_dur - q_dur)
            suggested_dur = max(suggested_dur, round(s_dur + extra, 2))
            adj_reasons.append(f"SRT cue #{q['index']} speaks at {q_wpm} WPM; add ~{extra:.2f}s breathing room.")
            adj_action = adj_action or "extend_shot"
            issues.append({
                "code": "rushed_narration",
                "severity": sev,
                "shot_id": sid,
                "message": f"SRT cue #{q['index']} in '{title}' runs at {q_wpm} WPM ({q_words} words in {q_dur:.2f}s).",
                "metric_value": q_wpm,
                "threshold": max_wpm,
                "suggestion": f"Slow cue #{q['index']} to ~{ideal_q_dur:.2f}s and extend '{title}' to {suggested_dur:.2f}s.",
            })

        # 2. Long static hold check (> max_static_hold_seconds without visual change)
        has_visual_change, static_span = _shot_visual_change_span(shot, s_dur, fps)
        if static_span > max_static_hold:
            static_hold_shots += 1
            flags.append("long_static_hold")
            sev = "critical" if static_span > max_static_hold * 2.0 else "warning"
            last_cue_end = max((q["end_seconds"] for q in shot_cues), default=s_start)
            floor = max(
                (word_count / target_wpm) * 60.0 if word_count else 0.0,
                max(0.0, last_cue_end - s_start),
            )
            trim_target = round(max(max_static_hold - 0.5, floor), 2)
            if (word_count == 0 or wpm <= target_wpm * 0.8) and trim_target < s_dur:
                if suggested_dur == s_dur:
                    suggested_dur = min(suggested_dur, trim_target)
                    adj_action = adj_action or "trim_or_animate"
            else:
                adj_action = adj_action or "add_visual_beat"
            mid_s = round(s_dur / 2.0, 2)
            adj_reasons.append(f"Static hold of {static_span:.2f}s (>{max_static_hold:.1f}s); add camera push/keyframe near {mid_s:.2f}s or split shot.")
            issues.append({
                "code": "long_static_hold",
                "severity": sev,
                "shot_id": sid,
                "message": f"Shot '{title}' holds visually static for {static_span:.2f}s (limit {max_static_hold:.1f}s).",
                "metric_value": static_span,
                "threshold": max_static_hold,
                "suggestion": f"Add a mid-shot keyframe or camera zoom around {mid_s:.2f}s, or trim/split the shot under {max_static_hold:.1f}s.",
            })

        # 3. Transition duration overflow (transition >= shot duration)
        if "transition_seconds" in ov:
            trans_s = ov["transition_seconds"]
        elif isinstance(shot.get("transition_seconds"), (int, float)) and not isinstance(shot.get("transition_seconds"), bool):
            trans_s = float(shot["transition_seconds"])
        elif isinstance(shot.get("transition_frames"), int) and not isinstance(shot.get("transition_frames"), bool):
            trans_s = shot["transition_frames"] / fps
        elif isinstance(shot.get("transition"), dict) and isinstance(shot["transition"].get("duration_seconds"), (int, float)):
            trans_s = float(shot["transition"]["duration_seconds"])
        else:
            trans_s = default_trans

        suggested_trans = None
        transition_load = prev_trans_s + trans_s
        if transition_load >= s_dur:
            transition_overflows += 1
            flags.append("transition_overflow")
            suggested_trans = round(min(0.5, s_dur * 0.25), 2)
            min_shot_for_trans = round(transition_load + 1.0, 2)
            suggested_dur = max(suggested_dur, min_shot_for_trans)
            adj_action = "cap_transition"
            adj_reasons.append(
                f"Transitions ({transition_load:.2f}s) overflow shot ({s_dur:.2f}s); cap both to {suggested_trans:.2f}s or extend shot to {min_shot_for_trans:.2f}s."
            )
            issues.append({
                "code": "transition_overflow",
                "severity": "critical",
                "shot_id": sid,
                "message": f"Shot '{title}' transition total ({transition_load:.2f}s) meets or exceeds shot duration ({s_dur:.2f}s).",
                "metric_value": round(transition_load, 2),
                "threshold": round(s_dur, 2),
                "suggestion": f"Cap each transition to <= {suggested_trans:.2f}s or extend shot duration to >= {min_shot_for_trans:.2f}s.",
            })
        prev_trans_s = trans_s

        # 4. Audio-to-visual sync drift (SRT cues & beat grid)
        if shot_cues:
            cue_start = min(q["start_seconds"] for q in shot_cues)
            cue_end = max(q["end_seconds"] for q in shot_cues)
            onset_drift = abs(cue_start - s_start)
            overhang_drift = max(0.0, cue_end - s_end)
            cue_drift = round(max(onset_drift, overhang_drift), 2)
            if cue_drift > max_sync_drift:
                shot_drift = max(shot_drift, cue_drift)
                max_drift_observed = max(max_drift_observed, cue_drift)
                sync_drift_issues += 1
                flags.append("audio_visual_sync_drift")
                sev = "critical" if cue_drift > 1.5 else "warning"
                if overhang_drift > max_sync_drift:
                    needed = round(cue_end - s_start, 2)
                    suggested_dur = max(suggested_dur, needed)
                    adj_reasons.append(f"Narration overhangs cut by {overhang_drift:.2f}s; extend shot to {needed:.2f}s.")
                    adj_action = adj_action or "align_cut"
                else:
                    adj_reasons.append(f"Narration onset drifts {onset_drift:.2f}s from shot start; align cut or cue start.")
                    adj_action = adj_action or "align_cut"
                issues.append({
                    "code": "audio_visual_sync_drift",
                    "severity": sev,
                    "shot_id": sid,
                    "message": f"Shot '{title}' narration drifts {cue_drift:.2f}s from visual bounds ({s_start:.2f}s–{s_end:.2f}s).",
                    "metric_value": cue_drift,
                    "threshold": max_sync_drift,
                    "suggestion": f"Align shot '{title}' boundary within +/-{max_sync_drift:.2f}s of narration cue ({cue_start:.2f}s–{cue_end:.2f}s).",
                })

        if beat_times and shot_idx > 0:
            nearest_beat = min(beat_times, key=lambda bt: abs(bt - s_start))
            beat_drift = round(abs(s_start - nearest_beat), 2)
            if beat_drift > max_sync_drift:
                shot_drift = max(shot_drift, beat_drift)
                max_drift_observed = max(max_drift_observed, beat_drift)
                sync_drift_issues += 1
                flags.append("beat_sync_drift")
                adj_reasons.append(f"Shot cut at {s_start:.2f}s is {beat_drift:.2f}s off nearest beat ({nearest_beat:.2f}s).")
                adj_action = adj_action or "align_cut"
                issues.append({
                    "code": "beat_sync_drift",
                    "severity": "warning",
                    "shot_id": sid,
                    "message": f"Shot '{title}' cut at {s_start:.2f}s drifts {beat_drift:.2f}s from nearest beat ({nearest_beat:.2f}s).",
                    "metric_value": beat_drift,
                    "threshold": max_sync_drift,
                    "suggestion": "Run beat_sync_attach with snap_cuts=true to lock cuts onto beat boundaries.",
                })

        shot_status = "fail" if any(f in ("transition_overflow",) for f in flags) or any(
            i["shot_id"] == sid and i["severity"] == "critical" for i in issues
        ) else ("warn" if flags else "ok")

        per_shot.append({
            "shot_id": sid,
            "title": title[:80],
            "start_seconds": round(s_start, 2),
            "duration_seconds": round(s_dur, 2),
            "duration_frames": shot["duration_frames"],
            "word_count": word_count,
            "wpm": wpm,
            "text_source": text_source,
            "has_visual_change": has_visual_change,
            "max_static_span_seconds": static_span,
            "transition_seconds": round(trans_s, 2),
            "sync_drift_seconds": round(shot_drift, 2),
            "status": shot_status,
            "flags": flags,
        })

        if adj_reasons:
            delta_s = round(suggested_dur - s_dur, 2)
            adj = {
                "shot_id": sid,
                "title": title[:80],
                "current_duration_seconds": round(s_dur, 2),
                "suggested_duration_seconds": round(suggested_dur, 2),
                "delta_seconds": delta_s,
                "suggested_duration_frames": max(1, round(suggested_dur * fps)),
                "action": adj_action or "adjust_timing",
                "reason": " ".join(adj_reasons)[:220],
            }
            if suggested_trans is not None:
                adj["suggested_transition_seconds"] = suggested_trans
            adjustments.append(adj)

    # Record cut-straddling SRT cues not already surfaced
    reported_drift_shots = {i["shot_id"] for i in issues if i["code"] == "audio_visual_sync_drift"}
    for straddle_sid, cut_t, drift_val, cue_idx in straddle_flags:
        max_drift_observed = max(max_drift_observed, drift_val)
        if straddle_sid not in reported_drift_shots:
            sync_drift_issues += 1
            reported_drift_shots.add(straddle_sid)
            issues.append({
                "code": "audio_visual_sync_drift",
                "severity": "critical" if drift_val > 1.5 else "warning",
                "shot_id": straddle_sid,
                "message": f"SRT cue #{cue_idx} straddles cut at {cut_t:.2f}s by {drift_val:.2f}s.",
                "metric_value": drift_val,
                "threshold": max_sync_drift,
                "suggestion": f"Shift the cut at {cut_t:.2f}s to align with the end of SRT cue #{cue_idx}.",
            })

    # Check if SRT audio runs past visual timeline end
    visual_end_s = max((we for _, _, we, _ in shot_windows), default=0.0)
    srt_end_s = max((q["end_seconds"] for q in cues), default=0.0)
    if cues and srt_end_s > visual_end_s + max_sync_drift:
        tail_drift = round(srt_end_s - visual_end_s, 2)
        max_drift_observed = max(max_drift_observed, tail_drift)
        sync_drift_issues += 1
        last_shot = ordered_shots[-1]
        issues.append({
            "code": "audio_outlives_visual",
            "severity": "critical",
            "shot_id": last_shot["shot_id"],
            "message": f"Narration audio ends at {srt_end_s:.2f}s, {tail_drift:.2f}s past visual end ({visual_end_s:.2f}s).",
            "metric_value": tail_drift,
            "threshold": max_sync_drift,
            "suggestion": f"Extend composition and final shot '{last_shot.get('title', last_shot['shot_id'])}' by {tail_drift:.2f}s.",
        })

    critical_count = sum(1 for i in issues if i["severity"] == "critical")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")
    score = max(0, min(100, 100 - critical_count * 18 - warning_count * 9))
    grade = "A" if score >= 90 else ("B" if score >= 80 else ("C" if score >= 70 else ("D" if score >= 55 else "F")))
    ready = score >= 75 and critical_count == 0
    overall_wpm = round((total_words / total_visual_s) * 60.0, 1) if total_visual_s > 0 else 0.0

    report = {
        "composition_id": c["composition_id"],
        "revision": c["revision"],
        "fps": fps,
        "score": score,
        "grade": grade,
        "ready": ready,
        "metrics": {
            "shot_count": len(ordered_shots),
            "total_words": total_words,
            "overall_wpm": overall_wpm,
            "peak_wpm": round(peak_wpm, 1),
            "rushed_shots": rushed_shots,
            "static_hold_shots": static_hold_shots,
            "transition_overflows": transition_overflows,
            "sync_drift_issues": sync_drift_issues,
            "max_sync_drift_seconds": round(max_drift_observed, 2),
            "visual_duration_seconds": round(visual_end_s, 2),
            "narration_duration_seconds": round(srt_end_s if cues else total_visual_s, 2),
            "srt_cue_count": len(cues),
            "critical_count": critical_count,
            "warning_count": warning_count,
        },
        "per_shot": per_shot[:40],
        "issues": issues[:40],
        "adjustments": adjustments[:40],
        "thresholds": {
            "max_wpm": max_wpm,
            "target_wpm": target_wpm,
            "max_static_hold_seconds": max_static_hold,
            "max_sync_drift_seconds": max_sync_drift,
            "default_transition_seconds": default_trans,
        },
    }
    # Keep aggregate metrics complete when the detail rows exceed the host budget.
    rows = (report["per_shot"], report["issues"], report["adjustments"])
    report["metrics"]["details_truncated"] = False
    while len(encoded({"ok": True, **report})) >= RESPONSE_LIMIT:
        max(rows, key=len).pop()
    report["metrics"]["details_truncated"] = any(
        len(sent) < len(full) for sent, full in zip(rows, (per_shot, issues, adjustments))
    )
    return report


PLAYER = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Motion playback</title>
<style>body{margin:0;background:#10141d;color:white;font:16px system-ui}canvas{display:block;max-width:100vw;max-height:90vh;margin:auto}input{width:65vw}</style></head><body>
<canvas></canvas><button>Play</button><input type="range" min="0" step="1" aria-label="Timeline frame">
<script type="application/json" id="composition">COMPOSITION_DATA</script>
<script>
const c=JSON.parse(document.querySelector('#composition').textContent);
const canvas=document.querySelector('canvas'),ctx=canvas.getContext('2d');
const slider=document.querySelector('input'),button=document.querySelector('button');
canvas.width=c.width;canvas.height=c.height;slider.max=c.duration_frames-1;
let playing=false,origin=0,frame=0;
function animate(base,keys,age,dur){
 const state={...base};
 const norm=(keys||[]).map(k=>{
  if(k&&typeof k.property==='string'&&Number.isFinite(k.value)){
   const prop=k.property==='cameraZoom'?'zoom':k.property;
   const pct=Number.isFinite(k.time_pct)?k.time_pct:(Number.isFinite(k.t)?k.t:0);
   const f=Number.isFinite(k.frame)?k.frame:Math.round((pct/100)*Math.max(1,(dur||c.duration_frames)-1));
   return {frame:f,[prop]:k.value,easing:k.easing};
  }
  return k;
 });
 for(const prop of ['x','y','opacity','zoom']){
  const points=norm.filter(k=>k&&Number.isFinite(k[prop])&&Number.isFinite(k.frame)).sort((a,b)=>a.frame-b.frame);
  if(!points.length)continue;
  const right=points.find(k=>k.frame>=age)||points[points.length-1];
  const left=points.filter(k=>k.frame<=age).pop()||right;
  const span=right.frame-left.frame;
  let t=span<=0?0:(age-left.frame)/span;
  if(right.easing==='ease-in-out')t=t*t*(3-2*t);
  state[prop]=left[prop]+(right[prop]-left[prop])*t;
 }
 return state;
}
function renderFrame(n){
 frame=Math.max(0,Math.min(c.duration_frames-1,Math.floor(n)));slider.value=frame;
 const w=c.width,h=c.height,palette=c.brand_kit.colors||[];
 ctx.fillStyle=palette[0]||'#111827';ctx.fillRect(0,0,w,h);
 const shots=c.shots.filter(s=>s.start_frame<=frame && frame<s.start_frame+s.duration_frames);
 for(const s of shots.length?shots:(c.shots.length?[]:[{title:c.name,start_frame:0,duration_frames:c.duration_frames}])){
  const age=frame-s.start_frame,t=Math.min(1,(age+1)/(c.fps*.4));
  ctx.save();ctx.globalAlpha=t;ctx.translate(0,(1-t)*h*.04);
  const camera=animate({zoom:s.camera_zoom||1},s.keyframes,age,s.duration_frames);
  ctx.translate(w/2,h/2);ctx.scale(camera.zoom,camera.zoom);ctx.translate(-w/2,-h/2);
  const layers=[...(s.layers||[]),...(s.nodes||[]).map(n=>({...n,type:'node'}))];
  if(!layers.length)layers.push({text:s.title||c.name});
  layers.forEach((l,i)=>{
   l=animate(l,l.keyframes,age,s.duration_frames);ctx.globalAlpha=t*(l.opacity??1);
   ctx.fillStyle=l.color||palette[1]||'#f9fafb';
   const x=(l.x??.08)*w,y=(l.y??(.42+i*.1))*h;
   if(l.type==='rect'||l.type==='node'){ctx.fillRect(x,y,w*.12,h*.1);}
   else{ctx.font='600 '+(l.font_size||Math.round(w*.045))+'px '+(c.brand_kit.font||'sans-serif');
   ctx.fillText(l.text||l.label||'',x,y,w*.86);}
  });ctx.restore();
 }
}
window.renderFrame=renderFrame;renderFrame(0);
function tick(now){if(!playing)return;renderFrame((now-origin)*c.fps/1000);
 if(frame===c.duration_frames-1){playing=false;button.textContent='Play';}else requestAnimationFrame(tick);}
button.onclick=()=>{playing=!playing;button.textContent=playing?'Pause':'Play';
 if(playing){if(frame===c.duration_frames-1)renderFrame(0);origin=performance.now()-frame*1000/c.fps;requestAnimationFrame(tick);}};
slider.oninput=()=>{playing=false;button.textContent='Play';renderFrame(Number(slider.value));};
</script></body></html>"""


def publish(folder, name, payload):
    path = safe(folder / name)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        with tmp.open("wb") as out:
            out.write(payload)
            out.flush()
            if len(payload) >= _backends.PAGE_CACHE_EVICT_THRESHOLD_BYTES:
                _backends._evict_page_cache(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(path=str(path), sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload))


def export(tool, c, a, roots, data):
    backend = a.get("backend", "hyperframes") if tool == "render_plan" else None
    if tool == "render_plan" and backend not in ("hyperframes", "ffmpeg", "manimgx", *NATIVE, *LEGACY_ALIASES):
        raise Problem("Unknown render backend")
    checks = preflight(c, roots, data)
    if not checks["ready"]:
        raise Problem("Composition failed preflight", 422, issues=checks["issues"])
    folder = contained(a.get("output_dir", str(data / "exports" / c["composition_id"])), roots, data)
    if folder.exists() and not folder.is_dir():
        raise Problem("output_dir is not a directory", 400)
    html = PLAYER.replace("COMPOSITION_DATA", encoded(c).decode().replace("<", "\\u003c")).encode()
    digest = hashlib.sha256(html).hexdigest()
    # Immutable source names keep earlier handoffs valid after subsequent edits.
    html_name = f"motion-{digest}.html"
    receipt = publish(folder, html_name, html)
    if tool == "export_html_motion":
        return {**receipt, "output_path": receipt["path"]}
    clips = [
        dict(
            shot_id=s["shot_id"],
            start_frame=s["start_frame"],
            duration_frames=s["duration_frames"],
            source_in_frame=s["start_frame"],
            source=html_name,
        )
        for s in c["shots"]
    ]
    timeline = dict(
        schema_version=1,
        composition_id=c["composition_id"],
        revision=c["revision"],
        width=c["width"],
        height=c["height"],
        fps=c["fps"],
        duration_frames=c["duration_frames"],
        source=receipt,
        clips=clips,
        overlays=[dict(shot_id=s["shot_id"], layers=s.get("layers", [])) for s in c["shots"]],
        beat_cues=c["beat_cues"],
    )
    is_native_backend = backend in NATIVE or backend in LEGACY_ALIASES
    if tool == "vme_handoff":
        payload = encoded(timeline)
        result = {"manifest": timeline}
    elif is_native_backend:
        canonical, migrated_from = _backends.resolve_backend_name(backend)
        renderer = NATIVE[canonical]
        disclosure = {"engine": canonical, "license": "MIT", "native": True}
        plan = dict(
            backend=canonical,
            mode="native_mit",
            native=True,
            task=renderer["task"],
            parameters=dict(
                width=c["width"],
                height=c["height"],
                fps=c["fps"],
                start_frame=0,
                duration_frames=c["duration_frames"],
                shots=c["shots"],
                brand_kit=c["brand_kit"],
            ),
            planned_output=dict(format="mp4", path=str(safe(folder / f"{canonical}.mp4"))),
            timeline=timeline,
            license_disclosure=disclosure,
        )
        if migrated_from is not None:
            plan["migrated_from"] = migrated_from
        payload = encoded(plan)
        result = {"plan": plan, "backend": canonical, "license_disclosure": disclosure}
        if migrated_from is not None:
            result["migrated_from"] = migrated_from
    else:
        plan = dict(
            frame_capture=dict(
                engine="hyperframes",
                entry=receipt["path"],
                seek_function="renderFrame",
                frames=c["duration_frames"],
                output=str(folder / "frame-%06d.png"),
            ),
            fps=c["fps"],
            manimgx=dict(optional=True, scenes=[s["shot_id"] for s in c["shots"]]),
            ffmpeg_argv=[
                "ffmpeg",
                "-framerate",
                str(c["fps"]),
                "-start_number",
                "0",
                "-i",
                str(folder / "frame-%06d.png"),
                "-frames:v",
                str(c["duration_frames"]),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(folder / "motion.mp4"),
            ],
            timeline=timeline,
        )
        payload = encoded(plan)
        result = {"plan": plan}
    if len(encoded(result)) > 29000:
        result = {"composition_id": c["composition_id"], "clip_count": len(clips)}
        if is_native_backend:
            result.update(
                backend=canonical,
                license_disclosure=disclosure,
                planned_output=plan["planned_output"],
            )
            if migrated_from is not None:
                result["migrated_from"] = migrated_from
    info = publish(folder, tool + "-" + hashlib.sha256(payload).hexdigest() + ".json", payload)
    return {**result, **info, "output_path": info["path"]}


def response(c):
    return dict(
        composition=c,
        composition_id=c["composition_id"],
        revision=c["revision"],
        sha256=hashlib.sha256(encoded(c)).hexdigest(),
    )


def dispatch(tool, a, ctx):
    if tool not in ALL_TOOLS:
        raise Problem("Unknown tool", 404)
    if ctx.get("read_only") and tool not in READ:
        raise Problem("Read-only context", 403)
    if len(encoded(a)) > 64000:
        raise Problem("Arguments exceed size limit", 413)
    path, roots = locations(ctx)
    host_db = _resolve_host_db(ctx)
    data_dir = path.parent

    if tool == "backend_install":
        res = _backends.install_backend(
            a.get("backend"),
            accept_license=a.get("accept_license"),
            data_dir=data_dir,
            force=a.get("force", False),
            timeout_seconds=a.get("timeout_seconds"),
        )
        _bump_host_state(host_db, path, tool)
        return res
    if tool == "backend_remove":
        res = _backends.remove_backend(
            a.get("backend"),
            data_dir=data_dir,
        )
        _bump_host_state(host_db, path, tool)
        return res

    if tool == "render_execute":
        cid = a.get("composition_id")
        if not isinstance(cid, str) or not cid.strip():
            raise Problem("Invalid composition_id", 400)
        with database(path, False) as db:
            row = db.execute("SELECT body FROM compositions WHERE id=?", (cid,)).fetchone() if db else None
            if not row:
                raise Problem("Composition not found", 404)
            c = json.loads(row[0])
        if "expected_revision" in a and (
            type(a["expected_revision"]) is not int or a["expected_revision"] != c["revision"]
        ):
            raise Problem("Revision conflict", 409, current_revision=c["revision"])
        sha = hashlib.sha256(encoded(c)).hexdigest()
        if "expected_sha256" in a and a["expected_sha256"] != sha:
            raise Problem("Composition hash conflict", 409, current_sha256=sha)
        checks = preflight(c, roots, data_dir)
        if not checks["ready"]:
            raise Problem("Composition failed preflight", 422, issues=checks["issues"])
        res = _backends.execute_render(
            c,
            backend=a.get("backend"),
            data_dir=data_dir,
            output_name=a.get("output_name", "out.mp4"),
            tsx_source=a.get("tsx_source"),
            run_check=a.get("run_check", False),
            quality=a["quality"] if "quality" in a else _backends.DEFAULT_QUALITY,
            timeout_seconds=a.get("timeout_seconds"),
        )
        _bump_host_state(host_db, path, tool)
        return res

    result = None
    with database(path, tool in EDIT) as db:
        if tool == "runtime_status":
            health = db.execute("PRAGMA quick_check(1)").fetchone()[0] if db else "uninitialized"
            render_backends, detailed_native = _backends.discover_all_engines(data_dir)
            shared_dir = _backends.resolve_shared_runtimes_dir(data_dir)
            local_dir = _backends.resolve_local_runtimes_dir(data_dir)
            return dict(
                version=APP_VERSION,
                db_path=str(path),
                storage_root=str(data_dir),
                shared_runtimes_dir=str(shared_dir),
                local_runtimes_dir=str(local_dir),
                db_health=health,
                render_backends=render_backends,
                native_renderers=detailed_native,
                external_renderers=detailed_native,
                backends=detailed_native,
                legacy_aliases=dict(LEGACY_ALIASES),
            )
        if tool == "composition_list":
            offset = a.get("offset", 0)
            if type(offset) is not int or offset < 0:
                raise Problem("Invalid offset")
            rows = []
            cursor = (
                db.execute("SELECT body FROM compositions ORDER BY id LIMIT 41 OFFSET ?", (offset,))
                if db
                else ()
            )
            for (body,) in cursor:
                c = json.loads(body)
                rows.append({k: c[k] for k in ("composition_id", "name", "revision")})
                if len(encoded(rows)) > 27000 or len(rows) > 40:
                    rows.pop()
                    return dict(compositions=rows, templates=RECIPES, next_offset=offset + len(rows))
            return dict(compositions=rows, templates=RECIPES)
        if tool in {"composition_create", "brag_from_repo"}:
            c = scan(a, roots) if tool == "brag_from_repo" else create(a, roots)
            if "brand_name" in a and a["brand_name"] != "":
                brand_name = a["brand_name"]
                if not isinstance(brand_name, str) or not brand_name.strip():
                    raise Problem("Invalid brand_name", 400)
                row = db.execute("SELECT body FROM brands WHERE name=?", (brand_name,)).fetchone()
                if not row:
                    raise Problem("Unknown brand kit", 404)
                c["brand_kit"] = brand(json.loads(row[0]), roots)
            check_size(response(c))
            db.execute("INSERT INTO compositions VALUES (?,?)", (c["composition_id"], encoded(c).decode()))
            result = response(c)
        elif tool == "brand_kit_save" and not a.get("composition_id"):
            kit = brand(a.get("brand_kit"), roots)
            name = label(a.get("name") or kit.get("name") or "Default")
            db.execute("INSERT OR REPLACE INTO brands VALUES (?,?)", (name, encoded(kit).decode()))
            result = check_size(dict(name=name, brand_kit=kit))
        else:
            kit = None
            if tool == "brand_kit_save":
                kit = brand(a.get("brand_kit"), roots)
                name = label(a.get("name") or kit.get("name") or "Default")
                db.execute("INSERT OR REPLACE INTO brands VALUES (?,?)", (name, encoded(kit).decode()))
            cid = a.get("composition_id")
            if not isinstance(cid, str) or not cid.strip():
                raise Problem("Invalid composition_id", 400)
            row = db.execute("SELECT body FROM compositions WHERE id=?", (cid,)).fetchone() if db else None
            if not row:
                raise Problem("Composition not found", 404)
            c = json.loads(row[0])
            if tool == "composition_get":
                return response(c)
            if tool == "preflight":
                return {**preflight(c, roots, data_dir), "revision": c["revision"]}
            if tool == "pacing_audit":
                return pacing_audit(c, a)
            if tool == "shot_edit" and "expected_revision" not in a:
                raise Problem("expected_revision required")
            if "expected_revision" in a and (
                type(a["expected_revision"]) is not int or a["expected_revision"] != c["revision"]
            ):
                raise Problem("Revision conflict", 409, current_revision=c["revision"])
            sha = hashlib.sha256(encoded(c)).hexdigest()
            if "expected_sha256" in a and a["expected_sha256"] != sha:
                raise Problem("Composition hash conflict", 409, current_sha256=sha)
            if tool in EXPORT:
                result = {**export(tool, c, a, roots, data_dir), "revision": c["revision"]}
            else:
                if tool == "shot_edit":
                    edit_shot(c, a)
                elif tool == "beat_sync_attach":
                    attach(c, a)
                else:
                    c["brand_kit"] = kit
                # Reject unsafe linked paths before committing edits.
                preflight(c, roots, data_dir)
                c["revision"] += 1
                result = check_size(response(c))
                db.execute("UPDATE compositions SET body=? WHERE id=?", (encoded(c).decode(), cid))
    if tool in MUTATING_TOOLS:
        _bump_host_state(host_db, path, tool)
    return result


def invoke(tool: str, arguments: dict, context: dict | None = None) -> dict:
    try:
        if not isinstance(arguments, dict) or (context is not None and not isinstance(context, dict)):
            raise Problem("Expected arguments and context objects")
        return check_size({"ok": True, **dispatch(tool, arguments, context or {})})
    except Problem as exc:
        return dict(ok=False, error=str(exc), status=exc.status, **exc.details)
    except sqlite3.IntegrityError:
        return dict(ok=False, error="Composition already exists", status=409)
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError) as exc:
        return dict(ok=False, error=f"Invalid input: {str(exc)[:240]}", status=400)
    except (OSError, sqlite3.Error) as exc:
        return dict(ok=False, error=f"Storage unavailable: {str(exc)[:240]}", status=500)
