"""Verify ownership and conflict handling for the bundled toolkit."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import override
from unittest.mock import patch

from syncAddonTool.engine import runSynchronization
from syncAddonTool.toolkit import RECORD, TEST_SUPPORT, TOOLKIT, synchronize

ROOT = Path(__file__).parents[3]


class TestToolkitSync(unittest.TestCase):
	def __init__(self, methodName: str = "runTest") -> None:
		super().__init__(methodName)
		self.root = Path()
		self.source = Path()
		self.target = Path()

	@override
	def setUp(self) -> None:
		temp = tempfile.TemporaryDirectory()
		self.addCleanup(temp.cleanup)
		self.root = Path(temp.name)
		self.source = self.root / "source"
		self.target = self.root / "target"
		_ = shutil.copytree(ROOT / TOOLKIT, self.source / TOOLKIT)
		_ = shutil.copytree(ROOT / TEST_SUPPORT, self.source / TEST_SUPPORT)

	def test_test_fixtures_are_managed_separately(self) -> None:
		synchronize(self.source, self.target, component=TEST_SUPPORT)
		installed = self.target / TEST_SUPPORT
		self.assertTrue((installed / RECORD).is_file())
		_ = (installed / "__init__.py").write_text("local customization", encoding="utf-8")
		with self.assertRaisesRegex(ValueError, "changed"):
			synchronize(self.source, self.target, component=TEST_SUPPORT)
		self.assertEqual((installed / "__init__.py").read_text(encoding="utf-8"), "local customization")

	def test_update_does_not_replace_unowned_test_fixtures(self) -> None:
		self.target.mkdir()
		for name in ("buildVars.py", "pyproject.toml"):
			_ = shutil.copy2(ROOT / name, self.source / name)
			_ = shutil.copy2(ROOT / name, self.target / name)
		fixtures = self.target / TEST_SUPPORT
		fixtures.mkdir()
		user_file = fixtures / "__init__.py"
		_ = user_file.write_text("custom fixture", encoding="utf-8")
		self.assertFalse(runSynchronization(str(self.source), str(self.target), False))
		self.assertEqual(user_file.read_text(encoding="utf-8"), "custom fixture")

	def test_install_update_and_conflicts(self) -> None:
		synchronize(self.source, self.target, dry_run=True)
		self.assertFalse(self.target.exists())
		synchronize(self.source, self.target)
		installed = self.target / TOOLKIT
		self.assertTrue((installed / RECORD).is_file())
		user_file = self.target / "addon" / "user.py"
		_ = user_file.write_text("untouched", encoding="utf-8")
		cache = installed / "__pycache__" / "local.pyc"
		cache.parent.mkdir()
		_ = cache.write_bytes(b"cache")
		_ = (self.source / TOOLKIT / "extra.py").write_text("new", encoding="utf-8")
		synchronize(self.source, self.target)
		self.assertEqual((installed / "extra.py").read_text(encoding="utf-8"), "new")
		self.assertEqual(cache.read_bytes(), b"cache")
		self.assertEqual(user_file.read_text(encoding="utf-8"), "untouched")
		_ = (installed / "extra.py").write_text("local", encoding="utf-8")
		with self.assertRaisesRegex(ValueError, "changed"):
			synchronize(self.source, self.target)
		self.assertEqual((installed / "extra.py").read_text(encoding="utf-8"), "local")

	def test_unowned_or_missing_files_are_preserved(self) -> None:
		installed = self.target / TOOLKIT
		installed.mkdir(parents=True)
		_ = (installed / "own.py").write_text("mine", encoding="utf-8")
		with self.assertRaisesRegex(ValueError, "not managed"):
			synchronize(self.source, self.target)
		self.assertEqual((installed / "own.py").read_text(encoding="utf-8"), "mine")
		(installed / "own.py").unlink()
		installed.rmdir()
		synchronize(self.source, self.target)
		(installed / "logging.py").unlink()
		with self.assertRaisesRegex(ValueError, "changed"):
			synchronize(self.source, self.target)

	def test_failed_replacement_restores_old_toolkit(self) -> None:
		synchronize(self.source, self.target)
		installed = self.target / TOOLKIT
		before = json.loads((installed / RECORD).read_text(encoding="utf-8"))
		original = Path.rename

		def fail_stage(path: Path, destination: Path) -> Path:
			if path.name == "new":
				raise OSError("replacement failed")
			return original(path, destination)

		with patch.object(Path, "rename", fail_stage), self.assertRaisesRegex(OSError, "replacement failed"):
			synchronize(self.source, self.target)
		self.assertEqual(json.loads((installed / RECORD).read_text(encoding="utf-8")), before)
		self.assertTrue((installed / "__init__.py").is_file())

	def test_failed_restore_preserves_backup(self) -> None:
		synchronize(self.source, self.target)
		original = Path.rename

		def fail_replacement_and_restore(path: Path, destination: Path) -> Path:
			if path.name in ("new", "old"):
				raise OSError("rename failed")
			return original(path, destination)

		with (
			patch.object(Path, "rename", fail_replacement_and_restore),
			self.assertRaisesRegex(RuntimeError, "preserved backup"),
		):
			synchronize(self.source, self.target)
		backups = list((self.target / "addon").glob(".toolkit-update-*/old"))
		self.assertEqual(len(backups), 1)
		self.assertTrue((backups[0] / "__init__.py").is_file())
