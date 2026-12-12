"""Add-on metadata and bundled resources."""

from pathlib import Path
from typing import Protocol


class Addon(Protocol):
	@property
	def name(self) -> str: ...

	@property
	def version(self) -> str: ...

	@property
	def path(self) -> str: ...


class Metadata:
	def __init__(self, addon: Addon) -> None:
		super().__init__()
		self.name = addon.name
		self.version = addon.version
		self.root = Path(addon.path).resolve()

	def resource(self, relative_path: str | Path) -> Path:
		"""Return a bundled resource path, rejecting paths outside the add-on."""
		path = (self.root / relative_path).resolve()
		if not path.is_relative_to(self.root):
			raise ValueError("Resource path must be inside the add-on")
		if not path.exists():
			raise FileNotFoundError(path)
		return path
