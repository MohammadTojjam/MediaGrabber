from __future__ import annotations

import re


def fmt_duration(sec: int | float | None) -> str:
    if not sec:
        return ""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_views(n: int | None) -> str:
    if not n:
        return ""
    for div, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if n >= div:
            return f"{n / div:.1f}".rstrip("0").rstrip(".") + suffix
    return str(n)


def fmt_size(b: int | float | None) -> str:
    if not b:
        return ""
    mb = b / 1024 / 1024
    if mb >= 1024:
        return f"{mb / 1024:.1f}GB"
    return f"{mb:.0f}MB" if mb >= 10 else f"{mb:.1f}MB"


def bar(pct: float, width: int = 10) -> str:
    filled = max(0, min(width, int(pct / 100 * width)))
    return "▰" * filled + "▱" * (width - filled)


def safe_filename(title: str, ext: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", title).strip()[:80] or "file"
    return f"{name}.{ext}"
