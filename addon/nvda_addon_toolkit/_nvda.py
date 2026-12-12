"""Typed boundaries for the NVDA APIs used by the toolkit."""

from collections.abc import Mapping, MutableMapping
from types import FrameType
from typing import Protocol


class ApiVersion(Protocol):
	CURRENT: tuple[int, int, int]


class Arguments(Protocol):
	secure: bool


class GlobalVars(Protocol):
	appArgs: Arguments


class ConfigManager(Protocol):
	spec: Mapping[str, object]

	def __getitem__(self, key: str) -> MutableMapping[str, object]: ...


class ConfigSections(Protocol):
	def registerSection(self, name: str, spec: dict[str, object], isBaseOnly: bool = False) -> None: ...
	def unregisterSection(self, name: str) -> None: ...


class ConfigModule(Protocol):
	conf: ConfigManager
	configSections: ConfigSections


class Logger(Protocol):
	INFO: int

	def info(self, message: str, *args: object, **kwargs: object) -> None: ...
	def warning(self, message: str, *args: object, **kwargs: object) -> None: ...
	def error(self, message: str, *args: object, **kwargs: object) -> None: ...
	def exception(self, message: str, **kwargs: object) -> None: ...
	def isEnabledFor(self, level: int) -> bool: ...


class LogHandler(Protocol):
	log: Logger

	def getCodePath(self, frame: FrameType) -> str: ...
