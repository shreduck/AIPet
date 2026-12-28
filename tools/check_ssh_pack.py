"""Check that SSH is separate, report package sizes, and exercise installation in the packaged app."""
from pathlib import Path
import subprocess
import sys
import zipfile


def check(exe, pack):
    app = exe.parents[2] if sys.platform == "darwin" else exe.parent
    files = [p for p in app.rglob("*") if not p.is_symlink() and p.is_file()]
    unwanted = [p for p in files if p.name.lower().startswith(
        ("libcrypto", "libssl", "_rust.", "_sodium.", "_bcrypt.", "_ssl.", "_hashlib."))]
    if unwanted:
        raise RuntimeError(f"Unexpected libraries in the standard app: {unwanted}")
    with zipfile.ZipFile(pack) as z:
        if z.testzip() or not any("/_rust." in name for name in z.namelist()):
            raise RuntimeError("Invalid SSH archive")
    print(f"App {sum(p.stat().st_size for p in files):,} bytes, optional SSH ZIP {pack.stat().st_size:,} bytes")
    for path in sorted(files, key=lambda p: p.stat().st_size, reverse=True)[:12]:
        print(f"{path.stat().st_size:>12,}  {path.relative_to(app)}")
    subprocess.run([str(exe.resolve()), "--selftest-ssh", str(pack.resolve())], check=True, timeout=60)


if __name__ == "__main__":
    check(Path(sys.argv[1]), Path(sys.argv[2]))
