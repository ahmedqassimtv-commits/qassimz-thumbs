"""Delta-first self-update checker & bandwidth-saving updater for QASSIMZ Thumbs.

Downloads ONLY changed chunks via HTTP Range requests against the remote .qpkg
archive (DeltaUpdater), avoiding full Setup.exe downloads whenever possible.
"""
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
from .delta_updater import DeltaUpdater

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


def _install_dir() -> Path | None:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def _fetch_json(url: str, timeout: float = 4.5) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"QASSIMZ-Thumbs/{APP_VERSION}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_for_update(current_version: str = APP_VERSION) -> dict[str, Any]:
    """Check QASSIMZ Hub catalog and compute exact Delta download size."""
    latest_ver = ""
    setup_url = ""
    delta_manifest_url = ""
    delta_qpkg_url = ""
    delta_manifest_sha256 = ""
    full_bytes = 0
    release_url = f"https://github.com/{REPO}/releases/latest"

    try:
        cat = _fetch_json(CATALOG_URL)
        app_entry = (cat.get("apps") or {}).get(APP_ID) or {}
        item_entry = next((it for it in (cat.get("items") or []) if it.get("id") == APP_ID), {})
        latest_ver = str(app_entry.get("version") or item_entry.get("version") or "").strip()
        setup_url = str(app_entry.get("setup_url") or item_entry.get("setup_url") or "").strip()
        delta_manifest_url = str(
            app_entry.get("delta_manifest_url") or item_entry.get("delta_manifest_url") or ""
        ).strip()
        delta_qpkg_url = str(
            app_entry.get("delta_qpkg_url") or item_entry.get("delta_qpkg_url") or ""
        ).strip()
        delta_manifest_sha256 = str(item_entry.get("delta_manifest_sha256") or "").strip()
        full_bytes = int(item_entry.get("setup_size") or 0)
    except Exception:
        pass

    if not latest_ver:
        try:
            rel = _fetch_json(RELEASES_API)
            latest_ver = str(rel.get("tag_name") or "").lstrip("vV").strip()
            release_url = str(rel.get("html_url") or release_url)
            for asset in rel.get("assets") or []:
                name = str(asset.get("name") or "")
                low = name.lower()
                if low == "manifest.json":
                    delta_manifest_url = str(asset.get("browser_download_url") or "")
                elif low.endswith(".qpkg"):
                    delta_qpkg_url = str(asset.get("browser_download_url") or "")
                elif low.endswith(".exe") and "portable" not in low:
                    setup_url = str(asset.get("browser_download_url") or "")
                    full_bytes = int(asset.get("size") or 0)
        except Exception:
            return {
                "ok": True,
                "update_available": False,
                "current_version": current_version,
                "latest_version": current_version,
                "delta_available": False,
                "delta_bytes": 0,
                "full_bytes": 0,
                "saved_pct": 0.0,
                "setup_url": "",
                "delta_manifest_url": "",
                "delta_qpkg_url": "",
                "release_url": release_url,
            }

    available = bool(latest_ver and is_newer(latest_ver, current_version))
    delta_bytes = 0
    saved_pct = 0.0
    delta_available = bool(delta_manifest_url and delta_qpkg_url)

    # Compute exact changed delta bytes if installed locally
    inst = _install_dir()
    if available and delta_available and inst is not None:
        try:
            du = DeltaUpdater(timeout=6.0)
            manifest, _ = du.fetch_manifest(
                [delta_manifest_url],
                timeout=6.0,
                expected_sha256=delta_manifest_sha256 or None,
            )
            plan = du.compute_plan(manifest, inst)
            delta_bytes = int(plan.download_bytes)
            if plan.total_bytes > 0:
                full_bytes = int(plan.total_bytes)
                saved_pct = round(plan.saved_pct(), 1)
        except Exception:
            pass

    return {
        "ok": True,
        "update_available": available,
        "current_version": current_version,
        "latest_version": latest_ver or current_version,
        "delta_available": delta_available,
        "delta_bytes": delta_bytes,
        "full_bytes": full_bytes,
        "saved_pct": saved_pct,
        "setup_url": setup_url if is_allowed_download_url(setup_url) else "",
        "delta_manifest_url": delta_manifest_url if is_allowed_download_url(delta_manifest_url) else "",
        "delta_qpkg_url": delta_qpkg_url if is_allowed_download_url(delta_qpkg_url) else "",
        "delta_manifest_sha256": delta_manifest_sha256,
        "release_url": release_url,
    }


def download_and_launch_update(
    setup_url: str,
    release_url: str = "",
    *,
    delta_manifest_url: str = "",
    delta_qpkg_url: str = "",
    delta_manifest_sha256: str = "",
    latest_version: str = "",
) -> dict[str, Any]:
    """Apply bandwidth-saving Delta .qpkg update first; fall back to Setup.exe only if needed."""
    inst = _install_dir()
    if (
        sys.platform == "win32"
        and inst is not None
        and is_allowed_download_url(delta_manifest_url)
        and is_allowed_download_url(delta_qpkg_url)
    ):
        try:
            du = DeltaUpdater(timeout=30.0)
            cache_dir = Path(tempfile.gettempdir()) / "qassimz_thumbs_delta_cache"
            item = {
                "id": APP_ID,
                "repo": REPO,
                "version": latest_version,
                "delta_manifest_url": delta_manifest_url,
                "delta_qpkg_url": delta_qpkg_url,
                "delta_manifest_sha256": delta_manifest_sha256,
            }
            res = du.apply_delta_update(item, inst, cache_dir)
            if res.ok and not res.fallback_needed:
                return {
                    "ok": True,
                    "method": "delta",
                    "downloaded_bytes": int(res.downloaded_bytes),
                    "saved_pct": round(res.saved_pct, 1),
                    "restart_required": True,
                    "message_ar": f"تم التحديث الذكي بتحميل {res.downloaded_bytes // 1024} KB فقط! أعد تشغيل البرنامج.",
                    "message_en": f"Delta update applied ({res.downloaded_bytes // 1024} KB downloaded)! Restart app.",
                }
        except Exception:
            pass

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
        return {"ok": True, "method": "full_setup", "launched": True}
    except Exception as exc:
        return {
            "ok": False,
            "error": "download_failed",
            "message_en": f"Could not download update: {exc}",
            "message_ar": f"تعذّر تحميل التحديث: {exc}",
        }
