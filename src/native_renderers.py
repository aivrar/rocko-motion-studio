"""100% Native MIT renderers for Rocko Motion Studio.

Provides four self-contained, zero-download render engines using Python stdlib
(with optional ModernGL/NumPy/Pillow acceleration for rocko_3d and optional
system FFmpeg video encoding):

- rocko_motion: Motion graphics & kinetic typography renderer
- rocko_3d: Offscreen 3D shaded & turntable renderer (ModernGL or Z-buffer fallback)
- rocko_montage: FFmpeg timeline NLE compositor (crossfades, overlays, grade)
- rocko_capture: Storyboard contact-sheet, keyframe sequence & preview capture
"""

from __future__ import annotations

import array
import json
import math
import os
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Any, Callable

QUALITY_PRESETS: dict[str, dict[str, Any]] = {
    "draft": {"max_dim": 320, "max_frames": 24, "crf": "28", "preset": "ultrafast"},
    "high": {"max_dim": 480, "max_frames": 48, "crf": "20", "preset": "fast"},
    "master": {"max_dim": 640, "max_frames": 90, "crf": "16", "preset": "medium"},
}

# Crisp 5x7 uppercase bitmap font (row-major 5-bit masks, 7 rows each)
_FONT_5X7: dict[str, tuple[int, ...]] = {
    "A": (0b01110, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),
    "B": (0b11110, 0b10001, 0b10001, 0b11110, 0b10001, 0b10001, 0b11110),
    "C": (0b01111, 0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b01111),
    "D": (0b11110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b11110),
    "E": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b11111),
    "F": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b10000),
    "G": (0b01111, 0b10000, 0b10000, 0b10111, 0b10001, 0b10001, 0b01110),
    "H": (0b10001, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),
    "I": (0b01110, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b01110),
    "J": (0b00111, 0b00010, 0b00010, 0b00010, 0b10010, 0b10010, 0b01100),
    "K": (0b10001, 0b10010, 0b10100, 0b11000, 0b10100, 0b10010, 0b10001),
    "L": (0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b11111),
    "M": (0b10001, 0b11011, 0b10101, 0b10101, 0b10001, 0b10001, 0b10001),
    "N": (0b10001, 0b11001, 0b10101, 0b10011, 0b10001, 0b10001, 0b10001),
    "O": (0b01110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01110),
    "P": (0b11110, 0b10001, 0b10001, 0b11110, 0b10000, 0b10000, 0b10000),
    "Q": (0b01110, 0b10001, 0b10001, 0b10001, 0b10101, 0b10010, 0b01101),
    "R": (0b11110, 0b10001, 0b10001, 0b11110, 0b10100, 0b10010, 0b10001),
    "S": (0b01111, 0b10000, 0b10000, 0b01110, 0b00001, 0b00001, 0b11110),
    "T": (0b11111, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0b00100),
    "U": (0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01110),
    "V": (0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01010, 0b00100),
    "W": (0b10001, 0b10001, 0b10001, 0b10101, 0b10101, 0b11011, 0b10001),
    "X": (0b10001, 0b10001, 0b01010, 0b00100, 0b01010, 0b10001, 0b10001),
    "Y": (0b10001, 0b10001, 0b01010, 0b00100, 0b00100, 0b00100, 0b00100),
    "Z": (0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b10000, 0b11111),
    "0": (0b01110, 0b10011, 0b10101, 0b10101, 0b11001, 0b10001, 0b01110),
    "1": (0b00100, 0b01100, 0b00100, 0b00100, 0b00100, 0b00100, 0b01110),
    "2": (0b01110, 0b10001, 0b00001, 0b00110, 0b01000, 0b10000, 0b11111),
    "3": (0b11110, 0b00001, 0b00001, 0b01110, 0b00001, 0b00001, 0b11110),
    "4": (0b00010, 0b00110, 0b01010, 0b10010, 0b11111, 0b00010, 0b00010),
    "5": (0b11111, 0b10000, 0b11110, 0b00001, 0b00001, 0b10001, 0b01110),
    "6": (0b01110, 0b10000, 0b11110, 0b10001, 0b10001, 0b10001, 0b01110),
    "7": (0b11111, 0b00001, 0b00010, 0b00100, 0b01000, 0b01000, 0b01000),
    "8": (0b01110, 0b10001, 0b10001, 0b01110, 0b10001, 0b10001, 0b01110),
    "9": (0b01110, 0b10001, 0b10001, 0b01111, 0b00001, 0b00010, 0b11100),
    " ": (0, 0, 0, 0, 0, 0, 0),
    ".": (0, 0, 0, 0, 0, 0b01100, 0b01100),
    ",": (0, 0, 0, 0, 0, 0b00100, 0b01000),
    ":": (0, 0b00100, 0b00100, 0, 0b00100, 0b00100, 0),
    "-": (0, 0, 0, 0b11111, 0, 0, 0),
    "_": (0, 0, 0, 0, 0, 0, 0b11111),
    "/": (0b00001, 0b00010, 0b00100, 0b00100, 0b01000, 0b10000, 0),
    "!": (0b00100, 0b00100, 0b00100, 0b00100, 0b00100, 0, 0b00100),
    "?": (0b01110, 0b10001, 0b00010, 0b00100, 0b00100, 0, 0b00100),
    "+": (0, 0b00100, 0b00100, 0b11111, 0b00100, 0b00100, 0),
    "%": (0b11001, 0b11010, 0b00100, 0b00100, 0b01011, 0b10011, 0),
    "(": (0b00010, 0b00100, 0b01000, 0b01000, 0b01000, 0b00100, 0b00010),
    ")": (0b01000, 0b00100, 0b00010, 0b00010, 0b00010, 0b00100, 0b01000),
    "[": (0b01110, 0b01000, 0b01000, 0b01000, 0b01000, 0b01000, 0b01110),
    "]": (0b01110, 0b00010, 0b00010, 0b00010, 0b00010, 0b00010, 0b01110),
    "#": (0b01010, 0b11111, 0b01010, 0b01010, 0b11111, 0b01010, 0),
    "'": (0b00100, 0b00100, 0, 0, 0, 0, 0),
    '"': (0b01010, 0b01010, 0, 0, 0, 0, 0),
}


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _clamp_u8(val: float) -> int:
    iv = int(round(val))
    return 0 if iv < 0 else (255 if iv > 255 else iv)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _ease(name: str, t: float) -> float:
    x = _clamp(t, 0.0, 1.0)
    low = (name or "").lower()
    if low == "linear":
        return x
    if low in ("easeinoutcubic", "ease-in-out", "ease_in_out"):
        return 4.0 * x * x * x if x < 0.5 else 1.0 - ((-2.0 * x + 2.0) ** 3) / 2.0
    if low in ("easeoutexpo", "ease_out_expo"):
        return 1.0 if x >= 1.0 else 1.0 - (2.0 ** (-10.0 * x))
    if low == "spring":
        if x in (0.0, 1.0):
            return x
        return _clamp(1.0 - math.exp(-7.5 * x) * math.cos(14.0 * x), 0.0, 1.15)
    # Default: easeOutCubic
    return 1.0 - (1.0 - x) ** 3


