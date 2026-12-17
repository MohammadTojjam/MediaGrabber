from __future__ import annotations

import asyncio
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError  # noqa: F401  (re-exported)

from . import config

ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^\s]*&)?v=|shorts/|live/|embed/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)
WANTED_HEIGHTS = (240, 360, 480, 720, 1080)


@dataclass
class Video:
    id: str
    title: str
    channel: str = ""
    duration: int | None = None
    views: int | None = None
    # [(height, estimated_bytes | None)]
    heights: list[tuple[int, int | None]] = field(default_factory=list)


@dataclass
class Result:
    path: Path
    width: int | None
    height: int | None
    duration: int | None


def extract_video_id(text: str) -> str | None:
    m = ID_RE.search(text)
    return m.group(1) if m else None


def choose_abr(duration: int | None, limit_bytes: int) -> int | None:
    """Pick the highest MP3 bitrate (kbps) that fits the upload limit; None if too long."""
    if not duration:
        return 192
    for br in (192, 128, 96, 64):
        if duration * br * 125 <= limit_bytes * 0.95:
            return br
    return None


def _base_opts() -> dict:
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 3,
    }
    if config.COOKIES_FILE:
        opts["cookiefile"] = config.COOKIES_FILE
    if config.YT_PROXY:
        opts["proxy"] = config.YT_PROXY
    return opts


# ───────────────────────── search ─────────────────────────
_search_cache: dict[tuple[str, int], tuple[float, list[Video]]] = {}
SEARCH_TTL = 600


def _search_sync(query: str, limit: int) -> list[Video]:
    opts = {**_base_opts(), "extract_flat": True, "skip_download": True}
    with YoutubeDL(opts) as ydl:
        data = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    out: list[Video] = []
    for e in (data or {}).get("entries") or []:
        if not e or len(e.get("id") or "") != 11:
            continue
        out.append(
            Video(
                id=e["id"],
                title=e.get("title") or "—",
                channel=e.get("channel") or e.get("uploader") or "",
                duration=int(e["duration"]) if e.get("duration") else None,
                views=e.get("view_count"),
            )
        )
    return out


async def search(query: str, limit: int = 10) -> list[Video]:
    key = (query.lower().strip(), limit)
    hit = _search_cache.get(key)
    if hit and time.time() - hit[0] < SEARCH_TTL:
        return hit[1]
    res = await asyncio.to_thread(_search_sync, query, limit)
    _search_cache[key] = (time.time(), res)
    if len(_search_cache) > 500:  # simple bound
        for k in sorted(_search_cache, key=lambda k: _search_cache[k][0])[:100]:
            _search_cache.pop(k, None)
    return res


# ───────────────────────── info ─────────────────────────
_info_cache: dict[str, tuple[float, Video]] = {}
INFO_TTL = 900


def _info_sync(vid: str) -> Video:
    with YoutubeDL({**_base_opts(), "skip_download": True}) as ydl:
        d = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    if d.get("is_live"):
        raise DownloadError("live streams are not supported")

    by_height: dict[int, list[tuple[bool, int | None]]] = {}
    best_audio: tuple[float, int | None] = (-1, None)
    for f in d.get("formats") or []:
        size = f.get("filesize") or f.get("filesize_approx")
        vcodec, acodec = f.get("vcodec"), f.get("acodec")
        if vcodec not in (None, "none") and f.get("height") in WANTED_HEIGHTS:
            by_height.setdefault(f["height"], []).append((f.get("ext") == "mp4", size))
        elif vcodec in (None, "none") and acodec not in (None, "none"):
            abr = f.get("abr") or 0
            if abr > best_audio[0]:
                best_audio = (abr, size)

    heights: list[tuple[int, int | None]] = []
    for h in sorted(by_height):
        cands = by_height[h]
        mp4 = [c for c in cands if c[0]] or cands
        sizes = [s for _, s in mp4 if s]
        vsize = max(sizes) if sizes else None
        total = (vsize + (best_audio[1] or 0)) if vsize else None
        heights.append((h, total))
    if not heights:
        heights = [(360, None), (720, None)]

    return Video(
        id=vid,
        title=d.get("title") or "—",
        channel=d.get("channel") or d.get("uploader") or "",
        duration=int(d["duration"]) if d.get("duration") else None,
        views=d.get("view_count"),
        heights=heights,
    )


async def get_info(vid: str) -> Video:
    hit = _info_cache.get(vid)
    if hit and time.time() - hit[0] < INFO_TTL:
        return hit[1]
    v = await asyncio.to_thread(_info_sync, vid)
    _info_cache[vid] = (time.time(), v)
    return v


