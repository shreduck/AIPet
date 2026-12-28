import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile

from tools.shared_stdlib import common_modules, share_stdlib


class SharedStdlibTests(unittest.TestCase):
    def test_only_complete_identical_stdlib_packages_are_shared(self):
        common = [(name, name + ".py", "PYMODULE") for name in
                  ("email", "email.parser", "json", "importlib", "aipet_hook_runtime", "typing")]
        app = common + [("email.utils", "utils.py", "PYMODULE"), ("json.decoder", "app.py", "PYMODULE")]
        hook = common + [("json.decoder", "hook.py", "PYMODULE")]
        self.assertEqual(common_modules(app, hook), [("typing", "typing.py", "PYMODULE")])

    def test_archive_is_importable_and_preserves_cached_base(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / "base_library.zip"
            with zipfile.ZipFile(base, "w") as archive:
                archive.writestr("original", b"base")
            original = base.read_bytes()
            modules = [("json" if p.stem == "__init__" else "json." + p.stem, str(p), "PYMODULE")
                       for p in Path(json.__file__).parent.glob("*.py")]
            self.assertTrue(modules)
            for _ in range(2):
                app, hook = [SimpleNamespace(pure=list(modules), datas=[("base_library.zip", str(base), "DATA")])
                             for _ in range(2)]
                share_stdlib(app, hook, root)
                self.assertEqual(app.pure, [])
                self.assertEqual(hook.pure, [])
                self.assertEqual(app.datas, hook.datas)
                self.assertEqual(base.read_bytes(), original)
                target = app.datas[0][1]
                with zipfile.ZipFile(target) as archive:
                    self.assertEqual(archive.read("original"), b"base")
                    self.assertEqual(len(archive.namelist()), 1 + len(modules))
            command = ("import sys; sys.path.insert(0, sys.argv[1]); import json; "
                       "assert json.decoder.__file__.startswith(sys.argv[1]); "
                       "assert json.loads('[1]') == [1]")
            subprocess.run([sys.executable, "-I", "-S", "-c", command, target], check=True, timeout=15)
