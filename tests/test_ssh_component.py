import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from aipetlib.integrations import ssh, ssh_component as component


class ComponentTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(component.paths, "HOME_DIR", str(root / "user")))
        self.enterContext(patch.object(component.paths, "RESOURCE_DIR", str(root)))
        self.enterContext(patch.object(component.sys, "frozen", True, create=True))
        self.enterContext(patch.object(component, "_loaded", False))
        self.archive = root / "sample.zip"
        with zipfile.ZipFile(self.archive, "w") as z:
            z.writestr("example/module.pyc", b"sample")
        self.info = dict(sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest(),
                         files={"example/module.pyc": hashlib.sha256(b"sample").hexdigest()})
        (root / "ssh-pack.json").write_text(json.dumps(self.info))

    def test_install_validates_zip_and_rechecks_files_on_next_start(self):
        self.assertFalse(component.installed())
        with patch.object(component, "activate") as activate:
            component.install(self.archive)
            activate.assert_called_once()
        self.assertTrue(component.installed())
        root = component.folder(self.info)
        (root / "extra.py").write_text("extra")
        self.assertFalse(component.installed())
        with self.assertRaises(ValueError):
            component.activate()
        (root / "extra.py").unlink()
        (root / "example/module.pyc").write_bytes(b"changed")
        self.assertFalse(component.installed())
        with self.assertRaises(ValueError):
            component.activate()
        with patch.object(component, "activate"):
            component.install(self.archive)
        self.assertTrue(component._valid(root, self.info))

    def test_wrong_package_never_reaches_extraction(self):
        with patch.object(component, "_download", return_value=b"wrong release"), \
                patch.object(component, "activate") as activate:
            with self.assertRaisesRegex(ValueError, "mismatch"):
                component.install()
            activate.assert_not_called()
        self.assertFalse(component.installed())

    def test_download_uses_matching_release_over_https(self):
        with patch.object(component.subprocess, "check_output", return_value=b"zip") as run:
            self.assertEqual(component._download(dict(tag="v1.2.3", name="ssh.zip")), b"zip")
        args = run.call_args.args[0]
        self.assertEqual(args[-1], component.RELEASES_URL + "/download/v1.2.3/ssh.zip")
        self.assertEqual(args[args.index("--proto") + 1], "=https")

    def test_existing_profiles_pause_without_download_and_resume_after_install(self):
        profile = dict(id="host", enabled=True, secret="encrypted")
        with patch.object(ssh, "_load", return_value=({"host": profile}, "")), \
                patch.object(ssh, "SSHWorker") as worker, patch.object(component, "_download") as download:
            connections = ssh.SSHConnections({})
            self.addCleanup(connections.close)
            self.assertFalse(connections.available)
            self.assertNotIn("secret", connections.profiles()[0])
            self.assertEqual(connections.records(), [])
            worker.assert_not_called()
            download.assert_not_called()
            with patch.object(component, "activate"):
                connections.install_component(self.archive)
            worker.assert_called_once_with(profile, {})
            worker.return_value.start.assert_called_once()
            self.assertTrue(connections.available)

    def test_source_uses_normal_environment(self):
        with patch.object(component.sys, "frozen", False), patch.object(component, "manifest") as manifest:
            self.assertTrue(component.installed())
            component.activate()
            manifest.assert_not_called()
