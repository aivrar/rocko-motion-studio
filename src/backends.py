"""Native MIT render engine management, safety guards, and bounded render execution.

All four render engines are 100% Native MIT built-ins requiring zero external downloads:
- rocko_motion (replaces legacy 'raea'): Native MIT motion graphics & kinetic typography renderer
- rocko_3d (replaces legacy 'ashen_core'): Native MIT offscreen 3D shaded & turntable renderer
- rocko_montage (replaces legacy 'openmontage'): Native MIT FFmpeg timeline NLE compositor
- rocko_capture (replaces legacy 'bloodshot'): Native MIT storyboard & keyframe capture renderer

Legacy backend names are cleanly mapped with an explicit `migrated_from` notice on
status/render calls, external downloads are refused, and `backend_remove` safely
cleans up any leftover pre-v0.4.0 managed directories on disk.
"""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host fallback
    fcntl = None  # type: ignore[assignment]
import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

try:
    from . import native_renderers as _native
except ImportError:
    _SRC_DIR = str(Path(__file__).resolve().parent)
    if _SRC_DIR not in sys.path:
        sys.path.insert(0, _SRC_DIR)
    import native_renderers as _native

APP_VERSION = "0.4.0"
RECEIPT_FILENAME = "install.json"
RECEIPT_SCHEMA_VERSION = 1

MAX_LOG_CHARS = 4000
MAX_TSX_BYTES = 48_000
DEFAULT_RENDER_TIMEOUT = 180
MAX_RENDER_TIMEOUT = 600
QUALITY_PRESETS = ("draft", "high", "master")
DEFAULT_QUALITY = "high"
DEFAULT_RAEA_QUALITY = DEFAULT_QUALITY  # Backwards-compat constant name
PAGE_CACHE_EVICT_THRESHOLD_BYTES = 4 * 1024 * 1024  # 4 MiB
STALE_AGE_SECONDS = 24 * 60 * 60  # 24 hours

SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
ALLOWED_MEDIA_EXTENSIONS = (".mp4", ".webm", ".gif", ".png")

NATIVE_BACKENDS: dict[str, dict[str, Any]] = {
    "rocko_motion": {
        "display_name": "Rocko Motion",
        "license": "MIT",
        "native": True,
        "task": "motion_graphics",
        "description": "Native MIT motion graphics & kinetic typography renderer (PNG sequence + FFmpeg MP4/WebM/GIF)",
        "replaces": "raea",
    },
    "rocko_3d": {
        "display_name": "Rocko 3D",
        "license": "MIT",
        "native": True,
        "task": "offscreen_3d",
        "description": "Native MIT offscreen 3D shaded & turntable renderer (ModernGL or deterministic Z-buffer fallback)",
        "replaces": "ashen_core",
    },
    "rocko_montage": {
        "display_name": "Rocko Montage",
        "license": "MIT",
        "native": True,
        "task": "timeline_compositor",
        "description": "Native MIT FFmpeg timeline NLE compositor (multi-scene crossfades, overlays, color grade)",
        "replaces": "openmontage",
    },
    "rocko_capture": {
        "display_name": "Rocko Capture",
        "license": "MIT",
        "native": True,
        "task": "storyboard_capture",
        "description": "Native MIT storyboard contact-sheet, keyframe PNG sequence & preview capture renderer",
        "replaces": "bloodshot",
    },
}

LEGACY_BACKEND_ALIASES: dict[str, str] = {
    "raea": "rocko_motion",
    "ashen_core": "rocko_3d",
    "openmontage": "rocko_montage",
    "bloodshot": "rocko_capture",
}

# Storage metadata retained strictly for safe backend_remove cleanup of pre-v0.4.0 directories on disk.
_LEGACY_CLEANUP_META: dict[str, dict[str, Any]] = {
    "raea": {"shared": True, "shared_apps": ["rocko-motion-studio", "rocko-game-studio"], "path_candidates": ("raea",)},
    "ashen_core": {"shared": True, "shared_apps": ["rocko-motion-studio", "rocko-3d-studio"], "path_candidates": ("ashen_core", "ashen")},
    "openmontage": {"shared": False, "shared_apps": ["rocko-motion-studio"], "path_candidates": ("openmontage",)},
    "bloodshot": {"shared": False, "shared_apps": ["rocko-motion-studio"], "path_candidates": ("bloodshot",)},
}

# Compact summary map exported for main.py plan generation.
NATIVE_ENGINE_SUMMARY: dict[str, dict[str, Any]] = {
    key: {
        "engine": key,
        "display_name": meta["display_name"],
        "license": meta["license"],
        "native": True,
        "task": meta["task"],
        "description": meta["description"],
    }
    for key, meta in NATIVE_BACKENDS.items()
}


