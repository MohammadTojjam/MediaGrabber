from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR") or BASE_DIR / "data")
DOWNLOAD_DIR = DATA_DIR / "downloads"
DB_PATH = DATA_DIR / "bot.db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}

# Telegram Bot API limit for uploads is 50MB (2000MB with a local Bot API server)
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "49"))
MAX_PARALLEL = int(os.getenv("MAX_PARALLEL", "3"))

# Optional
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY") or None   # e.g. socks5://127.0.0.1:1080
YT_PROXY = os.getenv("YT_PROXY") or None               # proxy used for YouTube/yt-dlp
COOKIES_FILE = os.getenv("COOKIES_FILE") or None       # Netscape cookies.txt for YouTube
API_SERVER = os.getenv("TELEGRAM_API_SERVER") or None  # e.g. http://localhost:8081
