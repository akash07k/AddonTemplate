"""Utilities bundled independently with each NVDA add-on."""

from importlib import import_module
from typing import cast

from ._nvda import ApiVersion
from .config import Configuration
from .lifecycle import Lifecycle
from .logging import AddonLogger
from .metadata import Addon, Metadata

api_version = cast(ApiVersion, import_module("addonAPIVersion"))
if api_version.CURRENT < (2026, 3, 2):
	raise RuntimeError("NVDA Add-on Toolkit requires NVDA 2026.3.2 or later")

__version__ = "0.1.0"


class Toolkit:
	"""Create add-on-scoped utilities from an NVDA Addon instance."""

	def __init__(self, addon: Addon) -> None:
		super().__init__()
		self.metadata = Metadata(addon)
		self.config = Configuration(self.metadata.name)
		self.log = AddonLogger(self.metadata, self.config)
		self.lifecycle = Lifecycle()
