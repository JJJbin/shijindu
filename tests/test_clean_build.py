from contextlib import redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from portable.clean_build import clean, plan


class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.work = self.root / ".local/distribution"
        self.work.mkdir(parents=True)
        self.dist = self.root / "dist"
        self.dist.mkdir()
        self.images = []
        for v in ("1.9.9", "1.10.0", "2.0.0"):
            image = self.dist / f"拾进度-{v}-universal.dmg"
            image.write_bytes(v.encode())
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            image.with_suffix(".dmg.sha256").write_text(f"{digest}  {image.name}\n")
            self.images.append(image)
        self.raw = self.work / "raw-release-Q9p0Za"
        self.raw.mkdir()
        (self.raw / "clean.dmg").touch()

    def test_preview_numeric_order_and_repeat(self):
        other = self.dist / "custom.dmg"
        other.touch()
        with redirect_stdout(StringIO()):
            clean(self.root)
            self.assertTrue(self.raw.exists())
            self.assertTrue(self.images[0].exists())
            clean(self.root, True, self.images[-1].name)
        self.assertEqual(plan(self.root), [])
        self.assertFalse(self.raw.exists())
        self.assertTrue(other.exists())
        for i, image in enumerate(self.images):
            self.assertEqual(image.exists(), i > 0)
            self.assertEqual(image.with_suffix(".dmg.sha256").exists(), i > 0)

    def test_invalid_pair_and_older_build_stop_before_deletion(self):
        with self.assertRaises(ValueError):
            clean(self.root, True, self.images[1].name)
        self.images[1].write_bytes(b"broken")
        with self.assertRaises(ValueError):
            clean(self.root, True)
        self.images[1].with_suffix(".dmg.sha256").unlink()
        with self.assertRaises(ValueError):
            clean(self.root, True)
        self.assertTrue(self.raw.exists())
        self.assertTrue(self.images[0].exists())

    def test_protected_and_unrelated_files(self):
        (self.raw / "private.sjbackup").touch()
        folder = self.work / "window-123abc"
        folder.mkdir()
        (folder / "config.toml").touch()
        (self.work / "install-abcdef").symlink_to(self.dist)
        self.assertEqual(set(plan(self.root)), {self.images[0], self.images[0].with_suffix(".dmg.sha256")})

    def test_symlink_root_refused(self):
        (self.root / ".local").rename(self.root / "elsewhere")
        (self.root / ".local").symlink_to(self.root / "elsewhere")
        with self.assertRaises(ValueError):
            clean(self.root, True)
        self.assertTrue(self.raw.exists())

    def test_mount_and_backup_protection(self):
        folder = self.work / "install-123abc"
        (folder / "volume").mkdir(parents=True)
        (folder / "volume/important").touch()
        app = folder / "new/Applications/拾进度.app/Contents"
        app.mkdir(parents=True)
        (app / "Info.plist").touch()
        self.assertNotIn(folder, plan(self.root))
        (folder / "volume/important").unlink()
        (app / "private.sjbackup").touch()
        self.assertNotIn(folder, plan(self.root))
        (app / "private.sjbackup").unlink()
        self.assertIn(folder, plan(self.root))
