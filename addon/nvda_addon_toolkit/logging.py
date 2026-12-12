"""Add-on-scoped logging through NVDA's existing logger."""

import inspect
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from types import FrameType
from typing import ContextManager, cast

from ._nvda import GlobalVars, LogHandler
from .config import Configuration
from .metadata import Metadata

globalVars = cast(GlobalVars, import_module("globalVars"))
logHandler = cast(LogHandler, import_module("logHandler"))
Message = str | Callable[[], str]


def _caller() -> FrameType:
	frame = inspect.currentframe()
	if frame is None or frame.f_back is None or frame.f_back.f_back is None:
		raise RuntimeError("Cannot determine the add-on logging caller")
	return frame.f_back.f_back


def _debug_build() -> bool:
	path = Path(__file__).with_name("_build_mode.txt")
	try:
		mode = path.read_text(encoding="ascii").strip()
	except FileNotFoundError:
		logHandler.log.warning("NVDA Add-on Toolkit build mode is missing; diagnostics are disabled")
		return False
	if mode not in ("debug", "release"):
		logHandler.log.warning("NVDA Add-on Toolkit build mode is invalid; diagnostics are disabled")
		return False
	return mode == "debug"


class AddonLogger:
	def __init__(self, metadata: Metadata, configuration: Configuration) -> None:
		super().__init__()
		self._prefix = f"[{metadata.name} v{metadata.version}]"
		self._config = configuration
		self.debug_build = _debug_build()

	def _emit(
		self,
		method: Callable[..., object],
		message: Message,
		args: tuple[object, ...],
		frame: FrameType,
		*,
		diagnostic: bool = False,
	) -> None:
		prefix = f"{self._prefix} DEBUG: " if diagnostic else f"{self._prefix} "
		if callable(message):
			message = message()
		_ = method(prefix + message, *args, codepath=logHandler.getCodePath(frame))

	def info(self, message: Message, *args: object) -> None:
		self._emit(logHandler.log.info, message, args, _caller())

	def warning(self, message: Message, *args: object) -> None:
		self._emit(logHandler.log.warning, message, args, _caller())

	def error(self, message: Message, *args: object) -> None:
		self._emit(logHandler.log.error, message, args, _caller())

	def exception(self, message: str) -> None:
		self._emit(logHandler.log.exception, message, (), _caller())

	def _enabled(self) -> bool:
		return (
			self.debug_build
			and not globalVars.appArgs.secure
			and self._config.diagnostics_enabled
			and logHandler.log.isEnabledFor(logHandler.log.INFO)
		)

	def debug(self, message: Message, *args: object) -> None:
		if self._enabled():
			self._emit(logHandler.log.info, message, args, _caller(), diagnostic=True)

	def content(self, supplier: Callable[[], str]) -> None:
		"""Log explicitly supplied sensitive content only with separate user consent."""
		if self._enabled() and self._config.content_enabled:
			self._emit(logHandler.log.info, supplier, (), _caller(), diagnostic=True)

	def timing(self, label: str) -> ContextManager[None]:
		frame = _caller()

		@contextmanager
		def measure() -> Generator[None, None, None]:
			enabled = self._enabled()
			start = time.perf_counter() if enabled else 0
			try:
				yield
			finally:
				if enabled and self._enabled():
					self._emit(
						logHandler.log.info,
						"%s took %.1f ms",
						(label, (time.perf_counter() - start) * 1000),
						frame,
						diagnostic=True,
					)

		return measure()
