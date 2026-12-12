# Copyright (C) 2026 NV Access Limited, Abdel
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Command-line interface and main entry point orchestration."""

import argparse
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .buildVarsSync import extractBuildvarsMetadata
from .bootstrap import bootstrap
from .engine import runSynchronization

logger: logging.Logger = logging.getLogger("syncAddon")
TEMPLATE_URL = "https://github.com/akash07k/AddonTemplate.git"


def buildArgParser() -> argparse.ArgumentParser:
	"""Build and configure the command-line argument parser.

	:return: Configured ArgumentParser object.
	"""
	parser: argparse.ArgumentParser = argparse.ArgumentParser(
		description="Set up or update NVDA add-ons using the AddonTemplate.",
	)
	_ = parser.add_argument(
		"--prompt-target",
		action="store_true",
		help="Prompt for the add-on directory (used by the Windows launcher).",
	)
	_ = parser.add_argument(
		"--setup-template-dir",
		default=None,
		help="Local template directory to use only for fresh setup; updates still fetch the configured source.",
	)
	_ = parser.add_argument(
		"-ad",
		"--addon-dir",
		dest="addonDir",
		default=None,
		help="Path to the root directory of the add-on to update (defaults to current directory).",
	)
	_ = parser.add_argument(
		"-td",
		"--template-dir",
		dest="templateDir",
		default=None,
		help="Path to a local directory containing the NVDA AddonTemplate to use instead of fetching it via Git.",
	)
	_ = parser.add_argument(
		"-dr",
		"--dry-run",
		dest="dryRun",
		action="store_true",
		help="Simulate execution without modifying any files.",
	)
	_ = parser.add_argument(
		"-s",
		"--skip-backup",
		dest="skipBackup",
		action="store_true",
		help="Disable safety automatic project backup.",
	)
	_ = parser.add_argument(
		"-v",
		"--verbose",
		dest="verbose",
		action="store_true",
		help="Enable verbose debug logs.",
	)
	return parser


def main() -> None:
	"""Execute main CLI entry point for the NVDA Add-on update tool.

	:return: None
	"""
	parserObj: argparse.ArgumentParser = buildArgParser()
	parsedArgs: argparse.Namespace = parserObj.parse_args()

	loggingLevel: int = logging.DEBUG if parsedArgs.verbose else logging.INFO
	logging.basicConfig(level=loggingLevel, format="[%(levelname)s] %(message)s")

	addonDirInputText: str | None = parsedArgs.addonDir
	if parsedArgs.prompt_target:
		if addonDirInputText:
			parserObj.error("--prompt-target cannot be combined with --addon-dir")
		try:
			addonDirInputText = input("Add-on directory: ").strip().strip('"')
		except EOFError:
			logger.error("No add-on directory was provided.")
			sys.exit(1)
		if not addonDirInputText:
			logger.error("An add-on directory is required.")
			sys.exit(1)
	addonDir: str
	if addonDirInputText:
		addonDir = os.path.abspath(addonDirInputText)
	else:
		cwdPath: Path = Path(os.getcwd()).resolve()
		addonRootPath: Path | None = next(
			(p for p in (cwdPath, *cwdPath.parents) if (p / "buildVars.py").exists()),
			None,
		)
		addonDir = str(addonRootPath) if addonRootPath is not None else str(cwdPath)

	logger.info("=== NVDA ADD-ON UPDATE TOOL ===")
	logger.info("Target Directory: %s", addonDir)

	oldBuildvarsPath: str = os.path.join(addonDir, "buildVars.py")
	isSetup = not os.path.exists(oldBuildvarsPath)
	if Path(addonDir).resolve() == Path(__file__).resolve().parent.parent:
		try:
			gitRoot = subprocess.run(
				["git", "-C", addonDir, "rev-parse", "--show-toplevel"],
				capture_output=True,
				text=True,
				check=False,
			)
			remote = (
				subprocess.run(
					["git", "-C", addonDir, "remote", "get-url", "origin"],
					capture_output=True,
					text=True,
					check=False,
				)
				if gitRoot.returncode == 0
				and Path(gitRoot.stdout.strip()).resolve() == Path(addonDir).resolve()
				else None
			)
		except FileNotFoundError:
			remote = None
		if (
			remote
			and remote.returncode == 0
			and remote.stdout.strip().removesuffix(".git").lower()
			in (
				"https://github.com/akash07k/addontemplate",
				"git@github.com:akash07k/addontemplate",
				"ssh://git@github.com/akash07k/addontemplate",
			)
		):
			logger.error("The template checkout cannot be used as the target add-on.")
			sys.exit(1)
	if isSetup:
		logger.info("No buildVars.py found; starting fresh add-on setup.")
	else:
		logger.info("Existing buildVars.py found; updating add-on infrastructure.")

	if not isSetup:
		logger.info("Phase 1: Analyzing existing project structure and metadata...")
		buildvarsMetadataDict: dict[str, Any]
		buildvarsMetadataDict, _ = extractBuildvarsMetadata(oldBuildvarsPath)
		addonNameVal: Any = buildvarsMetadataDict.get("addon_name", os.path.basename(addonDir))
		logger.info("Target Add-on Identified: %s", addonNameVal)

	if parsedArgs.dryRun:
		logger.info("RUNNING IN SIMULATION MODE (--dry-run). No files will be modified.")

	logger.info("Phase 2: Safety backup verification...")
	if parsedArgs.dryRun:
		logger.debug("Safety backup skipped (simulation mode active).")
	elif isSetup:
		logger.info("Fresh setup does not overwrite existing files; no backup needed.")
	elif parsedArgs.skipBackup:
		logger.info("Safety backup skipped (--skip-backup requested by user).")
	else:
		backupDirPath: str = f"{addonDir}_bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
		logger.info("Creating safety automatic backup in: %s...", os.path.basename(backupDirPath))
		try:
			_ = shutil.copytree(
				addonDir,
				backupDirPath,
				ignore=shutil.ignore_patterns(".git", "__pycache__", ".venv", "*_bak_*"),
			)
			logger.info("Backup created successfully.")
		except Exception as exceptionObj:
			logger.error("Critical: Backup failed (%s). Aborting update.", exceptionObj)
			if sys.stdin.isatty():
				_ = input("\nPress Enter to exit...")
			sys.exit(1)

	def applyTemplate(templatePath: str) -> bool:
		if Path(templatePath).resolve() == Path(addonDir).resolve():
			logger.error("The template source and add-on target must be different directories.")
			return False
		if isSetup:
			try:
				bootstrap(Path(templatePath), Path(addonDir), parsedArgs.dryRun)
			except (OSError, ValueError, RuntimeError, EOFError) as error:
				logger.error("Setup failed: %s", error or "input ended before setup was complete")
				return False
			return True
		return runSynchronization(templatePath, addonDir, parsedArgs.dryRun)

	selectedTemplate: str | None = parsedArgs.templateDir or (
		parsedArgs.setup_template_dir if isSetup else None
	)
	if selectedTemplate:
		templatePath: str = os.path.abspath(selectedTemplate)
		logger.info("Phase 3: Using local template directory: %s", templatePath)
		if not os.path.exists(os.path.join(templatePath, "buildVars.py")):
			logger.error(
				"Provided template directory does not appear to be a valid NVDA AddonTemplate (missing buildVars.py).",
			)
			if sys.stdin.isatty():
				_ = input("\nPress Enter to exit...")
			sys.exit(1)
		syncSuccess: bool = applyTemplate(templatePath)
	else:
		logger.info("Phase 3: Fetching AddonTemplate from %s...", TEMPLATE_URL)
		with tempfile.TemporaryDirectory() as tempDir:
			logger.debug("Cloning template into temporary workspace...")
			try:
				_ = subprocess.run(
					["git", "clone", "--depth", "1", TEMPLATE_URL, tempDir],
					check=True,
					stdout=subprocess.DEVNULL,
					stderr=subprocess.PIPE,
				)
				logger.info("Template cloned successfully.")
			except (subprocess.CalledProcessError, FileNotFoundError) as exceptionObj:
				logger.error("Failed to execute git clone. Make sure Git is available in your PATH.")
				if isinstance(exceptionObj, subprocess.CalledProcessError) and exceptionObj.stderr:
					logger.error("Details: %s", exceptionObj.stderr.decode("utf-8", errors="ignore"))
				if sys.stdin.isatty():
					_ = input("\nPress Enter to exit...")
				sys.exit(1)

			syncSuccess = applyTemplate(tempDir)

	if not syncSuccess:
		logger.error("Setup or update completed with errors. Check logs above.")
		if sys.stdin.isatty():
			_ = input("\nPress Enter to exit...")
		sys.exit(1)

	if not parsedArgs.dryRun:
		logger.info("Project successfully %s.", "initialized" if isSetup else "updated")
	else:
		logger.info("Simulation finished. Workspace cleared.")
