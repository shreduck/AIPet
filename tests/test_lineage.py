import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aipetlib import lineage


class DesktopLinksTests(unittest.TestCase):
    def test_links_stay_in_account_and_follow_detach(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(lineage, "_stores", return_value=[Path(tmp)]):
            folder = Path(tmp) / "account" / "org"
            folder.mkdir(parents=True)
            (folder / "local_a.json").write_text(json.dumps({"cliSessionId": "parent"}))
            child = folder / "local_b.json"
            row = {"cliSessionId": "child", "spawnedFrom": {"sessionId": "local_a"}}
            child.write_text(json.dumps(row))
            (folder / "local_c.json").write_text(json.dumps({"cliSessionId": "fork", "forkedFromSessionId": "local_b"}))
            other = folder.parent / "other"
            other.mkdir()
            (other / child.name).write_text(json.dumps(dict(row, cliSessionId="unrelated")))
            links = lineage.DesktopLinks()
            self.assertEqual(links.read(), {"child": "parent", "fork": "child"})
            child.write_text(json.dumps(dict(row, lineageDetached=True)))
            links.refresh_at = 0
            self.assertEqual(links.read(), {"fork": "child"})
