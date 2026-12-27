"""
Seismic Desk — Verified GitHub Releases Desktop Auto-Updater
=============================================================
Checks GitHub Releases (`SoniSanskar1/Seismic-Desk`) for newer Windows releases,
returns minimal clean metadata (current version, latest version, size, release date),
downloads the Setup installer with live progress, verifies its SHA-256 checksum against
GitHub's published digest / `SHA256SUMS.txt`, and launches an in-place silent upgrade!
"""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
from typing import Any
import urllib.request

APP_VERSION = "2.6.0"
GITHUB_REPO = "SoniSanskar1/Seismic-Desk"
UNINSTALL_REG = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SeismicDesk"


def _normalize_ver(raw: str) -> str:
    return raw.strip().lstrip("vV")


def compare_versions(a: str, b: str) -> int:
    pa = [int(x) for x in _normalize_ver(a).replace("-", ".").split(".") if x.isdigit()]
    pb = [int(x) for x in _normalize_ver(b).replace("-", ".").split(".") if x.isdigit()]
    n = max(len(pa), len(pb))
    for i in range(n):
        va = pa[i] if i < len(pa) else 0
        vb = pb[i] if i < len(pb) else 0
        if va != vb:
            return 1 if va > vb else -1
    return 0


def format_release_date(iso_str: str) -> str:
    """Convert ISO-8601 GitHub timestamp ('2026-12-26T16:43:41Z') -> 'Dec 26, 2026'."""
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%b %d, %Y").replace(" 0", " ")
    except Exception:
        return iso_str[:10]


def detect_install_dir() -> Path | None:
    if platform.system() != "Windows":
        return None
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "InstallLocation")
            if val and str(val).strip():
                return Path(str(val).strip())
    except OSError:
        pass
    return None


