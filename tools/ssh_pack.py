"""Split SSH-only dependencies out of the app before PyInstaller creates its PYZ."""
import hashlib
import json
import os
from pathlib import Path
import py_compile
import re
import subprocess
import sys
import tempfile
import zipfile


PACKAGES = {"paramiko", "cryptography", "keyring", "bcrypt", "nacl", "cffi",
            "_cffi_backend", "pycparser", "win32ctypes", "jaraco", "more_itertools"}


def split_ssh(analysis, dist, work):
    """Share the app interpreter and stdlib. Preserve package paths and importlib metadata."""
    platform = "mac-arm64" if sys.platform == "darwin" else "windows-x64"
    dist.mkdir(parents=True, exist_ok=True)
    target = dist / f"AIPet-ssh-{platform}.zip"
    entries = {}
    kept = []
    for row in analysis.pure:
        name, src, _ = row
        if name.split(".")[0] not in PACKAGES:
            kept.append(row)
        elif src != "-":  # namespace package
            module = name.replace(".", "/")
            if Path(src).stem == "__init__":
                module += "/__init__"
            entries[module + ".pyc"] = Path(src)
    analysis.pure = kept
    for field in ("binaries", "datas"):
        kept = []
        for row in getattr(analysis, field):
            name, src, kind = row
            name = name.replace("\\", "/")
            root = name.split("/")[0].split(".")[0].split("-")[0]
            if root in PACKAGES and kind != "SYMLINK":
                entries[name] = Path(src)
            else:
                kept.append(row)
        setattr(analysis, field, kept)

    for package in ("paramiko", "cryptography", "keyring", "bcrypt", "nacl"):
        if package + "/__init__.pyc" not in entries:
            raise RuntimeError(f"Missing SSH dependency {package}. Install requirements.txt before packaging.")
    files = {}
    with tempfile.TemporaryDirectory(dir=work) as tmp, zipfile.ZipFile(target, "w") as archive:
        for name, src in sorted(entries.items()):
            if name.endswith(".pyc"):
                src = Path(py_compile.compile(str(src), cfile=str(Path(tmp) / "module.pyc"),
                                              dfile=name[:-1], doraise=True, optimize=0,
                                              invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH))
            elif sys.platform == "darwin" and src.suffix in (".so", ".dylib"):
                signed = Path(tmp) / src.name
                signed.write_bytes(src.read_bytes())
                subprocess.run(["codesign", "--force", "--sign", "-", str(signed)], check=True)
                src = signed
            data = src.read_bytes()
            files[name] = hashlib.sha256(data).hexdigest()
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    tag = os.environ.get("AIPET_RELEASE_TAG") or os.environ.get("GITHUB_REF_NAME", "")
    if not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){1,2}", tag):
        tag = "latest"
    manifest = work / "ssh-pack.json"
    manifest.write_text(json.dumps(dict(name=target.name, tag=tag, files=files,
                                        sha256=hashlib.sha256(target.read_bytes()).hexdigest())), encoding="utf-8")
    analysis.datas.append((manifest.name, str(manifest), "DATA"))
    print(f"Optional SSH component: {target} ({target.stat().st_size:,} bytes)")
