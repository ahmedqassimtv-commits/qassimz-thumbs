"""Self-update checker & one-click silent installer for QASSIMZ Thumbs."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from . import APP_VERSION

APP_ID = "qassimz-thumbs"
REPO = "ahmedqassimtv-commits/qassimz-thumbs"
CATALOG_URL = "https://raw.githubusercontent.com/ahmedqassimtv-commits/qassimz-hub/main/catalog.json"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
ALLOWED_DOWNLOAD_PREFIXES = (
    "https://github.com/ahmedqassimtv-commits/",
    "https://objects.githubusercontent.com/",
)


def parse_version(raw: str) -> tuple[int, ...]:
    cleaned = (raw or "").strip().lstrip("vV")
    nums = [int(p) for p in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def is_newer(latest: str, current: str = APP_VERSION) -> bool:
    return parse_version(latest) > parse_version(current)


def is_allowed_download_url(url: str) -> bool:
    return isinstance(url, str) and url.startswith(ALLOWED_DOWNLOAD_PREFIXES)


def _fetch_json(url: str, timeout: float = 4.5) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"QASSIMZ-Thumbs/{APP_VERSION}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_for_update(current_version: str = APP_VERSION) -> dict[str, Any]:
    """Check QASSIMZ Hub catalog (fallback: GitHub Releases) for a newer version."""
    latest_ver = ""
    setup_url = ""
    release_url = f"https://github.com/{REPO}/releases/latest"

    try:
        cat = _fetch_json(CATALOG_URL)
        app_entry = (cat.get("apps") or {}).get(APP_ID) or {}
        latest_ver = str(app_entry.get("version") or "").strip()
        setup_url = str(app_entry.get("setup_url") or "").strip()
    except Exception:
        pass

    if not latest_ver:
        try:
            rel = _fetch_json(RELEASES_API)
            latest_ver = str(rel.get("tag_name") or "").lstrip("vV").strip()
            release_url = str(rel.get("html_url") or release_url)
            for asset in rel.get("assets") or []:
                name = str(asset.get("name") or "")
                if name.lower().endswith(".exe") and "portable" not in name.lower():
                    setup_url = str(asset.get("browser_download_url") or "")
                    break
        except Exception:
            return {
                "ok": True,
                "update_available": False,
                "current_version": current_version,
                "latest_version": current_version,
                "setup_url": "",
                "release_url": release_url,
            }

    available = bool(latest_ver and is_newer(latest_ver, current_version))
    return {
        "ok": True,
        "update_available": available,
        "current_version": current_version,
        "latest_version": latest_ver or current_version,
        "setup_url": setup_url if is_allowed_download_url(setup_url) else "",
        "release_url": release_url,
    }


def download_and_launch_update(setup_url: str, release_url: str = "") -> dict[str, Any]:
    """Download verified Setup.exe and launch silent self-update on Windows."""
    if not is_allowed_download_url(setup_url):
        if release_url and release_url.startswith("https://github.com/ahmedqassimtv-commits/"):
            webbrowser.open(release_url)
            return {"ok": True, "opened_browser": True}
        return {
            "ok": False,
            "error": "invalid_update_url",
            "message_en": "Update download URL is not from the official QASSIMZ repository.",
            "message_ar": "رابط التحديث غير صادر من المستودع الرسمي لـ QASSIMZ.",
        }

    if sys.platform != "win32":
        webbrowser.open(release_url or setup_url)
        return {"ok": True, "opened_browser": True}

    try:
        target = Path(tempfile.gettempdir()) / f"QASSIMZ-Thumbs-Update-{os.getpid()}.exe"
        req = urllib.request.Request(setup_url, headers={"User-Agent": f"QASSIMZ-Thumbs/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=60) as resp, target.open("wb") as fh:
            while True:
                chunk = resp.read(131072)
                if not chunk:
                    break
                fh.write(chunk)

        subprocess.Popen(
            [str(target), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/AUTORUN=1"],
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
        )
        return {"ok": True, "launched": True}
    except Exception as exc:
        return {
            "ok": False,
            "error": "download_failed",
            "message_en": f"Could not download update: {exc}",
            "message_ar": f"تعذّر تحميل التحديث: {exc}",
        }