class DesktopUpdater:
    """Manages GitHub Release checks, SHA-256 verification, and in-place Windows upgrades."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state: str = "idle"  # idle | checking | downloading | verifying | installing | error | ready
        self.progress: float = 0.0
        self.message: str = ""
        self.error: str | None = None
        self.latest_info: dict[str, Any] | None = None

    def _build_req(self, url: str, accept: str = "application/vnd.github+json") -> urllib.request.Request:
        return urllib.request.Request(
            url,
            headers={
                "Accept": accept,
                "Cache-Control": "no-cache",
                "User-Agent": f"SeismicDesk-Desktop/{APP_VERSION}",
            },
        )

    def _find_best_release(self) -> tuple[dict[str, Any], dict[str, Any], str | None]:
        """
        Scan recent GitHub Releases and ALWAYS pick the single highest semantic version
        containing a valid asset for this OS — guarantees jumping straight from 2–3+ old
        versions directly to the absolute latest release!
        """
        is_win = platform.system() == "Windows"
        url = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=30"
        with urllib.request.urlopen(self._build_req(url), timeout=15) as resp:
            releases = json.loads(resp.read().decode("utf-8"))

        if not isinstance(releases, list):
            releases = []

        best_tuple: tuple[str, dict[str, Any], dict[str, Any], str | None] | None = None

        for rel in releases:
            if not isinstance(rel, dict):
                continue
            if rel.get("draft") or rel.get("prerelease"):
                continue
            tag = str(rel.get("tag_name", "")).strip()
            ver = _normalize_ver(tag)
            if not ver:
                continue

            assets = rel.get("assets") or []
            chosen = None
            sums_url = None
            for a in assets:
                name = str(a.get("name", ""))
                low = name.lower()
                if low == "sha256sums.txt":
                    sums_url = str(a.get("browser_download_url", "")) or None
                elif is_win and low.endswith(".exe") and "setup" in low:
                    chosen = a
                elif not is_win and low.endswith(".zip") and "macos" in low:
                    chosen = a

            if chosen is None and is_win:
                for a in assets:
                    if str(a.get("name", "")).lower().endswith(".exe"):
                        chosen = a
                        break

            if chosen is None:
                continue

            if best_tuple is None or compare_versions(ver, best_tuple[0]) > 0:
                best_tuple = (ver, rel, chosen, sums_url)

        if best_tuple is None:
            raise RuntimeError("No published installer release found on GitHub.")
        return best_tuple[1], best_tuple[2], best_tuple[3]

    def _fetch_sha256_from_sums(self, sums_url: str, asset_name: str) -> str | None:
        try:
            with urllib.request.urlopen(self._build_req(sums_url, "application/octet-stream"), timeout=15) as r:
                text = r.read().decode("utf-8", errors="ignore")
            for line in text.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2:
                    h = parts[0].strip().lower()
                    fn = parts[-1].strip().lstrip("*")
                    if fn.lower() == asset_name.lower() and len(h) == 64:
                        return h
        except Exception:
            pass
        return None

    def check_latest(self) -> dict[str, Any]:
        with self._lock:
            self.state = "checking"
            self.error = None
            self.message = "Checking GitHub Releases…"

        try:
            rel, chosen, sums_url = self._find_best_release()
            tag = str(rel.get("tag_name", "v0.0.0"))
            latest_ver = _normalize_ver(tag)
            pub_date = format_release_date(str(rel.get("published_at") or rel.get("created_at") or ""))
            is_win = platform.system() == "Windows"

            asset_name = str(chosen.get("name", ""))
            asset_url = str(chosen.get("browser_download_url", ""))
            size_bytes = int(chosen.get("size", 0))
            size_mb = round(size_bytes / (1024.0 * 1024.0), 1)

            raw_digest = str(chosen.get("digest") or "")
            expected_sha = None
            if raw_digest.lower().startswith("sha256:"):
                cand = raw_digest.split(":", 1)[1].strip().lower()
                if len(cand) == 64:
                    expected_sha = cand
            if expected_sha is None and sums_url:
                expected_sha = self._fetch_sha256_from_sums(sums_url, asset_name)

            info = {
                "current_version": APP_VERSION,
                "latest_version": latest_ver,
                "tag_name": tag,
                "update_available": compare_versions(latest_ver, APP_VERSION) > 0,
                "published_date": pub_date,
                "asset_name": asset_name,
                "asset_url": asset_url,
                "size_bytes": size_bytes,
                "size_mb": size_mb,
                "expected_sha256": expected_sha,
                "can_auto_install": is_win and asset_name.lower().endswith(".exe"),
                "release_url": str(rel.get("html_url", f"https://github.com/{GITHUB_REPO}/releases/latest")),
            }
            with self._lock:
                self.latest_info = info
                self.state = "ready"
                self.progress = 0.0
                self.message = (
                    f"Version {latest_ver} is available."
                    if info["update_available"]
                    else f"Up to date (v{APP_VERSION})."
                )
            return {"ok": True, **self.status()}
        except Exception as exc:
            with self._lock:
                self.state = "error"
                self.error = str(exc)
                self.message = "Update check failed."
            return {"ok": False, "error": str(exc), **self.status()}

    def start_download_and_install(self) -> dict[str, Any]:
        if platform.system() != "Windows":
            return {"ok": False, "error": "Automatic install is supported on Windows; download the macOS ZIP from GitHub Releases."}

        with self._lock:
            if self.state in ("downloading", "verifying", "installing"):
                return {"ok": True, **self.status()}

        # Always refresh right before downloading so even a long-running app jumps
        # straight to the single highest latest release (never a stale cached version!)
        res = self.check_latest()
        if not res.get("ok"):
            return res
        with self._lock:
            info = self.latest_info

        assert info is not None
        if not info.get("can_auto_install"):
            return {"ok": False, "error": "No Windows installer asset found in this release."}

        threading.Thread(target=self._download_worker, args=(dict(info),), daemon=True).start()
        return {"ok": True, **self.status()}

    def _download_worker(self, info: dict[str, Any]) -> None:
        with self._lock:
            self.state = "downloading"
            self.progress = 0.02
            self.error = None
            self.message = f"Downloading {info['asset_name']}…"

        try:
            tmp_dir = Path(tempfile.gettempdir()) / "SeismicDeskUpdate"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            target = tmp_dir / info["asset_name"]
            expected_sha = info.get("expected_sha256")
            total = int(info.get("size_bytes") or 0)

            h = hashlib.sha256()
            downloaded = 0
            with urllib.request.urlopen(self._build_req(info["asset_url"], "application/octet-stream"), timeout=60) as resp:
                hdr_len = resp.headers.get("Content-Length")
                if hdr_len and hdr_len.isdigit():
                    total = int(hdr_len)
                with target.open("wb") as f:
                    while True:
                        chunk = resp.read(64 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        h.update(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = min(0.92, downloaded / total)
                            mb_d = downloaded / (1024 * 1024)
                            mb_t = total / (1024 * 1024)
                            with self._lock:
                                self.progress = round(pct, 3)
                                self.message = f"Downloading {mb_d:.1f} / {mb_t:.1f} MB…"

            with self._lock:
                self.state = "verifying"
                self.progress = 0.96
                self.message = "Verifying SHA-256 release checksum…"

            actual_sha = h.hexdigest().lower()
            if not expected_sha:
                target.unlink(missing_ok=True)
                raise RuntimeError("Release is missing a verified SHA-256 checksum; update aborted for safety.")
            if actual_sha != expected_sha.lower():
                target.unlink(missing_ok=True)
                raise RuntimeError("SHA-256 checksum mismatch! Downloaded file was corrupted or modified.")

            with self._lock:
                self.state = "installing"
                self.progress = 1.0
                self.message = "Verified! Installing update and restarting Seismic Desk…"

            cmd = [str(target), "--silent"]
            inst_dir = detect_install_dir()
            if inst_dir is not None:
                cmd.extend(["--install-dir", str(inst_dir)])

            # Launch installer detached with a clean environment (strip PyInstaller _MEI/_PYI vars!)
            clean_env = {
                k: v for k, v in os.environ.items()
                if not k.startswith(("_MEI", "_PYI")) and k not in ("TCL_LIBRARY", "TK_LIBRARY")
            }
            DETACHED = 0x00000008
            CREATE_NEW_PROCESS_GROUP = 0x00000200
            subprocess.Popen(
                cmd,
                env=clean_env,
                creationflags=DETACHED | CREATE_NEW_PROCESS_GROUP,
                close_fds=True,
            )
        except Exception as exc:
            with self._lock:
                self.state = "error"
                self.error = str(exc)
                self.message = "Update failed."

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "current_version": APP_VERSION,
                "state": self.state,
                "progress": self.progress,
                "message": self.message,
                "error": self.error,
                "release": self.latest_info,
            }