def parse_hex_rgb(value: Any, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith("#") and len(raw) == 7:
            try:
                return (int(raw[1:3], 16), int(raw[3:5], 16), int(raw[5:7], 16))
            except ValueError:
                pass
        if raw.startswith("#") and len(raw) == 4:
            try:
                return (int(raw[1] * 2, 16), int(raw[2] * 2, 16), int(raw[3] * 2, 16))
            except ValueError:
                pass
    return fallback


def extract_palette(composition: dict[str, Any]) -> dict[str, tuple[int, int, int]]:
    bk = composition.get("brand_kit") or {}
    colors = bk.get("colors")
    bg = (10, 14, 26)
    fg = (248, 250, 252)
    primary = (56, 189, 248)
    secondary = (168, 85, 247)
    accent = (34, 211, 238)
    surface = (19, 29, 53)
    if isinstance(colors, list):
        if len(colors) > 0:
            bg = parse_hex_rgb(colors[0], bg)
        if len(colors) > 1:
            fg = parse_hex_rgb(colors[1], fg)
        if len(colors) > 2:
            primary = parse_hex_rgb(colors[2], primary)
        if len(colors) > 3:
            secondary = parse_hex_rgb(colors[3], secondary)
        if len(colors) > 4:
            accent = parse_hex_rgb(colors[4], accent)
        if len(colors) > 5:
            surface = parse_hex_rgb(colors[5], surface)
    elif isinstance(colors, dict):
        bg = parse_hex_rgb(colors.get("background") or colors.get("bg"), bg)
        fg = parse_hex_rgb(colors.get("text") or colors.get("foreground"), fg)
        primary = parse_hex_rgb(colors.get("primary"), primary)
        secondary = parse_hex_rgb(colors.get("secondary"), secondary)
        accent = parse_hex_rgb(colors.get("accent"), accent)
        surface = parse_hex_rgb(colors.get("surface"), surface)
    return {
        "bg": bg,
        "fg": fg,
        "primary": primary,
        "secondary": secondary,
        "accent": accent,
        "surface": surface,
    }


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    k = _clamp(t, 0.0, 1.0)
    return (
        _clamp_u8(a[0] + (b[0] - a[0]) * k),
        _clamp_u8(a[1] + (b[1] - a[1]) * k),
        _clamp_u8(a[2] + (b[2] - a[2]) * k),
    )


def _compute_render_dims(comp_w: int, comp_h: int, max_dim: int) -> tuple[int, int]:
    w = max(64, int(comp_w or 1280))
    h = max(64, int(comp_h or 720))
    scale = min(1.0, float(max_dim) / float(max(w, h)))
    rw = max(64, int(round(w * scale)))
    rh = max(64, int(round(h * scale)))
    # Ensure even dimensions for H.264 yuv420p compatibility
    rw = rw - (rw % 2)
    rh = rh - (rh % 2)
    return max(64, rw), max(64, rh)


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag)
    crc = zlib.crc32(payload, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def encode_rgb_png(width: int, height: int, rgb_buf: bytes | bytearray) -> bytes:
    """Encode an RGB24 buffer into a valid PNG byte payload using stdlib zlib."""
    stride = width * 3
    raw = bytearray((stride + 1) * height)
    dst = 0
    src = 0
    for _ in range(height):
        raw[dst] = 0  # Filter type 0 (None)
        raw[dst + 1 : dst + 1 + stride] = rgb_buf[src : src + stride]
        dst += stride + 1
        src += stride
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=1)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _atomic_write_file(dest: Path, data: bytes) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix="tmp_frame_", delete=False) as fh:
        tmp = Path(fh.name)
    try:
        tmp.write_bytes(data)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


