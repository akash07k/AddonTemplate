"""Exercise fresh setup and update-source selection."""

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path
from typing import BinaryIO
from unittest.mock import patch

from syncAddonTool import cli
from syncAddonTool.bootstrap import bootstrap
from syncAddonTool.buildVarsSync import extractBuildvarsMetadata

ROOT = Path(__file__).parents[3]


class TestBootstrap(unittest.TestCase):
	def runSetup(self, target: Path, answers: list[str], *extra: str) -> subprocess.CompletedProcess[str]:
		environment = os.environ.copy()
		for name in ("CI", "GITHUB_REF_TYPE", "GITHUB_REF_NAME"):
			_ = environment.pop(name, None)
		return subprocess.run(
			[
				sys.executable,
				"-m",
				"syncAddonTool",
				"-ad",
				str(target),
				"-td",
				str(ROOT),
				*extra,
			],
			cwd=ROOT,
			input="\n".join(answers) + "\n",
			text=True,
			capture_output=True,
			env=environment,
			check=False,
		)

	def test_setup_preserves_existing_files_and_builds(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			target = Path(temp) / "fresh add-on"
			target.mkdir()
			(target / ".git").mkdir()
			_ = (target / "readme.md").write_text("# Existing documentation\n", encoding="utf-8")
			(target / "addon").mkdir()
			_ = (target / "addon" / "existing.py").write_text("value = 1\n", encoding="utf-8")
			answers = [
				"exampleAddon",
				"Example Add-on",
				"A description",
				"Example Author",
				"1.2.3",
				"2023.1",
				"2025.1",
				"https://example.com/repository",
				"https://example.com/help",
				"MIT",
				"https://example.com/license",
			]
			result = self.runSetup(target, answers)
			self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
			metadata, _ = extractBuildvarsMetadata(target / "buildVars.py")
			self.assertEqual(metadata["addon_name"], "exampleAddon")
			self.assertEqual(metadata["addon_version"], "1.2.3")
			self.assertEqual(metadata["addon_sourceURL"], "https://example.com/repository")
			self.assertEqual(metadata["addon_license"], "MIT")
			project = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))
			self.assertEqual(project["project"]["name"], "exampleAddon")
			self.assertEqual(project["project"]["urls"]["Repository"], "https://example.com/repository")
			self.assertEqual(project["project"]["readme"], "readme.md")
			self.assertEqual((target / "readme.md").read_text(encoding="utf-8"), "# Existing documentation\n")
			self.assertTrue((target / ".git").is_dir())
			self.assertTrue((target / "addon" / "existing.py").is_file())
			self.assertTrue((target / "addon" / "nvda_addon_toolkit" / "__init__.py").is_file())
			self.assertTrue((target / "addon_toolkit_testing" / "__init__.py").is_file())
			self.assertTrue((target / "manage-addon.bat").is_file())
			self.assertFalse((target / "tests" / ".addon-template-source").exists())
			self.assertTrue((target / "site_scons" / "addon_version.py").is_file())
			self.assertFalse((target / ".github" / "workflows" / "tests.yml").exists())
			self.assertEqual(
				(target / ".github" / "PULL_REQUEST_TEMPLATE.md").read_bytes(),
				(ROOT / ".github" / "PULL_REQUEST_TEMPLATE" / "ADDON_PR.md").read_bytes(),
			)

			environment = os.environ.copy()
			for name in ("CI", "GITHUB_REF_TYPE", "GITHUB_REF_NAME"):
				_ = environment.pop(name, None)
			build = subprocess.run(
				[sys.executable, "-c", "from SCons.Script import main; main()", "-Q"],
				cwd=target,
				env=environment,
				capture_output=True,
				text=True,
				check=False,
			)
			self.assertEqual(build.returncode, 0, f"{build.stdout}\n{build.stderr}")
			with zipfile.ZipFile(target / "dist" / "exampleAddon-1.2.4.nvda-addon") as bundle:
				manifest = bundle.read("manifest.ini").decode("utf-8")
				self.assertEqual(bundle.read("nvda_addon_toolkit/_build_mode.txt"), b"release\n")
				self.assertIn("version = 1.2.4", manifest.splitlines())
				self.assertIn("minimumNVDAVersion = 2023.1", manifest.splitlines())

	def test_skipped_fields_and_dry_run(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			target = Path(temp) / "nested" / "fresh"
			dry = self.runSetup(target, [], "--dry-run")
			self.assertEqual(dry.returncode, 0, f"{dry.stdout}\n{dry.stderr}")
			self.assertFalse(target.exists())
			result = self.runSetup(target, [""] * 11)
			self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
			metadata, _ = extractBuildvarsMetadata(target / "buildVars.py")
			self.assertEqual(metadata["addon_version"], "0.1.0")
			self.assertEqual(metadata["addon_name"], "changeMe")
			self.assertIn("Complete these fields", result.stderr)
			project = (target / "pyproject.toml").read_text(encoding="utf-8")
			self.assertNotIn("akash07k", project)
			self.assertNotIn("COPYING.txt", project)

	def test_bootstrapped_addon_update_preserves_license_and_metadata(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			root = Path(temp)
			target = root / "fresh"
			answers = [
				"exampleAddon",
				"Example Add-on",
				"Description",
				"Author",
				"1.2.3",
				"2023.1",
				"2025.1",
				"",
				"https://example.com/help",
				"MIT",
				"",
			]
			result = self.runSetup(target, answers)
			self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
			_ = (target / "COPYING.txt").write_text("add-on MIT license\n", encoding="utf-8")
			template = root / "template"
			template.mkdir()
			for name in ("buildVars.py", "pyproject.toml", "COPYING.txt"):
				_ = shutil.copy2(ROOT / name, template / name)
			result = self.runSetup(target, [], "-td", str(template), "--skip-backup")
			self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
			project = tomllib.loads((target / "pyproject.toml").read_text(encoding="utf-8"))["project"]
			self.assertEqual(project["license"], {"text": "MIT"})
			self.assertNotIn("urls", project)
			self.assertFalse(any(c.startswith("License ::") for c in project["classifiers"]))
			self.assertEqual((target / "COPYING.txt").read_text(encoding="utf-8"), "add-on MIT license\n")

	@unittest.skipUnless(shutil.which("git"), "Git is required")
	def test_fresh_setup_can_be_staged_with_strict_line_endings(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			template = Path(temp) / "template"
			checkout = Path(temp) / "checkout"
			target = Path(temp) / "fresh"
			result = self.runSetup(template, [""] * 11)
			self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
			environment = os.environ | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
			_ = subprocess.run(
				["git", "init", "-q"],
				cwd=template,
				env=environment,
				check=True,
				capture_output=True,
			)
			_ = subprocess.run(
				["git", "-c", "core.autocrlf=input", "-c", "core.safecrlf=false", "add", "-A"],
				cwd=template,
				env=environment,
				check=True,
				capture_output=True,
			)
			checkout.mkdir()
			_ = subprocess.run(
				[
					"git",
					"-c",
					"core.autocrlf=true",
					"checkout-index",
					"--all",
					f"--prefix={checkout}{os.sep}",
				],
				cwd=template,
				env=environment,
				check=True,
				capture_output=True,
			)
			result = self.runSetup(target, [""] * 11, "-td", str(checkout))
			self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
			for name in ("buildVars.py", "pyproject.toml", "README.md", "changelog.md"):
				with self.subTest(name=name):
					self.assertNotIn(b"\r\n", (target / name).read_bytes())

			_ = subprocess.run(
				["git", "init", "-q"],
				cwd=target,
				env=environment,
				check=True,
				capture_output=True,
			)
			stage = subprocess.run(
				["git", "-c", "core.autocrlf=input", "-c", "core.safecrlf=true", "add", "-A"],
				cwd=target,
				env=environment,
				capture_output=True,
				text=True,
				check=False,
			)
			self.assertEqual(stage.returncode, 0, stage.stderr)

	def test_setup_refuses_conflicts_and_incomplete_input_without_writing(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			target = Path(temp) / "fresh"
			target.mkdir()
			_ = (target / ".gitignore").write_text("do not replace\n", encoding="utf-8")
			result = self.runSetup(target, [""] * 11)
			self.assertNotEqual(result.returncode, 0)
			self.assertIn(".gitignore", result.stderr)
			self.assertEqual((target / ".gitignore").read_text(encoding="utf-8"), "do not replace\n")
			self.assertEqual({p.name for p in target.iterdir()}, {".gitignore"})
			(target / ".gitignore").unlink()
			result = self.runSetup(target, [])
			self.assertNotEqual(result.returncode, 0)
			self.assertEqual(list(target.iterdir()), [])

	def test_invalid_nvda_range_fails_before_creating_files(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			target = Path(temp) / "fresh"
			result = self.runSetup(target, ["", "", "", "", "", "2025.1", "2024.1", "", "", "", ""])
			self.assertNotEqual(result.returncode, 0)
			self.assertIn("must not exceed", result.stderr)
			self.assertFalse(target.exists())

	def test_setup_rolls_back_files_if_copy_fails(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			target = Path(temp) / "fresh"
			target.mkdir()
			_ = (target / "README.md").write_text("Existing\n", encoding="utf-8")
			copy = shutil.copyfileobj
			calls = 0

			def failSecond(source: BinaryIO, destination: BinaryIO) -> None:
				nonlocal calls
				calls += 1
				if calls == 2:
					raise OSError("copy failed")
				copy(source, destination)

			with (
				patch("builtins.input", return_value=""),
				patch("syncAddonTool.bootstrap.shutil.copyfileobj", side_effect=failSecond),
				self.assertRaisesRegex(OSError, "copy failed"),
			):
				bootstrap(ROOT, target)
			self.assertEqual({path.name for path in target.iterdir()}, {"README.md"})
			self.assertEqual((target / "README.md").read_text(encoding="utf-8"), "Existing\n")

	@unittest.skipUnless(shutil.which("git"), "Git is required")
	def test_nested_addon_does_not_inherit_template_checkout_guard(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			template = Path(temp) / "template"
			template.mkdir()
			_ = subprocess.run(["git", "init", "-q"], cwd=template, check=True, capture_output=True)
			_ = subprocess.run(
				["git", "remote", "add", "origin", cli.TEMPLATE_URL],
				cwd=template,
				check=True,
				capture_output=True,
			)
			addon = template / "addon-project"
			addon.mkdir()
			for target in (template, addon):
				_ = shutil.copytree(ROOT / "syncAddonTool", target / "syncAddonTool")
				_ = shutil.copy2(ROOT / "buildVars.py", target / "buildVars.py")

			def runOwnTool(target: Path) -> subprocess.CompletedProcess[str]:
				return subprocess.run(
					[
						sys.executable,
						"-m",
						"syncAddonTool",
						"-ad",
						str(target),
						"-td",
						str(ROOT),
						"--dry-run",
					],
					cwd=target,
					text=True,
					capture_output=True,
					check=False,
				)

			rootResult = runOwnTool(template)
			self.assertNotEqual(rootResult.returncode, 0)
			self.assertIn("cannot be used as the target", rootResult.stderr)
			addonResult = runOwnTool(addon)
			self.assertEqual(addonResult.returncode, 0, f"{addonResult.stdout}\n{addonResult.stderr}")

	def test_refuses_source_target_identity(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			target = Path(temp) / "addon"
			target.mkdir()
			_ = shutil.copy2(ROOT / "buildVars.py", target / "buildVars.py")
			result = self.runSetup(target, [], "-td", str(target), "--dry-run")
			self.assertNotEqual(result.returncode, 0)
			self.assertIn("source and add-on target must be different", result.stderr)

	def test_default_update_clones_our_fork(self) -> None:
		with tempfile.TemporaryDirectory() as temp:
			target = Path(temp) / "addon"
			target.mkdir()
			_ = (target / "buildVars.py").write_text("addon_info = {}\n", encoding="utf-8")
			with (
				patch.object(
					sys,
					"argv",
					["syncAddonTool", "-ad", str(target), "--dry-run", "--setup-template-dir", str(ROOT)],
				),
				patch.object(cli.subprocess, "run") as git,
				patch.object(cli, "runSynchronization", return_value=True),
			):
				cli.main()
			command = git.call_args.args[0]
			self.assertEqual(command[:4], ["git", "clone", "--depth", "1"])
			self.assertEqual(command[4], "https://github.com/akash07k/AddonTemplate.git")


if __name__ == "__main__":
	_ = unittest.main()
