"""M13 uses only synthetic temporary directories and in-process HTTP mocks."""
import tempfile
import unittest
from pathlib import Path

import httpx

from tests import test_m3 as m3
from tools.m13_storage import inventory


class Storage(unittest.TestCase):
    def test_inventory_separates_safety_archives_and_ignores_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "recipeink.db").write_bytes(b"db")
            (root / "before-restore-example.zip").write_bytes(b"safety")
            stage = root / ".restore-staged"
            stage.mkdir()
            (stage / "recipeink.db").write_bytes(b"staged")
            (stage / "ignored").symlink_to(root / "recipeink.db")
            (root / ".restore-link").symlink_to(stage, target_is_directory=True)
            result = inventory(root)
            self.assertEqual(result["restore"], dict(count=1, bytes=6))
            self.assertEqual(result["safety"], dict(count=1, bytes=6))
            self.assertEqual(result["database"], dict(count=1, bytes=2))
            self.assertEqual((stage / "recipeink.db").read_bytes(), b"staged")


class LookupFailure(unittest.TestCase):
    setUp = m3.M3.setUp
    restart = m3.M3.restart
    client = m3.M3.client
    configure = m3.M3.configure

    def test_public_timeouts_never_create_or_contact_configured_model(self):
        self.configure()

        def timeout(request):
            self.assertEqual(request.url.host, "www.thecocktaildb.com")
            raise httpx.ReadTimeout("fixture")

        self.mock.override = timeout
        for trial in range(1, 4):
            r = self.c.post(m3.LOOKUP, json=dict(query="教父", provider="cocktaildb"))
            self.assertEqual((r.status_code, r.json()["code"]), (504, "public_timeout"))
            self.assertEqual(len(self.mock.requests), trial)
            self.assertEqual(self.c.get(m3.LIB).json()["total"], 0)