class FrameCanvas:
    """Fast pure-Python RGB24 software rasterizer using scanline slice operations."""

    def __init__(self, width: int, height: int, bg: tuple[int, int, int] = (10, 14, 26)) -> None:
        self.width = width
        self.height = height
        self.buf = bytearray(bytes(bg) * (width * height))

    def fill_vertical_gradient(self, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> None:
        w = self.width
        h = self.height
        stride = w * 3
        denom = max(1, h - 1)
        for y in range(h):
            t = y / denom
            row = bytes(_mix_rgb(top, bottom, t)) * w
            off = y * stride
            self.buf[off : off + stride] = row

    def fill_rect(self, x: int, y: int, w: int, h: int, rgb: tuple[int, int, int], alpha: float = 1.0) -> None:
        if w <= 0 or h <= 0 or alpha <= 0.0:
            return
        x0 = max(0, int(x))
        y0 = max(0, int(y))
        x1 = min(self.width, int(x + w))
        y1 = min(self.height, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return
        span_px = x1 - x0
        stride = self.width * 3
        if alpha >= 0.999:
            row = bytes(rgb) * span_px
            span_bytes = span_px * 3
            for row_y in range(y0, y1):
                off = row_y * stride + x0 * 3
                self.buf[off : off + span_bytes] = row
        else:
            a = _clamp(alpha, 0.0, 1.0)
            ia = 1.0 - a
            r_add = rgb[0] * a
            g_add = rgb[1] * a
            b_add = rgb[2] * a
            buf = self.buf
            for row_y in range(y0, y1):
                off = row_y * stride + x0 * 3
                end = off + span_px * 3
                for idx in range(off, end, 3):
                    buf[idx] = int(buf[idx] * ia + r_add)
                    buf[idx + 1] = int(buf[idx + 1] * ia + g_add)
                    buf[idx + 2] = int(buf[idx + 2] * ia + b_add)

    def draw_rect_outline(self, x: int, y: int, w: int, h: int, rgb: tuple[int, int, int], thickness: int = 2) -> None:
        t = max(1, thickness)
        self.fill_rect(x, y, w, t, rgb)
        self.fill_rect(x, y + h - t, w, t, rgb)
        self.fill_rect(x, y, t, h, rgb)
        self.fill_rect(x + w - t, y, t, h, rgb)

    def draw_circle(self, cx: int, cy: int, radius: int, rgb: tuple[int, int, int], alpha: float = 1.0) -> None:
        if radius <= 0:
            return
        r2 = radius * radius
        for dy in range(-radius, radius + 1):
            dx = int(math.sqrt(max(0, r2 - dy * dy)))
            self.fill_rect(cx - dx, cy + dy, dx * 2 + 1, 1, rgb, alpha=alpha)

    def draw_line(self, x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int]) -> None:
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        w, h = self.width, self.height
        buf = self.buf
        r, g, b = rgb
        while True:
            if 0 <= x0 < w and 0 <= y0 < h:
                off = (y0 * w + x0) * 3
                buf[off] = r
                buf[off + 1] = g
                buf[off + 2] = b
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def draw_text(
        self,
        text: str,
        x: int,
        y: int,
        scale: int,
        rgb: tuple[int, int, int],
        *,
        align: str = "left",
        max_chars: int = 44,
    ) -> None:
        cleaned = str(text or "").upper()[:max_chars].strip()
        if not cleaned:
            return
        sc = max(1, int(scale))
        char_w = 6 * sc
        total_w = len(cleaned) * char_w - sc
        if align == "center":
            start_x = int(x - total_w // 2)
        elif align == "right":
            start_x = int(x - total_w)
        else:
            start_x = int(x)
        cursor_x = start_x
        for ch in cleaned:
            glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
            for row_idx, bits in enumerate(glyph):
                if bits == 0:
                    continue
                py = y + row_idx * sc
                for col_idx in range(5):
                    if bits & (1 << (4 - col_idx)):
                        self.fill_rect(cursor_x + col_idx * sc, py, sc, sc, rgb)
            cursor_x += char_w

    def blit_scaled_from(self, src: "FrameCanvas", dst_x: int, dst_y: int, dst_w: int, dst_h: int) -> None:
        """Nearest-neighbor blit of another FrameCanvas into a destination rectangle."""
        if dst_w <= 0 or dst_h <= 0:
            return
        sw, sh = src.width, src.height
        sbuf = src.buf
        dbuf = self.buf
        dw, dh = self.width, self.height
        for ty in range(dst_h):
            dy = dst_y + ty
            if dy < 0 or dy >= dh:
                continue
            sy = min(sh - 1, (ty * sh) // dst_h)
            s_row = sy * sw * 3
            d_row = dy * dw * 3
            for tx in range(dst_w):
                dx = dst_x + tx
                if dx < 0 or dx >= dw:
                    continue
                sx = min(sw - 1, (tx * sw) // dst_w)
                soff = s_row + sx * 3
                doff = d_row + dx * 3
                dbuf[doff : doff + 3] = sbuf[soff : soff + 3]

    def to_png_bytes(self) -> bytes:
        return encode_rgb_png(self.width, self.height, self.buf)

    def save_png(self, path: Path) -> int:
        payload = self.to_png_bytes()
        _atomic_write_file(path, payload)
        return len(payload)


def _normalize_shots(composition: dict[str, Any]) -> list[dict[str, Any]]:
    fps = max(1, int(composition.get("fps", 60)))
    total_frames = max(1, int(composition.get("duration_frames", fps * 3)))
    raw = composition.get("shots") or []
    if not raw:
        return [
            {
                "shot_id": "title",
                "title": str(composition.get("name") or "Rocko Motion Studio"),
                "headline": str(composition.get("name") or "Rocko Motion Studio"),
                "subtitle": "Native MIT Motion Graphics",
                "recipe": "product_launch",
                "start_frame": 0,
                "duration_frames": total_frames,
                "layers": [{"type": "text", "text": str(composition.get("name") or "Rocko Motion Studio")}],
            }
        ]
    ordered = sorted(raw, key=lambda s: int(s.get("start_frame", 0)))
    return ordered


def _active_shot_at(shots: list[dict[str, Any]], frame_idx: int, total_frames: int) -> tuple[dict[str, Any], int, float]:
    for idx, shot in enumerate(shots):
        sf = int(shot.get("start_frame", 0))
        df = max(1, int(shot.get("duration_frames", total_frames)))
        if sf <= frame_idx < sf + df:
            prog = _clamp((frame_idx - sf) / max(1.0, float(df - 1)), 0.0, 1.0)
            return shot, idx, prog
    last = shots[-1]
    return last, len(shots) - 1, 1.0


def _beat_pulse_at(composition: dict[str, Any], time_sec: float) -> float:
    cues = composition.get("beat_cues") or []
    nearest = 999.0
    for cue in cues:
        if isinstance(cue, dict) and isinstance(cue.get("time_seconds"), (int, float)):
            diff = time_sec - float(cue["time_seconds"])
            if 0.0 <= diff < nearest:
                nearest = diff
    if nearest > 0.22:
        return 0.0
    return (1.0 - nearest / 0.22) ** 2


def _render_motion_frame(
    composition: dict[str, Any],
    shots: list[dict[str, Any]],
    palette: dict[str, tuple[int, int, int]],
    width: int,
    height: int,
    comp_frame: int,
    total_comp_frames: int,
    fps: int,
) -> FrameCanvas:
    shot, shot_idx, local_prog = _active_shot_at(shots, comp_frame, total_comp_frames)
    global_prog = _clamp(comp_frame / max(1.0, float(total_comp_frames - 1)), 0.0, 1.0)
    time_sec = comp_frame / max(1.0, float(fps))
    pulse = _beat_pulse_at(composition, time_sec)
    eased = _ease(str(shot.get("easing") or "easeOutCubic"), min(1.0, local_prog * 2.2))

    # Subtle animated gradient shifting across shots
    top_col = _mix_rgb(palette["bg"], palette["surface"], 0.2 + 0.15 * math.sin(global_prog * math.pi))
    bot_col = _mix_rgb(palette["surface"], palette["primary"], 0.12 + 0.12 * pulse)
    canvas = FrameCanvas(width, height, bg=top_col)
    canvas.fill_vertical_gradient(top_col, bot_col)

    # Subtle studio grid lines
    grid_col = _mix_rgb(palette["bg"], palette["fg"], 0.09)
    step = max(24, min(width, height) // 10)
    for gx in range(step, width, step):
        canvas.fill_rect(gx, 0, 1, height, grid_col)
    for gy in range(step, height, step):
        canvas.fill_rect(0, gy, width, 1, grid_col)

    # Ambient glowing accent bands (C-speed scanline fills)
    orb_x = int(width * (0.22 + 0.56 * math.sin(global_prog * math.pi + shot_idx)))
    orb_y = int(height * (0.30 + 0.14 * math.cos(global_prog * math.pi * 2.0)))
    orb_r = int(min(width, height) * (0.16 + 0.04 * pulse))
    canvas.draw_circle(orb_x, orb_y, orb_r, _mix_rgb(top_col, palette["primary"], 0.22), alpha=1.0)
    canvas.draw_circle(orb_x, orb_y, max(4, orb_r // 2), _mix_rgb(top_col, palette["accent"], 0.3), alpha=1.0)

    recipe = str(shot.get("recipe") or "").lower()
    pad_x = max(14, int(width * 0.07))
    pad_y = max(14, int(height * 0.08))
    slide_y = int(_lerp(height * 0.08, 0.0, eased))

    headline = str(shot.get("headline") or shot.get("title") or composition.get("name") or "ROCKO MOTION")
    layers = shot.get("layers") or []
    layer_texts = [str(ly.get("text") or ly.get("label") or "") for ly in layers if isinstance(ly, dict)]
    layer_texts = [t for t in layer_texts if t.strip()]
    subtitle = str(shot.get("subtitle") or (layer_texts[0] if layer_texts and layer_texts[0] != headline else ""))
    kicker = str(shot.get("kicker") or f"SHOT {shot_idx + 1} / {len(shots)}")

    sc_head = max(2, min(width, height) // 75)
    sc_sub = max(1, min(width, height) // 130)

    card_fill = _mix_rgb(top_col, palette["surface"], 0.85)
    if "lower" in recipe:
        # Lower-third broadcast chyron card
        bar_h = max(44, int(height * 0.22))
        bar_y = height - pad_y - bar_h + slide_y
        bar_w = int((width - pad_x * 2) * _clamp(eased, 0.15, 1.0))
        canvas.fill_rect(pad_x, bar_y, bar_w, bar_h, card_fill, alpha=1.0)
        canvas.fill_rect(pad_x, bar_y, max(4, width // 80), bar_h, palette["accent"])
        canvas.draw_text(kicker, pad_x + 16, bar_y + 8, sc_sub, palette["accent"])
        canvas.draw_text(headline, pad_x + 16, bar_y + 8 + sc_sub * 10, sc_head, palette["fg"])
    else:
        # Hero card / kinetic typography / feature / diagram layout
        card_w = width - pad_x * 2
        card_h = int(height * 0.64)
        card_y = int(height * 0.14) + slide_y
        canvas.fill_rect(pad_x, card_y, card_w, card_h, card_fill, alpha=1.0)
        border_col = palette["accent"] if pulse > 0.25 else palette["primary"]
        canvas.draw_rect_outline(pad_x, card_y, card_w, card_h, border_col, thickness=2)

        # Top accent stripe animating in
        stripe_w = int(card_w * _clamp(eased, 0.08, 1.0))
        canvas.fill_rect(pad_x, card_y, stripe_w, max(3, height // 90), palette["primary"])

        # Kicker + Headline + Subtitle
        cx = width // 2
        canvas.draw_text(kicker, cx, card_y + int(card_h * 0.14), sc_sub, palette["accent"], align="center")
        canvas.draw_text(headline, cx, card_y + int(card_h * 0.34), sc_head, palette["fg"], align="center", max_chars=26)
        if subtitle:
            canvas.draw_text(subtitle, cx, card_y + int(card_h * 0.56), sc_sub, _mix_rgb(palette["fg"], palette["primary"], 0.35), align="center", max_chars=40)

        # Animated nodes / feature pills or bar telemetry
        nodes = shot.get("nodes") or []
        if nodes:
            labels = [n["label"] if isinstance(n, dict) else str(n) for n in nodes[:4]]
            gap = 8
            pill_w = max(24, (card_w - 32 - gap * (len(labels) - 1)) // max(1, len(labels)))
            pill_h = max(18, int(card_h * 0.18))
            pill_y = card_y + int(card_h * 0.74)
            pill_bg = _mix_rgb(card_fill, palette["bg"], 0.85)
            for idx, lbl in enumerate(labels):
                stagger = _ease("easeOutCubic", _clamp((local_prog - idx * 0.08) * 2.4, 0.0, 1.0))
                px = pad_x + 16 + idx * (pill_w + gap)
                py = pill_y + int((1.0 - stagger) * 14)
                canvas.fill_rect(px, py, pill_w, pill_h, pill_bg, alpha=1.0)
                bar_col = palette["primary"] if idx % 2 == 0 else palette["secondary"]
                canvas.fill_rect(px, py, int(pill_w * stagger), 3, bar_col)
                canvas.draw_text(lbl, px + pill_w // 2, py + max(5, (pill_h - 7 * sc_sub) // 2), sc_sub, palette["fg"], align="center", max_chars=12)

    # Bottom progress bar & timecode badge
    prog_y = height - max(10, int(height * 0.055))
    prog_w = width - pad_x * 2
    canvas.fill_rect(pad_x, prog_y, prog_w, max(4, height // 80), _mix_rgb(bot_col, palette["bg"], 0.8), alpha=1.0)
    fill_w = max(2, int(prog_w * global_prog))
    canvas.fill_rect(pad_x, prog_y, fill_w, max(4, height // 80), palette["accent"])

    return canvas


def _build_storyboard_sheet(frames: list[FrameCanvas], labels: list[str], palette: dict[str, tuple[int, int, int]]) -> FrameCanvas:
    """Compose up to 12 keyframes into a crisp multi-column storyboard contact sheet."""
    count = max(1, min(len(frames), 12))
    selected = frames[:count]
    cols = min(3, count) if count > 1 else 1
    rows = math.ceil(count / cols)
    sample = selected[0]
    aspect = sample.width / max(1.0, float(sample.height))
    cell_w = 240
    cell_h = max(120, int(round(cell_w / max(0.4, min(2.4, aspect)))))
    pad = 14
    header_h = 34
    label_h = 20

    sheet_w = pad + cols * (cell_w + pad)
    sheet_h = header_h + pad + rows * (cell_h + label_h + pad)
    # Even dims
    sheet_w += sheet_w % 2
    sheet_h += sheet_h % 2
    sheet = FrameCanvas(sheet_w, sheet_h, bg=palette["bg"])
    sheet.fill_rect(0, 0, sheet_w, header_h, palette["surface"])
    sheet.draw_text("ROCKO CAPTURE STORYBOARD", pad, 10, 2, palette["accent"])

    for idx, frame in enumerate(selected):
        r = idx // cols
        c = idx % cols
        dx = pad + c * (cell_w + pad)
        dy = header_h + pad + r * (cell_h + label_h + pad)
        sheet.blit_scaled_from(frame, dx, dy, cell_w, cell_h)
        sheet.draw_rect_outline(dx, dy, cell_w, cell_h, palette["primary"], thickness=1)
        lbl = labels[idx] if idx < len(labels) else f"KEYFRAME {idx + 1}"
        sheet.draw_text(lbl, dx + 2, dy + cell_h + 5, 1, palette["fg"], max_chars=36)
    return sheet


# ---------------------------------------------------------------------------
# Deterministic Z-Buffered 3D Software Rasterizer + Optional ModernGL Backend
# ---------------------------------------------------------------------------

def _build_3d_scene_geometry(palette: dict[str, tuple[int, int, int]]) -> list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[int, int, int]]]:
    """Build a shaded 3D studio hero assembly (octahedral crystal + plinth + orbiting cube)."""
    tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[int, int, int]]] = []

    # 1. Central beveled diamond / octahedron hero
    top = (0.0, 1.35, 0.0)
    bot = (0.0, -1.05, 0.0)
    ring = [(1.05, 0.15, 0.0), (0.0, 0.15, 1.05), (-1.05, 0.15, 0.0), (0.0, 0.15, -1.05)]
    c_prim = palette["primary"]
    c_sec = palette["secondary"]
    c_acc = palette["accent"]
    for i in range(4):
        a = ring[i]
        b = ring[(i + 1) % 4]
        col = c_prim if i % 2 == 0 else c_sec
        tris.append((top, a, b, col))
        tris.append((bot, b, a, _mix_rgb(col, c_acc, 0.35)))

    # 2. Studio pedestal slab under the hero
    py0, py1, pr = -1.35, -1.12, 1.55
    p_col = _mix_rgb(palette["surface"], palette["fg"], 0.25)
    corners_top = [(-pr, py1, -pr), (pr, py1, -pr), (pr, py1, pr), (-pr, py1, pr)]
    corners_bot = [(-pr, py0, -pr), (pr, py0, -pr), (pr, py0, pr), (-pr, py0, pr)]
    tris.append((corners_top[0], corners_top[2], corners_top[1], p_col))
    tris.append((corners_top[0], corners_top[3], corners_top[2], p_col))
    for i in range(4):
        ni = (i + 1) % 4
        side_c = _mix_rgb(palette["surface"], palette["primary"], 0.18)
        tris.append((corners_top[i], corners_bot[i], corners_bot[ni], side_c))
        tris.append((corners_top[i], corners_bot[ni], corners_top[ni], side_c))

    # 3. Orbiting satellite cube
    ox, oy, oz, s = 1.65, 0.55, 0.4, 0.28
    verts = [
        (ox - s, oy - s, oz + s), (ox + s, oy - s, oz + s), (ox + s, oy + s, oz + s), (ox - s, oy + s, oz + s),
        (ox - s, oy - s, oz - s), (ox + s, oy - s, oz - s), (ox + s, oy + s, oz - s), (ox - s, oy + s, oz - s),
    ]
    cube_faces = [
        (0, 1, 2, 3), (5, 4, 7, 6), (3, 2, 6, 7), (4, 5, 1, 0), (1, 5, 6, 2), (4, 0, 3, 7),
    ]
    for f0, f1, f2, f3 in cube_faces:
        tris.append((verts[f0], verts[f1], verts[f2], c_acc))
        tris.append((verts[f0], verts[f2], verts[f3], c_acc))
    return tris


def _render_3d_software_frame(
    width: int,
    height: int,
    palette: dict[str, tuple[int, int, int]],
    geometry: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[int, int, int]]],
    angle_y: float,
    angle_x: float,
    cam_dist: float,
    title_overlay: str,
) -> FrameCanvas:
    canvas = FrameCanvas(width, height, bg=palette["bg"])
    canvas.fill_vertical_gradient(palette["bg"], _mix_rgb(palette["surface"], palette["primary"], 0.14))

    cx, sx = math.cos(angle_x), math.sin(angle_x)
    cy, sy = math.cos(angle_y), math.sin(angle_y)
    fov = min(width, height) * 1.15
    half_w = width * 0.5
    half_h = height * 0.5

    def transform(p: tuple[float, float, float]) -> tuple[float, float, float]:
        x0, y0, z0 = p
        # Rotate Y then X
        x1 = x0 * cy + z0 * sy
        z1 = -x0 * sy + z0 * cy
        y2 = y0 * cx - z1 * sx
        z2 = y0 * sx + z1 * cx + cam_dist
        return (x1, y2, z2)

    # Turntable floor grid lines
    grid_col = _mix_rgb(palette["surface"], palette["primary"], 0.32)
    gy = -1.36
    for g in range(-3, 4):
        p_a = transform((float(g), gy, -3.0))
        p_b = transform((float(g), gy, 3.0))
        if p_a[2] > 0.3 and p_b[2] > 0.3:
            canvas.draw_line(
                int(half_w + p_a[0] * fov / p_a[2]),
                int(half_h - p_a[1] * fov / p_a[2]),
                int(half_w + p_b[0] * fov / p_b[2]),
                int(half_h - p_b[1] * fov / p_b[2]),
                grid_col,
            )
        p_c = transform((-3.0, gy, float(g)))
        p_d = transform((3.0, gy, float(g)))
        if p_c[2] > 0.3 and p_d[2] > 0.3:
            canvas.draw_line(
                int(half_w + p_c[0] * fov / p_c[2]),
                int(half_h - p_c[1] * fov / p_c[2]),
                int(half_w + p_d[0] * fov / p_d[2]),
                int(half_h - p_d[1] * fov / p_d[2]),
                grid_col,
            )

    zbuf = array.array("f", [1e9]) * (width * height)
    buf = canvas.buf
    light_key = (0.52, 0.72, -0.46)
    light_fill = (-0.6, 0.25, -0.75)

    for v0, v1, v2, base_col in geometry:
        t0 = transform(v0)
        t1 = transform(v1)
        t2 = transform(v2)
        if t0[2] <= 0.25 or t1[2] <= 0.25 or t2[2] <= 0.25:
            continue

        # Face normal in camera space
        ux, uy, uz = t1[0] - t0[0], t1[1] - t0[1], t1[2] - t0[2]
        vx, vy, vz = t2[0] - t0[0], t2[1] - t0[1], t2[2] - t0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nlen < 1e-7:
            continue
        nx /= nlen
        ny /= nlen
        nz /= nlen
        # Backface cull (facing camera means nz < 0 in +Z away view)
        if nz >= 0.0:
            continue

        # Studio 3-point + Fresnel rim shading
        diff_key = max(0.0, nx * light_key[0] + ny * light_key[1] + nz * light_key[2])
        diff_fill = max(0.0, nx * light_fill[0] + ny * light_fill[1] + nz * light_fill[2]) * 0.35
        rim = (1.0 - max(0.0, -nz)) ** 2.2 * 0.38
        spec = max(0.0, diff_key) ** 10 * 0.45
        shade = 0.24 + diff_key * 0.72 + diff_fill
        fr = _clamp_u8(base_col[0] * shade + 255 * (spec + rim * 0.4))
        fg = _clamp_u8(base_col[1] * shade + 255 * (spec + rim * 0.6))
        fb = _clamp_u8(base_col[2] * shade + 255 * (spec + rim * 0.8))

        # Project vertices
        sx0 = half_w + t0[0] * fov / t0[2]
        sy0 = half_h - t0[1] * fov / t0[2]
        sx1 = half_w + t1[0] * fov / t1[2]
        sy1 = half_h - t1[1] * fov / t1[2]
        sx2 = half_w + t2[0] * fov / t2[2]
        sy2 = half_h - t2[1] * fov / t2[2]

        min_x = max(0, int(math.floor(min(sx0, sx1, sx2))))
        max_x = min(width - 1, int(math.ceil(max(sx0, sx1, sx2))))
        min_y = max(0, int(math.floor(min(sy0, sy1, sy2))))
        max_y = min(height - 1, int(math.ceil(max(sy0, sy1, sy2))))
        if min_x > max_x or min_y > max_y:
            continue

        denom = (sy1 - sy2) * (sx0 - sx2) + (sx2 - sx1) * (sy0 - sy2)
        if abs(denom) < 1e-6:
            continue
        inv_denom = 1.0 / denom

        for py in range(min_y, max_y + 1):
            py_f = py + 0.5
            row_idx = py * width
            for px in range(min_x, max_x + 1):
                px_f = px + 0.5
                w0 = ((sy1 - sy2) * (px_f - sx2) + (sx2 - sx1) * (py_f - sy2)) * inv_denom
                if w0 < 0.0:
                    continue
                w1 = ((sy2 - sy0) * (px_f - sx2) + (sx0 - sx2) * (py_f - sy2)) * inv_denom
                if w1 < 0.0:
                    continue
                w2 = 1.0 - w0 - w1
                if w2 < 0.0:
                    continue
                z_val = w0 * t0[2] + w1 * t1[2] + w2 * t2[2]
                z_idx = row_idx + px
                if z_val < zbuf[z_idx]:
                    zbuf[z_idx] = z_val
                    boff = z_idx * 3
                    buf[boff] = fr
                    buf[boff + 1] = fg
                    buf[boff + 2] = fb

    if title_overlay:
        sc = max(1, min(width, height) // 130)
        canvas.fill_rect(10, height - 28, min(width - 20, len(title_overlay[:32]) * 6 * sc + 16), 20, palette["bg"], alpha=1.0)
        canvas.draw_text(title_overlay, 16, height - 22, sc, palette["accent"], max_chars=32)
    return canvas


def _try_render_3d_moderngl(
    frames_dir: Path,
    width: int,
    height: int,
    frame_count: int,
    palette: dict[str, tuple[int, int, int]],
) -> tuple[str | None, list[Path]]:
    """Attempt headless ModernGL rendering when moderngl + numpy + PIL are installed."""
    try:
        import moderngl  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]
    except ImportError:
        return None, []

    ctx = None
    backend_tag = None
    for try_egl in (True, False):
        try:
            ctx = moderngl.create_standalone_context(backend="egl") if try_egl else moderngl.create_standalone_context()
            backend_tag = "moderngl_egl" if try_egl else "moderngl_standalone"
            break
        except Exception:
            ctx = None
    if ctx is None or backend_tag is None:
        return None, []

    written: list[Path] = []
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
                    vec3 n = normalize(v_norm);
                    float key = max(dot(n, normalize(vec3(0.6, 0.8, 1.0))), 0.0);
                    float fill = max(dot(n, normalize(vec3(-0.6, 0.3, 0.5))), 0.0) * 0.35;
                    fragColor = vec4(u_color * (0.24 + key * 0.72 + fill), 1.0);
                }
            """,
        )
        faces = [
            ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, -1, 1), (1, 1, 1), (-1, 1, 1)]),
            ((0, 0, -1), [(-1, -1, -1), (-1, 1, -1), (1, 1, -1), (-1, -1, -1), (1, 1, -1), (1, -1, -1)]),
            ((0, 1, 0), [(-1, 1, -1), (-1, 1, 1), (1, 1, 1), (-1, 1, -1), (1, 1, 1), (1, 1, -1)]),
            ((0, -1, 0), [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, -1), (1, -1, 1), (-1, -1, 1)]),
            ((1, 0, 0), [(1, -1, -1), (1, 1, -1), (1, 1, 1), (1, -1, -1), (1, 1, 1), (1, -1, 1)]),
            ((-1, 0, 0), [(-1, -1, -1), (-1, -1, 1), (-1, 1, 1), (-1, -1, -1), (-1, 1, 1), (-1, 1, -1)]),
        ]
        verts = []
        for n, vlist in faces:
            for v in vlist:
                verts.extend([float(v[0]), float(v[1]), float(v[2]), float(n[0]), float(n[1]), float(n[2])])
        vbo = ctx.buffer(np.array(verts, dtype="f4").tobytes())
        vao = ctx.simple_vertex_array(prog, vbo, "in_pos", "in_norm")
        fbo = ctx.simple_framebuffer((width, height))
        fbo.use()

        f = 1.0 / math.tan(math.radians(45.0) / 2.0)
        aspect = float(width) / max(1.0, float(height))
        near, far = 0.1, 100.0
        proj = np.zeros((4, 4), dtype="f4")
        proj[0, 0] = f / aspect
        proj[1, 1] = f
        proj[2, 2] = (far + near) / (near - far)
        proj[2, 3] = (2.0 * far * near) / (near - far)
        proj[3, 2] = -1.0

        bg = tuple(c / 255.0 for c in palette["bg"])
        fg = tuple(c / 255.0 for c in palette["primary"])
        prog["u_color"].value = fg

        for idx in range(frame_count):
            t = idx / max(1.0, float(frame_count))
            ax = 0.42 + 0.25 * math.sin(t * math.tau)
            ay = t * math.tau
            cx, sx = math.cos(ax), math.sin(ax)
            cy, sy = math.cos(ay), math.sin(ay)
            rx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]], dtype="f4")
            ry = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], dtype="f4")
            tr = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, -4.4], [0, 0, 0, 1]], dtype="f4")
            mvp = (proj @ tr @ rx @ ry).T.astype("f4")
            prog["u_mvp"].write(mvp.tobytes())
            ctx.clear(bg[0], bg[1], bg[2], 1.0)
            vao.render(moderngl.TRIANGLES)
            raw = fbo.read(components=3)
            img = Image.frombytes("RGB", (width, height), raw).transpose(Image.FLIP_TOP_BOTTOM)
            out_png = frames_dir / f"frame_{idx:06d}.png"
            img.save(out_png)
            written.append(out_png)
        return backend_tag, written
    except Exception:
        return None, []
    finally:
        try:
            ctx.release()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# FFmpeg Video Encoding Helpers
# ---------------------------------------------------------------------------

def _encode_sequence_ffmpeg(
    ffmpeg_path: Path,
    frames_pattern: Path,
    output_path: Path,
    *,
    in_fps: float,
    out_fps: int,
    target_w: int,
    target_h: int,
    quality: str,
    job_dir: Path,
    timeout: int,
    run_bounded: Callable[..., dict[str, Any]],
    extra_vf: str | None = None,
) -> dict[str, Any]:
    preset_cfg = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["high"])
    ext = output_path.suffix.lower()
    even_w = max(2, target_w - (target_w % 2))
    even_h = max(2, target_h - (target_h % 2))
    vf_parts = [f"scale={even_w}:{even_h}:flags=lanczos"]
    if extra_vf:
        vf_parts.append(extra_vf)

    if ext == ".gif":
        vf_gif = ",".join([*vf_parts, "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"])
        argv = [
            str(ffmpeg_path),
            "-y",
            "-framerate",
            f"{max(0.5, in_fps):.4f}",
            "-i",
            str(frames_pattern),
            "-vf",
            vf_gif,
            "-r",
            str(min(24, out_fps)),
            str(output_path),
        ]
    elif ext == ".webm":
        argv = [
            str(ffmpeg_path),
            "-y",
            "-framerate",
            f"{max(0.5, in_fps):.4f}",
            "-i",
            str(frames_pattern),
            "-vf",
            ",".join(vf_parts),
            "-r",
            str(out_fps),
            "-c:v",
            "libvpx-vp9",
            "-b:v",
            "0",
            "-crf",
            "32",
            "-pix_fmt",
            "yuv420p",
            str(output_path),
        ]
    else:
        argv = [
            str(ffmpeg_path),
            "-y",
            "-framerate",
            f"{max(0.5, in_fps):.4f}",
            "-i",
            str(frames_pattern),
            "-vf",
            ",".join(vf_parts),
            "-r",
            str(out_fps),
            "-c:v",
            "libx264",
            "-preset",
            preset_cfg["preset"],
            "-crf",
            preset_cfg["crf"],
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    return run_bounded(argv, cwd=job_dir, timeout=timeout)


def _check_tsx_and_composition(
    composition: dict[str, Any],
    tsx_source: str | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    if not composition.get("shots"):
        findings.append({
            "id": "floor.no_shots",
            "source": "floor.structure",
            "severity": "warn",
            "what": "Composition has no shots; rendering title card fallback.",
        })
    if tsx_source is not None:
        if tsx_source.count("{") != tsx_source.count("}") or tsx_source.count("(") != tsx_source.count(")"):
            findings.append({
                "id": "tsx.unbalanced_delimiters",
                "source": "check.tsx",
                "severity": "error",
                "what": "Custom tsx_source has unbalanced braces or parentheses.",
            })
    passed = not any(f["severity"] == "error" for f in findings)
    return {
        "passed": passed,
        "returncode": 0 if passed else 2,
        "stdout": "native rocko_motion check passed\n" if passed else "",
        "stderr": "" if passed else "; ".join(f["what"] for f in findings if f["severity"] == "error"),
        "findings": findings,
    }, findings


# ---------------------------------------------------------------------------
# Public Native MIT Renderer Entrypoints
# ---------------------------------------------------------------------------

def render_rocko_motion(
    composition: dict[str, Any],
    job_dir: Path,
    output_path: Path,
    *,
    quality: str,
    run_check: bool,
    tsx_source: str | None,
    timeout: int,
    ffmpeg_path: Path | None,
    run_bounded: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """Native MIT motion graphics & kinetic typography renderer (replaces raea)."""
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["high"])
    comp_w = int(composition.get("width", 1920))
    comp_h = int(composition.get("height", 1080))
    fps = max(1, int(composition.get("fps", 60)))
    total_comp_frames = max(1, int(composition.get("duration_frames", fps * 3)))
    duration_sec = max(1.0 / fps, float(composition.get("duration_seconds", total_comp_frames / fps)))
    rw, rh = _compute_render_dims(comp_w, comp_h, preset["max_dim"])
    frame_count = max(2, min(total_comp_frames, preset["max_frames"]))

    project_files: list[str] = []
    comp_file = job_dir / "composition.json"
    _atomic_write_file(comp_file, json.dumps(composition, indent=2, sort_keys=True).encode("utf-8"))
    project_files.append(str(comp_file))
    if tsx_source is not None:
        tsx_file = job_dir / "edit.tsx"
        _atomic_write_file(tsx_file, tsx_source.encode("utf-8"))
        project_files.append(str(tsx_file))

    check_result = None
    floor_findings: list[dict[str, Any]] = []
    if run_check:
        check_result, floor_findings = _check_tsx_and_composition(composition, tsx_source)
        if not check_result["passed"]:
            return {
                "check_failed": True,
                "check_result": check_result,
                "project_files": project_files,
            }

    palette = extract_palette(composition)
    shots = _normalize_shots(composition)
    frames_dir = job_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    rendered_canvases: list[FrameCanvas] = []
    total_png_bytes = 0
    for idx in range(frame_count):
        frac = idx / max(1.0, float(frame_count - 1))
        comp_f = int(round(frac * max(0, total_comp_frames - 1)))
        canvas = _render_motion_frame(composition, shots, palette, rw, rh, comp_f, total_comp_frames, fps)
        frame_path = frames_dir / f"frame_{idx:06d}.png"
        total_png_bytes += canvas.save_png(frame_path)
        if idx in (0, frame_count // 2, frame_count - 1):
            rendered_canvases.append(canvas)

    # Generate storyboard thumbnail sheet alongside frames
    storyboard_path = job_dir / "storyboard.png"
    sheet = _build_storyboard_sheet(
        rendered_canvases,
        ["START", "MIDPOINT", "END"],
        palette,
    )
    sheet.save_png(storyboard_path)

    in_fps = frame_count / duration_sec
    ext = output_path.suffix.lower()
    if ext == ".png":
        _atomic_write_file(output_path, storyboard_path.read_bytes())
        return {
            "renderer_used": "native_rocko_motion_rgb",
            "output_path": output_path,
            "output_format": "png",
            "mp4_encoded": False,
            "frame_count": frame_count,
            "frames_dir": frames_dir,
            "storyboard_path": storyboard_path,
            "total_png_bytes": total_png_bytes,
            "project_files": project_files,
            "check_result": check_result,
            "floor_findings": floor_findings,
            "command": ["native:rocko_motion", f"--quality={quality}", f"--frames={frame_count}"],
            "stdout": f"Rendered {frame_count} motion frames ({rw}x{rh}) + storyboard PNG.\n",
            "stderr": "",
            "logs_truncated": False,
        }

    fallback_reason = None
    ff_stderr = ""
    ff_cmd = ["native:rocko_motion", f"--quality={quality}", f"--frames={frame_count}"]
    if ffmpeg_path is not None:
        ff_res = _encode_sequence_ffmpeg(
            ffmpeg_path,
            frames_dir / "frame_%06d.png",
            output_path,
            in_fps=in_fps,
            out_fps=fps,
            target_w=comp_w,
            target_h=comp_h,
            quality=quality,
            job_dir=job_dir,
            timeout=timeout,
            run_bounded=run_bounded,
        )
        ff_cmd = ff_res["command"]
        if ff_res["returncode"] == 0 and output_path.is_file() and output_path.stat().st_size > 0:
            fmt = ext.lstrip(".") or "mp4"
            return {
                "renderer_used": "native_rocko_motion_ffmpeg",
                "output_path": output_path,
                "output_format": fmt,
                "mp4_encoded": fmt == "mp4",
                "frame_count": frame_count,
                "frames_dir": frames_dir,
                "storyboard_path": storyboard_path,
                "total_png_bytes": total_png_bytes,
                "project_files": project_files,
                "check_result": check_result,
                "floor_findings": floor_findings,
                "command": ff_cmd,
                "stdout": ff_res["stdout"] or f"Encoded {frame_count} frames to {fmt}.\n",
                "stderr": ff_res["stderr"],
                "logs_truncated": ff_res["logs_truncated"],
            }
        fallback_reason = f"ffmpeg_exit_{ff_res['returncode']}"
        ff_stderr = ff_res["stderr"]
    else:
        fallback_reason = "ffmpeg_unavailable"

    return {
        "renderer_used": "native_rocko_motion_png_sequence",
        "output_path": frames_dir / "frame_000000.png",
        "output_format": "png_sequence",
        "mp4_encoded": False,
        "fallback_reason": fallback_reason,
        "frame_count": frame_count,
        "frames_dir": frames_dir,
        "storyboard_path": storyboard_path,
        "total_png_bytes": total_png_bytes,
        "project_files": project_files,
        "check_result": check_result,
        "floor_findings": floor_findings,
        "command": ff_cmd,
        "stdout": f"Rendered {frame_count} motion PNG frames ({rw}x{rh}) + storyboard.\n",
        "stderr": ff_stderr,
        "logs_truncated": False,
    }


def render_rocko_3d(
    composition: dict[str, Any],
    job_dir: Path,
    output_path: Path,
    *,
    quality: str,
    timeout: int,
    ffmpeg_path: Path | None,
    run_bounded: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """Native MIT offscreen 3D shaded & turntable renderer (replaces ashen_core)."""
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["high"])
    comp_w = int(composition.get("width", 1280))
    comp_h = int(composition.get("height", 720))
    fps = max(1, int(composition.get("fps", 60)))
    total_comp_frames = max(1, int(composition.get("duration_frames", fps * 3)))
    duration_sec = max(1.0 / fps, float(composition.get("duration_seconds", total_comp_frames / fps)))
    # Software Z-buffer stays crisp and fast at bounded working resolution
    sw_cap = min(preset["max_dim"], 360 if quality == "draft" else (420 if quality == "high" else 512))
    rw, rh = _compute_render_dims(comp_w, comp_h, sw_cap)
    frame_count = max(2, min(total_comp_frames, min(preset["max_frames"], 60)))

    palette = extract_palette(composition)
    frames_dir = job_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    scene_spec = {
        "schema_version": 1,
        "engine": "rocko_3d",
        "license": "MIT",
        "composition_id": composition.get("composition_id"),
        "width": comp_w,
        "height": comp_h,
        "render_width": rw,
        "render_height": rh,
        "fps": fps,
        "frame_count": frame_count,
        "turntable": True,
    }
    scene_path = job_dir / "scene_3d.json"
    _atomic_write_file(scene_path, json.dumps(scene_spec, indent=2, sort_keys=True).encode("utf-8"))
    project_files = [str(scene_path)]

    renderer_used, mgl_frames = _try_render_3d_moderngl(frames_dir, rw, rh, frame_count, palette)
    total_png_bytes = 0
    if renderer_used and mgl_frames:
        total_png_bytes = sum(p.stat().st_size for p in mgl_frames if p.is_file())
    else:
        renderer_used = "software_zbuffer_3d"
        geometry = _build_3d_scene_geometry(palette)
        title = str(composition.get("name") or "ROCKO 3D")
        for idx in range(frame_count):
            t = idx / max(1.0, float(frame_count))
            angle_y = t * math.tau
            angle_x = 0.34 + 0.14 * math.sin(t * math.tau)
            cam_dist = 4.6 - 0.35 * math.sin(t * math.pi)
            canvas = _render_3d_software_frame(rw, rh, palette, geometry, angle_y, angle_x, cam_dist, title)
            total_png_bytes += canvas.save_png(frames_dir / f"frame_{idx:06d}.png")

    in_fps = frame_count / duration_sec
    ext = output_path.suffix.lower()
    if ext == ".png":
        first_frame = frames_dir / "frame_000000.png"
        _atomic_write_file(output_path, first_frame.read_bytes())
        return {
            "renderer_used": renderer_used,
            "output_path": output_path,
            "output_format": "png",
            "mp4_encoded": False,
            "frame_count": frame_count,
            "frames_dir": frames_dir,
            "total_png_bytes": total_png_bytes,
            "project_files": project_files,
            "command": ["native:rocko_3d", f"--renderer={renderer_used}", f"--quality={quality}"],
            "stdout": f"Rendered {frame_count} 3D frames ({rw}x{rh}) via {renderer_used}.\n",
            "stderr": "",
            "logs_truncated": False,
        }

    fallback_reason = None
    ff_stderr = ""
    cmd = ["native:rocko_3d", f"--renderer={renderer_used}", f"--quality={quality}"]
    if ffmpeg_path is not None:
        ff_res = _encode_sequence_ffmpeg(
            ffmpeg_path,
            frames_dir / "frame_%06d.png",
            output_path,
            in_fps=in_fps,
            out_fps=fps,
            target_w=comp_w,
            target_h=comp_h,
            quality=quality,
            job_dir=job_dir,
            timeout=timeout,
            run_bounded=run_bounded,
        )
        cmd = ff_res["command"]
        if ff_res["returncode"] == 0 and output_path.is_file() and output_path.stat().st_size > 0:
            fmt = ext.lstrip(".") or "mp4"
            return {
                "renderer_used": renderer_used,
                "output_path": output_path,
                "output_format": fmt,
                "mp4_encoded": fmt == "mp4",
                "frame_count": frame_count,
                "frames_dir": frames_dir,
                "total_png_bytes": total_png_bytes,
                "project_files": project_files,
                "command": cmd,
                "stdout": ff_res["stdout"] or f"Encoded {frame_count} 3D frames via {renderer_used}.\n",
                "stderr": ff_res["stderr"],
                "logs_truncated": ff_res["logs_truncated"],
            }
        fallback_reason = f"ffmpeg_exit_{ff_res['returncode']}"
        ff_stderr = ff_res["stderr"]
    else:
        fallback_reason = "ffmpeg_unavailable"

    return {
        "renderer_used": renderer_used,
        "output_path": frames_dir / "frame_000000.png",
        "output_format": "png_sequence",
        "mp4_encoded": False,
        "fallback_reason": fallback_reason,
        "frame_count": frame_count,
        "frames_dir": frames_dir,
        "total_png_bytes": total_png_bytes,
        "project_files": project_files,
        "command": cmd,
        "stdout": f"Rendered {frame_count} 3D PNG frames ({rw}x{rh}) via {renderer_used}.\n",
        "stderr": ff_stderr,
        "logs_truncated": False,
    }


def render_rocko_montage(
    composition: dict[str, Any],
    job_dir: Path,
    output_path: Path,
    *,
    quality: str,
    timeout: int,
    ffmpeg_path: Path | None,
    run_bounded: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """Native MIT FFmpeg timeline NLE compositor (replaces openmontage)."""
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["high"])
    comp_w = int(composition.get("width", 1920))
    comp_h = int(composition.get("height", 1080))
    fps = max(1, int(composition.get("fps", 60)))
    total_comp_frames = max(1, int(composition.get("duration_frames", fps * 3)))
    duration_sec = max(1.0 / fps, float(composition.get("duration_seconds", total_comp_frames / fps)))
    rw, rh = _compute_render_dims(comp_w, comp_h, preset["max_dim"])
    palette = extract_palette(composition)
    shots = _normalize_shots(composition)

    frames_dir = job_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    plate_entries: list[dict[str, Any]] = []
    plate_canvases: list[FrameCanvas] = []
    plate_labels: list[str] = []
    total_png_bytes = 0

    for idx, shot in enumerate(shots[:16]):
        sf = int(shot.get("start_frame", 0))
        df = max(1, int(shot.get("duration_frames", max(1, total_comp_frames // len(shots)))))
        mid_frame = sf + df // 2
        shot_dur = max(0.25, df / float(fps))
        canvas = _render_motion_frame(composition, shots, palette, rw, rh, mid_frame, total_comp_frames, fps)
        plate_path = frames_dir / f"scene_{idx:03d}.png"
        total_png_bytes += canvas.save_png(plate_path)
        plate_canvases.append(canvas)
        plate_labels.append(f"S{idx + 1} {str(shot.get('title') or shot.get('shot_id'))[:20]}")
        plate_entries.append({
            "index": idx,
            "shot_id": str(shot.get("shot_id") or f"shot_{idx + 1}"),
            "title": str(shot.get("title") or f"Scene {idx + 1}"),
            "plate_path": str(plate_path),
            "duration_seconds": round(shot_dur, 3),
            "crossfade_seconds": round(min(0.4, shot_dur * 0.25), 3),
        })

    storyboard_path = job_dir / "storyboard.png"
    _build_storyboard_sheet(plate_canvases, plate_labels, palette).save_png(storyboard_path)

    even_w = max(2, comp_w - (comp_w % 2))
    even_h = max(2, comp_h - (comp_h % 2))
    grade_filter = "eq=contrast=1.04:saturation=1.08:brightness=0.01"

    manifest = {
        "schema_version": 1,
        "engine": "rocko_montage",
        "license": "MIT",
        "composition_id": composition.get("composition_id"),
        "width": even_w,
        "height": even_h,
        "fps": fps,
        "duration_seconds": round(duration_sec, 3),
        "color_grade": grade_filter,
        "audio_normalization": "loudnorm=I=-16:TP=-1.5:LRA=11",
        "scenes": plate_entries,
        "storyboard_path": str(storyboard_path),
    }
    manifest_path = job_dir / "montage_manifest.json"
    _atomic_write_file(manifest_path, json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"))
    project_files = [str(manifest_path)]

    fallback_reason = None
    ff_stderr = ""
    cmd = ["native:rocko_montage", f"--scenes={len(plate_entries)}", f"--quality={quality}"]
    ext = output_path.suffix.lower()

    if ffmpeg_path is not None and ext != ".png":
        argv: list[str] = [str(ffmpeg_path), "-y"]
        for entry in plate_entries:
            argv.extend(["-loop", "1", "-t", f"{entry['duration_seconds']:.3f}", "-i", entry["plate_path"]])

        filter_parts: list[str] = []
        for idx in range(len(plate_entries)):
            filter_parts.append(
                f"[{idx}:v]scale={even_w}:{even_h}:flags=lanczos,fps={fps},format=yuv420p,setsar=1[v{idx}]"
            )

        if len(plate_entries) == 1:
            filter_parts.append(f"[v0]{grade_filter}[vout]")
        else:
            prev_label = "v0"
            acc_dur = plate_entries[0]["duration_seconds"]
            for idx in range(1, len(plate_entries)):
                xf = min(0.35, plate_entries[idx - 1]["crossfade_seconds"], plate_entries[idx]["duration_seconds"] * 0.4)
                offset = max(0.05, acc_dur - xf)
                next_label = f"x{idx}"
                filter_parts.append(
                    f"[{prev_label}][v{idx}]xfade=transition=fade:duration={xf:.3f}:offset={offset:.3f}[{next_label}]"
                )
                prev_label = next_label
                acc_dur = offset + plate_entries[idx]["duration_seconds"]
            filter_parts.append(f"[{prev_label}]{grade_filter}[vout]")

        filter_complex = ";".join(filter_parts)
        argv.extend(["-filter_complex", filter_complex, "-map", "[vout]"])
        if ext == ".webm":
            argv.extend(["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "32", "-pix_fmt", "yuv420p", str(output_path)])
        elif ext == ".gif":
            argv.extend(["-r", str(min(20, fps)), str(output_path)])
        else:
            argv.extend([
                "-c:v",
                "libx264",
                "-preset",
                preset["preset"],
                "-crf",
                preset["crf"],
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(output_path),
            ])

        ff_res = run_bounded(argv, cwd=job_dir, timeout=timeout)
        cmd = ff_res["command"]
        if ff_res["returncode"] == 0 and output_path.is_file() and output_path.stat().st_size > 0:
            fmt = ext.lstrip(".") or "mp4"
            return {
                "renderer_used": "native_rocko_montage_ffmpeg",
                "output_path": output_path,
                "output_format": fmt,
                "mp4_encoded": fmt == "mp4",
                "frame_count": len(plate_entries),
                "frames_dir": frames_dir,
                "storyboard_path": storyboard_path,
                "total_png_bytes": total_png_bytes,
                "project_files": project_files,
                "command": cmd,
                "stdout": ff_res["stdout"] or f"Assembled {len(plate_entries)} scenes with crossfades & grade.\n",
                "stderr": ff_res["stderr"],
                "logs_truncated": ff_res["logs_truncated"],
            }
        fallback_reason = f"ffmpeg_exit_{ff_res['returncode']}"
        ff_stderr = ff_res["stderr"]
    elif ext == ".png":
        _atomic_write_file(output_path, storyboard_path.read_bytes())
        return {
            "renderer_used": "native_rocko_montage_storyboard",
            "output_path": output_path,
            "output_format": "png",
            "mp4_encoded": False,
            "frame_count": len(plate_entries),
            "frames_dir": frames_dir,
            "storyboard_path": storyboard_path,
            "total_png_bytes": total_png_bytes,
            "project_files": project_files,
            "command": cmd,
            "stdout": f"Rendered {len(plate_entries)} montage scene plates + storyboard PNG.\n",
            "stderr": "",
            "logs_truncated": False,
        }
    else:
        fallback_reason = "ffmpeg_unavailable"

    return {
        "renderer_used": "native_rocko_montage_png_sequence",
        "output_path": frames_dir / "scene_000.png",
        "output_format": "png_sequence",
        "mp4_encoded": False,
        "fallback_reason": fallback_reason,
        "frame_count": len(plate_entries),
        "frames_dir": frames_dir,
        "storyboard_path": storyboard_path,
        "total_png_bytes": total_png_bytes,
        "project_files": project_files,
        "command": cmd,
        "stdout": f"Rendered {len(plate_entries)} montage scene plates ({rw}x{rh}).\n",
        "stderr": ff_stderr,
        "logs_truncated": False,
    }


def render_rocko_capture(
    composition: dict[str, Any],
    job_dir: Path,
    output_path: Path,
    *,
    quality: str,
    timeout: int,
    ffmpeg_path: Path | None,
    run_bounded: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """Native MIT storyboard contact-sheet, keyframe sequence & preview capture (replaces bloodshot)."""
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["high"])
    comp_w = int(composition.get("width", 1920))
    comp_h = int(composition.get("height", 1080))
    fps = max(1, int(composition.get("fps", 60)))
    total_comp_frames = max(1, int(composition.get("duration_frames", fps * 3)))
    duration_sec = max(1.0 / fps, float(composition.get("duration_seconds", total_comp_frames / fps)))
    rw, rh = _compute_render_dims(comp_w, comp_h, preset["max_dim"])
    palette = extract_palette(composition)
    shots = _normalize_shots(composition)

    frames_dir = job_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    # Sample keyframes across every shot (start + mid) up to 12 storyboard tiles
    sample_points: list[tuple[int, str]] = []
    for idx, shot in enumerate(shots[:6]):
        sf = int(shot.get("start_frame", 0))
        df = max(1, int(shot.get("duration_frames", total_comp_frames)))
        title = str(shot.get("title") or shot.get("shot_id") or f"SHOT {idx + 1}")[:18]
        t_start = sf / float(fps)
        t_mid = (sf + df // 2) / float(fps)
        sample_points.append((sf, f"S{idx + 1} {t_start:.1f}S {title}"))
        if df >= 2:
            sample_points.append((min(total_comp_frames - 1, sf + df // 2), f"S{idx + 1} {t_mid:.1f}S MID"))
    if not sample_points:
        sample_points = [(0, "0.0S START")]

    canvases: list[FrameCanvas] = []
    labels: list[str] = []
    total_png_bytes = 0
    for idx, (fnum, lbl) in enumerate(sample_points):
        canvas = _render_motion_frame(composition, shots, palette, rw, rh, fnum, total_comp_frames, fps)
        total_png_bytes += canvas.save_png(frames_dir / f"frame_{idx:06d}.png")
        canvases.append(canvas)
        labels.append(lbl)

    storyboard_path = job_dir / "storyboard.png"
    sheet = _build_storyboard_sheet(canvases, labels, palette)
    sheet_bytes = sheet.save_png(storyboard_path)

    capture_manifest = {
        "schema_version": 1,
        "engine": "rocko_capture",
        "license": "MIT",
        "composition_id": composition.get("composition_id"),
        "width": comp_w,
        "height": comp_h,
        "fps": fps,
        "keyframe_count": len(canvases),
        "storyboard_path": str(storyboard_path),
        "storyboard_size_bytes": sheet_bytes,
        "frames_dir": str(frames_dir),
        "keyframes": [
            {"index": i, "frame": sample_points[i][0], "label": labels[i], "file": f"frame_{i:06d}.png"}
            for i in range(len(canvases))
        ],
    }
    manifest_path = job_dir / "capture_manifest.json"
    _atomic_write_file(manifest_path, json.dumps(capture_manifest, indent=2, sort_keys=True).encode("utf-8"))
    project_files = [str(manifest_path), str(storyboard_path)]

    ext = output_path.suffix.lower()
    cmd = ["native:rocko_capture", f"--keyframes={len(canvases)}", f"--quality={quality}"]
    if ext == ".png":
        _atomic_write_file(output_path, storyboard_path.read_bytes())
        return {
            "renderer_used": "native_rocko_capture_storyboard",
            "output_path": output_path,
            "output_format": "png",
            "mp4_encoded": False,
            "frame_count": len(canvases),
            "frames_dir": frames_dir,
            "storyboard_path": storyboard_path,
            "total_png_bytes": total_png_bytes + sheet_bytes,
            "project_files": project_files,
            "command": cmd,
            "stdout": f"Captured {len(canvases)} keyframes and storyboard contact sheet.\n",
            "stderr": "",
            "logs_truncated": False,
        }

    fallback_reason = None
    ff_stderr = ""
    if ffmpeg_path is not None:
        in_fps = max(0.5, len(canvases) / duration_sec)
        ff_res = _encode_sequence_ffmpeg(
            ffmpeg_path,
            frames_dir / "frame_%06d.png",
            output_path,
            in_fps=in_fps,
            out_fps=fps,
            target_w=comp_w,
            target_h=comp_h,
            quality=quality,
            job_dir=job_dir,
            timeout=timeout,
            run_bounded=run_bounded,
        )
        cmd = ff_res["command"]
        if ff_res["returncode"] == 0 and output_path.is_file() and output_path.stat().st_size > 0:
            fmt = ext.lstrip(".") or "mp4"
            return {
                "renderer_used": "native_rocko_capture_ffmpeg",
                "output_path": output_path,
                "output_format": fmt,
                "mp4_encoded": fmt == "mp4",
                "frame_count": len(canvases),
                "frames_dir": frames_dir,
                "storyboard_path": storyboard_path,
                "total_png_bytes": total_png_bytes + sheet_bytes,
                "project_files": project_files,
                "command": cmd,
                "stdout": ff_res["stdout"] or f"Captured {len(canvases)} keyframes + storyboard + {fmt} preview.\n",
                "stderr": ff_res["stderr"],
                "logs_truncated": ff_res["logs_truncated"],
            }
        fallback_reason = f"ffmpeg_exit_{ff_res['returncode']}"
        ff_stderr = ff_res["stderr"]
    else:
        fallback_reason = "ffmpeg_unavailable"

    return {
        "renderer_used": "native_rocko_capture_storyboard",
        "output_path": storyboard_path,
        "output_format": "storyboard_png",
        "mp4_encoded": False,
        "fallback_reason": fallback_reason,
        "frame_count": len(canvases),
        "frames_dir": frames_dir,
        "storyboard_path": storyboard_path,
        "total_png_bytes": total_png_bytes + sheet_bytes,
        "project_files": project_files,
        "command": cmd,
        "stdout": f"Captured {len(canvases)} keyframes and storyboard contact sheet ({storyboard_path.name}).\n",
        "stderr": ff_stderr,
        "logs_truncated": False,
    }