class Problem(ValueError):
    """Structured tool error with HTTP-like numeric status and extra fields."""

    def __init__(self, message: str, status: int = 400, **details: Any) -> None:
        super().__init__(message)
        self.status = status
        self.details = details


def _truncate_text(text: str | None, limit: int = MAX_LOG_CHARS) -> tuple[str, bool]:
    raw = text or ""
    if len(raw) <= limit:
        return raw, False
    return raw[:limit] + "\n...[truncated]", True


def _evict_page_cache(
    fd_or_path: int | str | os.PathLike[str],
    *,
    min_bytes: int = PAGE_CACHE_EVICT_THRESHOLD_BYTES,
) -> bool:
    """Advise the Linux/WSL2 kernel to drop page-cache pages for large media files (>= 4 MiB)."""
    if not (hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_DONTNEED")):
        return False
    if isinstance(fd_or_path, int) and not isinstance(fd_or_path, bool):
        try:
            st = os.fstat(fd_or_path)
            if st.st_size < min_bytes:
                return False
            os.posix_fadvise(fd_or_path, 0, 0, os.POSIX_FADV_DONTNEED)
            return True
        except OSError:
            return False
    try:
        target = Path(os.fspath(fd_or_path))
        if target.is_symlink() or not target.is_file():
            return False
        if target.stat().st_size < min_bytes:
            return False
        fd = os.open(str(target), os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            return True
        finally:
            os.close(fd)
    except OSError:
        return False


def _sha256_file_streamed(path: Path) -> tuple[int, str]:
    """Compute file size and SHA-256 in bounded 256 KiB chunks and evict page cache if >= 4 MiB."""
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(256 * 1024)
            if not chunk:
                break
            total += len(chunk)
            hasher.update(chunk)
        if total >= PAGE_CACHE_EVICT_THRESHOLD_BYTES:
            _evict_page_cache(fh.fileno())
    return total, hasher.hexdigest()


def _is_windows_c_mount(parts: tuple[str, ...]) -> bool:
    return (
        len(parts) >= 3
        and parts[0] == "/"
        and parts[1].lower() in {"mnt", "cygdrive"}
        and parts[2].lower() == "c"
    )


def _is_windows_c_drive(raw: str, parts: tuple[str, ...] = ()) -> bool:
    stripped = raw.strip()
    norm = stripped.replace("\\", "/")
    if len(stripped) >= 2 and stripped[0] in ("c", "C") and stripped[1] == ":":
        return True
    low_norm = norm.lower()
    if low_norm.startswith("//?/c:") or low_norm.startswith("//./c:"):
        return True
    if norm.startswith("/"):
        norm_parts = tuple(seg for seg in re.sub(r"/+", "/", norm).split("/") if seg)
        if len(norm_parts) >= 2 and norm_parts[0].lower() in {"mnt", "cygdrive"} and norm_parts[1].lower() == "c":
            return True
        if len(norm_parts) >= 1 and norm_parts[0].lower() == "c":
            return True
    if parts:
        if _is_windows_c_mount(parts):
            return True
        if parts[0].lower().startswith("c:"):
            return True
    return False


def validate_safe_path(path: str | os.PathLike[str]) -> Path:
    """Validate path against C:/mnt/c, traversal, restricted segments, and symlinks."""
    if isinstance(path, bool) or not isinstance(path, (str, os.PathLike)):
        raise Problem("Unsafe path", 400)
    value = os.fspath(path)
    if (
        not isinstance(value, str)
        or not value
        or not value.strip()
        or "\x00" in value
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise Problem("Unsafe path", 400)
    if _is_windows_c_drive(value):
        raise Problem("C: drive paths are restricted", 400)
    if os.name == "nt":
        if value.startswith("//") or value.startswith("\\\\"):
            raise Problem("Unsafe path", 400)
        colon_idx = value.find(":")
        if colon_idx != -1:
            if (
                colon_idx != 1
                or not value[0].isascii()
                or not value[0].isalpha()
                or value[0].lower() == "c"
                or ":" in value[2:]
                or len(value) < 3
                or value[2] not in ("\\", "/")
            ):
                raise Problem("Unsafe path", 400)
        raw_segments = re.split(r"[/\\]", value)
    else:
        if value.startswith("//") or any(c in value for c in ("\\", ":", "\x00")):
            raise Problem("Unsafe path", 400)
        raw_segments = value.split("/")
    if any(seg == ".." for seg in raw_segments):
        raise Problem("Path traversal is restricted", 400)
    p = Path(value)
    if _is_windows_c_drive(value, p.parts):
        raise Problem("C: drive paths are restricted", 400)
    if any(x.startswith(".") or x.lower() in {"credentials", "secrets"} for x in p.parts):
        raise Problem("Restricted path", 400)
    abs_p = p.absolute()
    if _is_windows_c_drive(str(abs_p), abs_p.parts):
        raise Problem("C: drive paths are restricted", 400)
    if any(x.startswith(".") or x.lower() in {"credentials", "secrets"} for x in abs_p.parts):
        raise Problem("Restricted path", 400)
    checked: set[Path] = set()
    for candidate in (p, *p.parents, abs_p, *abs_p.parents):
        if candidate in checked:
            continue
        checked.add(candidate)
        if candidate.is_symlink():
            raise Problem("Symbolic links are restricted", 400)
    return abs_p


def validate_filename(name: str, *, default_ext: str | None = None) -> str:
    if not isinstance(name, str) or not name.strip():
        raise Problem("Invalid output_name", 400)
    cleaned = name.strip()
    if "/" in cleaned or "\\" in cleaned or ":" in cleaned or ".." in cleaned or "\x00" in cleaned:
        raise Problem("Unsafe output_name", 400)
    if not SAFE_FILENAME_RE.fullmatch(cleaned):
        raise Problem("Invalid output_name characters", 400)
    if default_ext:
        low = cleaned.lower()
        if not any(low.endswith(ext) for ext in ALLOWED_MEDIA_EXTENSIONS):
            cleaned = f"{cleaned}{default_ext}"
    return cleaned


def resolve_shared_runtimes_dir(data_dir: Path) -> Path:
    """Resolve portable shared runtime storage from env override or data_dir.parent.parent/_shared_runtimes."""
    safe_data = validate_safe_path(data_dir)
    override = os.environ.get("ROCKO_SHARED_RUNTIMES_DIR")
    if override is not None and override.strip() != "":
        raw = override.strip()
        if not Path(raw).is_absolute():
            raise Problem("ROCKO_SHARED_RUNTIMES_DIR must be an absolute safe path", 400)
        return validate_safe_path(raw)
    derived = safe_data.parent.parent / "_shared_runtimes"
    return validate_safe_path(derived)


def resolve_local_runtimes_dir(data_dir: Path) -> Path:
    return validate_safe_path(validate_safe_path(data_dir) / "runtime")


def resolve_backend_name(backend: Any) -> tuple[str, str | None]:
    """Return (canonical_native_backend, migrated_from_legacy_or_None)."""
    if not isinstance(backend, str) or not backend.strip():
        raise Problem(
            f"Unknown render backend: {backend!r}. Expected one of: {', '.join(sorted(NATIVE_BACKENDS))}",
            400,
            code="unknown_backend",
        )
    key = backend.strip()
    if key in NATIVE_BACKENDS:
        return key, None
    if key in LEGACY_BACKEND_ALIASES:
        return LEGACY_BACKEND_ALIASES[key], key
    raise Problem(
        f"Unknown render backend: {backend!r}. Expected one of: {', '.join(sorted(NATIVE_BACKENDS))}",
        400,
        code="unknown_backend",
    )


def get_backend_meta(backend: str) -> dict[str, Any]:
    canonical, _ = resolve_backend_name(backend)
    return NATIVE_BACKENDS[canonical]


def _legacy_cleanup_root(legacy_backend: str, data_dir: Path) -> tuple[Path, Path]:
    meta = _LEGACY_CLEANUP_META[legacy_backend]
    base = resolve_shared_runtimes_dir(data_dir) if meta["shared"] else resolve_local_runtimes_dir(data_dir)
    return validate_safe_path(base / legacy_backend), validate_safe_path(base / "_locks")


def safe_which(command: str) -> tuple[bool, Path | None, str | None]:
    """Discover a command on PATH while rejecting Windows C:, /mnt/c, traversal, and symlinks."""
    raw = shutil.which(command)
    if raw is None or raw is False:
        return False, None, None
    if raw is True:
        return True, None, None
    try:
        safe_path = validate_safe_path(raw)
    except Problem as exc:
        return False, None, str(exc)
    if safe_path.exists() and not safe_path.is_file():
        return False, None, "PATH entry is not a regular file"
    return True, safe_path, None


def _pid_is_alive(pid: int | None) -> bool:
    """Windows-safe process liveness check. Never calls os.kill(pid, 0) on Windows (os.name == 'nt')."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            ERROR_ACCESS_DENIED = 5
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            ctypes.set_last_error(0)
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return ctypes.get_last_error() == ERROR_ACCESS_DENIED
            try:
                code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == STILL_ACTIVE
                return False
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    # Strictly POSIX below — os.kill(pid, 0) is NEVER called on Windows!
    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.is_file():
        try:
            stat_txt = proc_stat.read_text(encoding="utf-8", errors="replace")
            after = stat_txt.rsplit(")", 1)[1].strip()
            state_char = after.split()[0] if after else ""
            if state_char in ("Z", "X", "x"):
                return False
        except (OSError, IndexError):
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _try_lock_fd_nonblocking(fd: int) -> bool:
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        except OSError:
            return False
    import msvcrt

    try:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _unlock_fd(fd: int) -> None:
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        else:
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextmanager
def engine_lock(locks_dir: Path, backend: str):
    """Acquire an exclusive per-engine cross-process file lock."""
    safe_locks = validate_safe_path(locks_dir)
    safe_locks.mkdir(parents=True, exist_ok=True)
    lock_path = validate_safe_path(safe_locks / f"{backend}.lock")
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    locked = False
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        else:  # pragma: no cover - Windows host fallback
            deadline = time.monotonic() + 60.0
            while not _try_lock_fd_nonblocking(fd):
                if time.monotonic() >= deadline:
                    raise Problem(
                        f"Timed out waiting for lock on backend '{backend}'",
                        409,
                        code="backend_lock_timeout",
                    )
                time.sleep(0.02)
            locked = True
        yield lock_path
    finally:
        if locked:
            _unlock_fd(fd)
        os.close(fd)


@contextmanager
def active_render_lock(locks_dir: Path, backend: str, job_id: str):
    """Hold an active-run lockfile so concurrent admin actions cannot interfere mid-render."""
    safe_locks = validate_safe_path(locks_dir)
    safe_locks.mkdir(parents=True, exist_ok=True)
    safe_job = re.sub(r"[^A-Za-z0-9_-]", "_", str(job_id))[:80] or uuid.uuid4().hex[:12]
    run_lock_path = validate_safe_path(safe_locks / f"{backend}.render.{safe_job}.lock")
    fd: int | None = None
    locked = False
    try:
        with engine_lock(safe_locks, backend):
            fd = os.open(str(run_lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            if not _try_lock_fd_nonblocking(fd):
                raise Problem(
                    f"Active render lock collision for '{backend}'",
                    409,
                    code="backend_in_use",
                    error_code="backend_in_use",
                    backend=backend,
                )
            locked = True
            payload = json.dumps(
                {
                    "backend": backend,
                    "job_id": safe_job,
                    "pid": os.getpid(),
                    "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
                sort_keys=True,
            ).encode("utf-8")
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, payload)
        yield run_lock_path
    finally:
        if fd is not None:
            if locked:
                _unlock_fd(fd)
            os.close(fd)
        try:
            run_lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _assert_no_active_renders(locks_dir: Path, backend: str) -> None:
    """Reject runtime removal with 409 if any live render holds an active-run lock; prune dead locks."""
    safe_locks = validate_safe_path(locks_dir)
    if not safe_locks.is_dir():
        return
    prefix = f"{backend}.render."
    for entry in sorted(safe_locks.iterdir()):
        if not entry.name.startswith(prefix) or not entry.name.endswith(".lock"):
            continue
        if entry.is_symlink() or not entry.is_file():
            continue
        fd: int | None = None
        acquired = False
        stale_pid: int | None = None
        try:
            fd = os.open(str(entry), os.O_RDWR)
            acquired = _try_lock_fd_nonblocking(fd)
            if not acquired:
                raise Problem(
                    f"Cannot modify or remove '{backend}' while an active render job is running.",
                    status=409,
                    code="backend_in_use",
                    error_code="backend_in_use",
                    backend=backend,
                )
            os.lseek(fd, 0, os.SEEK_SET)
            raw = os.read(fd, 4096)
            try:
                meta = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                meta = {}
            pid_val = meta.get("pid") if isinstance(meta, dict) else None
            if isinstance(pid_val, int) and not isinstance(pid_val, bool) and pid_val > 0:
                stale_pid = pid_val
        except FileNotFoundError:
            continue
        except Problem:
            raise
        except OSError:
            raise Problem(
                f"Cannot modify or remove '{backend}' while an active render job is running.",
                status=409,
                code="backend_in_use",
                error_code="backend_in_use",
                backend=backend,
            )
        finally:
            if fd is not None:
                if acquired:
                    _unlock_fd(fd)
                os.close(fd)
        if stale_pid is not None and _pid_is_alive(stale_pid):
            raise Problem(
                f"Cannot modify or remove '{backend}' while an active render job (pid {stale_pid}) is running.",
                status=409,
                code="backend_in_use",
                error_code="backend_in_use",
                backend=backend,
            )
        try:
            entry.unlink(missing_ok=True)
        except OSError:
            pass


def prune_stale_locks_and_tmp(data_dir: Path, *, max_age_seconds: int = STALE_AGE_SECONDS) -> int:
    """Prune stale dead-PID render locks and aged temporary staging entries (>24h)."""
    removed = 0
    now = time.time()
    safe_data = validate_safe_path(data_dir)
    locks_dir = safe_data / "runtime" / "_locks"
    if locks_dir.is_dir() and not locks_dir.is_symlink():
        for entry in locks_dir.iterdir():
            if not entry.name.endswith(".lock") or ".render." not in entry.name:
                continue
            if entry.is_symlink() or not entry.is_file():
                continue
            try:
                raw = entry.read_text(encoding="utf-8", errors="replace")
                meta = json.loads(raw) if raw else {}
                pid_val = meta.get("pid") if isinstance(meta, dict) else None
                age = now - entry.stat().st_mtime
                if (isinstance(pid_val, int) and not _pid_is_alive(pid_val)) or age > max_age_seconds:
                    entry.unlink(missing_ok=True)
                    removed += 1
            except (OSError, json.JSONDecodeError):
                pass
    tmp_dir = safe_data / "_tmp"
    if tmp_dir.is_dir() and not tmp_dir.is_symlink():
        for entry in tmp_dir.iterdir():
            if entry.is_symlink():
                continue
            try:
                if now - entry.stat().st_mtime > max_age_seconds:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                pass
    return removed


def _atomic_write_bytes(dest: Path, payload: bytes) -> Path:
    safe_dest = validate_safe_path(dest)
    safe_dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=safe_dest.parent, prefix="tmp_", delete=False) as fh:
        tmp_path = Path(fh.name)
    try:
        with tmp_path.open("wb") as out:
            out.write(payload)
            out.flush()
            if len(payload) >= PAGE_CACHE_EVICT_THRESHOLD_BYTES:
                _evict_page_cache(out.fileno())
        os.replace(tmp_path, safe_dest)
    finally:
        tmp_path.unlink(missing_ok=True)
    return safe_dest


def _atomic_write_json(dest: Path, data: dict[str, Any]) -> Path:
    payload = json.dumps(data, indent=2, sort_keys=True, allow_nan=False).encode("utf-8")
    return _atomic_write_bytes(dest, payload)


def _read_verified_receipt(install_root: Path, backend: str) -> dict[str, Any] | None:
    try:
        safe_root = validate_safe_path(install_root)
    except Problem:
        return None
    if not safe_root.is_dir():
        return None
    receipt_path = safe_root / RECEIPT_FILENAME
    try:
        safe_receipt = validate_safe_path(receipt_path)
    except Problem:
        return None
    if not safe_receipt.is_file():
        return None
    try:
        with safe_receipt.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("managed") is not True or data.get("backend") != backend:
        return None
    recorded_root = data.get("install_root")
    if not isinstance(recorded_root, str):
        return None
    try:
        if validate_safe_path(recorded_root) != safe_root:
            return None
    except Problem:
        return None
    entry_raw = data.get("entrypoint_path") or data.get("binary_path") or data.get("venv_python")
    if not isinstance(entry_raw, str):
        return None
    try:
        entry_path = validate_safe_path(entry_raw)
    except Problem:
        return None
    if not entry_path.is_relative_to(safe_root) or not entry_path.is_file():
        return None
    return data


def discover_backend(backend: str, data_dir: Path) -> dict[str, Any]:
    """Return readiness metadata for a native MIT render engine (with legacy alias migration)."""
    canonical, migrated_from = resolve_backend_name(backend)
    meta = NATIVE_BACKENDS[canonical]
    validate_safe_path(data_dir)
    ffmpeg_ok, ffmpeg_path, _ = safe_which("ffmpeg")
    info: dict[str, Any] = {
        "backend": canonical,
        "display_name": meta["display_name"],
        "license": meta["license"],
        "native": True,
        "task": meta["task"],
        "description": meta["description"],
        "replaces": meta["replaces"],
        "opt_in": False,
        "shared": False,
        "installed": True,
        "ready": True,
        "managed": False,
        "source": "builtin",
        "version": APP_VERSION,
        "ffmpeg_available": ffmpeg_ok,
        "ffmpeg_path": str(ffmpeg_path) if ffmpeg_path is not None else None,
    }
    if migrated_from is not None:
        info["migrated_from"] = migrated_from
    return info


def discover_all_engines(data_dir: Path) -> tuple[dict[str, bool], dict[str, dict[str, Any]]]:
    """Return (render_backends_bool_map, detailed_native_renderers_map)."""
    system_tools = ("ffmpeg", "playwright", "hyperframes", "openmotion", "manimgx", "effectcraft")
    render_backends: dict[str, bool] = {}
    for tool_name in system_tools:
        found, _, _ = safe_which(tool_name)
        render_backends[tool_name] = found

    detailed: dict[str, dict[str, Any]] = {}
    for backend in NATIVE_BACKENDS:
        info = discover_backend(backend, data_dir)
        render_backends[backend] = True
        detailed[backend] = info
    return render_backends, detailed


def run_bounded(
    argv: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = DEFAULT_RENDER_TIMEOUT,
) -> dict[str, Any]:
    """Execute an argv subprocess directly without a shell and with bounded timeout/logs."""
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x for x in argv):
        raise Problem("Invalid subprocess command", 400)
    cmd0 = argv[0]
    if "/" in cmd0 or "\\" in cmd0 or ":" in cmd0:
        validate_safe_path(cmd0)
    if cwd is not None:
        validate_safe_path(cwd)
    started = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        out_raw = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_raw = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        out_s, out_trunc = _truncate_text(out_raw)
        err_s, err_trunc = _truncate_text(err_raw)
        raise Problem(
            f"Subprocess timed out after {timeout}s",
            504,
            code="subprocess_timeout",
            command=argv,
            stdout=out_s,
            stderr=err_s,
            logs_truncated=out_trunc or err_trunc,
            elapsed_seconds=round(time.monotonic() - started, 3),
        )
    except OSError as exc:
        raise Problem(f"Failed to execute command: {exc}", 500, code="subprocess_exec_error", command=argv)

    out_s, out_trunc = _truncate_text(proc.stdout)
    err_s, err_trunc = _truncate_text(proc.stderr)
    return {
        "returncode": proc.returncode,
        "stdout": out_s,
        "stderr": err_s,
        "logs_truncated": out_trunc or err_trunc,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "command": list(argv),
    }


def install_backend(
    backend: str,
    *,
    accept_license: Any = None,
    data_dir: Path,
    force: bool = False,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    """Native MIT renderers are built-in; external third-party repo downloads are refused."""
    canonical, migrated_from = resolve_backend_name(backend)
    validate_safe_path(data_dir)
    if type(force) is not bool:
        raise Problem("force must be a boolean", 400)
    if timeout_seconds is not None and (type(timeout_seconds) is not int or not 10 <= timeout_seconds <= 600):
        raise Problem("timeout_seconds must be an integer between 10 and 600", 400)

    if migrated_from is not None:
        raise Problem(
            f"External download for legacy backend '{migrated_from}' is disabled. "
            f"Native MIT renderer '{canonical}' is built-in and ready with zero installation required.",
            status=410,
            code="legacy_backend_replaced",
            error_code="legacy_backend_replaced",
            backend=canonical,
            migrated_from=migrated_from,
            native=True,
            ready=True,
            license="MIT",
        )

    meta = NATIVE_BACKENDS[canonical]
    return {
        "backend": canonical,
        "display_name": meta["display_name"],
        "installed": True,
        "already_installed": True,
        "reused": True,
        "ready": True,
        "native": True,
        "managed": False,
        "shared_runtime": False,
        "license": meta["license"],
        "version": APP_VERSION,
        "message": f"Native MIT renderer '{canonical}' is built-in and ready with zero installation required.",
    }


def remove_backend(backend: str, *, data_dir: Path) -> dict[str, Any]:
    """Safely clean up leftover pre-v0.4.0 managed directories; protect built-in MIT engines and PATH binaries."""
    canonical, migrated_from = resolve_backend_name(backend)
    if migrated_from is None:
        raise Problem(
            f"Built-in native MIT renderer '{canonical}' cannot be removed. "
            "Pass a legacy runtime name (raea, ashen_core, openmontage, bloodshot) to clean up leftover directories.",
            status=409,
            code="builtin_engine_protected",
            error_code="builtin_engine_protected",
            backend=canonical,
        )

    legacy = migrated_from
    meta = _LEGACY_CLEANUP_META[legacy]
    install_root, locks_dir = _legacy_cleanup_root(legacy, data_dir)
    expected_parent = install_root.parent

    with engine_lock(locks_dir, legacy):
        _assert_no_active_renders(locks_dir, legacy)
        receipt = _read_verified_receipt(install_root, legacy)
        if receipt is None:
            if install_root.exists():
                raise Problem(
                    f"Refusing to remove '{install_root}' because it lacks a verified managed {RECEIPT_FILENAME} receipt.",
                    status=409,
                    code="unverified_install_directory",
                    error_code="unverified_install_directory",
                    backend=legacy,
                )
            for cmd in meta.get("path_candidates", (legacy,)):
                found, path_bin, _ = safe_which(cmd)
                if found:
                    raise Problem(
                        f"Cannot remove PATH-discovered binary for {legacy}; only verified managed installs can be removed.",
                        status=409,
                        code="path_install_protected",
                        error_code="path_install_protected",
                        backend=legacy,
                        path_detected=str(path_bin) if path_bin is not None else cmd,
                    )
            raise Problem(
                f"No leftover managed installation found on disk for legacy backend '{legacy}'.",
                status=404,
                code="not_installed",
                error_code="not_installed",
                backend=legacy,
            )

        safe_root = validate_safe_path(install_root)
        if safe_root.parent != expected_parent or safe_root.name != legacy:
            raise Problem("Refusing to remove unexpected directory target", 403, code="unsafe_remove_target")

        shutil.rmtree(safe_root)
        sibling_apps = [app for app in meta["shared_apps"] if app != "rocko-motion-studio"]
        warning = (
            f"Cleaned up legacy shared runtime '{legacy}' (replaced by native MIT '{canonical}'); "
            f"sibling apps: {', '.join(sibling_apps)}."
            if meta["shared"] and sibling_apps
            else ""
        )
        return {
            "backend": legacy,
            "migrated_to": canonical,
            "removed": True,
            "removed_path": str(safe_root),
            "shared_runtime": meta["shared"],
            "affected_apps": list(meta["shared_apps"]),
            "shared_impact_warning": warning,
        }


def probe_media_duration(media_path: Path) -> tuple[float | None, bool]:
    """Measure output video duration using ffprobe if available and safe."""
    found, ffprobe_path, _ = safe_which("ffprobe")
    if not found or ffprobe_path is None:
        return None, False
    try:
        res = run_bounded(
            [
                str(ffprobe_path),
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(validate_safe_path(media_path)),
            ],
            timeout=15,
        )
    except Problem:
        return None, False
    if res["returncode"] != 0:
        return None, False
    try:
        val = float(res["stdout"].strip())
    except ValueError:
        return None, False
    if not math.isfinite(val) or val < 0:
        return None, False
    return round(val, 3), True


def _verify_output_file(path: Path, job_dir: Path) -> tuple[int, str]:
    safe_out = validate_safe_path(path)
    if not safe_out.is_relative_to(job_dir):
        raise Problem("Render output escaped job directory", 403, code="unsafe_output_path")
    if not safe_out.is_file():
        raise Problem(f"Expected render output file was not produced: {safe_out.name}", 502, code="output_missing")
    size, digest = _sha256_file_streamed(safe_out)
    if size <= 0:
        raise Problem(f"Render output file is empty: {safe_out.name}", 502, code="output_empty")
    return size, digest


def execute_render(
    composition: dict[str, Any],
    *,
    backend: str,
    data_dir: Path,
    output_name: str = "out.mp4",
    tsx_source: str | None = None,
    run_check: bool = False,
    quality: str | None = DEFAULT_QUALITY,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    """Execute a live render job inside data/renders/<job_id>/ using a native MIT renderer."""
    canonical, migrated_from = resolve_backend_name(backend)
    if type(run_check) is not bool:
        raise Problem("run_check must be a boolean", 400)
    selected_quality = DEFAULT_QUALITY if quality is None else quality
    if not isinstance(selected_quality, str) or selected_quality not in QUALITY_PRESETS:
        raise Problem(
            f"quality must be one of: {', '.join(QUALITY_PRESETS)}",
            400,
            code="invalid_quality",
        )
    timeout = DEFAULT_RENDER_TIMEOUT if timeout_seconds is None else timeout_seconds
    if type(timeout) is not int or not 5 <= timeout <= MAX_RENDER_TIMEOUT:
        raise Problem(f"timeout_seconds must be an integer between 5 and {MAX_RENDER_TIMEOUT}", 400)
    safe_output_name = validate_filename(output_name, default_ext=".mp4")
    if tsx_source is not None:
        if not isinstance(tsx_source, str) or not tsx_source.strip():
            raise Problem("tsx_source must be a non-empty string", 400)
        if len(tsx_source.encode("utf-8")) > MAX_TSX_BYTES:
            raise Problem(f"tsx_source exceeds {MAX_TSX_BYTES} bytes", 413)

    safe_data = validate_safe_path(data_dir)
    prune_stale_locks_and_tmp(safe_data)
    locks_dir = validate_safe_path(resolve_local_runtimes_dir(safe_data) / "_locks")
    job_id = f"{canonical}-{uuid.uuid4().hex[:12]}"

    started = time.monotonic()
    with active_render_lock(locks_dir, canonical, job_id):
        renders_root = validate_safe_path(safe_data / "renders")
        job_dir = validate_safe_path(renders_root / job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        target_out = validate_safe_path(job_dir / safe_output_name)

        ffmpeg_ok, ffmpeg_path, _ = safe_which("ffmpeg")
        ff_bin = ffmpeg_path if (ffmpeg_ok and ffmpeg_path is not None) else None

        if canonical == "rocko_motion":
            raw = _native.render_rocko_motion(
                composition,
                job_dir,
                target_out,
                quality=selected_quality,
                run_check=run_check,
                tsx_source=tsx_source,
                timeout=timeout,
                ffmpeg_path=ff_bin,
                run_bounded=run_bounded,
            )
            if raw.get("check_failed"):
                raise Problem(
                    "Native rocko_motion pre-render check failed",
                    422,
                    code="check_failed",
                    job_id=job_id,
                    job_dir=str(job_dir),
                    check_result=raw["check_result"],
                )
        elif canonical == "rocko_3d":
            raw = _native.render_rocko_3d(
                composition,
                job_dir,
                target_out,
                quality=selected_quality,
                timeout=timeout,
                ffmpeg_path=ff_bin,
                run_bounded=run_bounded,
            )
        elif canonical == "rocko_montage":
            raw = _native.render_rocko_montage(
                composition,
                job_dir,
                target_out,
                quality=selected_quality,
                timeout=timeout,
                ffmpeg_path=ff_bin,
                run_bounded=run_bounded,
            )
        else:
            raw = _native.render_rocko_capture(
                composition,
                job_dir,
                target_out,
                quality=selected_quality,
                timeout=timeout,
                ffmpeg_path=ff_bin,
                run_bounded=run_bounded,
            )

        out_path = validate_safe_path(raw["output_path"])
        size_bytes, digest = _verify_output_file(out_path, job_dir)
        out_format = str(raw["output_format"])
        duration_sec = None
        measured = False
        if out_format in ("mp4", "webm", "gif"):
            duration_sec, measured = probe_media_duration(out_path)

        # Clean up intermediate PNG frames after verified video encode (keep storyboard.png & rocko_capture keyframes)
        frames_dir = validate_safe_path(raw["frames_dir"])
        if (
            out_format in ("mp4", "webm")
            and canonical != "rocko_capture"
            and frames_dir.is_relative_to(job_dir)
            and frames_dir.is_dir()
            and not frames_dir.is_symlink()
        ):
            for entry in frames_dir.iterdir():
                if entry.suffix.lower() == ".png" and entry.is_file() and not entry.is_symlink():
                    try:
                        entry.unlink(missing_ok=True)
                    except OSError:
                        pass
            try:
                if not any(frames_dir.iterdir()):
                    frames_dir.rmdir()
            except OSError:
                pass

        stdout_s, out_trunc = _truncate_text(raw.get("stdout", ""))
        stderr_s, err_trunc = _truncate_text(raw.get("stderr", ""))

        result: dict[str, Any] = {
            "job_id": job_id,
            "composition_id": composition["composition_id"],
            "revision": composition["revision"],
            "backend": canonical,
            "native": True,
            "renderer_used": raw["renderer_used"],
            "quality": selected_quality,
            "runtime_source": "builtin",
            "job_dir": str(job_dir),
            "output_path": str(out_path),
            "output_format": out_format,
            "size_bytes": size_bytes,
            "sha256": digest,
            "duration_seconds": duration_sec if measured and duration_sec is not None else composition["duration_seconds"],
            "duration_measured": measured,
            "composition_duration_seconds": composition["duration_seconds"],
            "mp4_encoded": bool(raw.get("mp4_encoded", False)),
            "frame_count": int(raw.get("frame_count", 0)),
            "frames_dir": str(raw["frames_dir"]),
            "project_files": list(raw.get("project_files", [])),
            "command": list(raw.get("command", [])),
            "stdout": stdout_s,
            "stderr": stderr_s,
            "logs_truncated": bool(raw.get("logs_truncated", False)) or out_trunc or err_trunc,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "license_disclosure": {
                "engine": canonical,
                "license": "MIT",
                "native": True,
            },
        }
        if migrated_from is not None:
            result["migrated_from"] = migrated_from
        if raw.get("fallback_reason"):
            result["fallback_reason"] = str(raw["fallback_reason"])
        if raw.get("storyboard_path") is not None:
            result["storyboard_path"] = str(raw["storyboard_path"])
        if raw.get("check_result") is not None:
            result["check_result"] = raw["check_result"]
        if raw.get("floor_findings"):
            result["floor_diagnostics"] = {
                "passed": True,
                "findings": raw["floor_findings"],
                "total_findings": len(raw["floor_findings"]),
            }
        return result
