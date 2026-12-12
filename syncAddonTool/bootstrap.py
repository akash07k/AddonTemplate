"""Initialize a new add-on from a template without replacing existing files."""

import logging
import re
import shutil
import tempfile
from pathlib import Path

import tomlkit

from .buildVarsSync import mergeBuildvarsFile
from .pyproject import createPyprojectFromTemplate, fixTomlIndentation
from .toolkit import RECORD, TEST_SUPPORT, TOOLKIT, record, warn_compatibility

logger = logging.getLogger("syncAddon")

_FILES = (
	".addonmergeignore",
	".gitattributes",
	".gitignore",
	".python-version",
	"build-addon.bat",
	"build-addon-menu.bat",
	"manage-addon.bat",
	"manifest.ini.tpl",
	"manifest-translated.ini.tpl",
	"prek.toml",
	"sconstruct",
	"style.css",
)
_DIRECTORIES = ("site_scons", "syncAddonTool", "addon_toolkit_testing", ".github")
_GENERATED = ("buildVars.py", "pyproject.toml", "changelog.md")
_SKIP_PARTS = {"__pycache__", "build"}

_QUESTIONS = (
	("addon_name", "Add-on identifier"),
	("addon_summary", "Display name"),
	("addon_description", "Description"),
	("addon_author", "Author"),
	("addon_version", "Initial version [0.1.0]"),
	("addon_minimumNVDAVersion", "Minimum NVDA version"),
	("addon_lastTestedNVDAVersion", "Last-tested NVDA version"),
	("addon_sourceURL", "Repository URL"),
	("addon_url", "Documentation or support URL"),
	("addon_license", "License"),
	("addon_licenseURL", "License URL"),
)


def _template_files(template: Path) -> list[Path]:
	files = [Path(name) for name in _FILES]
	toolkit = template / TOOLKIT
	if not toolkit.is_dir():
		raise FileNotFoundError(f"Missing toolkit directory: {toolkit}")
	files.extend(
		path.relative_to(template)
		for path in toolkit.rglob("*")
		if path.is_file()
		and not any(part in _SKIP_PARTS for part in path.relative_to(toolkit).parts)
		and path.name != RECORD
	)
	for dirname in _DIRECTORIES:
		root = template / dirname
		if not root.is_dir():
			raise FileNotFoundError(f"Missing template directory: {root}")
		for path in root.rglob("*"):
			relative = path.relative_to(template)
			if path.is_file() and not any(part in _SKIP_PARTS for part in relative.parts):
				if relative.as_posix() != ".github/workflows/tests.yml" and relative != TEST_SUPPORT / RECORD:
					files.append(relative)
	for path in (
		*files,
		Path("buildVars.py"),
		Path("pyproject.toml"),
		Path(".github/PULL_REQUEST_TEMPLATE/ADDON_PR.md"),
	):
		if not (template / path).is_file():
			raise FileNotFoundError(f"Missing template file: {template / path}")
	return sorted(set(files))


def _check_destination(target: Path, paths: list[Path]) -> None:
	if target.exists() and not target.is_dir():
		raise ValueError(f"Target is not a directory: {target}")
	conflicts: list[str] = []
	for relative in paths:
		destination = target / relative
		for item in (destination, *destination.parents):
			if item == target.parent:
				break
			if (
				item.is_symlink()
				or (item == destination and item.exists())
				or (item != destination and item.exists() and not item.is_dir())
			):
				conflicts.append(str(item))
				break
	if conflicts:
		raise FileExistsError(
			"Setup would overwrite or traverse existing paths:\n" + "\n".join(sorted(set(conflicts))),
		)


def _ask_metadata() -> dict[str, str]:
	metadata: dict[str, str] = {}
	print("Enter add-on details, or press Enter to fill them in later.")
	for key, label in _QUESTIONS:
		while True:
			value = input(f"{label}: ").strip()
			if key == "addon_name" and value and not re.fullmatch(r"[A-Za-z0-9_]+", value):
				print("Use only letters, digits and underscores for the identifier.")
				continue
			if (
				key == "addon_version"
				and value
				and not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", value)
			):
				print("Use major.minor.patch, optionally followed by a prerelease suffix.")
				continue
			if key in ("addon_minimumNVDAVersion", "addon_lastTestedNVDAVersion") and value:
				if value != "0.0.0" and not re.fullmatch(r"\d{4}\.\d+(?:\.\d+)?", value):
					print("Use an NVDA version such as 2024.1 or 2024.1.0.")
					continue
			if value:
				metadata[key] = value
			break
	return metadata


