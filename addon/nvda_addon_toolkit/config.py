"""NVDA configuration with per-add-on diagnostics and consent."""

import hashlib
from collections.abc import MutableMapping
from importlib import import_module
from typing import cast

from ._nvda import ConfigModule

config = cast(ConfigModule, import_module("config"))


class SectionUnavailable(RuntimeError):
	"""A newly registered section requires an NVDA restart."""


class Configuration:
	def __init__(self, addon_name: str) -> None:
		super().__init__()
		identity = hashlib.sha256(addon_name.encode("utf-8")).hexdigest()[:20]
		self.diagnostics_section = f"addonToolkit_{identity}_diagnostics"
		self.consent_section = f"addonToolkit_{identity}_consent"
		self.settings_section = f"addonToolkit_{identity}_settings"
		self._registered: set[str] = set()
		self.register(self.diagnostics_section, {"enabled": "boolean(default=True)"})
		self.register(self.consent_section, {"contentLogging": "boolean(default=False)"}, base_only=True)

	def register(self, name: str, spec: dict[str, object], *, base_only: bool = False) -> None:
		"""Persist a section; new or changed specs are usable after NVDA restarts."""
		config.configSections.registerSection(name, spec, isBaseOnly=base_only)
		self._registered.add(name)

	def available(self, name: str) -> bool:
		return name in config.conf.spec

	def register_settings(self, spec: dict[str, object]) -> None:
		"""Register add-on settings which follow the active NVDA profile."""
		self.register(self.settings_section, spec)

	def unregister(self) -> None:
		"""Remove persistent section registrations when the add-on is uninstalled."""
		for name in (self.diagnostics_section, self.consent_section, self.settings_section):
			if name in self._registered or self.available(name):
				config.configSections.unregisterSection(name)
				self._registered.discard(name)

	@property
	def settings(self) -> MutableMapping[str, object]:
		return self.section(self.settings_section)

	def section(self, name: str) -> MutableMapping[str, object]:
		if not self.available(name):
			raise SectionUnavailable(f"NVDA must restart before configuration section {name} is available")
		return config.conf[name]

	@property
	def diagnostics_enabled(self) -> bool:
		if not self.available(self.diagnostics_section):
			return True
		value = self.section(self.diagnostics_section)["enabled"]
		if not isinstance(value, bool):
			raise ValueError("Invalid diagnostics setting")
		return value

	@property
	def content_enabled(self) -> bool:
		if not self.available(self.consent_section):
			return False
		value = self.section(self.consent_section)["contentLogging"]
		if not isinstance(value, bool):
			raise ValueError("Invalid content logging setting")
		return value
