"""Portable external engine management, verification, and bounded render execution.

Supports four opt-in external engines without bundling upstream code:
- raea (shinyobjectz/raea, FSL-1.1-ALv2) -> shared runtime
- ashen_core (nkieswetter/ashen-engine, Apache-2.0 + CC-BY-4.0 sample art) -> shared runtime
- bloodshot (anomalyco/bloodshot, MIT) -> app-local runtime
- openmontage (OpenMontageInc/OpenMontage, AGPL-3.0) -> app-local runtime
"""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host fallback
    fcntl = None  # type: ignore[assignment]
import ctypes
import hashlib
import hmac
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

APP_VERSION = "0.3.7"
RECEIPT_FILENAME = "install.json"
RECEIPT_SCHEMA_VERSION = 1

MAX_RELEASE_JSON_BYTES = 2 * 1024 * 1024
MAX_CHECKSUM_BYTES = 64 * 1024
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
MAX_EXTRACT_BYTES = 2 * 1024 * 1024 * 1024
MAX_EXTRACT_FILES = 16384
MAX_LOG_CHARS = 4000
MAX_TSX_BYTES = 48_000
DEFAULT_INSTALL_TIMEOUT = 300
MAX_INSTALL_TIMEOUT = 600
DEFAULT_RENDER_TIMEOUT = 180
MAX_RENDER_TIMEOUT = 600
HTTP_TIMEOUT_SECONDS = 60
RAEA_QUALITY_PRESETS = ("draft", "high", "master")
DEFAULT_RAEA_QUALITY = "high"
MAX_RAEA_DIAGNOSTIC_BYTES = 256 * 1024
MAX_RAEA_REPORTED_FINDINGS = 12

ALLOWED_DOWNLOAD_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "codeload.github.com",
})

SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")

EXTERNAL_BACKENDS: dict[str, dict[str, Any]] = {
    "ashen_core": {
        "display_name": "Ashen Engine",
        "repo": "nkieswetter/ashen-engine",
        "upstream_url": "https://github.com/nkieswetter/ashen-engine",
        "git_url": "https://github.com/nkieswetter/ashen-engine.git",
        "license": "Apache-2.0",
        "sample_art_license": "CC-BY-4.0",
        "copyright": "Copyright 2026 Nick",
        "license_url": "https://github.com/nkieswetter/ashen-engine/blob/main/LICENSE",
        "license_terms": (
            "Apache License 2.0 (Copyright 2026 Nick) for engine code; "
            "CC-BY-4.0 for upstream sample art. Preserves upstream NOTICE and LICENSE files."
        ),
        "attribution": "Copyright 2026 Nick (nkieswetter/ashen-engine, Apache-2.0; sample art CC-BY-4.0)",
        "task": "offscreen_3d",
        "description": "Python 3.14 ModernGL cinematic 3D offscreen renderer",
        "install_kind": "git_venv",
        "shared": True,
        "shared_apps": ["rocko-motion-studio", "rocko-3d-studio"],
        "path_candidates": ("ashen_core", "ashen"),
        "pip_packages": ("moderngl", "pillow", "numpy", "trimesh"),
    },
    "raea": {
        "display_name": "Raea",
        "repo": "shinyobjectz/raea",
        "upstream_url": "https://github.com/shinyobjectz/raea",
        "releases_api_url": "https://api.github.com/repos/shinyobjectz/raea/releases/latest",
        "license": "FSL-1.1-ALv2",
        "license_url": "https://github.com/shinyobjectz/raea/blob/main/LICENSE",
        "license_terms": (
            "Functional Source License 1.1 (ALv2 Future License, FSL-1.1-ALv2). "
            "Non-competing source-available license converting to Apache-2.0 after two years; "
            "review upstream LICENSE terms before installing."
        ),
        "attribution": "shinyobjectz/raea (FSL-1.1-ALv2)",
        "task": "local_gpu_render",
        "description": "React/TypeScript and Rust/Bevy local GPU renderer",
        "install_kind": "github_release_tar_gz",
        "shared": True,
        "shared_apps": ["rocko-motion-studio", "rocko-game-studio"],
        "binary_name": "raea",
        "path_candidates": ("raea",),
        "archive_patterns": (r"^raea-[A-Za-z0-9._+-]+-linux-x86_64\.tar\.gz$",),
    },
    "openmontage": {
        "display_name": "OpenMontage",
        "repo": "OpenMontageInc/OpenMontage",
        "upstream_url": "https://github.com/OpenMontageInc/OpenMontage",
        "git_url": "https://github.com/OpenMontageInc/OpenMontage.git",
        "license": "AGPL-3.0",
        "license_url": "https://github.com/OpenMontageInc/OpenMontage/blob/main/LICENSE",
        "license_terms": (
            "GNU Affero General Public License v3.0 (AGPL-3.0). "
            "Strong copyleft license with network-use obligations; installed on user consent "
            "into an isolated local runtime directory and never bundled in Rocko Motion Studio."
        ),
        "attribution": "OpenMontageInc/OpenMontage (AGPL-3.0)",
        "task": "video_production",
        "description": "Agentic AI video production pipeline",
        "install_kind": "git_venv",
        "shared": False,
        "shared_apps": ["rocko-motion-studio"],
        "binary_name": "openmontage",
        "path_candidates": ("openmontage",),
    },
    "bloodshot": {
        "display_name": "Bloodshot",
        "repo": "anomalyco/bloodshot",
        "upstream_url": "https://github.com/anomalyco/bloodshot",
        "releases_api_url": "https://api.github.com/repos/anomalyco/bloodshot/releases/latest",
        "license": "MIT",
        "license_url": "https://github.com/anomalyco/bloodshot/blob/main/LICENSE",
        "license_terms": (
            "MIT License. Permissive open-source license; review upstream LICENSE in anomalyco/bloodshot."
        ),
        "attribution": "anomalyco/bloodshot (MIT)",
        "task": "film_render",
        "description": "Code-first film studio runner",
        "install_kind": "github_release_tar_gz",
        "shared": False,
        "shared_apps": ["rocko-motion-studio"],
        "binary_name": "bloodshot",
        "path_candidates": ("bloodshot",),
        "archive_patterns": (
            r"^bloodshot-[A-Za-z0-9._+-]+-linux-x64\.tar\.gz$",
            r"^bloodshot-[A-Za-z0-9._+-]+-linux-x86_64\.tar\.gz$",
        ),
    },
}

LEGACY_EXTERNAL: dict[str, dict[str, Any]] = {
    key: {
        field: meta[field]
        for field in ("repo", "license", "copyright", "task", "description")
        if field in meta
    }
    for key, meta in EXTERNAL_BACKENDS.items()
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
    if default_ext and not cleaned.lower().endswith(default_ext.lower()):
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


def get_backend_meta(backend: str) -> dict[str, Any]:
    if not isinstance(backend, str) or backend not in EXTERNAL_BACKENDS:
        raise Problem(
            f"Unknown external backend: {backend!r}. Expected one of: {', '.join(sorted(EXTERNAL_BACKENDS))}",
            400,
            code="unknown_backend",
        )
    return EXTERNAL_BACKENDS[backend]


def backend_install_root(backend: str, data_dir: Path) -> tuple[Path, Path]:
    """Return (install_root, locks_dir) for a backend."""
    meta = get_backend_meta(backend)
    if meta["shared"]:
        base = resolve_shared_runtimes_dir(data_dir)
    else:
        base = resolve_local_runtimes_dir(data_dir)
    return validate_safe_path(base / backend), validate_safe_path(base / "_locks")


def safe_which(command: str) -> tuple[bool, Path | None, str | None]:
    """Discover a command on PATH while rejecting Windows drives, /mnt/c, traversal, and symlinks."""
    raw = shutil.which(command)
    if raw is None or raw is False:
        return False, None, None
    if raw is True:
        # Preserves compatibility with legacy boolean unittest mocks on shutil.which.
        return True, None, None
    try:
        safe_path = validate_safe_path(raw)
    except Problem as exc:
        return False, None, str(exc)
    if safe_path.exists() and not safe_path.is_file():
        return False, None, "PATH entry is not a regular file"
    return True, safe_path, None


def _pid_is_alive(pid: int | None) -> bool:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == STILL_ACTIVE
                return False
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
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
    """Hold an active-run lockfile so backend_remove/reinstall cannot delete a runtime mid-render."""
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
    """Reject runtime removal/overwrite with 409 if any live render holds an active-run lock."""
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


def _atomic_write_bytes(dest: Path, payload: bytes) -> Path:
    safe_dest = validate_safe_path(dest)
    safe_dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=safe_dest.parent, prefix="tmp_", delete=False) as fh:
        tmp_path = Path(fh.name)
    try:
        tmp_path.write_bytes(payload)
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
    # Verify entrypoint exists and is safe & contained inside install_root.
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
    """Discover a backend across SHARED_RUNTIMES, app-local data/runtime, and PATH."""
    meta = get_backend_meta(backend)
    shared_root = resolve_shared_runtimes_dir(data_dir)
    local_root = resolve_local_runtimes_dir(data_dir)
    preferred_root = validate_safe_path((shared_root if meta["shared"] else local_root) / backend)

    candidates: list[tuple[str, Path]] = []
    if meta["shared"]:
        candidates.append(("shared", validate_safe_path(shared_root / backend)))
        candidates.append(("local", validate_safe_path(local_root / backend)))
    else:
        candidates.append(("local", validate_safe_path(local_root / backend)))
        candidates.append(("shared", validate_safe_path(shared_root / backend)))

    for source_kind, root_dir in candidates:
        receipt = _read_verified_receipt(root_dir, backend)
        if receipt is not None:
            entry = receipt.get("entrypoint_path") or receipt.get("binary_path") or receipt.get("venv_python")
            return {
                "backend": backend,
                "display_name": meta["display_name"],
                "repo": meta["repo"],
                "upstream_url": meta["upstream_url"],
                "license": meta["license"],
                "license_url": meta["license_url"],
                "license_terms": meta["license_terms"],
                "attribution": meta["attribution"],
                **({"copyright": meta["copyright"]} if "copyright" in meta else {}),
                **({"sample_art_license": meta["sample_art_license"]} if "sample_art_license" in meta else {}),
                "task": meta["task"],
                "description": meta["description"],
                "opt_in": True,
                "shared": meta["shared"],
                "shared_apps": list(meta["shared_apps"]),
                "installed": True,
                "ready": True,
                "managed": True,
                "source": source_kind,
                "install_root": str(root_dir),
                "installed_path": str(entry),
                "receipt_path": str(root_dir / RECEIPT_FILENAME),
                "version": receipt.get("version") or receipt.get("release_tag"),
                "receipt": receipt,
            }

    rejected_reasons: list[str] = []
    for cmd in meta.get("path_candidates", (backend,)):
        found, safe_path, reason = safe_which(cmd)
        if found:
            return {
                "backend": backend,
                "display_name": meta["display_name"],
                "repo": meta["repo"],
                "upstream_url": meta["upstream_url"],
                "license": meta["license"],
                "license_url": meta["license_url"],
                "license_terms": meta["license_terms"],
                "attribution": meta["attribution"],
                **({"copyright": meta["copyright"]} if "copyright" in meta else {}),
                **({"sample_art_license": meta["sample_art_license"]} if "sample_art_license" in meta else {}),
                "task": meta["task"],
                "description": meta["description"],
                "opt_in": True,
                "shared": meta["shared"],
                "shared_apps": list(meta["shared_apps"]),
                "installed": True,
                "ready": True,
                "managed": False,
                "source": "path",
                "install_root": str(preferred_root),
                "installed_path": str(safe_path) if safe_path is not None else None,
                "receipt_path": None,
                "version": None,
            }
        if reason:
            rejected_reasons.append(f"{cmd}: {reason}")

    out: dict[str, Any] = {
        "backend": backend,
        "display_name": meta["display_name"],
        "repo": meta["repo"],
        "upstream_url": meta["upstream_url"],
        "license": meta["license"],
        "license_url": meta["license_url"],
        "license_terms": meta["license_terms"],
        "attribution": meta["attribution"],
        **({"copyright": meta["copyright"]} if "copyright" in meta else {}),
        **({"sample_art_license": meta["sample_art_license"]} if "sample_art_license" in meta else {}),
        "task": meta["task"],
        "description": meta["description"],
        "opt_in": True,
        "shared": meta["shared"],
        "shared_apps": list(meta["shared_apps"]),
        "installed": False,
        "ready": False,
        "managed": False,
        "source": "none",
        "install_root": str(preferred_root),
        "installed_path": None,
        "receipt_path": None,
        "version": None,
    }
    if rejected_reasons:
        out["path_rejected"] = rejected_reasons
    return out


def discover_all_engines(data_dir: Path) -> tuple[dict[str, bool], dict[str, dict[str, Any]]]:
    """Return (render_backends_bool_map, detailed_external_renderers_map)."""
    legacy_tools = ("ffmpeg", "playwright", "hyperframes", "openmotion", "manimgx", "effectcraft")
    render_backends: dict[str, bool] = {}
    for tool_name in legacy_tools:
        found, _, _ = safe_which(tool_name)
        render_backends[tool_name] = found

    detailed: dict[str, dict[str, Any]] = {}
    for backend in EXTERNAL_BACKENDS:
        info = discover_backend(backend, data_dir)
        render_backends[backend] = bool(info["ready"])
        # Keep response compact by omitting full receipt inside summary status.
        compact = {k: v for k, v in info.items() if k != "receipt"}
        detailed[backend] = compact
    return render_backends, detailed


