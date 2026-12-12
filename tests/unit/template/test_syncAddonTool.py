# Copyright (C) 2026 NV Access Limited, Abdel
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Unit test suite for syncAddonTool package."""

import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

# Import functions from their exact module location within syncAddonTool
from syncAddonTool.buildVarsSync import extractBuildvarsMetadata, mergeBuildvarsFile
from syncAddonTool.engine import runSynchronization, setupAddonMergeIgnore
from syncAddonTool.pyproject import (
	fixTomlIndentation,
	formatAuthorList,
	mergeDependencyLists,
	mergePyprojectToml,
)

FIXTURES_DIR: Path = Path(__file__).parent / "fixtures"


def load_tests(
	loader: unittest.TestLoader,
	tests: unittest.TestSuite,
	pattern: str | None,
) -> unittest.TestSuite:
	"""Protocol function to override default unittest test loading order.

	Enforces test execution in source code definition order using class dict insertion order.
	"""
	orderIndex: dict[str, int] = {name: i for i, name in enumerate(TestSyncAddonTool.__dict__)}
	loader.sortTestMethodsUsing = lambda a, b: orderIndex.get(a, 999) - orderIndex.get(b, 999)
	return loader.loadTestsFromTestCase(TestSyncAddonTool)


class TestSyncAddonTool(unittest.TestCase):
	"""Test cases for checking synchronization logic and file merges."""

	def testMergeBuildvarsPreservesQuoteStyleFromFixture(self) -> None:
		"""Ensure mergeBuildvarsFile preserves single or double quote style based on the template fixture."""
		with tempfile.TemporaryDirectory() as tempDir:
			projBvPath: Path = Path(tempDir) / "buildVars.py"
			tplBvPath: Path = Path(tempDir) / "template_buildVars.py"

			# 1. Load legacy and template buildVars fixtures
			legacyFixture: Path = FIXTURES_DIR / "legacyBuildVars.py"
			_ = projBvPath.write_text(legacyFixture.read_text(encoding="utf-8"), encoding="utf-8")

			templateFixture: Path = FIXTURES_DIR / "templateBuildVars.py"
			_ = tplBvPath.write_text(templateFixture.read_text(encoding="utf-8"), encoding="utf-8")

			# 2. Extract metadata and merge template into project file
			metadata, globalVars = extractBuildvarsMetadata(projBvPath)
			status: str = mergeBuildvarsFile(
				projBvPath,
				tplBvPath,
				metadata,
				globalVars,
				dryRun=False,
			)

			self.assertEqual(status, "merged & structured (AST verified)")
			self.assertNotIn(b"\r\n", projBvPath.read_bytes())

			content: str = projBvPath.read_text(encoding="utf-8")

			# 3. Verify quote style preservation based on templateBuildVars.py
			self.assertIn('addon_name="myAddon"', content)
			self.assertIn('addon_summary=_("My Test Addon")', content)

	def testSetupAddonMergeIgnore(self) -> None:
		"""Verify bootstrapping of .addonmergeignore from template to add-on directory.

		Tests creation when missing, preservation when existing, and behavior in dry-run mode.
		"""
		tempDirObj: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
		self.addCleanup(tempDirObj.cleanup)
		tempPath: Path = Path(tempDirObj.name)

		addonDir: Path = tempPath / "myAddon"
		templateDir: Path = tempPath / "template"
		addonDir.mkdir(parents=True, exist_ok=True)
		templateDir.mkdir(parents=True, exist_ok=True)

		# Create template .addonmergeignore
		templateIgnore: Path = templateDir / ".addonmergeignore"
		_ = templateIgnore.write_text("*.tmp\nbuild/\n", encoding="utf-8")

		addonIgnore: Path = addonDir / ".addonmergeignore"

		# Case 1: Dry run should NOT copy the file
		setupAddonMergeIgnore(tempDir=templateDir, addonDir=addonDir, dryRun=True)
		self.assertFalse(addonIgnore.exists())

		# Case 2: Standard execution should copy (bootstrap) the missing file
		setupAddonMergeIgnore(tempDir=templateDir, addonDir=addonDir, dryRun=False)
		self.assertTrue(addonIgnore.exists())
		self.assertEqual(addonIgnore.read_text(encoding="utf-8"), "*.tmp\nbuild/\n")

		# Case 3: Existing file should NOT be overwritten by template
		_ = addonIgnore.write_text("customRule/\n", encoding="utf-8")
		setupAddonMergeIgnore(tempDir=templateDir, addonDir=addonDir, dryRun=False)
		self.assertEqual(addonIgnore.read_text(encoding="utf-8"), "customRule/\n")

	def testAddonMergeIgnore(self) -> None:
		"""Verify that files specified in .addonmergeignore are excluded during synchronization.

		Ensures that existing files listed in the ignore file retain their original content
		and are not overwritten by template files.
		"""
		tempDirObj: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory()
		self.addCleanup(tempDirObj.cleanup)
		tempPath: Path = Path(tempDirObj.name)

		# 1. Setup project directories
		addonDir: Path = tempPath / "myAddon"
		templateDir: Path = tempPath / "template"
		addonDir.mkdir(parents=True, exist_ok=True)
		templateDir.mkdir(parents=True, exist_ok=True)

		# 2. Populate template and addon files
		normalFileTemplate: Path = templateDir / "normalFile.txt"
		_ = normalFileTemplate.write_text("Template content", encoding="utf-8")

		ignoredFileTemplate: Path = templateDir / "ignoredFile.txt"
		_ = ignoredFileTemplate.write_text("Template ignored content", encoding="utf-8")

		ignoredFileAddon: Path = addonDir / "ignoredFile.txt"
		_ = ignoredFileAddon.write_text("Original addon content", encoding="utf-8")
		protectedDirectory: Path = templateDir / "nested" / "protected"
		protectedDirectory.mkdir(parents=True)
		_ = (protectedDirectory / "file.txt").write_text("Template content", encoding="utf-8")

		# 3. Create .addonmergeignore file in the addon directory
		ignoreFile: Path = addonDir / ".addonmergeignore"
		_ = ignoreFile.write_text(
			"ignoredFile.txt\nnested/protected/\nbuildVars.py\npyproject.toml\n",
			encoding="utf-8",
		)
		_ = (addonDir / "buildVars.py").write_text("addon_info = {}\n", encoding="utf-8")

		# 4. Execute synchronization with correct arguments
		self.assertTrue(
			runSynchronization(tempDir=str(templateDir), addonDir=str(addonDir), dryRun=False),
		)

		# 5. Assertions
		normalFileAddon: Path = addonDir / "normalFile.txt"
		self.assertTrue(normalFileAddon.exists())
		self.assertEqual(normalFileAddon.read_text(encoding="utf-8"), "Template content")

		# The ignored file must preserve its original content
		self.assertEqual(
			ignoredFileAddon.read_text(encoding="utf-8"),
			"Original addon content",
		)
		self.assertFalse((addonDir / "nested" / "protected" / "file.txt").exists())

	def testAddonMergeIgnoreOrderedExceptions(self) -> None:
		"""Allow exceptions within custom exclusions without overriding built-in protections."""
		for dryRun in (False, True):
			with self.subTest(dryRun=dryRun), tempfile.TemporaryDirectory() as tempDir:
				root: Path = Path(tempDir)
				addonDir: Path = root / "addonProject"
				templateDir: Path = root / "template"
				addonDir.mkdir()
				templateDir.mkdir()
				relativePaths: list[str] = [
					"work/keep.txt",
					"work/skip.txt",
					"work/deep/rescue.txt",
					"work/deep/blocked.txt",
					"addon/keep.txt",
					"readme.md",
					".github/workflows/tests.yml",
					"tests/.addon-template-source",
				]
				for relativePath in relativePaths:
					for directory, content in ((addonDir, "original"), (templateDir, "template")):
						path: Path = directory / relativePath
						path.parent.mkdir(parents=True, exist_ok=True)
						_ = path.write_text(content, encoding="utf-8")
				_ = (addonDir / "buildVars.py").write_text("addon_info = {}\n", encoding="utf-8")
				_ = (addonDir / ".addonmergeignore").write_text(
					"work/\n!WORK/KEEP.TXT\n!work/deep/\nwork/deep/*.txt\n"
					+ "!work/deep/rescue.txt\n!addon/\n!addon/keep.txt\n!readme.md\n"
					+ "!.github/workflows/tests.yml\n!tests/.addon-template-source\n"
					+ "buildVars.py\npyproject.toml\n",
					encoding="utf-8",
				)

				self.assertTrue(runSynchronization(str(templateDir), str(addonDir), dryRun))
				for relativePath in relativePaths:
					expected: str = (
						"template"
						if not dryRun and relativePath in ("work/keep.txt", "work/deep/rescue.txt")
						else "original"
					)
					self.assertEqual((addonDir / relativePath).read_text(encoding="utf-8"), expected)

	def testTemplateSourceMarkerIsNotCopiedDuringUpdate(self) -> None:
		with tempfile.TemporaryDirectory() as tempDir:
			root = Path(tempDir)
			templateDir = root / "template"
			addonDir = root / "addonProject"
			templateDir.mkdir()
			addonDir.mkdir()
			(templateDir / "tests").mkdir()
			_ = (templateDir / "tests" / ".addon-template-source").write_text("template\n", encoding="utf-8")
			_ = (addonDir / "buildVars.py").write_text("addon_info = {}\n", encoding="utf-8")
			_ = (addonDir / ".addonmergeignore").write_text(
				"buildVars.py\npyproject.toml\n",
				encoding="utf-8",
			)
			self.assertTrue(runSynchronization(str(templateDir), str(addonDir), False))
			self.assertFalse((addonDir / "tests" / ".addon-template-source").exists())

	def testGeneratedPackageMetadataIsProtectedDuringUpdate(self) -> None:
		with tempfile.TemporaryDirectory() as tempDir:
			root = Path(tempDir)
			templateDir = root / "template"
			addonDir = root / "addonProject"
			templateDir.mkdir()
			addonDir.mkdir()
			for relative in ("nvda_addon_toolkit.egg-info", "nested/other.EGG-INFO"):
				source = templateDir / relative
				source.mkdir(parents=True)
				_ = (source / "PKG-INFO").write_text("template\n", encoding="utf-8")
			existing = addonDir / "nvda_addon_toolkit.egg-info"
			existing.mkdir()
			_ = (existing / "PKG-INFO").write_text("addon\n", encoding="utf-8")
			_ = (addonDir / "buildVars.py").write_text("addon_info = {}\n", encoding="utf-8")
			_ = (addonDir / ".addonmergeignore").write_text(
				"buildVars.py\npyproject.toml\n!*.egg-info/\n",
				encoding="utf-8",
			)

			self.assertTrue(runSynchronization(str(templateDir), str(addonDir), False))
			self.assertEqual((existing / "PKG-INFO").read_text(encoding="utf-8"), "addon\n")
			self.assertFalse((addonDir / "nested" / "other.EGG-INFO").exists())

	def testNestedAddonIsNotCopiedIntoItself(self) -> None:
		for relativeTarget in ("scratch", "scratch/nested"):
			with self.subTest(relativeTarget=relativeTarget), tempfile.TemporaryDirectory() as tempDir:
				template = Path(tempDir) / "template"
				addon = template / relativeTarget
				addon.mkdir(parents=True)
				_ = (template / "tool.txt").write_text("template tool\n", encoding="utf-8")
				_ = (addon / "project.txt").write_text("add-on data\n", encoding="utf-8")
				_ = (addon / "buildVars.py").write_text("addon_info = {}\n", encoding="utf-8")
				_ = (addon / ".addonmergeignore").write_text(
					"buildVars.py\npyproject.toml\n!scratch/nested/\n",
					encoding="utf-8",
				)
				backup = addon.with_name(f"{addon.name}_bak_20261212")
				backup.mkdir()
				_ = (backup / "backup.txt").write_text("backup data\n", encoding="utf-8")
				copy = shutil.copy2
				copyCount = 0

				def boundedCopy(source: str, destination: str) -> str:
					nonlocal copyCount
					copyCount += 1
					if copyCount > 10:
						raise RuntimeError("recursive copying detected")
					return str(copy(source, destination))

				with patch("syncAddonTool.engine.shutil.copy2", side_effect=boundedCopy):
					self.assertTrue(runSynchronization(str(template), str(addon), False))
				self.assertEqual((addon / "tool.txt").read_text(encoding="utf-8"), "template tool\n")
				self.assertEqual((addon / "project.txt").read_text(encoding="utf-8"), "add-on data\n")
				self.assertFalse((addon / relativeTarget / "project.txt").exists())
				self.assertFalse((addon / backup.relative_to(template) / "backup.txt").exists())

	def testUpdateDoesNotReplaceOrIntroduceTemplateLicense(self) -> None:
		for hasLicense in (False, True):
			with self.subTest(hasLicense=hasLicense), tempfile.TemporaryDirectory() as tempDir:
				root = Path(tempDir)
				template = root / "template"
				addon = root / "addonProject"
				template.mkdir()
				addon.mkdir()
				_ = (template / "COPYING.txt").write_text("template GPL\n", encoding="utf-8")
				_ = (addon / "buildVars.py").write_text("addon_info = {}\n", encoding="utf-8")
				_ = (addon / ".addonmergeignore").write_text(
					"buildVars.py\npyproject.toml\n!COPYING.txt\n",
					encoding="utf-8",
				)
				licensePath = addon / "COPYING.txt"
				if hasLicense:
					_ = licensePath.write_text("add-on MIT\n", encoding="utf-8")
				self.assertTrue(runSynchronization(str(template), str(addon), False))
				if hasLicense:
					self.assertEqual(licensePath.read_text(encoding="utf-8"), "add-on MIT\n")
				else:
					self.assertFalse(licensePath.exists())

	def testMergeBuildvarsAutoImportsOs(self) -> None:
		"""Ensure 'import os' is automatically added if merged buildVars uses the os module."""
		with tempfile.TemporaryDirectory() as tempDir:
			projBvPath: Path = Path(tempDir) / "buildVars.py"
			tplBvPath: Path = Path(tempDir) / "template_buildVars.py"

			# Legacy buildVars using os module without import in template
			_ = projBvPath.write_text(
				"import os\n" + 'pythonSources = [os.path.join("addon", "*.py")]\n',
				encoding="utf-8",
			)

			_ = tplBvPath.write_text(
				"pythonSources: list[str] = []\n",
				encoding="utf-8",
			)

			metadata, globalVars = extractBuildvarsMetadata(projBvPath)
			_ = mergeBuildvarsFile(projBvPath, tplBvPath, metadata, globalVars, dryRun=False)

			content: str = projBvPath.read_text(encoding="utf-8")
			self.assertTrue(content.startswith("import os\n"))

	def testMergeBuildvarsAutoImportsGlob(self) -> None:
		"""Ensure 'from glob import glob' is automatically added if merged buildVars uses the glob module."""
		with tempfile.TemporaryDirectory() as tempDir:
			projBvPath: Path = Path(tempDir) / "buildVars.py"
			tplBvPath: Path = Path(tempDir) / "template_buildVars.py"

			# Legacy buildVars using glob function without import in template
			_ = projBvPath.write_text(
				'pythonSources = glob("*.py")\n',
				encoding="utf-8",
			)

			_ = tplBvPath.write_text(
				"pythonSources: list[str] = []\n",
				encoding="utf-8",
			)

			metadata, globalVars = extractBuildvarsMetadata(projBvPath)
			_ = mergeBuildvarsFile(projBvPath, tplBvPath, metadata, globalVars, dryRun=False)

			content: str = projBvPath.read_text(encoding="utf-8")
			self.assertIn("from glob import glob", content)

	def testFixTomlIndentation(self) -> None:
		"""Ensure 4-space indentations are converted to tabs across TOML blocks."""
		inputToml: str = (
			'name = "myAddon"\n'
			"maintainers = [\n"
			'    {name = "John Doe", email = "john@example.com"},\n'
			"]\n"
			"otherSection = {\n"
			'    key = "value"\n'
			"}\n"
		)
		expectedOutput: str = (
			'name = "myAddon"\n'
			"maintainers = [\n"
			'\t{name = "John Doe", email = "john@example.com"},\n'
			"]\n"
			"otherSection = {\n"
			'\tkey = "value"\n'
			"}\n"
		)

		result: str = fixTomlIndentation(inputToml)
		self.assertEqual(result, expectedOutput)

	def testFormatAuthorList(self) -> None:
		"""Ensure raw author string parsing produces a formatted tomlkit array."""
		rawAuthors: str = "John Doe <john@example.com>, Jane Smith"
		authorsArray = formatAuthorList(rawAuthors)

		self.assertEqual(len(authorsArray), 2)
		self.assertEqual(authorsArray[0]["name"], "John Doe")
		self.assertEqual(authorsArray[0]["email"], "john@example.com")
		self.assertEqual(authorsArray[1]["name"], "Jane Smith")
		# Verify that the email key is omitted when empty (PEP 621 / uv compliance)
		self.assertNotIn("email", authorsArray[1])

	def testMergeDependencyLists(self) -> None:
		"""Ensure dependency lists merge updates existing package versions while preserving custom ones."""
		projDeps: list[str] = ["pyright>=1.1.0", "requests>=2.28.0", "ruff==0.1.0"]
		tplDeps: list[str] = ["pyright>=1.2.0", "ruff==0.2.0", "pytest"]

		merged: list[str] = mergeDependencyLists(projDeps, tplDeps)

		# Check that versions from template override project versions
		self.assertIn("pyright>=1.2.0", merged)
		self.assertNotIn("pyright>=1.1.0", merged)
		self.assertIn("ruff==0.2.0", merged)

		# Check that custom dependency is preserved
		self.assertIn("requests>=2.28.0", merged)

		# Check that new template dependency is added
		self.assertIn("pytest", merged)

	def testCreatePyprojectUsesExistingReadmeCase(self) -> None:
		for readmeName, existingProject in (
			("README.md", False),
			("readme.md", False),
			("README.md", True),
			("readme.md", True),
		):
			with (
				self.subTest(readmeName=readmeName, existingProject=existingProject),
				tempfile.TemporaryDirectory() as tempDir,
			):
				root = Path(tempDir)
				template = root / "template.toml"
				project = root / "pyproject.toml"
				_ = template.write_text(
					'[project]\nname = "template"\nreadme = "README.md"\n',
					encoding="utf-8",
				)
				_ = (root / readmeName).write_text("# Add-on\n", encoding="utf-8")
				if existingProject:
					_ = project.write_text('[project]\nname = "addon"\n', encoding="utf-8")

				self.assertEqual(
					mergePyprojectToml(project, template, metadataDict={}),
					"merged intelligently (tomlkit)" if existingProject else "created from template",
				)
				data = tomllib.loads(project.read_text(encoding="utf-8"))
				self.assertEqual(data["project"]["readme"], readmeName)
				self.assertNotIn(b"\r\n", project.read_bytes())

	def testPyprojectUpdatePreservesLicenseAndOmitsTemplateIdentity(self) -> None:
		templateText = (
			'[project]\nname = "template"\nlicense = {file = "COPYING.txt"}\n'
			+ 'classifiers = ["License :: Template GPL", "Topic :: Accessibility"]\n'
			+ '[project.urls]\nRepository = "https://example.com/template"\n'
		)
		for licenseEntry in ('license = {text = "MIT"}\n', 'license = {file = "LICENSE"}\n', ""):
			with self.subTest(licenseEntry=licenseEntry), tempfile.TemporaryDirectory() as tempDir:
				root = Path(tempDir)
				template = root / "template.toml"
				project = root / "pyproject.toml"
				_ = template.write_text(templateText, encoding="utf-8")
				_ = project.write_text(
					'[project]\nname = "addon"\n'
					+ licenseEntry
					+ 'classifiers = ["License :: Add-on MIT"]\n',
					encoding="utf-8",
				)
				self.assertEqual(
					mergePyprojectToml(
						project,
						template,
						metadataDict={"addon_url": "https://example.com/help"},
					),
					"merged intelligently (tomlkit)",
				)
				data = tomllib.loads(project.read_text(encoding="utf-8"))["project"]
				expectedLicense = (
					{"text": "MIT"}
					if "text" in licenseEntry
					else {"file": "LICENSE"}
					if licenseEntry
					else None
				)
				self.assertEqual(data.get("license"), expectedLicense)
				self.assertNotIn("urls", data)
				self.assertIn("License :: Add-on MIT", data["classifiers"])
				self.assertNotIn("License :: Template GPL", data["classifiers"])

	def testMissingPyprojectUsesAddonLicenseNotTemplateLicense(self) -> None:
		with tempfile.TemporaryDirectory() as tempDir:
			root = Path(tempDir)
			template = root / "template.toml"
			project = root / "pyproject.toml"
			_ = template.write_text(
				'[project]\nname = "template"\nlicense = {file = "COPYING.txt"}\n'
				+ 'classifiers = ["License :: Template GPL"]\n'
				+ '[project.urls]\nRepository = "https://example.com/template"\n',
				encoding="utf-8",
			)
			self.assertEqual(
				mergePyprojectToml(project, template, metadataDict={"addon_license": "MIT"}),
				"created from template",
			)
			data = tomllib.loads(project.read_text(encoding="utf-8"))["project"]
			self.assertEqual(data["license"], {"text": "MIT"})
			self.assertNotIn("urls", data)
			self.assertNotIn("License :: Template GPL", data["classifiers"])

	def testPyprojectUpdateUsesAddonRepositoryWithoutReplacingExistingUrl(self) -> None:
		for existing in (False, True):
			with self.subTest(existing=existing), tempfile.TemporaryDirectory() as tempDir:
				root = Path(tempDir)
				template = root / "template.toml"
				project = root / "pyproject.toml"
				_ = template.write_text(
					'[project]\nname = "template"\n'
					+ '[project.urls]\nRepository = "https://example.com/template"\n',
					encoding="utf-8",
				)
				_ = project.write_text(
					'[project]\nname = "addon"\n'
					+ ('[project.urls]\nRepository = "https://example.com/existing"\n' if existing else ""),
					encoding="utf-8",
				)
				self.assertEqual(
					mergePyprojectToml(
						project,
						template,
						metadataDict={"addon_sourceURL": "https://example.com/addon"},
					),
					"merged intelligently (tomlkit)",
				)
				data = tomllib.loads(project.read_text(encoding="utf-8"))["project"]
				self.assertEqual(
					data["urls"]["Repository"],
					"https://example.com/existing" if existing else "https://example.com/addon",
				)

	def testMergePyprojectTomlIntelligent(self) -> None:
		"""Ensure pyproject.toml is intelligently merged without duplicating dependencies."""
		with tempfile.TemporaryDirectory() as tempDir:
			projToml: Path = Path(tempDir) / "pyproject.toml"
			tplToml: Path = Path(tempDir) / "template_pyproject.toml"

			_ = projToml.write_text(
				"[project]\n"
				+ 'name = "myAddon"\n'
				+ 'dependencies = ["requests>=2.0.0", "pyright>=1.0.0"]\n',
				encoding="utf-8",
			)

			_ = tplToml.write_text(
				"[project]\n"
				+ 'name = "addonTemplate"\n'
				+ 'dependencies = ["pyright>=2.0.0", "ruff"]\n'
				+ "[dependency-groups]\n"
				+ 'dev = ["pytest"]\n',
				encoding="utf-8",
			)

			status: str = mergePyprojectToml(
				projToml,
				tplToml,
				metadataDict={},
				dryRun=False,
			)
			self.assertEqual(status, "merged intelligently (tomlkit)")

			content: str = projToml.read_text(encoding="utf-8")
			self.assertIn('name = "myAddon"', content)
			self.assertIn("requests>=2.0.0", content)

	def testMergePyprojectTomlPreservesHigherUserVersions(self) -> None:
		"""Ensure user dependencies with higher versions than template are preserved during merge."""
		with tempfile.TemporaryDirectory() as tempDir:
			projToml: Path = Path(tempDir) / "pyproject.toml"
			tplToml: Path = Path(tempDir) / "template_pyproject.toml"

			userFixture: Path = FIXTURES_DIR / "userPyproject.toml"
			_ = projToml.write_text(userFixture.read_text(encoding="utf-8"), encoding="utf-8")

			templateFixture: Path = FIXTURES_DIR / "templatePyproject.toml"
			_ = tplToml.write_text(templateFixture.read_text(encoding="utf-8"), encoding="utf-8")

			status: str = mergePyprojectToml(
				projToml,
				tplToml,
				metadataDict={},
				dryRun=False,
			)
			self.assertEqual(status, "merged intelligently (tomlkit)")

			content: str = projToml.read_text(encoding="utf-8")

			# Verify that higher user version 1.1.411 is retained over template version 1.1.407
			self.assertIn(
				"1.1.411",
				content,
				"Higher user version 1.1.411 was not preserved in pyproject.toml",
			)
			self.assertNotIn(
				"1.1.407",
				content,
				"Lower template version 1.1.407 should have been overridden",
			)

	def testMergePyprojectTomlPreservesHigherTemplateVersions(self) -> None:
		"""Ensure template dependencies with higher versions than user are adopted during merge."""
		with tempfile.TemporaryDirectory() as tempDir:
			projToml: Path = Path(tempDir) / "pyproject.toml"
			tplToml: Path = Path(tempDir) / "template_pyproject.toml"

			userFixture: Path = FIXTURES_DIR / "userPyproject.toml"
			_ = projToml.write_text(userFixture.read_text(encoding="utf-8"), encoding="utf-8")

			templateFixture: Path = FIXTURES_DIR / "templatePyproject.toml"
			_ = tplToml.write_text(templateFixture.read_text(encoding="utf-8"), encoding="utf-8")

			status: str = mergePyprojectToml(
				projToml,
				tplToml,
				metadataDict={},
				dryRun=False,
			)
			self.assertEqual(status, "merged intelligently (tomlkit)")

			content: str = projToml.read_text(encoding="utf-8")

			# Verify that higher template version 0.2.0 (ruff) overrides lower user version 0.1.0
			self.assertIn(
				"0.2.0",
				content,
				"Higher template version 0.2.0 was not adopted in pyproject.toml",
			)
			self.assertNotIn(
				"0.1.0",
				content,
				"Lower user version 0.1.0 should have been overridden",
			)


if __name__ == "__main__":
	_ = unittest.main()
