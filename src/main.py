"""Local motion composition tools. All timeline boundaries use integer frames."""
import hashlib
import json
import math
import os
import re
import shutil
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
    "3D Cinematic Shot (Ashen Core)",
]
EXTERNAL = _backends.LEGACY_EXTERNAL
READ = {"composition_list", "composition_get", "preflight", "runtime_status"}
EXPORT = {"export_html_motion", "render_plan", "vme_handoff"}
EDIT = {"composition_create", "brag_from_repo", "brand_kit_save", "shot_edit", "beat_sync_attach"}
RUNTIME_ADMIN = {"backend_install", "backend_remove"}
RENDER_EXEC = {"render_execute"}
ALL_TOOLS = READ | EDIT | EXPORT | RUNTIME_ADMIN | RENDER_EXEC


def encoded(obj):
    return json.dumps(obj, allow_nan=False, sort_keys=True).encode()


def check_size(result):
    if len(encoded(result)) >= 35000:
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
    for key in ("ffmpeg", "playwright", "hyperframes", "openmotion", "manimgx", "effectcraft", *EXTERNAL):
        found, _, _ = _backends.safe_which(key)
        result[key] = found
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
    if any(type(i) != int or not 1 <= i <= 8192 for i in (w, h)):
        raise Problem("Invalid pixel dimensions")
    fps = a.get("fps", 60)
    if type(fps) != int or fps not in (30, 60):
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
            if type(at) != int or not 0 <= at < len(shots):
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
        if type(duration) == int and duration >= 1:
            start = max(0, min(tail, c["duration_frames"] - duration))
        else:
            start = max(0, min(tail, c["duration_frames"]))
    if (
        type(start) != int
        or type(duration) != int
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
        tmp.write_bytes(payload)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(path=str(path), sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload))


def export(tool, c, a, roots, data):
    backend = a.get("backend", "hyperframes") if tool == "render_plan" else None
    if tool == "render_plan" and backend not in ("hyperframes", "ffmpeg", "manimgx", *EXTERNAL):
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
    if tool == "vme_handoff":
        payload = encoded(timeline)
        result = {"manifest": timeline}
    elif backend in EXTERNAL:
        renderer = EXTERNAL[backend]
        disclosure = {key: renderer[key] for key in ("repo", "license", "copyright") if key in renderer}
        plan = dict(
            backend=backend,
            mode="external_handoff",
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
            planned_output=dict(format="mp4", path=str(safe(folder / f"{backend}.mp4"))),
            timeline=timeline,
            license_disclosure=disclosure,
        )
        payload = encoded(plan)
        result = {"plan": plan, "license_disclosure": disclosure}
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
        if backend in EXTERNAL:
            result.update(
                backend=backend,
                license_disclosure=disclosure,
                planned_output=plan["planned_output"],
            )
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
        return _backends.install_backend(
            a.get("backend"),
            accept_license=a.get("accept_license"),
            data_dir=data_dir,
            force=a.get("force", False),
            timeout_seconds=a.get("timeout_seconds"),
        )
    if tool == "backend_remove":
        return _backends.remove_backend(
            a.get("backend"),
            data_dir=data_dir,
        )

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
            type(a["expected_revision"]) != int or a["expected_revision"] != c["revision"]
        ):
            raise Problem("Revision conflict", 409, current_revision=c["revision"])
        sha = hashlib.sha256(encoded(c)).hexdigest()
        if "expected_sha256" in a and a["expected_sha256"] != sha:
            raise Problem("Composition hash conflict", 409, current_sha256=sha)
        checks = preflight(c, roots, data_dir)
        if not checks["ready"]:
            raise Problem("Composition failed preflight", 422, issues=checks["issues"])
        return _backends.execute_render(
            c,
            backend=a.get("backend"),
            data_dir=data_dir,
            output_name=a.get("output_name", "out.mp4"),
            tsx_source=a.get("tsx_source"),
            run_check=a.get("run_check", False),
            quality=a["quality"] if "quality" in a else _backends.DEFAULT_RAEA_QUALITY,
            timeout_seconds=a.get("timeout_seconds"),
        )

    result = None
    with database(path, tool in EDIT) as db:
        if tool == "runtime_status":
            health = db.execute("PRAGMA quick_check(1)").fetchone()[0] if db else "uninitialized"
            render_backends, detailed_external = _backends.discover_all_engines(data_dir)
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
                external_renderers=detailed_external,
                backends=detailed_external,
            )
        if tool == "composition_list":
            offset = a.get("offset", 0)
            if type(offset) != int or offset < 0:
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
            if tool == "shot_edit" and "expected_revision" not in a:
                raise Problem("expected_revision required")
            if "expected_revision" in a and (
                type(a["expected_revision"]) != int or a["expected_revision"] != c["revision"]
            ):
                raise Problem("Revision conflict", 409, current_revision=c["revision"])
            sha = hashlib.sha256(encoded(c)).hexdigest()
            if "expected_sha256" in a and a["expected_sha256"] != sha:
                raise Problem("Composition hash conflict", 409, current_sha256=sha)
            if tool in EXPORT:
                return {**export(tool, c, a, roots, data_dir), "revision": c["revision"]}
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
    if tool in EDIT:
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
