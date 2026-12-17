import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from .management.commands.import_standardized_images import (
    Command,
    _normalize,
    _resolve_role,
)


class StandardizedGalleryParsingTests(SimpleTestCase):
    def setUp(self):
        self.command = Command()

    def test_normalize_removes_accents_and_separators(self):
        self.assertEqual(_normalize("Bulldog-Francés"), "bulldog-frances")
        self.assertEqual(_normalize("Jack Russell Terrier"), "jack-russell-terrier")

    def test_resolve_role_variants(self):
        self.assertEqual(_resolve_role("real", 2, ".png"), "REAL")
        self.assertEqual(_resolve_role("keychain", 1, ".png"), "KEYCHAIN")
        self.assertEqual(_resolve_role("keychain", 3, ".jpg"), "KEYCHAIN_REAL")
        self.assertEqual(_resolve_role("keychain-hand", 4, ".jpg"), "KEYCHAIN_HAND")
        self.assertEqual(_resolve_role("keychain-used", 5, ".jpg"), "KEYCHAIN_USED")
        self.assertEqual(_resolve_role("keychain-dimension", 6, ".jpg"), "KEYCHAIN_DIMENSION")
        self.assertEqual(_resolve_role("keychain-real", 3, ".jpg"), "KEYCHAIN_REAL")

    def test_parse_folder_reorders_by_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in [
                "1-img-AkitaInu-keychain.png",
                "2-img-AkitaInu-real.png",
                "3-img-AkitaInu-keychain-real.jpg",
                "4-img-AkitaInu-keychain-hand.jpg",
                "5-img-AkitaInu-keychain-used.jpg",
                "6-img-AkitaInu-keychain-dimension.jpg",
            ]:
                (folder / name).write_bytes(b"")
            entries, errors = self.command._parse_folder(folder)
            self.assertEqual(errors, [])
            self.assertEqual(entries["REAL"]["source_name"], "2-img-AkitaInu-real.png")
            self.assertEqual(entries["KEYCHAIN"]["source_name"], "1-img-AkitaInu-keychain.png")
            self.assertEqual(entries["KEYCHAIN_HAND"]["source_name"], "4-img-AkitaInu-keychain-hand.jpg")
            self.assertEqual(entries["KEYCHAIN_REAL"]["source_name"], "3-img-AkitaInu-keychain-real.jpg")

    def test_parse_folder_accepts_legacy_keychain_jpg_as_keychain_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in [
                "1-img-BostonTerrier-keychain.png",
                "2-img-BostonTerrier-real.png",
                "3-img-BostonTerrier-keychain.jpg",
                "4-img-BostonTerrier-keychain-hand.jpg",
                "5-img-BostonTerrier-keychain-used.jpg",
                "6-img-BostonTerrier-keychain-dimension.jpg",
            ]:
                (folder / name).write_bytes(b"")
            entries, errors = self.command._parse_folder(folder)
            self.assertEqual(errors, [])
            self.assertEqual(entries["KEYCHAIN_REAL"]["source_name"], "3-img-BostonTerrier-keychain.jpg")

    def test_parse_folder_reports_missing_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "1-img-Pug-real.png").write_bytes(b"")
            entries, errors = self.command._parse_folder(folder)
            self.assertIn("REAL", entries)
            self.assertTrue(errors)