def bootstrap(template: Path, target: Path, dryRun: bool = False) -> None:
	files = _template_files(template)
	existingNames: set[str] = {path.name for path in target.iterdir()} if target.is_dir() else set()
	readmeName = next(
		(name for name in ("readme.md", "README.md") if name in existingNames),
		None,
	)
	if readmeName is not None and not (target / readmeName).is_file():
		raise FileExistsError(f"Existing README is not a file: {target / readmeName}")
	generated = [Path(name) for name in _GENERATED]
	generated.extend((TOOLKIT / RECORD, TEST_SUPPORT / RECORD))
	if readmeName is None:
		generated.append(Path("README.md"))
	_check_destination(target, files + generated)
	for component in (TOOLKIT, TEST_SUPPORT):
		if (target / component).exists() or (target / component).is_symlink():
			raise FileExistsError(f"Existing toolkit directory is not owned by setup: {target / component}")
	if (target / "addon").is_symlink() or ((target / "addon").exists() and not (target / "addon").is_dir()):
		raise FileExistsError(f"Cannot create add-on directory: {target / 'addon'}")
	if dryRun:
		logger.info(
			"Setup would create %d template files in %s; existing README and addon are preserved.",
			len(files) + len(generated),
			target,
		)
		return

	metadata = _ask_metadata()
	minimum = metadata.get("addon_minimumNVDAVersion")
	lastTested = metadata.get("addon_lastTestedNVDAVersion")
	if minimum and lastTested:
		minimumParts = tuple(int(part) for part in (minimum + ".0").split(".")[:3])
		lastTestedParts = tuple(int(part) for part in (lastTested + ".0").split(".")[:3])
		if minimumParts > lastTestedParts:
			raise ValueError("Minimum NVDA version must not exceed the last-tested NVDA version.")
	missing = [label for key, label in _QUESTIONS if key not in metadata and key != "addon_version"]
	values = {
		"addon_name": "changeMe",
		"addon_summary": "TODO: Add-on name",
		"addon_description": "TODO: Add-on description",
		"addon_author": "TODO: Author",
		"addon_changelog": "TODO: Changelog",
		**metadata,
	}
	_check_destination(target, files + generated)
	with tempfile.TemporaryDirectory() as temporary:
		stage = Path(temporary)
		result = mergeBuildvarsFile(stage / "buildVars.py", template / "buildVars.py", values, {})
		if result.lower().startswith("failed"):
			raise RuntimeError(f"Could not create buildVars.py: {result}")
		project = createPyprojectFromTemplate(template / "pyproject.toml", values)
		section = project["project"]
		if readmeName is not None:
			section["readme"] = readmeName
		_ = (stage / "pyproject.toml").write_text(
			fixTomlIndentation(tomlkit.dumps(project)),
			encoding="utf-8",
			newline="\n",
		)
		if readmeName is None:
			_ = (stage / "README.md").write_text(
				f"# {values['addon_summary']}\n\nTODO: Add documentation.\n",
				encoding="utf-8",
				newline="\n",
			)
		_ = (stage / "changelog.md").write_text(
			"# Changelog\n\nTODO: Add release notes.\n",
			encoding="utf-8",
			newline="\n",
		)
		(stage / TOOLKIT).mkdir(parents=True)
		_ = (stage / TOOLKIT / RECORD).write_text(record(template / TOOLKIT), encoding="utf-8", newline="\n")
		(stage / TEST_SUPPORT).mkdir(parents=True)
		_ = (stage / TEST_SUPPORT / RECORD).write_text(
			record(template / TEST_SUPPORT), encoding="utf-8", newline="\n"
		)
		_check_destination(target, files + generated)
		for component in (TOOLKIT, TEST_SUPPORT):
			if (target / component).exists() or (target / component).is_symlink():
				raise FileExistsError(
					f"Existing toolkit directory is not owned by setup: {target / component}"
				)
		createdFiles: list[Path] = []
		createdDirs: list[Path] = []

		def ensureDirectory(path: Path) -> None:
			if path.is_symlink():
				raise FileExistsError(f"Cannot use a symlink as a setup directory: {path}")
			if path.is_dir():
				return
			ensureDirectory(path.parent)
			path.mkdir()
			createdDirs.append(path)

		try:
			ensureDirectory(target)
			for relative in files + generated:
				destination = target / relative
				ensureDirectory(destination.parent)
				sourcePath = (stage if relative in generated else template) / relative
				if relative.as_posix() == ".github/PULL_REQUEST_TEMPLATE.md":
					sourcePath = template / ".github" / "PULL_REQUEST_TEMPLATE" / "ADDON_PR.md"
				with sourcePath.open("rb") as source, destination.open("xb") as output:
					createdFiles.append(destination)
					shutil.copyfileobj(source, output)
			ensureDirectory(target / "addon")
		except OSError:
			for path in reversed(createdFiles):
				try:
					path.unlink()
				except OSError as cleanupError:
					logger.warning("Could not remove incomplete setup file %s: %s", path, cleanupError)
			for path in reversed(createdDirs):
				try:
					path.rmdir()
				except OSError as cleanupError:
					logger.warning("Could not remove incomplete setup directory %s: %s", path, cleanupError)
			raise
	logger.info("Setup complete in %s.", target)
	warn_compatibility(values.get("addon_minimumNVDAVersion"))
	if missing:
		logger.warning("Complete these fields later in buildVars.py: %s", ", ".join(missing))
	logger.warning("Review pyproject.toml, license files and GitHub workflow settings before publishing.")
