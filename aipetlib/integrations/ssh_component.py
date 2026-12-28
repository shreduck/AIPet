"""Install only the SSH distribution pinned by this frozen app. Never fetch at startup."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile

from ..runtime import paths
from ..update import RELEASES_URL

_LOCK = threading.RLock()
_loaded = False
LIMIT = 32 * 1024 * 1024


def manifest():
    return json.loads((Path(paths.RESOURCE_DIR) / "ssh-pack.json").read_text(encoding="utf-8"))


def folder(info):
    return Path(paths.HOME_DIR) / "components" / "ssh" / info["sha256"]


def installed():
    if not getattr(sys, "frozen", False):
        return True  # source installations use requirements.txt
    try:
        info = manifest()
        return _valid(folder(info), info)
    except (OSError, ValueError, KeyError):
        return False


def _valid(root, info):
    if root.is_symlink() or not root.is_dir():
        return False
    seen = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            return False
        if path.is_dir():
            continue
        name = path.relative_to(root).as_posix()
        if name not in info["files"] or hashlib.sha256(path.read_bytes()).hexdigest() != info["files"][name]:
            return False
        seen.add(name)
    return seen == set(info["files"])


def activate():
    """Check installed files before the first import, including on subsequent launches."""
    global _loaded
    if not getattr(sys, "frozen", False):
        return
    with _LOCK:
        if _loaded:
            return
        info = manifest()
        root = folder(info)
        if not _valid(root, info):
            raise ValueError("Install the matching SSH component in SSH connections.")
        sys.path.append(str(root))
        try:
            import paramiko
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            from .ssh_credentials import _vault
            _vault()  # construct the platform backend without reading saved passwords
        except Exception as exc:
            sys.path.remove(str(root))
            raise ValueError(f"SSH could not load ({exc}). Restart and check the component.") from exc
        _loaded = True


def _download(info):
    # Use the OS curl and certificate store, with user curl configuration disabled.
    curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe") if os.name == "nt" else "/usr/bin/curl"
    url = f"{RELEASES_URL}/download/{info['tag']}/{info['name']}"
    try:
        return subprocess.check_output([curl, "-q", "--fail", "--silent", "--location", "--proto", "=https",
                                        "--max-filesize", str(LIMIT), "--max-time", "90", url],
                                       timeout=95, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        raise ValueError(f"Download failed. Check your connection or choose {info['name']} from the same release.") from None


def install(source=None):
    info = manifest()
    if source is None:
        data = _download(info)
    else:
        with open(source, "rb") as stream:
            data = stream.read(LIMIT + 1)
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != info["sha256"]:
        raise ValueError("SSH package mismatch. Choose the ZIP from the exact same build as AIPet.")
    root = folder(info)
    with _LOCK:
        if not _valid(root, info):
            root.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root.parent) as temp:
                stage = Path(temp) / "files"
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    if set(archive.namelist()) != set(info["files"]):
                        raise ValueError("Incomplete SSH package.")
                    archive.extractall(stage)
                if not _valid(stage, info):
                    raise ValueError("SSH file verification failed.")
                if root.exists():
                    root.rename(Path(temp) / "damaged")
                stage.rename(root)
        activate()
