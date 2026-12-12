# Copyright (C) 2026 NV Access Limited, Abdel
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""File tree traversal, file copying, ignore handling, and synchronization orchestration."""

import ast
import logging
import fnmatch
import os
from pathlib import Path
import shutil
from typing import Any

from .buildVarsSync import extractBuildvarsMetadata, mergeBuildvarsFile
from .pyproject import mergePyprojectToml
from .toolkit import TEST_SUPPORT, TOOLKIT, synchronize, warn_compatibility

logger: logging.Logger = logging.getLogger("syncAddon")


def setupAddonMergeIgnore(tempDir: str | Path, addonDir: str | Path, dryRun: bool = False) -> None:
	"""Ensure .addonmergeignore exists in the target add-on directory.

	If missing, copies it from the template to bootstrap default ignore rules.
	Does nothing if the file is already present.

	:param tempDir: Path to the template directory.
	:param addonDir: Path to the target add-on directory.
	:param dryRun: If True, simulate execution without modifying files.
	:return: None
	"""
	ignoreFilePath: Path = Path(addonDir) / ".addonmergeignore"
	templateIgnorePath: Path = Path(tempDir) / ".addonmergeignore"

	if not ignoreFilePath.exists() and templateIgnorePath.exists():
		if not dryRun:
			_ = shutil.copy2(templateIgnorePath, ignoreFilePath)
		logger.info("Bootstrapped missing .addonmergeignore from template.")


def runSynchronization(tempDir: str, addonDir: str, dryRun: bool) -> bool:
	"""Synchronize template machinery files from the temporary workspace into the target directory.

	:param tempDir: Path to the local temporary directory containing the template files.
	:param addonDir: Path to the target add-on root directory.
	:param dryRun: If True, simulate the sync without writing changes to disk.
	:return: True if synchronization completed without errors, False otherwise.
	"""
	logger.info("Phase 4: Synchronizing template machinery files...")
	setupAddonMergeIgnore(tempDir, addonDir, dryRun)
	addonRoot = Path(addonDir).resolve()

	protectedElementsSet: set[str] = {
		".addonmergeignore",
		".addon-version",
		".addon-version.lock",
		".addon-version.*.tmp",
		"*_bak_*",
		"readme.md",
		"changelog.md",
		"copying.txt",
		"*.egg-info",
		".github/workflows/tests.yml",
		".github/pull_request_template.md",
		"addon",
		"addon_toolkit_testing",
		".git",
		"__pycache__",
		".venv",
		"docs",
		"dist",
		".ruff_cache",
		"tests",
	}
	ignoreRules: list[str] = []

	ignoreFilePath: str = os.path.join(addonDir, ".addonmergeignore")
	if dryRun and not os.path.exists(ignoreFilePath):
		ignoreFilePath = os.path.join(tempDir, ".addonmergeignore")
	if os.path.exists(ignoreFilePath):
		logger.debug("Reading local custom exclusions from .addonmergeignore...")
		try:
			with open(ignoreFilePath, "r", encoding="utf-8") as f:
				lineItem: str
				for lineItem in f:
					cleanLineText: str = lineItem.strip().replace("\\", "/").lower()
					if cleanLineText and not cleanLineText.startswith("#"):
						ignoreRules.append(cleanLineText)
		except Exception as exceptionObj:
			logger.error("Failed to parse .addonmergeignore (%s). Aborting synchronization.", exceptionObj)
			return False

	syncReportList: list[str] = []
	hasExceptions: bool = any(rule.startswith("!") for rule in ignoreRules)

	def addReportEntry(reportEntryText: str) -> None:
		"""Add an entry to syncReportList ensuring no duplicates exist.

		:param reportEntryText: The status report line to record.
		:return: None
		"""
		if reportEntryText not in syncReportList:
			syncReportList.append(reportEntryText)

	def pathCandidates(relPathText: str) -> list[tuple[str, bool]]:
		pathNormalizedText: str = relPathText.replace("\\", "/").lower()
		isDirectory: bool = os.path.isdir(os.path.join(tempDir, relPathText))
		parts: list[str] = pathNormalizedText.split("/")
		return [
			("/".join(parts[:index]), index < len(parts) or isDirectory) for index in range(1, len(parts) + 1)
		]

	def matchesRule(pattern: str, candidates: list[tuple[str, bool]]) -> bool:
		directoryOnly: bool = pattern.endswith("/")
		pattern = pattern.rstrip("/")
		return bool(pattern) and any(
			(not directoryOnly or isDirectory)
			and (fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], pattern))
			for path, isDirectory in candidates
		)

	def isBuiltInProtected(relPathText: str) -> bool:
		candidates: list[tuple[str, bool]] = pathCandidates(relPathText)
		return any(matchesRule(pattern, candidates) for pattern in protectedElementsSet)

	def isPathProtected(relPathText: str) -> bool:
		"""Apply ordered custom rules without allowing them to override built-in protections."""
		if isBuiltInProtected(relPathText):
			return True
		return isCustomProtected(relPathText)

	def isCustomProtected(relPathText: str) -> bool:
		candidates: list[tuple[str, bool]] = pathCandidates(relPathText)
		protected: bool = False
		for rule in ignoreRules:
			negated: bool = rule.startswith("!")
			if matchesRule(rule[1:] if negated else rule, candidates):
				protected = not negated
		return protected

	toolkitSource = Path(tempDir) / TOOLKIT
	for component in (TOOLKIT, TEST_SUPPORT):
		componentSource = Path(tempDir) / component
		componentPaths = [component, *(path.relative_to(tempDir) for path in componentSource.rglob("*"))]
		installedComponent = Path(addonDir) / component
		componentPaths.extend(path.relative_to(addonDir) for path in installedComponent.rglob("*"))
		if not componentSource.is_dir():
			addReportEntry(f"- **{component.as_posix()}/**: skipped (not present in template)")
		elif any(isCustomProtected(str(path)) for path in componentPaths):
			addReportEntry(f"- **{component.as_posix()}/**: skipped (custom exclusion)")
		else:
			try:
				synchronize(Path(tempDir), Path(addonDir), dry_run=dryRun, component=component)
				addReportEntry(f"- **{component.as_posix()}/**: synchronized")
			except (OSError, ValueError, RuntimeError) as error:
				addReportEntry(f"- **{component.as_posix()}/**: failed ({error})")

	def inspectAndCopyDirectory(srcDirPath: str, dstDirPath: str) -> None:
		"""Inspect directory recursively for protected elements and copy non-protected files.

		:param srcDirPath: Path to the source directory to inspect.
		:param dstDirPath: Path to the destination target directory.
		:return: None
		"""
		walkRoot: str
		walkDirs: list[str]
		walkFiles: list[str]
		for walkRoot, walkDirs, walkFiles in os.walk(srcDirPath):
			relDirPath: str = os.path.relpath(walkRoot, tempDir)

			dirsToCopyList: list[str] = []
			dirNameItem: str
			for dirNameItem in walkDirs:
				relPathText: str = dirNameItem if relDirPath == "." else os.path.join(relDirPath, dirNameItem)
				if (
					(Path(walkRoot) / dirNameItem).resolve() == addonRoot
					or isBuiltInProtected(relPathText)
					or (not hasExceptions and isPathProtected(relPathText))
				):
					displayPathText: str = relPathText.replace("\\", "/")
					addReportEntry(f"- **{displayPathText}/**: skipped (protected scope)")
				else:
					# Custom exclusions can contain exceptions deeper in the tree.
					dirsToCopyList.append(dirNameItem)
			walkDirs[:] = dirsToCopyList

			relDstPath: str = os.path.relpath(walkRoot, srcDirPath)
			targetRootPath: str = os.path.join(dstDirPath, relDstPath)

			fileNameItem: str
			for fileNameItem in walkFiles:
				relPathText = fileNameItem if relDirPath == "." else os.path.join(relDirPath, fileNameItem)
				if isPathProtected(relPathText):
					displayPathText = relPathText.replace("\\", "/")
					addReportEntry(f"- **{displayPathText}**: skipped (protected scope)")
				else:
					if not dryRun:
						srcFilePath: str = os.path.join(walkRoot, fileNameItem)
						dstFilePath: str = os.path.join(targetRootPath, fileNameItem)
						os.makedirs(os.path.dirname(dstFilePath), exist_ok=True)
						_ = shutil.copy2(srcFilePath, dstFilePath)

	rootItemName: str
	for rootItemName in os.listdir(tempDir):
		if rootItemName == TEST_SUPPORT.name:
			continue
		srcItemPath: str = os.path.join(tempDir, rootItemName)
		if (
			Path(srcItemPath).resolve() == addonRoot
			or isBuiltInProtected(rootItemName)
			or ((not os.path.isdir(srcItemPath) or not hasExceptions) and isPathProtected(rootItemName))
		):
			addReportEntry(f"- **{rootItemName}**: skipped (protected scope)")
			continue

		if rootItemName in ["buildVars.py", "pyproject.toml"]:
			continue

		dstItemPath: str = os.path.join(addonDir, rootItemName)

		try:
			if os.path.isdir(srcItemPath):
				inspectAndCopyDirectory(srcItemPath, dstItemPath)
				addReportEntry(f"- **{rootItemName}/**: merged safely")
			else:
				if not dryRun:
					_ = shutil.copy2(srcItemPath, dstItemPath)
				addReportEntry(f"- **{rootItemName}**: synchronized")
		except Exception as exceptionObj:
			addReportEntry(f"- **{rootItemName}**: failed ({str(exceptionObj)})")

	logger.info("Processing structural configuration merges...")
	templateBuildvarsPath: str = os.path.join(tempDir, "buildVars.py")
	templatePyprojectPath: str = os.path.join(tempDir, "pyproject.toml")

	oldBuildvarsPath: str = os.path.join(addonDir, "buildVars.py")
	oldPyprojectPath: str = os.path.join(addonDir, "pyproject.toml")

	buildvarsMetadataDict: dict[str, Any]
	buildvarsGlobalsDict: dict[str, tuple[ast.AST, str]]
	buildvarsMetadataDict, buildvarsGlobalsDict = extractBuildvarsMetadata(oldBuildvarsPath)
	addonNameVal: Any = buildvarsMetadataDict.get("addon_name", os.path.basename(addonDir))
	if toolkitSource.is_dir():
		warn_compatibility(buildvarsMetadataDict.get("addon_minimumNVDAVersion"))

	# Honor .addonmergeignore rules for structural configuration files as well
	buildvarsStatusText: str = (
		"skipped (protected scope)"
		if isPathProtected("buildVars.py")
		else mergeBuildvarsFile(
			oldBuildvarsPath,
			templateBuildvarsPath,
			buildvarsMetadataDict,
			buildvarsGlobalsDict,
			dryRun,
		)
	)
	pyprojectStatusText: str = (
		"skipped (protected scope)"
		if isPathProtected("pyproject.toml")
		else mergePyprojectToml(
			oldPyprojectPath,
			templatePyprojectPath,
			buildvarsMetadataDict,
			dryRun,
		)
	)

	logger.info("=" * 50)
	logger.info("UPDATE REPORT")
	logger.info("=" * 50)
	logger.info("Add-on: %s", addonNameVal)
	logger.info("\nTemplate synchronization:")
	reportEntryItem: str
	for reportEntryItem in sorted(syncReportList):
		logger.info("  %s", reportEntryItem)
	logger.info(
		"\nConfiguration files:\n  - **buildVars.py**: %s\n  - **pyproject.toml**: %s",
		buildvarsStatusText,
		pyprojectStatusText,
	)

	hasFailuresBool: bool = (
		any("failed" in reportEntryItem for reportEntryItem in syncReportList)
		or "failed" in buildvarsStatusText.lower()
		or "failed" in pyprojectStatusText.lower()
	)
	return not hasFailuresBool
