"""Verify that add-on packaging supports both root README spellings."""

import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


class TestReadmeBuild(unittest.TestCase):
	def test_readme_spellings_produce_lowercase_help_file(self) -> None:
		projectRoot = Path(__file__).parents[3]
		for readmeName in ("README.md", "readme.md"):
			with self.subTest(readmeName=readmeName), tempfile.TemporaryDirectory() as tempDir:
				root = Path(tempDir)
				for name in ("sconstruct", "buildVars.py", "manifest.ini.tpl", "manifest-translated.ini.tpl"):
					_ = shutil.copy2(projectRoot / name, root / name)
				_ = shutil.copytree(
					projectRoot / "site_scons",
					root / "site_scons",
					ignore=shutil.ignore_patterns("__pycache__"),
				)
				(root / "addon").mkdir()
				_ = (root / readmeName).write_text("# Add-on help\n", encoding="utf-8")

				result = subprocess.run(
					[sys.executable, "-c", "from SCons.Script import main; main()", "-Q"],
					cwd=root,
					capture_output=True,
					text=True,
					check=False,
				)
				self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
				with zipfile.ZipFile(next((root / "dist").glob("*.nvda-addon"))) as bundle:
					self.assertIn("doc/en/readme.html", bundle.namelist())
