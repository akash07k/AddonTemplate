import zipfile
from collections.abc import Iterable
from pathlib import Path


def matchesNoPatterns(path: Path, patterns: Iterable[str]) -> bool:
	"""Checks if the path, the first argument, does not match any of the patterns passed as the second argument."""
	return not any((path.match(pattern) for pattern in patterns))


def createAddonBundleFromPath(
	path: str | Path, dest: str, excludePatterns: Iterable[str], buildMode="release"
):
	"""Creates a bundle from a directory that contains an addon manifest file."""
	if isinstance(path, str):
		path = Path(path)
	basedir = path.absolute()
	if buildMode not in ("debug", "release"):
		raise ValueError(f"Invalid add-on build mode: {buildMode}")
	modePath = Path("nvda_addon_toolkit") / "_build_mode.txt"
	toolkitIncluded = False
	with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
		for p in basedir.rglob("*"):
			if p.is_dir():
				continue
			pathInBundle = p.relative_to(basedir)
			if pathInBundle.parts[0] == "nvda_addon_toolkit" and (
				"__pycache__" in pathInBundle.parts
				or pathInBundle.suffix == ".pyc"
				or pathInBundle.name == ".toolkit-managed.json"
			):
				continue
			if pathInBundle == modePath:
				continue
			if matchesNoPatterns(pathInBundle, excludePatterns):
				z.write(p, pathInBundle)
				if pathInBundle == Path("nvda_addon_toolkit") / "__init__.py":
					toolkitIncluded = True
		if toolkitIncluded:
			z.writestr(modePath.as_posix(), buildMode + "\n")
	return dest
