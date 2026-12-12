"""Exercise package versioning through real, isolated SCons builds."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import override
from unittest.mock import patch

from site_scons import addon_version


class TestAddonBuildVersion(unittest.TestCase):
	def __init__(self, methodName: str = "runTest") -> None:
		super().__init__(methodName)
		self.root = Path()
		self.environment: dict[str, str] = {}

	@override
	def setUp(self) -> None:
		tempDir = tempfile.TemporaryDirectory()
		self.addCleanup(tempDir.cleanup)
		self.root = Path(tempDir.name)
		projectRoot = Path(__file__).parents[3]
		for name in ("sconstruct", "buildVars.py", "manifest.ini.tpl", "manifest-translated.ini.tpl"):
			_ = shutil.copy2(projectRoot / name, self.root / name)
		_ = shutil.copytree(
			projectRoot / "site_scons",
			self.root / "site_scons",
			ignore=shutil.ignore_patterns("__pycache__"),
		)
		(self.root / "addon").mkdir()
		self.environment = os.environ.copy()
		for name in ("CI", "GITHUB_REF_TYPE", "GITHUB_REF_NAME", "SCONSFLAGS"):
			_ = self.environment.pop(name, None)

	def build(
		self,
		*args: str,
		env: dict[str, str] | None = None,
		failSave: bool = False,
	) -> subprocess.CompletedProcess[str]:
		script = "from SCons.Script import main; main()"
		if failSave:
			script = (
				"import site_scons.addon_version as v; from unittest.mock import Mock; "
				+ "v.save_local_version = Mock(side_effect=OSError('state write failed')); "
				+ script
			)
		return subprocess.run(
			[sys.executable, "-c", script, "-Q", *args],
			cwd=self.root,
			env=env or self.environment,
			capture_output=True,
			text=True,
			check=False,
		)

	def assertSuccess(self, result: subprocess.CompletedProcess[str]) -> None:
		self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")

	def assertBundle(self, version: str) -> None:
		path = self.root / "dist" / f"addonTemplate-{version}.nvda-addon"
		self.assertTrue(path.is_file(), path)
		with zipfile.ZipFile(path) as bundle:
			manifest = bundle.read("manifest.ini").decode("utf-8")
		self.assertIn(f"version = {version}", manifest.splitlines())
		self.assertEqual(list(self.root.glob("*.nvda-addon")), [])

	def setReleaseVersion(self, version: str) -> None:
		path = self.root / "buildVars.py"
		content = path.read_text(encoding="utf-8")
		_ = path.write_text(
			content.replace('addon_version="0.1.0"', f'addon_version="{version}"'),
			encoding="utf-8",
		)

	def test_successful_builds_advance_state_and_manifest(self) -> None:
		self.assertSuccess(self.build())
		self.assertBundle("0.1.1")
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.1")
		self.assertSuccess(self.build())
		self.assertBundle("0.1.2")
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.2")
		self.assertFalse((self.root / ".addon-version.lock").exists())

	def test_build_with_crlf_manifest_template(self) -> None:
		template = self.root / "manifest.ini.tpl"
		_ = template.write_bytes(template.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
		self.assertSuccess(self.build())
		self.assertBundle("0.1.1")

	def test_release_version_advances_local_baseline_and_drops_prerelease_suffix(self) -> None:
		_ = (self.root / ".addon-version").write_text("0.1.7\n", encoding="utf-8")
		self.setReleaseVersion("0.2.0-beta.1")
		self.assertSuccess(self.build())
		self.assertBundle("0.2.1")
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.2.1")

	def test_explicit_and_dev_builds_do_not_advance_counter(self) -> None:
		_ = (self.root / ".addon-version").write_text("0.1.7\n", encoding="utf-8")
		self.assertSuccess(self.build("version=3.4.5"))
		self.assertBundle("3.4.5")
		self.assertSuccess(self.build("dev=true"))
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.7")

	def test_debug_and_release_bundles_have_isolated_modes(self) -> None:
		projectRoot = Path(__file__).parents[3]
		_ = shutil.copytree(
			projectRoot / "addon" / "nvda_addon_toolkit",
			self.root / "addon" / "nvda_addon_toolkit",
			ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
		)
		self.assertSuccess(self.build("debug=true"))
		debug = self.root / "dist" / "debug" / "addonTemplate-0.1.1-debug.nvda-addon"
		with zipfile.ZipFile(debug) as bundle:
			self.assertEqual(bundle.read("nvda_addon_toolkit/_build_mode.txt"), b"debug\n")
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.1")
		self.assertSuccess(self.build())
		release = self.root / "dist" / "addonTemplate-0.1.2.nvda-addon"
		with zipfile.ZipFile(release) as bundle:
			self.assertEqual(bundle.read("nvda_addon_toolkit/_build_mode.txt"), b"release\n")
		self.assertFalse((self.root / "addon" / "nvda_addon_toolkit" / "_build_mode.txt").exists())
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.2")
		self.assertEqual(list((self.root / "dist").glob("*-debug.nvda-addon")), [])
		self.assertSuccess(self.build("dev=true"))
		dev = [path for path in (self.root / "dist" / "debug").glob("*-debug.nvda-addon") if path != debug]
		self.assertEqual(len(dev), 1)
		with zipfile.ZipFile(dev[0]) as bundle:
			self.assertEqual(bundle.read("nvda_addon_toolkit/_build_mode.txt"), b"debug\n")
			self.assertIn("updateChannel = dev", bundle.read("manifest.ini").decode("utf-8").splitlines())
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.2")
		self.assertSuccess(self.build("-c", "debug=true"))
		self.assertTrue(release.exists())
		self.assertFalse(debug.exists())

	def test_translation_target_includes_toolkit_ui(self) -> None:
		projectRoot = Path(__file__).parents[3]
		_ = shutil.copytree(
			projectRoot / "addon" / "nvda_addon_toolkit",
			self.root / "addon" / "nvda_addon_toolkit",
			ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
		)
		gettextTool = self.root / "site_scons" / "site_tools" / "gettexttool" / "__init__.py"
		content = gettextTool.read_text(encoding="utf-8")
		command = 'Action("xgettext " + XGETTEXT_COMMON_ARGS, "Generating pot file $TARGET")'
		fakeCommand = (
			'Action(lambda target, source, env: open(str(target[0]), "w").write('
			'"\\n".join(str(s) for s in source)) and None, "Generating pot file $TARGET")'
		)
		self.assertIn(command, content)
		_ = gettextTool.write_text(content.replace(command, fakeCommand), encoding="utf-8")
		self.assertSuccess(self.build("pot"))
		sources = (self.root / "addonTemplate.pot").read_text(encoding="utf-8")
		self.assertIn("nvda_addon_toolkit", sources)
		self.assertIn("ui.py", sources)

	def test_local_build_keeps_configured_update_channel(self) -> None:
		buildVars = self.root / "buildVars.py"
		content = buildVars.read_text(encoding="utf-8")
		_ = buildVars.write_text(
			content.replace("addon_updateChannel=None", 'addon_updateChannel="beta"'),
			encoding="utf-8",
		)
		self.assertSuccess(self.build())
		with zipfile.ZipFile(self.root / "dist" / "addonTemplate-0.1.1.nvda-addon") as bundle:
			manifest = bundle.read("manifest.ini").decode("utf-8")
		self.assertIn("updateChannel = beta", manifest.splitlines())

	def test_explicit_bundle_target_is_numbered(self) -> None:
		self.assertSuccess(self.build(str(Path("dist") / "addonTemplate-0.1.1.nvda-addon")))
		self.assertBundle("0.1.1")
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.1")

	def test_dist_directory_target_is_numbered(self) -> None:
		self.assertSuccess(self.build("dist"))
		self.assertBundle("0.1.1")
		self.assertEqual((self.root / ".addon-version").read_text().strip(), "0.1.1")

	def test_translation_only_does_not_create_version_state(self) -> None:
		gettextTool = self.root / "site_scons" / "site_tools" / "gettexttool" / "__init__.py"
		content = gettextTool.read_text(encoding="utf-8")
		command = 'Action("xgettext " + XGETTEXT_COMMON_ARGS, "Generating pot file $TARGET")'
		fakeCommand = (
			'Action(lambda target, source, env: open(str(target[0]), "w").close(), '
			'"Generating pot file $TARGET")'
		)
		self.assertIn(command, content)
		_ = gettextTool.write_text(content.replace(command, fakeCommand), encoding="utf-8")
		self.assertSuccess(self.build("pot"))
		self.assertTrue((self.root / "addonTemplate.pot").exists())
		self.assertFalse((self.root / ".addon-version").exists())
		self.assertFalse((self.root / ".addon-version.lock").exists())

	def test_dry_run_does_not_create_version_state(self) -> None:
		self.assertSuccess(self.build("-n"))
		self.assertFalse((self.root / ".addon-version").exists())
		self.assertFalse((self.root / ".addon-version.lock").exists())
		self.assertFalse((self.root / "dist").exists())

	def test_dry_run_translation_and_clean_do_not_advance_counter(self) -> None:
		self.assertSuccess(self.build())
		self.assertSuccess(self.build())
		state = self.root / ".addon-version"
		self.assertSuccess(self.build("-n"))
		self.assertSuccess(self.build("-n", "pot"))
		self.assertSuccess(self.build("-c", "pot"))
		self.assertEqual(state.read_text().strip(), "0.1.2")
		self.assertSuccess(self.build("-c", "version=0.1.1"))
		self.assertFalse((self.root / "dist" / "addonTemplate-0.1.1.nvda-addon").exists())
		self.assertBundle("0.1.2")
		self.assertSuccess(self.build("-c"))
		self.assertEqual(state.read_text().strip(), "0.1.2")
		self.assertEqual(list((self.root / "dist").glob("*.nvda-addon")), [])

	def test_failures_do_not_advance_state_and_locks_are_respected(self) -> None:
		state = self.root / ".addon-version"
		_ = state.write_text("invalid\n", encoding="utf-8")
		result = self.build()
		self.assertNotEqual(result.returncode, 0)
		self.assertIn(".addon-version must be", result.stderr)
		self.assertEqual(state.read_text().strip(), "invalid")
		self.assertFalse((self.root / ".addon-version.lock").exists())

		_ = state.write_text("0.1.2\n", encoding="utf-8")
		(self.root / "manifest.ini.tpl").unlink()
		self.assertNotEqual(self.build().returncode, 0)
		self.assertEqual(state.read_text().strip(), "0.1.2")
		self.assertFalse((self.root / ".addon-version.lock").exists())

		lock = self.root / ".addon-version.lock"
		lock.touch()
		result = self.build()
		self.assertNotEqual(result.returncode, 0)
		self.assertIn("Another package build may be running", result.stderr)
		self.assertTrue(lock.exists())
		self.assertEqual(state.read_text().strip(), "0.1.2")

	def test_state_write_failure_is_reported_without_advancing_counter(self) -> None:
		state = self.root / ".addon-version"
		_ = state.write_text("0.1.2\n", encoding="utf-8")
		result = self.build(failSave=True)
		self.assertNotEqual(result.returncode, 0)
		self.assertIn("state write failed", result.stderr)
		self.assertEqual(state.read_text().strip(), "0.1.2")
		self.assertFalse((self.root / ".addon-version.lock").exists())
		self.assertFalse((self.root / "dist" / "addonTemplate-0.1.3.nvda-addon").exists())
		with (
			patch.object(addon_version, "STATE_FILE", state),
			patch.object(Path, "replace", side_effect=OSError("replace failed")),
			self.assertRaisesRegex(OSError, "replace failed"),
		):
			addon_version.save_local_version("0.1.3")
		self.assertEqual(state.read_text().strip(), "0.1.2")
		self.assertEqual(list(self.root.glob(".addon-version.*.tmp")), [])

	def test_ci_uses_configured_version_and_checks_release_tags(self) -> None:
		environment = self.environment | {"CI": "true", "GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.1.0"}
		self.assertSuccess(self.build(env=environment))
		self.assertBundle("0.1.0")
		self.assertFalse((self.root / ".addon-version").exists())
		self.assertSuccess(self.build(env=environment | {"GITHUB_REF_NAME": "0.1.0"}))

		result = self.build(env=environment | {"GITHUB_REF_NAME": "v0.1.1"})
		self.assertNotEqual(result.returncode, 0)
		self.assertIn("does not match", result.stderr)
		self.assertNotEqual(self.build("version=0.1.1", env=environment).returncode, 0)

		self.setReleaseVersion("0.2.0-beta.1")
		self.assertSuccess(self.build(env=environment | {"GITHUB_REF_NAME": "v0.2.0-beta.1"}))
		self.assertBundle("0.2.0-beta.1")


if __name__ == "__main__":
	_ = unittest.main()
