"""Version selection and local state for add-on builds."""

import atexit
import os
import re
import tempfile
from pathlib import Path


_RELEASE_VERSION = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:-[0-9A-Za-z.-]+)?\Z")
_LOCAL_VERSION = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)\Z")
STATE_FILE = Path(".addon-version")
LOCK_FILE = Path(".addon-version.lock")


def validate_release_tag(version: str, tag: str) -> None:
	if tag.removeprefix("v") != version:
		raise ValueError(f"Release tag {tag!r} does not match configured add-on version {version!r}")


def _parts(version: str, pattern: re.Pattern[str], source: str) -> tuple[int, int, int]:
	match = pattern.fullmatch(version)
	if match is None:
		raise ValueError(
			f"{source} must be a major.minor.patch version"
			" (the configured release version may have a prerelease suffix)",
		)
	return tuple(int(part) for part in match.groups())


def next_local_version(release_version: str) -> str:
	release = _parts(release_version, _RELEASE_VERSION, "Configured add-on version")
	try:
		saved_version = STATE_FILE.read_text(encoding="utf-8").strip()
	except FileNotFoundError:
		saved = release
	else:
		saved = _parts(saved_version, _LOCAL_VERSION, str(STATE_FILE))
	major, minor, patch = max(release, saved)
	return f"{major}.{minor}.{patch + 1}"


def lock_build() -> None:
	try:
		fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
	except FileExistsError as error:
		raise RuntimeError(
			f"Another package build may be running ({LOCK_FILE} exists). "
			"Remove the lock only after confirming no build is running.",
		) from error
	os.close(fd)
	atexit.register(LOCK_FILE.unlink, missing_ok=True)


def save_local_version(version: str) -> None:
	temporary = None
	try:
		with tempfile.NamedTemporaryFile(
			mode="w",
			encoding="utf-8",
			dir=STATE_FILE.parent,
			prefix=f"{STATE_FILE.name}.",
			suffix=".tmp",
			delete=False,
		) as state:
			temporary = Path(state.name)
			state.write(f"{version}\n")
		temporary.replace(STATE_FILE)
		temporary = None
	finally:
		if temporary is not None:
			temporary.unlink(missing_ok=True)