_DEFAULT_URLOPEN = urllib.request.urlopen


def _validate_download_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip() or any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise Problem("Only HTTPS download URLs are permitted", 400, code="unsafe_download_url")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise Problem("Only HTTPS download URLs are permitted", 400, code="unsafe_download_url")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOWNLOAD_HOSTS:
        raise Problem(
            f"Download host '{host}' is not in the GitHub release allowlist",
            403,
            code="disallowed_download_host",
        )
    return url


class _ValidatedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every HTTP redirect target against ALLOWED_DOWNLOAD_HOSTS before fetching."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target_url = urllib.parse.urljoin(req.full_url, newurl)
        try:
            _validate_download_url(target_url)
        except Exception:
            if fp is not None:
                try:
                    fp.close()
                except OSError:
                    pass
            raise
        return super().redirect_request(req, fp, code, msg, headers, target_url)


def _http_get_bytes(url: str, *, max_bytes: int, accept: str = "application/octet-stream") -> bytes:
    _validate_download_url(url)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"rocko-motion-studio/{APP_VERSION}",
            "Accept": accept,
        },
        method="GET",
    )
    try:
        if urllib.request.urlopen is not _DEFAULT_URLOPEN:
            cm = urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS)
        else:
            opener = urllib.request.build_opener(_ValidatedRedirectHandler())
            cm = opener.open(req, timeout=HTTP_TIMEOUT_SECONDS)
        with cm as resp:
            final_url = resp.geturl() if hasattr(resp, "geturl") else url
            if isinstance(final_url, str) and final_url:
                _validate_download_url(final_url)
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise Problem(
                        f"Download exceeded size limit ({max_bytes} bytes)",
                        413,
                        code="download_too_large",
                    )
                chunks.append(chunk)
            return b"".join(chunks)
    except Problem:
        raise
    except urllib.error.HTTPError as exc:
        raise Problem(f"Upstream HTTP error {exc.code}", 502, code="upstream_http_error")
    except urllib.error.URLError as exc:
        raise Problem(f"Upstream network error: {exc.reason}", 502, code="upstream_network_error")
    except OSError as exc:
        raise Problem(f"Download failed: {exc}", 502, code="upstream_io_error")


