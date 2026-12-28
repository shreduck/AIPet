"""Share complete Windows stdlib packages via the archive both bootloaders already use."""
import importlib.util
import marshal
from pathlib import Path
import shutil
import sys
import zipfile


def common_modules(app, hook):
    # Never split a package across zipimport and PyInstaller's PYZ importer.
    # Leave import machinery and bootstrap modules in their original locations.
    left, right = set(app), set(hook)
    excluded = {name.split(".")[0] for name, _, _ in left ^ right}
    excluded.update({"importlib", "encodings", "codecs", "io", "abc", "os", "zipimport", "zlib"})
    for name, source, kind in left & right:
        if kind != "PYMODULE" or not source or not source.endswith(".py"):
            excluded.add(name.split(".")[0])
    allowed = sys.stdlib_module_names - excluded
    return sorted(row for row in left & right if row[0].split(".")[0] in allowed)


def share_stdlib(app, hook, work):
    common = common_modules(app.pure, hook.pure)
    if not common:
        raise RuntimeError("No shared standard library modules found")
    # Keep PyInstaller's cached Analysis output pristine on incremental builds.
    base, = {src for analysis in (app, hook) for name, src, _ in analysis.datas
             if name == "base_library.zip"}
    target = work / "shared_library.zip"
    shutil.copyfile(base, target)
    with zipfile.ZipFile(target, "a") as archive:
        for name, source, _ in common:
            path = name.replace(".", "/")
            if Path(source).name == "__init__.py":
                path += "/__init__"
            if path + ".pyc" in archive.NameToInfo:
                raise RuntimeError(f"Duplicate stdlib module: {name}")
            code = compile(Path(source).read_bytes(), path + ".py", "exec", dont_inherit=True, optimize=0)
            # Timestamp-based pyc with zero timestamp and size, shipped without source.
            data = importlib.util.MAGIC_NUMBER + bytes(12) + marshal.dumps(code)
            archive.writestr(zipfile.ZipInfo(path + ".pyc"), data,
                             compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    shared = set(common)
    for analysis in (app, hook):
        analysis.pure = [row for row in analysis.pure if row not in shared]
        analysis.datas = [(name, str(target) if name == "base_library.zip" else src, kind)
                          for name, src, kind in analysis.datas]
    print(f"Shared {len(common)} stdlib modules between AIPet and the standalone hook")
