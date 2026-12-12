"""Install and update the toolkit without overwriting add-on-owned files."""

import hashlib
import json
import logging
import re
import shutil
import tempfile
from pathlib import Path
from typing import cast

logger = logging.getLogger("syncAddon")
TOOLKIT = Path("addon") / "nvda_addon_toolkit"
TEST_SUPPORT = Path("addon_toolkit_testing")
RECORD = ".toolkit-managed.json"


def warn_compatibility(minimum: object) -> None:
	if minimum is None or minimum == "":
		logger.warning(
			"The bundled toolkit requires NVDA 2026.3.2 or later; set the add-on minimum accordingly."
		)
		return
	if not isinstance(minimum, str) or not re.fullmatch(r"\d{4}\.\d+(?:\.\d+)?", minimum):
		logger.warning(
			"Cannot verify NVDA minimum %r; the bundled toolkit requires 2026.3.2 or later.", minimum
		)
		return
	parts = tuple(int(part) for part in (minimum + ".0").split(".")[:3])
	if parts < (2026, 3, 2):
		logger.warning(
			"The declared NVDA minimum %s is below the toolkit minimum 2026.3.2; review compatibility.",
			minimum,
		)


def hashes(directory: Path, *, ignore_cache: bool = False) -> dict[str, str]:
	result: dict[str, str] = {}
	for path in sorted(directory.rglob("*")):
		if path.is_symlink():
			raise ValueError(f"Toolkit contains a symlink: {path}")
		if ignore_cache and ("__pycache__" in path.relative_to(directory).parts or path.suffix == ".pyc"):
			continue
		if path.is_file() and path != directory / RECORD:
			result[path.relative_to(directory).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
	return result


def record(directory: Path) -> str:
	return json.dumps({"files": hashes(directory, ignore_cache=True)}, indent=2, sort_keys=True) + "\n"


def synchronize(template: Path, target: Path, *, dry_run: bool = False, component: Path = TOOLKIT) -> None:
	source = template / component
	destination = target / component
	if not source.is_dir():
		logger.warning("Template has no toolkit; skipping toolkit installation.")
		return
	_ = hashes(source, ignore_cache=True)
	if destination.is_symlink() or destination.parent.is_symlink():
		raise ValueError(f"Cannot install toolkit through a symlink: {destination}")
	if destination.exists():
		if (
			not destination.is_dir()
			or (destination / RECORD).is_symlink()
			or not (destination / RECORD).is_file()
		):
			raise ValueError(f"Toolkit directory is not managed; preserving {destination}")
		try:
			previous = json.loads((destination / RECORD).read_text(encoding="utf-8"))
		except (OSError, ValueError) as error:
			raise ValueError(f"Invalid toolkit ownership record: {destination / RECORD}") from error
		if not isinstance(previous, dict) or cast(dict[str, object], previous).get("files") != hashes(
			destination, ignore_cache=True
		):
			raise ValueError(f"Toolkit files have changed; preserving {destination}")
	if dry_run:
		logger.info("Would install or update toolkit at %s", destination)
		return
	destination.parent.mkdir(parents=True, exist_ok=True)
	temp = Path(tempfile.mkdtemp(prefix=".toolkit-update-", dir=destination.parent))
	stage = temp / "new"
	backup = temp / "old"
	retain_backup = False
	try:
		_ = shutil.copytree(source, stage, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", RECORD))
		if destination.exists():
			for path in destination.rglob("*"):
				relative = path.relative_to(destination)
				if path.is_file() and ("__pycache__" in relative.parts or path.suffix == ".pyc"):
					(stage / relative).parent.mkdir(parents=True, exist_ok=True)
					_ = shutil.copy2(path, stage / relative)
		_ = (stage / RECORD).write_text(record(stage), encoding="utf-8", newline="\n")
		if destination.exists():
			_ = destination.rename(backup)
		try:
			_ = stage.rename(destination)
		except OSError as error:
			if backup.exists():
				try:
					_ = backup.rename(destination)
				except OSError as restore_error:
					retain_backup = True
					raise RuntimeError(
						f"Toolkit replacement failed ({error}); restore the preserved backup from {backup}"
					) from restore_error
			raise
	finally:
		if not retain_backup:
			shutil.rmtree(temp)
	logger.info("Installed toolkit at %s", destination)