# ───────────────────────── download ─────────────────────────
def download(vid: str, kind: str, quality: int, workdir: str, state: dict, abr: int = 192) -> Result:
    """Blocking. kind: 'a' (mp3) or 'v' (mp4 at <= quality p). Updates `state` for progress."""
    n_streams = 1 if kind == "a" else 2
    seen: list[str] = []
    state.update(stage="download", pct=0.0)

    def hook(d: dict) -> None:
        if d.get("status") != "downloading":
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if not total:
            return
        fn = d.get("filename")
        if fn not in seen:
            seen.append(fn)
        idx = min(seen.index(fn), n_streams - 1)
        state["pct"] = min(99.0, (idx + d.get("downloaded_bytes", 0) / total) / n_streams * 100)

    def pp_hook(d: dict) -> None:
        if d.get("status") == "started":
            state["stage"] = "process"

    opts = {
        **_base_opts(),
        "outtmpl": f"{workdir}/%(id)s.%(ext)s",
        "progress_hooks": [hook],
        "postprocessor_hooks": [pp_hook],
        "concurrent_fragment_downloads": 4,
    }
    if kind == "a":
        opts["format"] = "bestaudio[ext=m4a]/bestaudio/best"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(abr)},
        ]
        want_ext = ".mp3"
    else:
        h = quality
        opts["format"] = (
            f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]"
            f"/best[height<={h}][ext=mp4]"
            f"/bestvideo[height<={h}]+bestaudio/best[height<={h}]"
        )
        opts["merge_output_format"] = "mp4"
        want_ext = ".mp4"

    with YoutubeDL(opts) as ydl:
        d = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=True)

    files = [p for p in Path(workdir).iterdir() if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
    if not files:
        raise DownloadError("no output file was produced")
    chosen = next((p for p in files if p.suffix.lower() == want_ext), None) or max(files, key=lambda p: p.stat().st_size)
    return Result(
        path=chosen,
        width=d.get("width"),
        height=d.get("height"),
        duration=int(d["duration"]) if d.get("duration") else None,
    )


# ───────────────────────── misc ─────────────────────────
async def fetch_bytes(url: str, timeout: int = 15) -> bytes | None:
    proxy, connector = None, None
    p = config.YT_PROXY
    try:
        if p and p.startswith("socks"):
            from aiohttp_socks import ProxyConnector

            connector = ProxyConnector.from_url(p)
        else:
            proxy = p
        async with aiohttp.ClientSession(
            connector=connector, timeout=aiohttp.ClientTimeout(total=timeout)
        ) as s:
            async with s.get(url, proxy=proxy) as r:
                return await r.read() if r.status == 200 else None
    except Exception:
        return None


# ───────────────────────── compression ─────────────────────────
MIN_VIDEO_KBPS = 150
MAX_COMPRESS_SOURCE_MB = 400


def compress_bitrate(duration: int | None, limit_bytes: int) -> int | None:
    """Video bitrate (kbps) that makes the file fit `limit_bytes`; None if impossible."""
    if not duration:
        return None
    total_kbps = limit_bytes * 0.92 * 8 / duration / 1000
    v = int(total_kbps - 96)
    return v if v >= MIN_VIDEO_KBPS else None


def compress(src: Path, duration: int | None, limit_bytes: int, state: dict) -> Path:
    """Blocking. Re-encode `src` with ffmpeg so it fits in `limit_bytes`."""
    vk = compress_bitrate(duration, limit_bytes)
    if vk is None:
        raise DownloadError("too large (cannot compress)")
    out = src.with_name(src.stem + ".small.mp4")
    state.update(stage="compress", pct=0.0)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", "-progress", "pipe:1", "-nostats",
        "-i", str(src),
        "-c:v", "libx264", "-preset", "veryfast",
        "-b:v", f"{vk}k", "-maxrate", f"{int(vk * 1.3)}k", "-bufsize", f"{vk * 2}k",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k",
        "-movflags", "+faststart",
        str(out),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    for line in proc.stdout:
        if line.startswith("out_time_us=") and duration:
            try:
                state["pct"] = min(99.0, int(line.split("=")[1]) / 1_000_000 / duration * 100)
            except ValueError:
                pass
    proc.wait()
    if proc.returncode != 0 or not out.exists():
        err = proc.stderr.read() if proc.stderr else ""
        raise DownloadError(f"compression failed: {err[-200:]}")
    src.unlink(missing_ok=True)
    return out