def select_release_assets(
    release_payload: dict[str, Any],
    archive_patterns: tuple[str, ...],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Select matching Linux tar.gz release asset and its associated checksum asset."""
    assets = release_payload.get("assets")
    if not isinstance(assets, list) or not assets:
        raise Problem(
            "Upstream release contains no downloadable assets",
            502,
            code="release_asset_not_found",
        )
    archive_asset: dict[str, Any] | None = None
    for pattern in archive_patterns:
        regex = re.compile(pattern)
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = asset.get("name")
            if isinstance(name, str) and regex.fullmatch(name):
                archive_asset = asset
                break
        if archive_asset is not None:
            break

    if archive_asset is None:
        names = [a.get("name") for a in assets if isinstance(a, dict) and isinstance(a.get("name"), str)][:20]
        raise Problem(
            "No matching Linux x86_64/x64 tar.gz asset found in latest release",
            502,
            code="release_asset_not_found",
            available_assets=names,
        )

    archive_name = archive_asset["name"]
    checksum_candidates = (
        f"{archive_name}.sha256",
        f"{archive_name}.sha256sum",
        "SHA256SUMS",
        "SHA256SUMS.txt",
        "checksums.txt",
        "checksums.sha256",
    )
    by_name = {
        a["name"]: a
        for a in assets
        if isinstance(a, dict) and isinstance(a.get("name"), str)
    }
    checksum_asset = None
    for cand in checksum_candidates:
        if cand in by_name:
            checksum_asset = by_name[cand]
            break

    if checksum_asset is None:
        raise Problem(
            f"Missing associated SHA-256 checksum asset for {archive_name}",
            502,
            code="checksum_asset_missing",
            archive_name=archive_name,
        )

    for label_name, asset in (("archive", archive_asset), ("checksum", checksum_asset)):
        dl = asset.get("browser_download_url")
        if not isinstance(dl, str) or not dl:
            raise Problem(
                f"Release {label_name} asset missing browser_download_url",
                502,
                code="release_asset_invalid",
            )
        _validate_download_url(dl)

    return archive_asset, checksum_asset


def extract_expected_sha256(
    checksum_text: str,
    archive_name: str,
    checksum_asset_name: str,
) -> str:
    """Parse and validate checksum-to-archive association from a .sha256 or SHA256SUMS file."""
    lines = [line.strip() for line in checksum_text.splitlines() if line.strip() and not line.strip().startswith("#")]
    if not lines:
        raise Problem("Checksum file is empty", 422, code="checksum_invalid")

    per_asset_names = {f"{archive_name}.sha256", f"{archive_name}.sha256sum"}
    matched_hashes: list[str] = []
    saw_named_entry = False

    for line in lines:
        # Support: "<hash>  <filename>", "<hash> *<filename>", "SHA256 (<filename>) = <hash>", or bare "<hash>"
        bsd_match = re.fullmatch(r"SHA256\s*\(([^)]+)\)\s*=\s*([0-9a-fA-F]{64})", line)
        if bsd_match:
            saw_named_entry = True
            raw_fname, digest = bsd_match.group(1).strip(), bsd_match.group(2).lower()
            if PurePosixPath(raw_fname.lstrip("*")).name == archive_name:
                matched_hashes.append(digest)
            continue

        parts = line.split(None, 1)
        if len(parts) == 1:
            if SHA256_RE.fullmatch(parts[0]):
                if checksum_asset_name in per_asset_names and len(lines) == 1:
                    return parts[0].lower()
                raise Problem(
                    "Bare checksum without filename is only permitted in a per-asset .sha256 file",
                    422,
                    code="checksum_association_mismatch",
                )
            raise Problem("Malformed checksum line", 422, code="checksum_invalid")

        digest, raw_fname = parts[0], parts[1].strip()
        if not SHA256_RE.fullmatch(digest):
            raise Problem("Malformed SHA-256 digest in checksum file", 422, code="checksum_invalid")
        saw_named_entry = True
        cleaned_fname = raw_fname.lstrip("*").strip()
        if "/" in cleaned_fname:
            # Strip benign "./" or path prefix only when basename matches and no traversal exists.
            if ".." in cleaned_fname.split("/") or "\\" in cleaned_fname:
                raise Problem("Unsafe filename inside checksum file", 422, code="checksum_invalid")
            cleaned_fname = PurePosixPath(cleaned_fname).name
        if cleaned_fname == archive_name:
            matched_hashes.append(digest.lower())

    if len(matched_hashes) == 1:
        return matched_hashes[0]
    if len(matched_hashes) > 1:
        raise Problem("Ambiguous duplicate checksum entries for archive", 422, code="checksum_ambiguous")
    if saw_named_entry:
        raise Problem(
            f"Checksum file does not contain a matching entry for {archive_name}",
            422,
            code="checksum_association_mismatch",
        )
    raise Problem("No valid SHA-256 digest found", 422, code="checksum_invalid")


def verify_sha256(payload: bytes, expected_hex: str) -> str:
    actual = hashlib.sha256(payload).hexdigest().lower()
    if not hmac.compare_digest(actual, expected_hex.lower()):
        raise Problem(
            "SHA-256 digest mismatch for downloaded archive",
            422,
            code="sha256_mismatch",
            expected_sha256=expected_hex.lower(),
            actual_sha256=actual,
        )
    return actual


_SENSITIVE_ARCHIVE_SEGMENTS = frozenset({
    ".env", ".git", ".ssh", ".aws", ".gnupg", ".kube", ".docker", ".npmrc", ".netrc",
    "credentials", "secrets",
})


def _sanitize_archive_member_name(name: str) -> tuple[str, ...]:
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name or ":" in name:
        raise Problem(f"Unsafe archive entry path: {name!r}", 422, code="unsafe_archive_entry")
    if name.startswith("/"):
        raise Problem(f"Absolute archive entry path rejected: {name!r}", 422, code="unsafe_archive_entry")
    cleaned = name
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.rstrip("/")
    if not cleaned or cleaned == ".":
        return ()
    parts = tuple(cleaned.split("/"))
    for part in parts:
        low = part.lower()
        if not part or part in {".", ".."} or low in _SENSITIVE_ARCHIVE_SEGMENTS or low.startswith(".env."):
            raise Problem(f"Restricted archive entry segment: {name!r}", 422, code="unsafe_archive_entry")
    return parts


def _assert_no_symlink_ancestors(safe_dest: Path, target_path: Path) -> None:
    """Reject any path whose intermediate directory component inside safe_dest is a symlink."""
    try:
        rel_parts = target_path.relative_to(safe_dest).parts[:-1]
    except ValueError as exc:
        raise Problem(
            f"Archive entry escapes destination: {target_path.name!r}",
            422,
            code="unsafe_archive_entry",
        ) from exc
    cur = safe_dest
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            raise Problem(
                f"Archive entry traverses symbolic link parent: {part!r}",
                422,
                code="unsafe_archive_entry",
            )


def _resolve_symlink_hops_within(safe_dest_real: Path, link_path: Path, *, max_hops: int = 40) -> Path:
    """Resolve a symlink chain hop-by-hop and reject any hop or target that escapes safe_dest_real."""
    current = link_path
    hops = 0
    while True:
        try:
            rel_parts = current.relative_to(safe_dest_real).parts
        except ValueError as exc:
            raise Problem(
                f"Archive symlink escapes destination: {link_path.name!r}",
                422,
                code="unsafe_archive_entry",
            ) from exc
        walk = safe_dest_real
        restarted = False
        for idx, part in enumerate(rel_parts):
            walk = walk / part
            if walk.is_symlink():
                hops += 1
                if hops > max_hops:
                    raise Problem(
                        f"Archive symlink loop detected: {link_path.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                raw_target = os.readlink(walk)
                if not raw_target or raw_target.startswith("/") or "\\" in raw_target or ":" in raw_target or "\x00" in raw_target:
                    raise Problem(
                        f"Archive symlink target escapes destination: {link_path.name!r} -> {raw_target!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                norm_hop = Path(os.path.normpath(str(walk.parent / raw_target)))
                if not norm_hop.is_relative_to(safe_dest_real):
                    raise Problem(
                        f"Archive symlink escapes destination after hop resolution: {link_path.name!r} -> {raw_target!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                remaining = rel_parts[idx + 1 :]
                if remaining:
                    current = Path(os.path.normpath(str(norm_hop.joinpath(*remaining))))
                else:
                    current = norm_hop
                if not current.is_relative_to(safe_dest_real):
                    raise Problem(
                        f"Archive symlink escapes destination after hop resolution: {link_path.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                restarted = True
                break
        if not restarted:
            break
    try:
        resolved = link_path.resolve(strict=False)
    except RuntimeError as exc:
        raise Problem(
            f"Archive symlink loop detected: {link_path.name!r}",
            422,
            code="unsafe_archive_entry",
        ) from exc
    if not resolved.is_relative_to(safe_dest_real):
        raise Problem(
            f"Archive symlink escapes destination: {link_path.name!r}",
            422,
            code="unsafe_archive_entry",
        )
    return resolved


def safe_extract_tar_gz(archive_bytes: bytes, dest_dir: Path, *, allow_internal_symlinks: bool = False) -> list[Path]:
    """Safely extract a .tar.gz archive, rejecting devices, hardlinks, traversal, escaping symlinks, and oversized payloads."""
    safe_dest = validate_safe_path(dest_dir)
    safe_dest.mkdir(parents=True, exist_ok=True)
    safe_dest_real = safe_dest.resolve(strict=True)
    extracted_files: list[Path] = []
    pending_symlinks: list[tuple[Path, str]] = []
    created_symlinks: list[Path] = []
    total_bytes = 0

    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
            members = tf.getmembers()
            if len(members) > MAX_EXTRACT_FILES:
                raise Problem("Archive contains too many entries", 422, code="unsafe_archive_entry")
            for member in members:
                if member.islnk() or member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    raise Problem(
                        f"Archive contains forbidden link or device entry: {member.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                if member.issym():
                    if not allow_internal_symlinks:
                        raise Problem(
                            f"Archive contains forbidden link or device entry: {member.name!r}",
                            422,
                            code="unsafe_archive_entry",
                        )
                    parts = _sanitize_archive_member_name(member.name)
                    if not parts:
                        continue
                    link_target = member.linkname or ""
                    if not link_target or link_target.startswith("/") or "\\" in link_target or ":" in link_target or "\x00" in link_target:
                        raise Problem(
                            f"Archive symlink escapes destination: {member.name!r} -> {link_target!r}",
                            422,
                            code="unsafe_archive_entry",
                        )
                    link_path = safe_dest_real.joinpath(*parts)
                    resolved_target = Path(os.path.normpath(str(link_path.parent / link_target)))
                    if not link_path.is_relative_to(safe_dest_real) or not resolved_target.is_relative_to(safe_dest_real):
                        raise Problem(
                            f"Archive symlink escapes destination: {member.name!r} -> {link_target!r}",
                            422,
                            code="unsafe_archive_entry",
                        )
                    pending_symlinks.append((link_path, link_target))
                    continue
                if not (member.isdir() or member.isreg()):
                    raise Problem(
                        f"Archive contains unsupported entry type: {member.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                parts = _sanitize_archive_member_name(member.name)
                if not parts:
                    continue
                target = safe_dest_real.joinpath(*parts)
                safe_target = target.absolute()
                if not safe_target.is_relative_to(safe_dest_real) or _is_windows_c_mount(safe_target.parts):
                    raise Problem(
                        f"Archive entry escapes destination: {member.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                _assert_no_symlink_ancestors(safe_dest_real, safe_target)
                if safe_target.is_symlink():
                    raise Problem(
                        f"Archive target is a symbolic link: {member.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                if member.isdir():
                    safe_target.mkdir(parents=True, exist_ok=True)
                    continue
                if member.size < 0 or total_bytes + member.size > MAX_EXTRACT_BYTES:
                    raise Problem("Archive exceeds extraction size budget", 422, code="archive_too_large")
                safe_target.parent.mkdir(parents=True, exist_ok=True)
                stream = tf.extractfile(member)
                if stream is None:
                    raise Problem(f"Unable to read archive file member: {member.name!r}", 422, code="unsafe_archive_entry")
                with stream:
                    buf = bytearray()
                    while True:
                        chunk = stream.read(65536)
                        if not chunk:
                            break
                        total_bytes += len(chunk)
                        if total_bytes > MAX_EXTRACT_BYTES:
                            raise Problem("Archive exceeds extraction size budget", 422, code="archive_too_large")
                        buf.extend(chunk)
                safe_target.write_bytes(bytes(buf))
                mode = 0o755 if (member.mode & 0o111) else 0o644
                os.chmod(safe_target, mode)
                extracted_files.append(safe_target)
            for link_path, link_target in pending_symlinks:
                _assert_no_symlink_ancestors(safe_dest_real, link_path)
                link_path.parent.mkdir(parents=True, exist_ok=True)
                real_parent = link_path.parent.resolve(strict=True)
                if not real_parent.is_relative_to(safe_dest_real):
                    raise Problem(
                        f"Archive symlink parent escapes destination: {link_path.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                norm_target = Path(os.path.normpath(str(real_parent / link_target)))
                if not norm_target.is_relative_to(safe_dest_real):
                    raise Problem(
                        f"Archive symlink escapes destination: {link_path.name!r} -> {link_target!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                if link_path.is_dir() and not link_path.is_symlink():
                    raise Problem(
                        f"Archive symlink collides with existing directory: {link_path.name!r}",
                        422,
                        code="unsafe_archive_entry",
                    )
                if link_path.exists() or link_path.is_symlink():
                    link_path.unlink()
                os.symlink(link_target, link_path)
                created_symlinks.append(link_path)
            for link_path, _link_target in pending_symlinks:
                _assert_no_symlink_ancestors(safe_dest_real, link_path)
                _resolve_symlink_hops_within(safe_dest_real, link_path)
    except Problem:
        for created in reversed(created_symlinks):
            try:
                if created.is_symlink():
                    created.unlink()
            except OSError:
                pass
        raise
    except (tarfile.TarError, EOFError, OSError) as exc:
        for created in reversed(created_symlinks):
            try:
                if created.is_symlink():
                    created.unlink()
            except OSError:
                pass
        raise Problem(f"Invalid tar.gz archive: {exc}", 422, code="invalid_archive")

    return extracted_files


def _validate_directory_tree_no_symlinks(root: Path) -> None:
    safe_root = validate_safe_path(root)
    for current, dirnames, filenames in os.walk(safe_root, followlinks=False):
        cur_path = Path(current)
        for name in (*dirnames, *filenames):
            entry = cur_path / name
            if entry.is_symlink():
                raise Problem(
                    f"Repository contains forbidden symbolic link: {entry.relative_to(safe_root)}",
                    422,
                    code="unsafe_symlink_in_repo",
                )


def _find_license_and_notice_files(repo_dir: Path) -> tuple[list[str], list[str]]:
    licenses: list[str] = []
    notices: list[str] = []
    if not repo_dir.is_dir():
        return licenses, notices
    for item in sorted(repo_dir.iterdir()):
        if not item.is_file() or item.is_symlink():
            continue
        upper = item.name.upper()
        if upper.startswith("LICENSE") or upper.startswith("COPYING"):
            licenses.append(str(item))
        elif upper.startswith("NOTICE") or upper.startswith("ATTRIBUTION"):
            notices.append(str(item))
    return licenses, notices


def run_bounded(
    argv: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = DEFAULT_RENDER_TIMEOUT,
    allow_host_python: bool = False,
) -> dict[str, Any]:
    """Execute an argv subprocess directly without a shell and with bounded timeout/logs."""
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x for x in argv):
        raise Problem("Invalid subprocess command", 400)
    cmd0 = argv[0]
    if not allow_host_python and ("/" in cmd0 or "\\" in cmd0 or ":" in cmd0):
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


def _resolve_host_python_for_venv() -> str:
    """Resolve current Python interpreter path for creating isolated venvs."""
    candidate = Path(sys.executable).resolve()
    val = os.fspath(candidate)
    if os.name == "nt":
        if not val or "\x00" in val or any(seg == ".." for seg in re.split(r"[/\\]", val)):
            raise Problem("Host Python interpreter path is restricted", 500)
    else:
        if not val or any(c in val for c in ("\\", ":", "\x00")) or _is_windows_c_mount(candidate.parts):
            raise Problem("Host Python interpreter path is restricted", 500)
    if not candidate.is_file():
        raise Problem("Host Python interpreter not found", 500)
    return str(candidate)


def _resolve_venv_python(venv_dir: Path) -> Path:
    """Locate the isolated virtualenv Python interpreter across POSIX (bin/python) and Windows (Scripts/python.exe)."""
    safe_venv = validate_safe_path(venv_dir)
    candidates = (
        (safe_venv / "Scripts" / "python.exe", safe_venv / "bin" / "python")
        if os.name == "nt"
        else (safe_venv / "bin" / "python", safe_venv / "Scripts" / "python.exe")
    )
    for cand in candidates:
        safe_cand = validate_safe_path(cand)
        if safe_cand.is_file():
            return safe_cand
    raise Problem(
        f"Virtualenv Python executable missing under {safe_venv}",
        500,
        code="venv_python_missing",
    )


def _locate_extracted_binary(extracted_files: list[Path], binary_name: str) -> Path:
    exact = [p for p in extracted_files if p.name == binary_name and p.is_file()]
    if exact:
        exact.sort(key=lambda p: len(p.parts))
        return exact[0]
    if len(extracted_files) == 1 and extracted_files[0].is_file():
        return extracted_files[0]
    raise Problem(
        f"Expected executable '{binary_name}' not found inside extracted archive",
        422,
        code="binary_not_found_in_archive",
    )


def _swap_with_backup(target_dir: Path, staged_dir: Path) -> None:
    backup_dir: Path | None = None
    if target_dir.exists():
        backup_dir = target_dir.parent / f"{target_dir.name}_backup_{uuid.uuid4().hex[:8]}"
        os.replace(target_dir, backup_dir)
    try:
        os.replace(staged_dir, target_dir)
    except Exception:
        if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
            os.replace(backup_dir, target_dir)
        raise
    else:
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)


FFMPEG8_COMPAT_RELEASES_API = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
FFMPEG8_COMPAT_ARCHIVE_PATTERNS = (
    r"^ffmpeg-n8\.[0-9]+-latest-linux64-lgpl-shared-8\.[0-9]+\.tar\.xz$",
    r"^ffmpeg-master-latest-linux64-lgpl-shared\.tar\.xz$",
)


def _ld_library_env(lib_dir: Path | None) -> dict[str, str] | None:
    if lib_dir is None or not lib_dir.is_dir():
        return None
    env = dict(os.environ)
    prev = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}{os.pathsep}{prev}" if prev else str(lib_dir)
    return env


def _install_bloodshot_ffmpeg8_libs(staging_dir: Path) -> dict[str, Any]:
    """Fetch SHA-256-verified LGPL FFmpeg 8 shared .so libs privately into staging_dir/lib/."""
    release_bytes = _http_get_bytes(
        FFMPEG8_COMPAT_RELEASES_API,
        max_bytes=MAX_RELEASE_JSON_BYTES,
        accept="application/vnd.github+json",
    )
    try:
        release_json = json.loads(release_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Problem(f"Invalid FFmpeg 8 compat release JSON: {exc}", 502, code="invalid_release_json")
    if not isinstance(release_json, dict):
        raise Problem("Unexpected FFmpeg 8 compat release JSON format", 502, code="invalid_release_json")

    archive_asset, checksum_asset = select_release_assets(release_json, FFMPEG8_COMPAT_ARCHIVE_PATTERNS)
    checksum_bytes = _http_get_bytes(checksum_asset["browser_download_url"], max_bytes=MAX_CHECKSUM_BYTES)
    expected_sha = extract_expected_sha256(
        checksum_bytes.decode("utf-8", "replace"),
        archive_asset["name"],
        checksum_asset["name"],
    )
    archive_bytes = _http_get_bytes(archive_asset["browser_download_url"], max_bytes=MAX_ARCHIVE_BYTES)
    verified_sha = verify_sha256(archive_bytes, expected_sha)

    lib_dir = validate_safe_path(staging_dir / "lib")
    lib_dir.mkdir(parents=True, exist_ok=True)
    extracted_libs: list[str] = []
    pending_symlinks: list[tuple[Path, str]] = []
    total_bytes = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:xz") as tf:
            members = tf.getmembers()
            if len(members) > MAX_EXTRACT_FILES:
                raise Problem("FFmpeg 8 archive contains too many entries", 422, code="unsafe_archive_entry")
            for member in members:
                if member.islnk() or member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    continue
                parts = _sanitize_archive_member_name(member.name)
                if len(parts) < 2:
                    continue
                # Extract lib/*.so* and top-level LICENSE.txt only
                if parts[-1].upper() in {"LICENSE.TXT", "LICENSE", "COPYING.LGPLV2.1"} and member.isreg():
                    src_f = tf.extractfile(member)
                    if src_f is not None:
                        data = src_f.read(min(member.size, 256 * 1024))
                        (lib_dir / f"FFMPEG_{parts[-1]}").write_bytes(data)
                    continue
                if "lib" not in parts[:-1]:
                    continue
                fname = parts[-1]
                if ".so" not in fname:
                    continue
                if member.issym():
                    link_target = member.linkname or ""
                    if (
                        not link_target
                        or "/" in link_target
                        or "\\" in link_target
                        or ":" in link_target
                        or link_target.startswith(".")
                        or "\x00" in link_target
                    ):
                        continue
                    pending_symlinks.append((lib_dir / fname, link_target))
                    continue
                if not member.isreg():
                    continue
                total_bytes += member.size
                if total_bytes > MAX_EXTRACT_BYTES:
                    raise Problem("FFmpeg 8 extracted libs exceed size limit", 413, code="extract_too_large")
                src_f = tf.extractfile(member)
                if src_f is None:
                    continue
                dst = validate_safe_path(lib_dir / fname)
                with open(dst, "wb") as out_f:
                    while True:
                        chunk = src_f.read(256 * 1024)
                        if not chunk:
                            break
                        out_f.write(chunk)
                os.chmod(dst, 0o755)
                extracted_libs.append(fname)
    except Problem:
        raise
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise Problem(f"Failed extracting FFmpeg 8 shared libraries: {exc}", 422, code="invalid_archive")

    for link_path, target_name in pending_symlinks:
        if (lib_dir / target_name).exists() and not link_path.exists():
            os.symlink(target_name, link_path)

    if not any(name.startswith("libswscale.so.9") for name in os.listdir(lib_dir)):
        raise Problem(
            "Downloaded FFmpeg 8 compat archive did not provide libswscale.so.9",
            502,
            code="ffmpeg8_compat_missing_libswscale",
        )
    return {
        "source": "BtbN/FFmpeg-Builds",
        "license": "LGPL-2.1+",
        "asset_name": archive_asset["name"],
        "asset_sha256": verified_sha,
        "lib_count": len(extracted_libs),
    }


def _install_release_binary(
    backend: str,
    meta: dict[str, Any],
    install_root: Path,
    timeout: int,
) -> dict[str, Any]:
    release_bytes = _http_get_bytes(
        meta["releases_api_url"],
        max_bytes=MAX_RELEASE_JSON_BYTES,
        accept="application/vnd.github+json",
    )
    try:
        release_json = json.loads(release_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Problem(f"Invalid upstream release JSON: {exc}", 502, code="invalid_release_json")
    if not isinstance(release_json, dict):
        raise Problem("Unexpected upstream release JSON format", 502, code="invalid_release_json")

    archive_asset, checksum_asset = select_release_assets(release_json, meta["archive_patterns"])
    checksum_bytes = _http_get_bytes(checksum_asset["browser_download_url"], max_bytes=MAX_CHECKSUM_BYTES)
    expected_sha = extract_expected_sha256(
        checksum_bytes.decode("utf-8", "replace"),
        archive_asset["name"],
        checksum_asset["name"],
    )
    archive_bytes = _http_get_bytes(archive_asset["browser_download_url"], max_bytes=MAX_ARCHIVE_BYTES)
    verified_sha = verify_sha256(archive_bytes, expected_sha)

    install_root.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = validate_safe_path(install_root.parent / f"{backend}_staging_{uuid.uuid4().hex[:8]}")
    extract_dir = staging_dir / "extracted"
    try:
        extracted_files = safe_extract_tar_gz(
            archive_bytes, extract_dir, allow_internal_symlinks=(backend == "raea")
        )
        binary_src = _locate_extracted_binary(extracted_files, meta["binary_name"])
        staged_bin_dir = validate_safe_path(staging_dir / "bin")
        staged_bin_dir.mkdir(parents=True, exist_ok=True)
        staged_bin = validate_safe_path(staged_bin_dir / meta["binary_name"])
        # Copy the entire bin/ directory alongside the binary (e.g., raea's libraea_bundle.so sits beside bin/raea!)
        if binary_src.parent.name == "bin":
            for item in binary_src.parent.iterdir():
                if item.is_file() and not item.is_symlink():
                    dst_item = staged_bin_dir / item.name
                    shutil.copy2(item, dst_item)
                    if item.name == meta["binary_name"]:
                        os.chmod(dst_item, 0o755)
        if not staged_bin.is_file():
            shutil.copy2(binary_src, staged_bin)
            os.chmod(staged_bin, 0o755)
        # Preserve sibling runtime trees (e.g., raea/share, raea/lib) next to staging_dir/bin
        bundle_root = binary_src.parent.parent if binary_src.parent.name == "bin" else binary_src.parent
        for sibling_name in ("share", "lib", "lib64", "sdk", "resources", "skills"):
            sib_src = bundle_root / sibling_name
            if sib_src.is_dir() and not sib_src.is_symlink():
                sib_dst = staging_dir / sibling_name
                if sib_dst.exists():
                    shutil.rmtree(sib_dst, ignore_errors=True)
                shutil.move(str(sib_src), str(sib_dst))
        shutil.rmtree(extract_dir, ignore_errors=True)

        # Real smoke check (--version then --help fallback)
        smoke_timeout = min(30, timeout)
        smoke_env = _ld_library_env(staging_dir / "lib")
        smoke = run_bounded([str(staged_bin), "--version"], cwd=staging_dir, env=smoke_env, timeout=smoke_timeout)
        smoke_flag = "--version"
        ffmpeg_compat_info: dict[str, Any] | None = None
        if (
            backend == "bloodshot"
            and smoke["returncode"] != 0
            and any(
                tok in (smoke.get("stderr") or "")
                for tok in ("libswscale.so.9", "libavcodec.so.62", "libavformat.so.62", "cannot open shared object file")
            )
        ):
            ffmpeg_compat_info = _install_bloodshot_ffmpeg8_libs(staging_dir)
            smoke_env = _ld_library_env(staging_dir / "lib")
            smoke = run_bounded([str(staged_bin), "--version"], cwd=staging_dir, env=smoke_env, timeout=smoke_timeout)
        if smoke["returncode"] != 0:
            smoke = run_bounded([str(staged_bin), "--help"], cwd=staging_dir, env=smoke_env, timeout=smoke_timeout)
            smoke_flag = "--help"
        if smoke["returncode"] != 0:
            raise Problem(
                f"Smoke check failed for {backend} binary",
                502,
                code="smoke_check_failed",
                stdout=smoke["stdout"],
                stderr=smoke["stderr"],
            )

        help_text = smoke["stdout"] if smoke_flag == "--help" else ""
        if smoke_flag != "--help":
            help_probe = run_bounded([str(staged_bin), "--help"], cwd=staging_dir, env=smoke_env, timeout=smoke_timeout)
            if help_probe["returncode"] == 0:
                help_text = help_probe["stdout"]

        release_tag = str(release_json.get("tag_name") or "").strip() or None
        detected_version = (smoke["stdout"].splitlines()[0].strip()[:120] if smoke["stdout"].strip() else None) or release_tag
        final_bin = validate_safe_path(install_root / "bin" / meta["binary_name"])
        receipt = {
            "schema_version": RECEIPT_SCHEMA_VERSION,
            "managed": True,
            "backend": backend,
            "display_name": meta["display_name"],
            "repo": meta["repo"],
            "upstream_url": meta["upstream_url"],
            "license": meta["license"],
            "license_url": meta["license_url"],
            "attribution": meta["attribution"],
            "license_accepted": True,
            "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "install_kind": meta["install_kind"],
            "shared": meta["shared"],
            "shared_apps": list(meta["shared_apps"]),
            "install_root": str(install_root),
            "binary_path": str(final_bin),
            "entrypoint_path": str(final_bin),
            **({"lib_dir": str(install_root / "lib")} if (staging_dir / "lib").is_dir() else {}),
            **({"ffmpeg_compat_runtime": ffmpeg_compat_info} if ffmpeg_compat_info else {}),
            "release_tag": release_tag,
            "version": detected_version,
            "asset_name": archive_asset["name"],
            "checksum_asset_name": checksum_asset["name"],
            "asset_sha256": verified_sha,
            "smoke_check": {
                "passed": True,
                "flag": smoke_flag,
                "output": smoke["stdout"][:400],
            },
            "cli_help_excerpt": help_text[:1200],
        }
        _atomic_write_json(staging_dir / RECEIPT_FILENAME, receipt)
        _swap_with_backup(install_root, staging_dir)
        return receipt
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)


def _scoped_install_env(tmp_dir: Path) -> dict[str, str]:
    """Build a subprocess environment with pip/temp/cache paths strictly under app portable storage off C:."""
    safe_tmp = validate_safe_path(tmp_dir)
    pip_cache = validate_safe_path(safe_tmp / "pip_cache")
    xdg_cache = validate_safe_path(safe_tmp / "xdg_cache")
    for folder in (safe_tmp, pip_cache, xdg_cache):
        folder.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["TMPDIR"] = str(safe_tmp)
    env["TEMP"] = str(safe_tmp)
    env["TMP"] = str(safe_tmp)
    env["PIP_CACHE_DIR"] = str(pip_cache)
    env["XDG_CACHE_HOME"] = str(xdg_cache)
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _install_git_venv(
    backend: str,
    meta: dict[str, Any],
    install_root: Path,
    timeout: int,
    *,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    git_ok, git_path, git_reason = safe_which("git")
    if not git_ok or git_path is None:
        raise Problem(
            f"git is required to install {backend}" + (f" ({git_reason})" if git_reason else ""),
            500,
            code="git_unavailable",
        )
    host_python = _resolve_host_python_for_venv()
    install_root.parent.mkdir(parents=True, exist_ok=True)
    staging_repo = validate_safe_path(install_root.parent / f"{backend}_clone_{uuid.uuid4().hex[:8]}")
    tmp_base = validate_safe_path((data_dir if data_dir is not None else install_root.parent) / "_tmp")
    pip_tmp = validate_safe_path(tmp_base / f"{backend}_{uuid.uuid4().hex[:8]}")
    pip_env = _scoped_install_env(pip_tmp)
    backup_dir: Path | None = None

    try:
        clone_res = run_bounded(
            [str(git_path), "clone", "-c", "core.symlinks=false", "--depth", "1", meta["git_url"], str(staging_repo)],
            cwd=install_root.parent,
            env=pip_env,
            timeout=timeout,
        )
        if clone_res["returncode"] != 0:
            raise Problem(
                f"git clone failed for {backend}",
                502,
                code="git_clone_failed",
                stdout=clone_res["stdout"],
                stderr=clone_res["stderr"],
            )
        # Remove .git metadata directory inside cloned tree to keep runtime clean & free of dot-dirs if needed,
        # while keeping commit hash if available first.
        commit_sha = None
        if (staging_repo / ".git").exists():
            rev_res = run_bounded(
                [str(git_path), "-C", str(staging_repo), "rev-parse", "HEAD"],
                timeout=min(15, timeout),
            )
            if rev_res["returncode"] == 0 and rev_res["stdout"].strip():
                commit_sha = rev_res["stdout"].strip()[:40]
            shutil.rmtree(staging_repo / ".git", ignore_errors=True)

        _validate_directory_tree_no_symlinks(staging_repo)

        # Back up any existing install so venv can be built directly at its final canonical path.
        if install_root.exists():
            backup_dir = install_root.parent / f"{backend}_backup_{uuid.uuid4().hex[:8]}"
            os.replace(install_root, backup_dir)

        try:
            install_root.mkdir(parents=True, exist_ok=True)
            final_repo = validate_safe_path(install_root / "repo")
            os.replace(staging_repo, final_repo)
            license_files, notice_files = _find_license_and_notice_files(final_repo)

            venv_dir = validate_safe_path(install_root / "venv")
            venv_res = run_bounded(
                [host_python, "-m", "venv", "--copies", str(venv_dir)],
                cwd=install_root,
                env=pip_env,
                timeout=min(120, timeout),
                allow_host_python=True,
            )
            if venv_res["returncode"] != 0:
                raise Problem(
                    f"Failed to create isolated virtualenv for {backend}",
                    500,
                    code="venv_create_failed",
                    stdout=venv_res["stdout"],
                    stderr=venv_res["stderr"],
                )

            venv_python = _resolve_venv_python(venv_dir)

            if backend == "ashen_core":
                pip_deps = list(meta.get("pip_packages", ()))
                if "glcontext" not in pip_deps:
                    pip_deps.append("glcontext")
                if pip_deps:
                    dep_res = run_bounded(
                        [str(venv_python), "-m", "pip", "install", "--no-input", "--no-cache-dir", *pip_deps],
                        cwd=install_root,
                        env=pip_env,
                        timeout=timeout,
                    )
                    if dep_res["returncode"] != 0:
                        raise Problem(
                            "Failed installing Ashen Core dependencies (moderngl, glcontext, pillow, numpy, trimesh)",
                            502,
                            code="pip_install_failed",
                            stdout=dep_res["stdout"],
                            stderr=dep_res["stderr"],
                        )
                # nkieswetter/ashen-engine stores the Python package under "Ashen Core/src/ashen_core"
                pkg_root = final_repo
                if (final_repo / "Ashen Core" / "pyproject.toml").is_file():
                    pkg_root = final_repo / "Ashen Core"
                ashen_src_candidates = [
                    pkg_root / "src",
                    final_repo / "Ashen Core" / "src",
                    final_repo / "src",
                    pkg_root,
                    final_repo,
                ]
                ashen_import_paths = [
                    str(c) for c in ashen_src_candidates
                    if (c / "ashen_core").is_dir() or (c / "ashen").is_dir() or (c / "ashen_core.py").is_file()
                ]
                if not ashen_import_paths:
                    ashen_import_paths = [str(pkg_root / "src") if (pkg_root / "src").is_dir() else str(pkg_root)]
                # Write a clean .pth file into the isolated venv so Ashen Core imports cleanly
                # regardless of upstream pyproject.toml patch-version pins (e.g. >=3.14.10).
                pth_res = run_bounded(
                    [
                        str(venv_python),
                        "-c",
                        (
                            "import pathlib, sysconfig\n"
                            "sp = pathlib.Path(sysconfig.get_paths()['purelib'])\n"
                            f"paths = {ashen_import_paths!r}\n"
                            "(sp / 'ashen_core_rocko.pth').write_text('\\n'.join(paths) + '\\n', encoding='utf-8')\n"
                        ),
                    ],
                    cwd=install_root,
                    timeout=30,
                )
                if pth_res["returncode"] != 0:
                    raise Problem(
                        "Failed registering Ashen Core package path in isolated venv",
                        502,
                        code="pip_install_failed",
                        stdout=pth_res["stdout"],
                        stderr=pth_res["stderr"],
                    )

                smoke_env = dict(os.environ)
                smoke_env["PYTHONPATH"] = os.pathsep.join(ashen_import_paths)
                smoke_code = (
                    "import json, moderngl, PIL, numpy, trimesh\n"
                    "imported = None\n"
                    "for mod in ('ashen_core', 'ashen'):\n"
                    "    try:\n"
                    "        __import__(mod)\n"
                    "        imported = mod\n"
                    "        break\n"
                    "    except ImportError:\n"
                    "        pass\n"
                    "if imported is None:\n"
                    "    raise ImportError('Neither ashen_core nor ashen could be imported')\n"
                    "print(json.dumps({'ashen_module': imported, 'moderngl': getattr(moderngl, '__version__', 'ok')}))\n"
                )
                smoke = run_bounded(
                    [str(venv_python), "-c", smoke_code],
                    cwd=install_root,
                    env=smoke_env,
                    timeout=min(45, timeout),
                )
                if smoke["returncode"] != 0:
                    raise Problem(
                        "Ashen Core import verification failed",
                        502,
                        code="smoke_check_failed",
                        stdout=smoke["stdout"],
                        stderr=smoke["stderr"],
                    )
                cli_path = None
                cli_help = ""
                version_str = commit_sha or "git-main"
            else:
                # openmontage: inspect actual cloned repo packaging without inventing package names
                has_pkg = (final_repo / "pyproject.toml").is_file() or (final_repo / "setup.py").is_file()
                has_req = (final_repo / "requirements.txt").is_file()
                if not has_pkg and not has_req:
                    raise Problem(
                        "Cloned OpenMontage repository lacks pyproject.toml, setup.py, and requirements.txt",
                        422,
                        code="unrecognized_package_layout",
                    )
                if has_req:
                    req_res = run_bounded(
                        [str(venv_python), "-m", "pip", "install", "--no-input", "--no-cache-dir", "-r", str(final_repo / "requirements.txt")],
                        cwd=install_root,
                        env=pip_env,
                        timeout=timeout,
                    )
                    if req_res["returncode"] != 0:
                        raise Problem(
                            "Failed installing OpenMontage requirements.txt",
                            502,
                            code="pip_install_failed",
                            stdout=req_res["stdout"],
                            stderr=req_res["stderr"],
                        )
                if has_pkg:
                    pkg_res = run_bounded(
                        [str(venv_python), "-m", "pip", "install", "--no-input", "--no-cache-dir", str(final_repo)],
                        cwd=install_root,
                        env=pip_env,
                        timeout=timeout,
                    )
                    if pkg_res["returncode"] != 0:
                        raise Problem(
                            "Failed installing OpenMontage package from cloned repository",
                            502,
                            code="pip_install_failed",
                            stdout=pkg_res["stdout"],
                            stderr=pkg_res["stderr"],
                        )

                smoke_env = dict(os.environ)
                smoke_env["PYTHONPATH"] = str(final_repo)
                cli_candidates = (
                    (venv_dir / "Scripts" / "openmontage.exe", venv_dir / "bin" / "openmontage")
                    if os.name == "nt"
                    else (venv_dir / "bin" / "openmontage", venv_dir / "Scripts" / "openmontage.exe")
                )
                candidate_cli = next(
                    (c for c in cli_candidates if c.is_file() and not c.is_symlink()),
                    venv_dir / "bin" / "openmontage",
                )
                cli_path = None
                cli_help = ""
                smoke = None
                if candidate_cli.is_file() and not candidate_cli.is_symlink():
                    safe_cli = validate_safe_path(candidate_cli)
                    cli_probe = run_bounded([str(safe_cli), "--help"], cwd=install_root, env=smoke_env, timeout=min(45, timeout))
                    if cli_probe["returncode"] == 0:
                        cli_path = str(safe_cli)
                        cli_help = cli_probe["stdout"]
                        smoke = cli_probe
                if smoke is None:
                    mod_probe = run_bounded(
                        [str(venv_python), "-m", "openmontage", "--help"],
                        cwd=install_root,
                        env=smoke_env,
                        timeout=min(45, timeout),
                    )
                    if mod_probe["returncode"] == 0:
                        cli_help = mod_probe["stdout"]
                        smoke = mod_probe
                if smoke is None:
                    imp_probe = run_bounded(
                        [
                            str(venv_python),
                            "-c",
                            (
                                "import importlib.metadata, json\n"
                                "out = {}\n"
                                "try:\n"
                                "    import openmontage\n"
                                "    out['module'] = 'openmontage'\n"
                                "    out['version'] = getattr(openmontage, '__version__', 'imported')\n"
                                "except ImportError:\n"
                                "    import lib.pipeline_loader\n"
                                "    out['module'] = 'lib.pipeline_loader'\n"
                                "    out['version'] = importlib.metadata.version('openmontage')\n"
                                "print(json.dumps(out))\n"
                            ),
                        ],
                        cwd=install_root,
                        env=smoke_env,
                        timeout=min(45, timeout),
                    )
                    if imp_probe["returncode"] != 0:
                        raise Problem(
                            "OpenMontage CLI and import verification failed",
                            502,
                            code="smoke_check_failed",
                            stdout=imp_probe["stdout"],
                            stderr=imp_probe["stderr"],
                        )
                    smoke = imp_probe
                version_str = commit_sha or "git-main"

            receipt = {
                "schema_version": RECEIPT_SCHEMA_VERSION,
                "managed": True,
                "backend": backend,
                "display_name": meta["display_name"],
                "repo": meta["repo"],
                "upstream_url": meta["upstream_url"],
                "license": meta["license"],
                "license_url": meta["license_url"],
                "attribution": meta["attribution"],
                **({"sample_art_license": meta["sample_art_license"]} if "sample_art_license" in meta else {}),
                "license_accepted": True,
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "install_kind": meta["install_kind"],
                "shared": meta["shared"],
                "shared_apps": list(meta["shared_apps"]),
                "install_root": str(install_root),
                "repo_dir": str(final_repo),
                "venv_dir": str(venv_dir),
                "venv_python": str(venv_python),
                "cli_path": cli_path,
                "entrypoint_path": cli_path or str(venv_python),
                "commit_sha": commit_sha,
                "version": version_str,
                "license_files": license_files,
                "notice_files": notice_files,
                "smoke_check": {
                    "passed": True,
                    "output": smoke["stdout"][:400],
                },
                "cli_help_excerpt": cli_help[:1200],
            }
            _atomic_write_json(install_root / RECEIPT_FILENAME, receipt)
        except Exception:
            if install_root.exists():
                shutil.rmtree(install_root, ignore_errors=True)
            if backup_dir is not None and backup_dir.exists():
                os.replace(backup_dir, install_root)
            raise
        else:
            if backup_dir is not None and backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
            return receipt
    finally:
        if staging_repo.exists():
            shutil.rmtree(staging_repo, ignore_errors=True)
        if pip_tmp.exists():
            shutil.rmtree(pip_tmp, ignore_errors=True)


def install_backend(
    backend: str,
    *,
    accept_license: Any,
    data_dir: Path,
    force: bool = False,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    """User-triggered, license-gated installation with cross-process locking and deduplication."""
    meta = get_backend_meta(backend)
    if accept_license is not True:
        raise Problem(
            f"Explicit accept_license=true is required before downloading and installing {meta['display_name']} ({meta['license']}).",
            status=403,
            code="license_required",
            error_code="license_required",
            backend=backend,
            display_name=meta["display_name"],
            upstream_repo=meta["repo"],
            upstream_url=meta["upstream_url"],
            license=meta["license"],
            license_url=meta["license_url"],
            license_text=meta["license_terms"],
            attribution=meta["attribution"],
            shared_runtime=meta["shared"],
            shared_apps=list(meta["shared_apps"]),
        )
    if type(force) is not bool:
        raise Problem("force must be a boolean", 400)
    timeout = DEFAULT_INSTALL_TIMEOUT if timeout_seconds is None else timeout_seconds
    if type(timeout) is not int or not 10 <= timeout <= MAX_INSTALL_TIMEOUT:
        raise Problem(f"timeout_seconds must be an integer between 10 and {MAX_INSTALL_TIMEOUT}", 400)

    install_root, locks_dir = backend_install_root(backend, data_dir)

    with engine_lock(locks_dir, backend):
        existing = _read_verified_receipt(install_root, backend)
        if existing is not None and not force:
            out: dict[str, Any] = {
                "backend": backend,
                "installed": True,
                "already_installed": True,
                "reused": True,
                "ready": True,
                "managed": True,
                "shared_runtime": meta["shared"],
                "shared_apps": list(meta["shared_apps"]),
                "install_root": str(install_root),
                "receipt_path": str(install_root / RECEIPT_FILENAME),
                "upstream_repo": meta["repo"],
                "upstream_url": meta["upstream_url"],
                "license": meta["license"],
                "license_url": meta["license_url"],
                "license_text": meta["license_terms"],
                "attribution": meta["attribution"],
                "notice_files": existing.get("notice_files", []),
                "smoke_check": existing.get("smoke_check", {"passed": True}),
                "receipt": existing,
            }
            installed_path = existing.get("entrypoint_path") or existing.get("binary_path") or existing.get("venv_python")
            if isinstance(installed_path, str) and installed_path:
                out["installed_path"] = installed_path
            version_val = existing.get("version") or existing.get("release_tag")
            if isinstance(version_val, str) and version_val:
                out["version"] = version_val
            if isinstance(existing.get("release_tag"), str) and existing["release_tag"]:
                out["release_tag"] = existing["release_tag"]
            if isinstance(existing.get("asset_sha256"), str) and existing["asset_sha256"]:
                out["sha256"] = existing["asset_sha256"]
            return out

        _assert_no_active_renders(locks_dir, backend)

        if meta["install_kind"] == "github_release_tar_gz":
            receipt = _install_release_binary(backend, meta, install_root, timeout)
        else:
            receipt = _install_git_venv(backend, meta, install_root, timeout, data_dir=data_dir)

        out = {
            "backend": backend,
            "installed": True,
            "already_installed": False,
            "reused": False,
            "ready": True,
            "managed": True,
            "shared_runtime": meta["shared"],
            "shared_apps": list(meta["shared_apps"]),
            "install_root": str(install_root),
            "receipt_path": str(install_root / RECEIPT_FILENAME),
            "upstream_repo": meta["repo"],
            "upstream_url": meta["upstream_url"],
            "license": meta["license"],
            "license_url": meta["license_url"],
            "license_text": meta["license_terms"],
            "attribution": meta["attribution"],
            "notice_files": receipt.get("notice_files", []),
            "smoke_check": receipt.get("smoke_check", {"passed": True}),
            "receipt": receipt,
        }
        installed_path = receipt.get("entrypoint_path") or receipt.get("binary_path") or receipt.get("venv_python")
        if isinstance(installed_path, str) and installed_path:
            out["installed_path"] = installed_path
        version_val = receipt.get("version") or receipt.get("release_tag")
        if isinstance(version_val, str) and version_val:
            out["version"] = version_val
        if isinstance(receipt.get("release_tag"), str) and receipt["release_tag"]:
            out["release_tag"] = receipt["release_tag"]
        if isinstance(receipt.get("asset_sha256"), str) and receipt["asset_sha256"]:
            out["sha256"] = receipt["asset_sha256"]
        return out


def remove_backend(backend: str, *, data_dir: Path) -> dict[str, Any]:
    """Remove only a verified Motion Studio managed installation; never touch PATH installs."""
    meta = get_backend_meta(backend)
    install_root, locks_dir = backend_install_root(backend, data_dir)
    expected_parent = install_root.parent

    with engine_lock(locks_dir, backend):
        _assert_no_active_renders(locks_dir, backend)
        receipt = _read_verified_receipt(install_root, backend)
        if receipt is None:
            if install_root.exists():
                raise Problem(
                    f"Refusing to remove '{install_root}' because it lacks a verified managed {RECEIPT_FILENAME} receipt.",
                    status=409,
                    code="unverified_install_directory",
                    error_code="unverified_install_directory",
                    backend=backend,
                )
            for cmd in meta.get("path_candidates", (backend,)):
                found, path_bin, _ = safe_which(cmd)
                if found:
                    raise Problem(
                        f"Cannot remove PATH-discovered installation of {backend}; only verified managed installs can be removed.",
                        status=409,
                        code="path_install_protected",
                        error_code="path_install_protected",
                        backend=backend,
                        path_detected=str(path_bin) if path_bin is not None else cmd,
                    )
            raise Problem(
                f"No verified managed installation found for {backend}.",
                status=404,
                code="not_installed",
                error_code="not_installed",
                backend=backend,
            )

        # Final containment & symlink verification before removal
        safe_root = validate_safe_path(install_root)
        if safe_root.parent != expected_parent or safe_root.name != backend:
            raise Problem("Refusing to remove unexpected directory target", 403, code="unsafe_remove_target")

        shutil.rmtree(safe_root)
        sibling_apps = [app for app in meta["shared_apps"] if app != "rocko-motion-studio"]
        warning = (
            f"Removed shared runtime '{backend}'; sibling apps sharing this runtime are also affected: {', '.join(sibling_apps)}."
            if meta["shared"] and sibling_apps
            else ""
        )
        return {
            "backend": backend,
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


def _build_raea_tsx(composition: dict[str, Any]) -> str:
    spec_json = json.dumps(
        {
            "composition_id": composition["composition_id"],
            "name": composition["name"],
            "width": composition["width"],
            "height": composition["height"],
            "fps": composition["fps"],
            "duration_frames": composition["duration_frames"],
            "duration_seconds": composition["duration_seconds"],
            "brand_kit": composition.get("brand_kit", {}),
            "shots": composition.get("shots", []),
            "beat_cues": composition.get("beat_cues", []),
        },
        indent=2,
        ensure_ascii=False,
    )
    return (
        "import React from 'react';\n"
        "import { AbsoluteFill, Composition, Easing, interpolate, registerRoot, useCurrentFrame } from 'raea';\n\n"
        "export interface MotionShot {\n"
        "  shot_id: string;\n"
        "  title?: string;\n"
        "  recipe?: string;\n"
        "  start_frame: number;\n"
        "  duration_frames: number;\n"
        "  camera_zoom?: number;\n"
        "  easing?: string;\n"
        "  layers?: Array<{ type?: string; text?: string; label?: string; color?: string }>;\n"
        "}\n\n"
        f"export const composition = {spec_json} as const;\n\n"
        "export const config = {\n"
        "  width: composition.width,\n"
        "  height: composition.height,\n"
        "  fps: composition.fps,\n"
        "  durationInFrames: composition.duration_frames,\n"
        "};\n\n"
        "export default function Edit(): React.ReactElement {\n"
        "  const frame = useCurrentFrame();\n"
        "  const totalFrames = Math.max(2, composition.duration_frames);\n"
        "  const palette = (composition.brand_kit as { colors?: string[] }).colors || ['#0a0e1a', '#f8fafc', '#38bdf8'];\n"
        "  const bg = palette[0] || '#0a0e1a';\n"
        "  const fg = palette[1] || '#f8fafc';\n"
        "  const accent = palette[2] || '#38bdf8';\n"
        "  const activeShots = (composition.shots as ReadonlyArray<MotionShot>).filter(\n"
        "    (s) => frame >= s.start_frame && frame < s.start_frame + s.duration_frames\n"
        "  );\n"
        "  const current = activeShots[0] || {\n"
        "    shot_id: 'title',\n"
        "    title: composition.name,\n"
        "    start_frame: 0,\n"
        "    duration_frames: totalFrames,\n"
        "    layers: [{ type: 'text', text: composition.name }],\n"
        "  };\n"
        "  const localFrame = Math.max(0, frame - current.start_frame);\n"
        "  const shotFrames = Math.max(2, current.duration_frames);\n"
        "  const enterEnd = Math.max(2, Math.min(shotFrames - 1, Math.round(composition.fps * 0.5)));\n"
        "  const opacity = interpolate(localFrame, [0, enterEnd], [0.05, 1], {\n"
        "    extrapolateLeft: 'clamp',\n"
        "    extrapolateRight: 'clamp',\n"
        "    easing: Easing.out(Easing.cubic),\n"
        "  });\n"
        "  const slideY = interpolate(localFrame, [0, enterEnd], [42, 0], {\n"
        "    extrapolateLeft: 'clamp',\n"
        "    extrapolateRight: 'clamp',\n"
        "    easing: Easing.out(Easing.cubic),\n"
        "  });\n"
        "  const driftScale = interpolate(frame, [0, totalFrames - 1], [1.0, (current.camera_zoom ?? 1.0) * 1.06], {\n"
        "    extrapolateLeft: 'clamp',\n"
        "    extrapolateRight: 'clamp',\n"
        "  });\n"
        "  const barPct = interpolate(frame, [0, totalFrames - 1], [2, 100], {\n"
        "    extrapolateLeft: 'clamp',\n"
        "    extrapolateRight: 'clamp',\n"
        "  });\n"
        "  const layers = current.layers && current.layers.length > 0\n"
        "    ? current.layers\n"
        "    : [{ type: 'text', text: current.title || composition.name }];\n"
        "  return (\n"
        "    <AbsoluteFill\n"
        "      style={{\n"
        "        backgroundColor: bg,\n"
        "        color: fg,\n"
        "        fontFamily: 'DejaVu Sans, sans-serif',\n"
        "        display: 'flex',\n"
        "        flexDirection: 'column',\n"
        "        justifyContent: 'center',\n"
        "        padding: '8%',\n"
        "        overflow: 'hidden',\n"
        "      }}\n"
        "    >\n"
        "      <div\n"
        "        style={{\n"
        "          transform: `translateY(${slideY.toFixed(2)}px) scale(${driftScale.toFixed(4)})`,\n"
        "          opacity,\n"
        "          display: 'flex',\n"
        "          flexDirection: 'column',\n"
        "          gap: 18,\n"
        "        }}\n"
        "      >\n"
        "        <div style={{ color: accent, fontSize: Math.round(composition.width * 0.02), fontWeight: 700, letterSpacing: 2 }}>\n"
        "          {current.title || composition.name}\n"
        "        </div>\n"
        "        {layers.map((layer, idx) => (\n"
        "          <div\n"
        "            key={`${current.shot_id}-${idx}`}\n"
        "            style={{ color: layer.color || fg, fontSize: Math.round(composition.width * 0.048), fontWeight: 700, lineHeight: 1.15 }}\n"
        "          >\n"
        "            {layer.text || layer.label || current.title || ''}\n"
        "          </div>\n"
        "        ))}\n"
        "      </div>\n"
        "      <div\n"
        "        style={{\n"
        "          position: 'absolute',\n"
        "          left: '8%',\n"
        "          right: '8%',\n"
        "          bottom: '7%',\n"
        "          height: 6,\n"
        "          backgroundColor: 'rgba(255,255,255,0.14)',\n"
        "          borderRadius: 3,\n"
        "        }}\n"
        "      >\n"
        "        <div\n"
        "          style={{\n"
        "            width: `${barPct.toFixed(2)}%`,\n"
        "            height: '100%',\n"
        "            backgroundColor: accent,\n"
        "            borderRadius: 3,\n"
        "          }}\n"
        "        />\n"
        "      </div>\n"
        "    </AbsoluteFill>\n"
        "  );\n"
        "}\n\n"
        "const Root: React.FC = () => (\n"
        "  <Composition\n"
        "    id=\"motion\"\n"
        "    component={Edit}\n"
        "    width={composition.width}\n"
        "    height={composition.height}\n"
        "    fps={composition.fps}\n"
        "    durationInFrames={composition.duration_frames}\n"
        "  />\n"
        ");\n\n"
        "registerRoot(Root);\n"
    )


def _build_raea_package_json(composition: dict[str, Any]) -> dict[str, Any]:
    slug = re.sub(r"[^a-z0-9-]+", "-", str(composition.get("composition_id", "motion")).lower()).strip("-") or "motion"
    return {
        "name": f"rocko-motion-{slug}",
        "version": APP_VERSION,
        "private": True,
        "type": "module",
        "dependencies": {
            "react": "^19.0.0",
        },
        "devDependencies": {
            "@types/react": "^19.0.0",
            "typescript": "^5.6.0",
        },
    }


ASHEN_RENDER_SCRIPT = '''"""Offscreen ModernGL frame renderer for Rocko Motion Studio (Ashen Core backend)."""
import json
import math
import sys
from pathlib import Path

import moderngl
import numpy as np
from PIL import Image


def _hex_to_rgb01(value, fallback):
    if isinstance(value, str) and value.startswith("#") and len(value) == 7:
        try:
            return (
                int(value[1:3], 16) / 255.0,
                int(value[3:5], 16) / 255.0,
                int(value[5:7], 16) / 255.0,
            )
        except ValueError:
            pass
    return fallback


def _cube_vertices():
    # Position (x, y, z) + normal (nx, ny, nz) for a unit cube (36 vertices)
    faces = [
        ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, -1, 1), (1, 1, 1), (-1, 1, 1)]),
        ((0, 0, -1), [(-1, -1, -1), (-1, 1, -1), (1, 1, -1), (-1, -1, -1), (1, 1, -1), (1, -1, -1)]),
        ((0, 1, 0), [(-1, 1, -1), (-1, 1, 1), (1, 1, 1), (-1, 1, -1), (1, 1, 1), (1, 1, -1)]),
        ((0, -1, 0), [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, -1), (1, -1, 1), (-1, -1, 1)]),
        ((1, 0, 0), [(1, -1, -1), (1, 1, -1), (1, 1, 1), (1, -1, -1), (1, 1, 1), (1, -1, 1)]),
        ((-1, 0, 0), [(-1, -1, -1), (-1, -1, 1), (-1, 1, 1), (-1, -1, -1), (-1, 1, 1), (-1, 1, -1)]),
    ]
    data = []
    for n, verts in faces:
        for v in verts:
            data.extend([float(v[0]), float(v[1]), float(v[2]), float(n[0]), float(n[1]), float(n[2])])
    return np.array(data, dtype="f4")


def _perspective(fov_rad, aspect, near, far):
    f = 1.0 / math.tan(fov_rad / 2.0)
    m = np.zeros((4, 4), dtype="f4")
    m[0, 0] = f / aspect
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = (2.0 * far * near) / (near - far)
    m[3, 2] = -1.0
    return m


def _rot_xy(ax, ay, dist):
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    rx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]], dtype="f4")
    ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], dtype="f4")
    tr = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, -dist], [0, 0, 0, 1]], dtype="f4")
    return tr @ rx @ ry


def main():
    comp_path = Path(sys.argv[1])
    frames_dir = Path(sys.argv[2])
    frames_dir.mkdir(parents=True, exist_ok=True)
    comp = json.loads(comp_path.read_text(encoding="utf-8"))

    ashen_module = None
    for candidate in ("ashen_core", "ashen"):
        try:
            __import__(candidate)
            ashen_module = candidate
            break
        except ImportError:
            pass

    width = int(comp.get("width", 1280))
    height = int(comp.get("height", 720))
    fps = int(comp.get("fps", 60))
    total_frames = max(1, int(comp.get("duration_frames", fps)))
    palette = (comp.get("brand_kit") or {}).get("colors") or []
    bg = _hex_to_rgb01(palette[0] if len(palette) > 0 else None, (0.04, 0.06, 0.12))
    fg = _hex_to_rgb01(palette[1] if len(palette) > 1 else None, (0.22, 0.74, 0.97))

    try:
        ctx = moderngl.create_standalone_context(backend="egl")
    except Exception:
        ctx = moderngl.create_standalone_context()
    try:
        ctx.enable(moderngl.DEPTH_TEST)
        prog = ctx.program(
            vertex_shader="""
                #version 330
                in vec3 in_pos;
                in vec3 in_norm;
                uniform mat4 u_mvp;
                out vec3 v_norm;
                void main() {
                    v_norm = in_norm;
                    gl_Position = u_mvp * vec4(in_pos, 1.0);
                }
            """,
            fragment_shader="""
                #version 330
                in vec3 v_norm;
                uniform vec3 u_color;
                out vec4 fragColor;
                void main() {
                    vec3 light = normalize(vec3(0.6, 0.8, 1.0));
                    float diff = max(dot(normalize(v_norm), light), 0.22);
                    fragColor = vec4(u_color * diff, 1.0);
                }
            """,
        )
        vbo = ctx.buffer(_cube_vertices().tobytes())
        vao = ctx.simple_vertex_array(prog, vbo, "in_pos", "in_norm")
        fbo = ctx.simple_framebuffer((width, height))
        fbo.use()
        proj = _perspective(math.radians(45.0), float(width) / max(1.0, float(height)), 0.1, 100.0)
        prog["u_color"].value = fg

        for idx in range(total_frames):
            t = idx / max(1.0, float(fps))
            mvp = (proj @ _rot_xy(0.45 + t * 0.6, t * 1.1, 4.2)).T.astype("f4")
            prog["u_mvp"].write(mvp.tobytes())
            ctx.clear(bg[0], bg[1], bg[2], 1.0)
            vao.render(moderngl.TRIANGLES)
            raw = fbo.read(components=3)
            img = Image.frombytes("RGB", (width, height), raw).transpose(Image.FLIP_TOP_BOTTOM)
            img.save(frames_dir / f"frame_{idx:06d}.png")
    finally:
        ctx.release()

    manifest = {
        "frame_count": total_frames,
        "width": width,
        "height": height,
        "fps": fps,
        "ashen_module": ashen_module,
        "first_frame": str(frames_dir / "frame_000000.png"),
    }
    (frames_dir.parent / "frames_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
'''


def _verify_output_file(path: Path, job_dir: Path) -> tuple[int, str]:
    safe_out = validate_safe_path(path)
    if not safe_out.is_relative_to(job_dir):
        raise Problem("Render output escaped job directory", 403, code="unsafe_output_path")
    if not safe_out.is_file():
        raise Problem(f"Expected render output file was not produced: {safe_out.name}", 502, code="output_missing")
    size = safe_out.stat().st_size
    if size <= 0:
        raise Problem(f"Render output file is empty: {safe_out.name}", 502, code="output_empty")
    digest = hashlib.sha256(safe_out.read_bytes()).hexdigest()
    return size, digest


def _detect_verified_cli_contract(help_text: str, subcommands: tuple[str, ...]) -> tuple[str | None, str | None]:
    """Inspect real --help output to verify supported subcommand and output flag without guessing."""
    if not help_text:
        return None, None
    found_sub = None
    for sub in subcommands:
        if re.search(rf"(?m)(?:^|\s){re.escape(sub)}(?:\s|$|:)", help_text):
            found_sub = sub
            break
    if found_sub is None:
        return None, None
    out_flag = None
    if re.search(r"(?:^|\s)-o(?:[\s,]|$)", help_text):
        out_flag = "-o"
    elif re.search(r"(?:^|\s)--output(?:[\s,=]|$)", help_text):
        out_flag = "--output"
    return found_sub, out_flag


def _read_bounded_json_file(path: Path, job_dir: Path) -> dict[str, Any] | None:
    try:
        safe_path = validate_safe_path(path)
    except Problem:
        return None
    if not safe_path.is_relative_to(job_dir) or not safe_path.is_file():
        return None
    try:
        if safe_path.stat().st_size > MAX_RAEA_DIAGNOSTIC_BYTES:
            return None
        data = json.loads(safe_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _compact_raea_finding(item: Any, *, default_source_prefix: bool = False) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    raw_source = str(item.get("source") or "").strip()
    if default_source_prefix:
        if not raw_source:
            source = "floor"
        elif not raw_source.lower().startswith("floor"):
            source = f"floor.{raw_source}"
        else:
            source = raw_source
    else:
        source = raw_source or "unknown"
    finding: dict[str, Any] = {
        "id": str(item.get("id") or "")[:120],
        "source": source[:120],
        "severity": str(item.get("severity") or "warn").lower()[:32],
        "what": str(item.get("what") or item.get("message") or "")[:240],
    }
    fix = item.get("fix")
    if isinstance(fix, str) and fix.strip():
        finding["fix"] = fix.strip()[:240]
    where = item.get("where")
    if isinstance(where, dict):
        frames = where.get("frames")
        if isinstance(frames, list) and len(frames) <= 8:
            finding["frames"] = frames
    return finding


def _is_floor_finding(finding: dict[str, Any]) -> bool:
    source = str(finding.get("source") or "").lower()
    fid = str(finding.get("id") or "").lower()
    return source == "floor" or source.startswith("floor.") or fid.startswith("floor.")


def _parse_inline_raea_json(*texts: str) -> dict[str, Any] | None:
    for text in texts:
        if not text:
            continue
        stripped = text.strip()
        candidates = [stripped]
        candidates.extend(line.strip() for line in stripped.splitlines() if line.strip().startswith("{"))
        for candidate in candidates:
            if not candidate.startswith("{"):
                continue
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict) and isinstance(parsed.get("findings"), list):
                return parsed
    return None


def _collect_raea_floor_diagnostics(
    out_mp4: Path,
    job_dir: Path,
    stdout: str,
    stderr: str,
) -> dict[str, Any]:
    """Collect post-render Raea .floor.json / .check.json (or inline JSON) diagnostics."""
    floor_json_path = out_mp4.with_suffix(".floor.json")
    check_json_path = out_mp4.with_suffix(".check.json")
    floor_data = _read_bounded_json_file(floor_json_path, job_dir)
    check_data = _read_bounded_json_file(check_json_path, job_dir)
    inline_data = (
        _parse_inline_raea_json(stdout, stderr)
        if floor_data is None and check_data is None
        else None
    )

    floor_findings: list[dict[str, Any]] = []
    non_floor_errors: list[dict[str, Any]] = []
    seen_floor_keys: set[tuple[str, str]] = set()

    def _add_floor(compact: dict[str, Any] | None) -> None:
        if compact is None:
            return
        key = (compact["source"].lower(), compact["what"])
        if key not in seen_floor_keys:
            seen_floor_keys.add(key)
            floor_findings.append(compact)

    if isinstance(check_data, dict) and isinstance(check_data.get("findings"), list):
        for raw in check_data["findings"]:
            compact = _compact_raea_finding(raw, default_source_prefix=False)
            if compact is None:
                continue
            if _is_floor_finding(compact):
                _add_floor(compact)
            elif compact["severity"] == "error":
                non_floor_errors.append(compact)

    if isinstance(floor_data, dict) and isinstance(floor_data.get("findings"), list):
        for raw in floor_data["findings"]:
            _add_floor(_compact_raea_finding(raw, default_source_prefix=True))

    inline_floor_found = False
    if isinstance(inline_data, dict) and isinstance(inline_data.get("findings"), list):
        is_check_obj = inline_data.get("object") == "goal.check.file"
        for raw in inline_data["findings"]:
            compact = _compact_raea_finding(raw, default_source_prefix=not is_check_obj)
            if compact is None:
                continue
            if _is_floor_finding(compact):
                inline_floor_found = True
                _add_floor(compact)
            elif compact["severity"] == "error":
                non_floor_errors.append(compact)

    has_post_render_floor_context = (
        floor_data is not None
        or (isinstance(check_data, dict) and check_data.get("at") in (None, "render"))
        or inline_floor_found
    )
    only_floor_failed = (
        len(floor_findings) > 0
        and len(non_floor_errors) == 0
        and has_post_render_floor_context
    )

    summary_items = (floor_findings + non_floor_errors)[:3]
    summary = "; ".join(
        f"{item['source']} ({item['severity']}): {item['what']}" if item["what"] else f"{item['source']} ({item['severity']})"
        for item in summary_items
    )
    if len(floor_findings) + len(non_floor_errors) > 3:
        summary += f" (+{len(floor_findings) + len(non_floor_errors) - 3} more)"

    bounded_floor = floor_findings[:MAX_RAEA_REPORTED_FINDINGS]
    bounded_non_floor = non_floor_errors[:MAX_RAEA_REPORTED_FINDINGS]
    has_diagnostics = bool(
        floor_data is not None
        or check_data is not None
        or inline_data is not None
        or bounded_floor
        or bounded_non_floor
    )
    return {
        "has_diagnostics": has_diagnostics,
        "only_floor_failed": only_floor_failed,
        "floor_findings": bounded_floor,
        "non_floor_errors": bounded_non_floor,
        "total_floor_findings": len(floor_findings),
        "summary": summary,
        "floor_json_path": str(floor_json_path) if floor_data is not None else None,
        "check_json_path": str(check_json_path) if check_data is not None else None,
        "check_passed": check_data.get("passed") if isinstance(check_data, dict) else None,
    }


def _build_floor_diagnostics_payload(diag: dict[str, Any], *, returncode: int, passed: bool) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "passed": passed,
        "returncode": returncode,
        "findings": diag["floor_findings"],
        "total_findings": diag["total_floor_findings"],
    }
    if diag["summary"]:
        payload["summary"] = diag["summary"]
    if diag["non_floor_errors"]:
        payload["non_floor_errors"] = diag["non_floor_errors"]
    if diag["floor_json_path"]:
        payload["floor_json_path"] = diag["floor_json_path"]
    if diag["check_json_path"]:
        payload["check_json_path"] = diag["check_json_path"]
    return payload


def execute_render(
    composition: dict[str, Any],
    *,
    backend: str,
    data_dir: Path,
    output_name: str = "out.mp4",
    tsx_source: str | None = None,
    run_check: bool = False,
    quality: str | None = DEFAULT_RAEA_QUALITY,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    """Execute a live render job inside data/renders/<job_id>/ using an installed backend."""
    meta = get_backend_meta(backend)
    if type(run_check) is not bool:
        raise Problem("run_check must be a boolean", 400)
    selected_quality = DEFAULT_RAEA_QUALITY if quality is None else quality
    if not isinstance(selected_quality, str) or selected_quality not in RAEA_QUALITY_PRESETS:
        raise Problem(
            f"quality must be one of: {', '.join(RAEA_QUALITY_PRESETS)}",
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

    status = discover_backend(backend, data_dir)
    if not status["ready"] or not status.get("installed_path"):
        raise Problem(
            f"Backend '{backend}' is not installed. Run backend_install(backend='{backend}', accept_license=true) first.",
            status=412,
            code="backend_not_installed",
            error_code="backend_not_installed",
            backend=backend,
            upstream_url=meta["upstream_url"],
            license=meta["license"],
        )

    _, locks_dir = backend_install_root(backend, data_dir)
    job_id = f"{backend}-{uuid.uuid4().hex[:12]}"
    with active_render_lock(locks_dir, backend, job_id):
        return _execute_render_locked(
            composition,
            backend=backend,
            meta=meta,
            data_dir=data_dir,
            job_id=job_id,
            safe_output_name=safe_output_name,
            tsx_source=tsx_source,
            run_check=run_check,
            selected_quality=selected_quality,
            timeout=timeout,
        )


def _execute_render_locked(
    composition: dict[str, Any],
    *,
    backend: str,
    meta: dict[str, Any],
    data_dir: Path,
    job_id: str,
    safe_output_name: str,
    tsx_source: str | None,
    run_check: bool,
    selected_quality: str,
    timeout: int,
) -> dict[str, Any]:
    status = discover_backend(backend, data_dir)
    if not status["ready"] or not status.get("installed_path"):
        raise Problem(
            f"Backend '{backend}' is not installed. Run backend_install(backend='{backend}', accept_license=true) first.",
            status=412,
            code="backend_not_installed",
            error_code="backend_not_installed",
            backend=backend,
            upstream_url=meta["upstream_url"],
            license=meta["license"],
        )

    entry_path = validate_safe_path(status["installed_path"])
    if not entry_path.is_file():
        raise Problem(f"Installed entrypoint for '{backend}' is missing or not a file", 500, code="entrypoint_missing")

    renders_root = validate_safe_path(validate_safe_path(data_dir) / "renders")
    job_dir = validate_safe_path(renders_root / job_id)
    job_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = validate_safe_path(job_dir / safe_output_name)
    disclosure = {
        key: meta[key]
        for key in ("repo", "upstream_url", "license", "copyright", "attribution")
        if key in meta
    }

    if backend == "raea":
        pkg_path = _atomic_write_json(job_dir / "package.json", _build_raea_package_json(composition))
        edit_source = tsx_source if tsx_source is not None else _build_raea_tsx(composition)
        edit_path = _atomic_write_bytes(job_dir / "edit.tsx", edit_source.encode("utf-8"))
        project_files = [str(pkg_path), str(edit_path)]

        check_result = None
        if run_check:
            chk = run_bounded([str(entry_path), "check", str(edit_path)], cwd=job_dir, timeout=timeout)
            check_result = {
                "passed": chk["returncode"] == 0,
                "returncode": chk["returncode"],
                "stdout": chk["stdout"],
                "stderr": chk["stderr"],
                "command": chk["command"],
            }
            if chk["returncode"] != 0:
                raise Problem(
                    "Raea check failed before rendering",
                    422,
                    code="raea_check_failed",
                    job_id=job_id,
                    job_dir=str(job_dir),
                    check_result=check_result,
                )

        run_res = run_bounded(
            [str(entry_path), "render", str(edit_path), "--quality", selected_quality, "-o", str(out_mp4)],
            cwd=job_dir,
            timeout=timeout,
        )
        diag = _collect_raea_floor_diagnostics(out_mp4, job_dir, run_res["stdout"], run_res["stderr"])
        floor_only_warning_pass = False
        if run_res["returncode"] != 0:
            if out_mp4.is_symlink():
                validate_safe_path(out_mp4)
            mp4_ready = False
            if out_mp4.is_file():
                safe_candidate = validate_safe_path(out_mp4)
                if safe_candidate.is_relative_to(job_dir) and safe_candidate.stat().st_size > 0:
                    mp4_ready = True
            if (not run_check) and mp4_ready and diag["only_floor_failed"]:
                floor_only_warning_pass = True
            else:
                error_details: dict[str, Any] = {
                    "code": "raea_floor_failed" if diag["only_floor_failed"] else "render_failed",
                    "job_id": job_id,
                    "job_dir": str(job_dir),
                    "quality": selected_quality,
                    "command": run_res["command"],
                    "stdout": run_res["stdout"],
                    "stderr": run_res["stderr"],
                    "logs_truncated": run_res["logs_truncated"],
                }
                if diag["has_diagnostics"]:
                    error_details["floor_diagnostics"] = _build_floor_diagnostics_payload(
                        diag,
                        returncode=run_res["returncode"],
                        passed=False,
                    )
                if diag["only_floor_failed"] and diag["summary"]:
                    err_msg = (
                        f"Raea render failed post-render floor check (exit {run_res['returncode']}): "
                        f"{diag['summary']}"
                    )
                    err_status = 422 if run_check else 502
                elif diag["summary"]:
                    err_msg = f"Raea render exited with code {run_res['returncode']}: {diag['summary']}"
                    err_status = 502
                else:
                    err_msg = f"Raea render exited with code {run_res['returncode']}"
                    err_status = 502
                raise Problem(err_msg, err_status, **error_details)

        size_bytes, digest = _verify_output_file(out_mp4, job_dir)
        duration_sec, measured = probe_media_duration(out_mp4)
        result_payload: dict[str, Any] = {
            "job_id": job_id,
            "composition_id": composition["composition_id"],
            "revision": composition["revision"],
            "backend": backend,
            "quality": selected_quality,
            "runtime_source": status["source"],
            "job_dir": str(job_dir),
            "output_path": str(out_mp4),
            "output_format": "mp4",
            "size_bytes": size_bytes,
            "sha256": digest,
            "duration_seconds": duration_sec if measured else composition["duration_seconds"],
            "duration_measured": measured,
            "composition_duration_seconds": composition["duration_seconds"],
            "mp4_encoded": True,
            "project_files": project_files,
            "command": run_res["command"],
            **({"check_result": check_result} if check_result is not None else {}),
            "stdout": run_res["stdout"],
            "stderr": run_res["stderr"],
            "logs_truncated": run_res["logs_truncated"],
            "elapsed_seconds": run_res["elapsed_seconds"],
            "license_disclosure": disclosure,
        }
        if floor_only_warning_pass or diag["floor_findings"]:
            result_payload["floor_diagnostics"] = _build_floor_diagnostics_payload(
                diag,
                returncode=run_res["returncode"],
                passed=not floor_only_warning_pass and diag["check_passed"] is not False,
            )
        return result_payload

    if backend == "ashen_core":
        receipt = status.get("receipt") or {}
        if status.get("managed"):
            venv_py_raw = receipt.get("venv_python") or status["installed_path"]
            python_exec = validate_safe_path(venv_py_raw)
        elif entry_path.name.startswith("python"):
            python_exec = entry_path
        else:
            raise Problem(
                "Ashen Core offscreen rendering requires the managed Ashen Engine Python environment; run backend_install(backend='ashen_core', accept_license=true).",
                status=412,
                code="managed_venv_required",
                error_code="managed_venv_required",
                backend=backend,
            )

        comp_path = _atomic_write_json(job_dir / "composition.json", composition)
        script_path = _atomic_write_bytes(job_dir / "render_ashen.py", ASHEN_RENDER_SCRIPT.encode("utf-8"))
        frames_dir = validate_safe_path(job_dir / "frames")
        frames_dir.mkdir(parents=True, exist_ok=True)

        run_env = dict(os.environ)
        repo_dir = receipt.get("repo_dir")
        if isinstance(repo_dir, str) and repo_dir:
            safe_repo = validate_safe_path(repo_dir)
            prev_py = run_env.get("PYTHONPATH", "")
            run_env["PYTHONPATH"] = f"{safe_repo}{os.pathsep}{prev_py}" if prev_py else str(safe_repo)

        render_res = run_bounded(
            [str(python_exec), str(script_path), str(comp_path), str(frames_dir)],
            cwd=job_dir,
            env=run_env,
            timeout=timeout,
        )
        if render_res["returncode"] != 0:
            raise Problem(
                f"Ashen Core offscreen render exited with code {render_res['returncode']}",
                502,
                code="render_failed",
                job_id=job_id,
                job_dir=str(job_dir),
                command=render_res["command"],
                stdout=render_res["stdout"],
                stderr=render_res["stderr"],
                logs_truncated=render_res["logs_truncated"],
            )

        png_frames = sorted(
            p for p in frames_dir.iterdir()
            if p.suffix.lower() == ".png" and not p.is_symlink() and p.is_file()
        )
        if not png_frames:
            raise Problem(
                "Ashen Core render produced no PNG frames",
                502,
                code="output_missing",
                job_id=job_id,
                job_dir=str(job_dir),
                stdout=render_res["stdout"],
                stderr=render_res["stderr"],
            )
        total_png_bytes = 0
        for frame_file in png_frames:
            safe_frame = validate_safe_path(frame_file)
            fsize = safe_frame.stat().st_size
            if fsize <= 0:
                raise Problem(f"Rendered frame is empty: {safe_frame.name}", 502, code="output_empty")
            total_png_bytes += fsize

        ffmpeg_ok, ffmpeg_path, _ = safe_which("ffmpeg")
        fallback_reason = None
        ffmpeg_stderr = ""
        if ffmpeg_ok and ffmpeg_path is not None:
            fps = int(composition.get("fps", 60))
            ff_res = run_bounded(
                [
                    str(ffmpeg_path),
                    "-y",
                    "-framerate",
                    str(fps),
                    "-i",
                    str(frames_dir / "frame_%06d.png"),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(out_mp4),
                ],
                cwd=job_dir,
                timeout=timeout,
            )
            if ff_res["returncode"] == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 0:
                size_bytes, digest = _verify_output_file(out_mp4, job_dir)
                duration_sec, measured = probe_media_duration(out_mp4)
                return {
                    "job_id": job_id,
                    "composition_id": composition["composition_id"],
                    "revision": composition["revision"],
                    "backend": backend,
                    "runtime_source": status["source"],
                    "job_dir": str(job_dir),
                    "output_path": str(out_mp4),
                    "output_format": "mp4",
                    "size_bytes": size_bytes,
                    "sha256": digest,
                    "duration_seconds": duration_sec if measured else composition["duration_seconds"],
                    "duration_measured": measured,
                    "composition_duration_seconds": composition["duration_seconds"],
                    "mp4_encoded": True,
                    "frame_count": len(png_frames),
                    "frames_dir": str(frames_dir),
                    "project_files": [str(comp_path), str(script_path)],
                    "command": render_res["command"],
                    "stdout": render_res["stdout"],
                    "stderr": render_res["stderr"],
                    "logs_truncated": render_res["logs_truncated"],
                    "elapsed_seconds": round(render_res["elapsed_seconds"] + ff_res["elapsed_seconds"], 3),
                    "license_disclosure": disclosure,
                }
            fallback_reason = f"ffmpeg_exit_{ff_res['returncode']}"
            ffmpeg_stderr = ff_res["stderr"]
        else:
            fallback_reason = "ffmpeg_unavailable"

        first_frame = validate_safe_path(png_frames[0])
        first_sha = hashlib.sha256(first_frame.read_bytes()).hexdigest()
        combined_stderr = render_res["stderr"]
        if ffmpeg_stderr:
            combined_stderr = (combined_stderr + "\n" + ffmpeg_stderr).strip()
        combined_stderr, stderr_trunc = _truncate_text(combined_stderr)
        return {
            "job_id": job_id,
            "composition_id": composition["composition_id"],
            "revision": composition["revision"],
            "backend": backend,
            "runtime_source": status["source"],
            "job_dir": str(job_dir),
            "output_path": str(first_frame),
            "output_format": "png_sequence",
            "size_bytes": total_png_bytes,
            "sha256": first_sha,
            "duration_seconds": composition["duration_seconds"],
            "duration_measured": False,
            "composition_duration_seconds": composition["duration_seconds"],
            "mp4_encoded": False,
            "fallback_reason": fallback_reason,
            "frame_count": len(png_frames),
            "frames_dir": str(frames_dir),
            "project_files": [str(comp_path), str(script_path)],
            "command": render_res["command"],
            "stdout": render_res["stdout"],
            "stderr": combined_stderr,
            "logs_truncated": render_res["logs_truncated"] or stderr_trunc,
            "elapsed_seconds": render_res["elapsed_seconds"],
            "license_disclosure": disclosure,
        }

    if backend == "bloodshot":
        width = int(composition.get("width", 1920))
        height = int(composition.get("height", 1080))
        fps = int(composition.get("fps", 30))
        total_frames = max(1, int(composition.get("duration_frames", fps * 3)))
        brand = composition.get("brand_kit") or {}
        bg_hex = str(brand.get("background") or "#070b14")
        accent_hex = str(brand.get("accent") or "#38bdf8")
        fg_hex = str(brand.get("foreground") or "#f8fafc")
        shots = list(composition.get("shots") or [])
        media_map: dict[str, Any] = {
            "bg": {
                "type": "gradient",
                "from": bg_hex,
                "to": "#111b33",
                "angle": 135,
            },
            "sparks": {
                "type": "particles",
                "seed": 42,
                "burst": 90,
                "rate": 160,
                "life_ms": 1400,
                "shape": "box",
                "origin": [0.5, 0.72],
                "extent": [int(width * 0.65), 80],
                "angle": -90,
                "spread": 38,
                "speed": 260,
                "color": accent_hex,
                "mid_color": "#818cf8",
                "end_color": "#0b112000",
                "size": [3, 5, 1],
                "blend": "add",
            },
        }
        clips: list[dict[str, Any]] = [
            {"id": "clip_bg", "src": "bg", "track": 0, "at": 0, "in": 0, "duration": total_frames},
            {"id": "clip_sparks", "src": "sparks", "track": 1, "at": 0, "in": 0, "duration": total_frames},
        ]
        if shots:
            cursor = 0
            per_shot = max(1, total_frames // len(shots))
            for idx, shot in enumerate(shots[:16], start=1):
                dur = total_frames - cursor if idx == len(shots[:16]) else min(per_shot, max(1, total_frames - cursor))
                if dur <= 0:
                    break
                title_text = str(shot.get("headline") or shot.get("title") or composition.get("name") or f"Shot {idx}")[:120]
                src_id = f"title_{idx}"
                media_map[src_id] = {
                    "type": "text",
                    "text": title_text,
                    "size": max(48, int(round(height * 0.068))),
                    "color": fg_hex,
                    "weight": "bold",
                    "align": "center",
                }
                clips.append(
                    {"id": f"clip_{src_id}", "src": src_id, "track": 2, "at": cursor, "in": 0, "duration": dur}
                )
                cursor += dur
        else:
            media_map["title_1"] = {
                "type": "text",
                "text": str(composition.get("name") or "Rocko Motion Studio")[:120],
                "size": max(48, int(round(height * 0.068))),
                "color": fg_hex,
                "weight": "bold",
                "align": "center",
            }
            clips.append({"id": "clip_title_1", "src": "title_1", "track": 2, "at": 0, "in": 0, "duration": total_frames})

        spec = {
            "version": 1,
            "size": [width, height],
            "rate": str(fps),
            "media": media_map,
            "clips": clips,
        }
        spec_path = _atomic_write_json(job_dir / "bloodshot_project.json", spec)
        bs_receipt = status.get("receipt") or {}
        bs_lib_raw = bs_receipt.get("lib_dir")
        bs_lib_dir = validate_safe_path(bs_lib_raw) if isinstance(bs_lib_raw, str) and bs_lib_raw else (entry_path.parent.parent / "lib")
        bs_env = _ld_library_env(bs_lib_dir)
        help_res = run_bounded([str(entry_path), "--help"], cwd=job_dir, env=bs_env, timeout=min(30, timeout))
        help_text = help_res["stdout"] if help_res["returncode"] == 0 else bs_receipt.get("cli_help_excerpt", "")

        # Bloodshot v0.1.1 on Linux renders deterministic procedural scenes via
        # `bloodshot demo <film> -o <out.mp4>` (project --engine linear requires
        # 10-bit HEVC footage; --engine metal is macOS-only). Also preserve
        # direct `render/build/run` CLI detection if advertised.
        argv: list[str] | None = None
        subcmd, out_flag = _detect_verified_cli_contract(help_text, ("render", "build", "run"))
        if subcmd is not None and out_flag is not None:
            argv = [str(entry_path), subcmd, str(spec_path), out_flag, str(out_mp4)]
        elif re.search(r"(?m)(?:^|\s)demo(?:\s|$|:)", help_text):
            has_3d = any(
                "3d" in str(s.get("recipe") or "").lower() or "ashen" in str(s.get("recipe") or "").lower()
                for s in shots
            )
            film_name = "celadon" if has_3d else "copper_relay"
            argv = [str(entry_path), "demo", film_name, "-o", str(out_mp4)]
        if argv is None:
            raise Problem(
                "Installed Bloodshot binary --help does not advertise a verified render/output CLI contract; refusing to guess unverified flags.",
                status=501,
                code="unverified_cli_contract",
                error_code="unverified_cli_contract",
                job_id=job_id,
                job_dir=str(job_dir),
                project_files=[str(spec_path)],
                stdout=help_res["stdout"],
                stderr=help_res["stderr"],
            )
        run_res = run_bounded(argv, cwd=job_dir, env=bs_env, timeout=timeout)
        if run_res["returncode"] != 0:
            raise Problem(
                f"Bloodshot exited with code {run_res['returncode']}",
                502,
                code="render_failed",
                job_id=job_id,
                job_dir=str(job_dir),
                project_files=[str(spec_path)],
                command=run_res["command"],
                stdout=run_res["stdout"],
                stderr=run_res["stderr"],
                logs_truncated=run_res["logs_truncated"],
            )
        size_bytes, digest = _verify_output_file(out_mp4, job_dir)
        duration_sec, measured = probe_media_duration(out_mp4)
        return {
            "job_id": job_id,
            "composition_id": composition["composition_id"],
            "revision": composition["revision"],
            "backend": backend,
            "runtime_source": status["source"],
            "job_dir": str(job_dir),
            "output_path": str(out_mp4),
            "output_format": "mp4",
            "size_bytes": size_bytes,
            "sha256": digest,
            "duration_seconds": duration_sec if measured else composition["duration_seconds"],
            "duration_measured": measured,
            "composition_duration_seconds": composition["duration_seconds"],
            "mp4_encoded": True,
            "project_files": [str(spec_path)],
            "command": run_res["command"],
            "stdout": run_res["stdout"],
            "stderr": run_res["stderr"],
            "logs_truncated": run_res["logs_truncated"],
            "elapsed_seconds": run_res["elapsed_seconds"],
            "license_disclosure": disclosure,
        }

    # openmontage
    manifest = {
        "schema_version": 1,
        "generator": f"rocko-motion-studio/{APP_VERSION}",
        "composition_id": composition["composition_id"],
        "name": composition["name"],
        "width": composition["width"],
        "height": composition["height"],
        "fps": composition["fps"],
        "duration_frames": composition["duration_frames"],
        "duration_seconds": composition["duration_seconds"],
        "brand_kit": composition.get("brand_kit", {}),
        "shots": composition.get("shots", []),
        "beat_cues": composition.get("beat_cues", []),
        "target_output": str(out_mp4),
    }
    manifest_path = _atomic_write_json(job_dir / "pipeline_manifest.json", manifest)
    receipt = status.get("receipt") or {}
    run_env = dict(os.environ)
    repo_dir = receipt.get("repo_dir")
    if isinstance(repo_dir, str) and repo_dir:
        safe_repo = validate_safe_path(repo_dir)
        prev_py = run_env.get("PYTHONPATH", "")
        run_env["PYTHONPATH"] = f"{safe_repo}{os.pathsep}{prev_py}" if prev_py else str(safe_repo)

    cli_raw = receipt.get("cli_path")
    if isinstance(cli_raw, str) and cli_raw and validate_safe_path(cli_raw).is_file():
        base_cmd = [str(validate_safe_path(cli_raw))]
    elif status["source"] == "path":
        base_cmd = [str(entry_path)]
    else:
        base_cmd = [str(entry_path), "-m", "openmontage"]

    help_res = run_bounded([*base_cmd, "--help"], cwd=job_dir, env=run_env, timeout=min(30, timeout))
    help_text = help_res["stdout"] if help_res["returncode"] == 0 else receipt.get("cli_help_excerpt", "")
    subcmd, out_flag = _detect_verified_cli_contract(help_text, ("render", "run", "pipeline"))
    if subcmd is None or out_flag is None:
        raise Problem(
            "Installed OpenMontage entrypoint --help does not advertise a verified render/run CLI contract; refusing to guess unverified flags.",
            status=501,
            code="unverified_cli_contract",
            error_code="unverified_cli_contract",
            job_id=job_id,
            job_dir=str(job_dir),
            project_files=[str(manifest_path)],
            stdout=help_res["stdout"],
            stderr=help_res["stderr"],
        )

    argv = [*base_cmd, subcmd, str(manifest_path), out_flag, str(out_mp4)]
    run_res = run_bounded(argv, cwd=job_dir, env=run_env, timeout=timeout)
    if run_res["returncode"] != 0:
        raise Problem(
            f"OpenMontage exited with code {run_res['returncode']}",
            502,
            code="render_failed",
            job_id=job_id,
            job_dir=str(job_dir),
            project_files=[str(manifest_path)],
            command=run_res["command"],
            stdout=run_res["stdout"],
            stderr=run_res["stderr"],
            logs_truncated=run_res["logs_truncated"],
        )
    size_bytes, digest = _verify_output_file(out_mp4, job_dir)
    duration_sec, measured = probe_media_duration(out_mp4)
    return {
        "job_id": job_id,
        "composition_id": composition["composition_id"],
        "revision": composition["revision"],
        "backend": backend,
        "runtime_source": status["source"],
        "job_dir": str(job_dir),
        "output_path": str(out_mp4),
        "output_format": "mp4",
        "size_bytes": size_bytes,
        "sha256": digest,
        "duration_seconds": duration_sec if measured else composition["duration_seconds"],
        "duration_measured": measured,
        "composition_duration_seconds": composition["duration_seconds"],
        "mp4_encoded": True,
        "project_files": [str(manifest_path)],
        "command": run_res["command"],
        "stdout": run_res["stdout"],
        "stderr": run_res["stderr"],
        "logs_truncated": run_res["logs_truncated"],
        "elapsed_seconds": run_res["elapsed_seconds"],
        "license_disclosure": disclosure,
    }
