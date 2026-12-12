"""Exercise the Windows build wrappers without installing dependencies."""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from typing import override


@unittest.skipUnless(sys.platform == "win32", "Windows batch scripts require cmd.exe")
class TestBuildBatch(unittest.TestCase):
	def __init__(self, methodName: str = "runTest") -> None:
		super().__init__(methodName)
		self.root = Path()
		self.environment: dict[str, str] = {}

	@override
	def setUp(self) -> None:
		tempDir = tempfile.TemporaryDirectory()
		self.addCleanup(tempDir.cleanup)
		self.root = Path(tempDir.name) / "add-on directory"
		self.root.mkdir()
		projectRoot = Path(__file__).parents[3]
		for name in ("build-addon.bat", "build-addon-menu.bat", "manage-addon.bat"):
			_ = shutil.copy2(projectRoot / name, self.root / name)

		binDir = Path(tempDir.name) / "mock bin"
		binDir.mkdir()
		_ = (binDir / "uv.cmd").write_text(
			"\n".join(
				(
					"@echo off",
					'>>"%MOCK_LOG%" echo %*',
					'>>"%MOCK_CWD%" cd',
					'if "%~1"=="sync" exit /b %MOCK_SYNC_EXIT%',
					'if defined MOCK_REPLACE_LAUNCHER "%MOCK_PYTHON%" -c "from pathlib import Path; '
					+ "Path(r'%MOCK_REPLACE_LAUNCHER%').write_text('@echo off\\nexit /b 92\\n')\"",
					"if defined MOCK_VERIFY_PATH goto verify_path",
					"if defined MOCK_REAL_SCONS goto real_scons",
					"exit /b %MOCK_RUN_EXIT%",
					":verify_path",
					(
						'"%MOCK_PYTHON%" -c "import os,sys; sys.exit(0 if os.path.abspath(sys.argv[1])'
						+ " == os.path.abspath(os.environ['MOCK_EXPECT_ROOT']) else 39)\" %9"
					),
					"exit /b %ERRORLEVEL%",
					":real_scons",
					'"%MOCK_PYTHON%" -c "from SCons.Script import main; main()" -Q %4 %5 %6 %7 %8 %9',
					"exit /b %ERRORLEVEL%",
					"",
				),
			),
			encoding="utf-8",
		)
		self.environment = os.environ.copy()
		self.environment.update(
			{
				"PATH": os.pathsep.join((str(binDir), str(Path(os.environ["SystemRoot"]) / "System32"))),
				"MOCK_LOG": str(Path(tempDir.name) / "uv.log"),
				"MOCK_CWD": str(Path(tempDir.name) / "cwd.log"),
				"MOCK_SYNC_EXIT": "0",
				"MOCK_RUN_EXIT": "0",
				"MOCK_PYTHON": sys.executable,
			},
		)
		for name in ("CI", "GITHUB_REF_TYPE", "GITHUB_REF_NAME", "MOCK_REAL_SCONS"):
			_ = self.environment.pop(name, None)

	def runScript(
		self,
		name: str,
		*args: str,
		inputText: str = "",
		env: dict[str, str] | None = None,
	) -> subprocess.CompletedProcess[str]:
		return subprocess.run(
			[os.environ["ComSpec"], "/d", "/c", str(self.root / name), *args],
			cwd=self.root.parent,
			env=env or self.environment,
			input=inputText,
			text=True,
			capture_output=True,
			check=False,
		)

	def log(self) -> list[str]:
		path = Path(self.environment["MOCK_LOG"])
		return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

	def runMenuVersion(self, version: str) -> subprocess.CompletedProcess[str]:
		args = [os.environ["ComSpec"], "/d", "/c", str(self.root / "build-addon-menu.bat")]
		process = subprocess.Popen(
			args,
			cwd=self.root.parent,
			env=self.environment,
			stdin=subprocess.PIPE,
			stdout=subprocess.PIPE,
			stderr=subprocess.PIPE,
			text=True,
		)
		assert process.stdin is not None and process.stdout is not None
		_ = process.stdin.write("2\n")
		process.stdin.flush()
		prefix: list[str] = []
		ready = threading.Event()

		def readPrompt() -> None:
			assert process.stdout is not None
			while character := process.stdout.read(1):
				prefix.append(character)
				if "".join(prefix).endswith("Version: "):
					break
			ready.set()

		reader = threading.Thread(target=readPrompt)
		reader.start()
		if not ready.wait(10):
			process.kill()
			reader.join()
			_, stderr = process.communicate()
			self.fail(f"Version prompt did not appear: {''.join(prefix)}\n{stderr}")
		reader.join()
		if not "".join(prefix).endswith("Version: "):
			_, stderr = process.communicate()
			self.fail(f"Menu exited before the version prompt: {''.join(prefix)}\n{stderr}")
		try:
			stdout, stderr = process.communicate(input=version + "\n", timeout=30)
		except subprocess.TimeoutExpired:
			process.kill()
			_ = process.communicate()
			raise
		return subprocess.CompletedProcess(args, process.returncode, "".join(prefix) + stdout, stderr)

	def test_command_line_forwards_arguments_from_script_directory(self) -> None:
		result = self.runScript("build-addon.bat", "-Q", "version=1.2.3-beta.1")
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(
			self.log(),
			[
				"sync --only-group build --no-install-project --inexact",
				"run --no-sync scons -Q version=1.2.3-beta.1",
			],
		)
		directories = Path(self.environment["MOCK_CWD"]).read_text(encoding="utf-8").splitlines()
		self.assertEqual(directories, [str(self.root), str(self.root)])

	def test_failures_preserve_exit_codes_and_stop_after_sync_failure(self) -> None:
		result = self.runScript("build-addon.bat", env=self.environment | {"MOCK_SYNC_EXIT": "23"})
		self.assertEqual(result.returncode, 23)
		self.assertEqual(len(self.log()), 1)

		Path(self.environment["MOCK_LOG"]).unlink()
		result = self.runScript("build-addon.bat", env=self.environment | {"MOCK_RUN_EXIT": "37"})
		self.assertEqual(result.returncode, 37)
		self.assertEqual(len(self.log()), 2)

		environment = self.environment | {"PATH": str(Path(os.environ["SystemRoot"]) / "System32")}
		result = self.runScript("build-addon.bat", env=environment)
		self.assertNotEqual(result.returncode, 0)
		self.assertIn("uv was not found", result.stderr)

	def test_management_launcher_uses_local_setup_source_and_returns_failure(self) -> None:
		(self.root / "tests").mkdir()
		_ = (self.root / "tests" / ".addon-template-source").write_text("template\n", encoding="utf-8")
		result = self.runScript("manage-addon.bat", env=self.environment | {"MOCK_RUN_EXIT": "37"})
		self.assertEqual(result.returncode, 37, result.stderr)
		self.assertEqual(len(self.log()), 1)
		self.assertIn("--prompt-target --setup-template-dir", self.log()[0])
		result = self.runScript(
			"manage-addon.bat",
			env=self.environment | {"MOCK_VERIFY_PATH": "1", "MOCK_EXPECT_ROOT": str(self.root)},
		)
		self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")

	def test_addon_launcher_uses_remote_setup_source(self) -> None:
		result = self.runScript("manage-addon.bat")
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertIn("--prompt-target", self.log()[0])
		self.assertNotIn("--setup-template-dir", self.log()[0])

	def test_management_launcher_survives_replacement_during_update(self) -> None:
		result = self.runScript(
			"manage-addon.bat",
			env=self.environment
			| {"MOCK_RUN_EXIT": "37", "MOCK_REPLACE_LAUNCHER": str(self.root / "manage-addon.bat")},
		)
		self.assertEqual(result.returncode, 37, f"{result.stdout}\n{result.stderr}")

	def test_menu_dispatches_each_build_and_propagates_failures(self) -> None:
		for choice, expected in (("1\n", ""), ("3\n", " dev=true")):
			with self.subTest(choice=choice):
				Path(self.environment["MOCK_LOG"]).unlink(missing_ok=True)
				result = self.runScript("build-addon-menu.bat", inputText=choice)
				self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
				self.assertEqual(self.log()[-1], f"run --no-sync scons{expected}")

		Path(self.environment["MOCK_LOG"]).unlink(missing_ok=True)
		result = self.runMenuVersion("1.2.3-beta+4")
		self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
		self.assertEqual(self.log()[-1], 'run --no-sync scons "version=1.2.3-beta+4"')

		result = self.runScript(
			"build-addon-menu.bat",
			inputText="1\n",
			env=self.environment | {"MOCK_RUN_EXIT": "37"},
		)
		self.assertEqual(result.returncode, 37)

	def test_menu_rejects_unsafe_input_without_running_uv(self) -> None:
		for choice in ("q\n", "invalid & echo unexpected\n", ""):
			with self.subTest(choice=choice):
				Path(self.environment["MOCK_LOG"]).unlink(missing_ok=True)
				result = self.runScript("build-addon-menu.bat", inputText=choice)
				self.assertEqual(result.returncode, 0 if choice == "q\n" else 1)
				self.assertEqual(self.log(), [])
				self.assertNotIn("unexpected", result.stdout)
		for version in ("1.2.3 & echo unexpected", '1.2.3" & echo unexpected & rem "', ""):
			with self.subTest(version=version):
				result = self.runMenuVersion(version)
				self.assertEqual(result.returncode, 1)
				self.assertEqual(self.log(), [])
				self.assertNotIn("unexpected", result.stdout)

	def test_command_line_runs_a_real_addon_build(self) -> None:
		projectRoot = Path(__file__).parents[3]
		for name in ("sconstruct", "buildVars.py", "manifest.ini.tpl", "manifest-translated.ini.tpl"):
			_ = shutil.copy2(projectRoot / name, self.root / name)
		_ = shutil.copytree(
			projectRoot / "site_scons",
			self.root / "site_scons",
			ignore=shutil.ignore_patterns("__pycache__"),
		)
		(self.root / "addon").mkdir()
		result = self.runScript("build-addon.bat", env=self.environment | {"MOCK_REAL_SCONS": "1"})
		self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
		with zipfile.ZipFile(self.root / "dist" / "addonTemplate-0.1.1.nvda-addon") as bundle:
			self.assertIn("version = 0.1.1", bundle.read("manifest.ini").decode("utf-8").splitlines())
		self.assertEqual((self.root / ".addon-version").read_text(encoding="utf-8").strip(), "0.1.1")
		self.environment["MOCK_REAL_SCONS"] = "1"
		result = self.runMenuVersion("1.2.3-beta+4")
		self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
		with zipfile.ZipFile(self.root / "dist" / "addonTemplate-1.2.3-beta+4.nvda-addon") as bundle:
			self.assertIn("version = 1.2.3-beta+4", bundle.read("manifest.ini").decode("utf-8").splitlines())
		self.assertEqual((self.root / ".addon-version").read_text(encoding="utf-8").strip(), "0.1.1")


if __name__ == "__main__":
	_ = unittest.main()
