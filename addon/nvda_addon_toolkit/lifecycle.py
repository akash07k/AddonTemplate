"""Explicit cleanup for add-on registrations and other resources."""

from collections.abc import Callable
from typing import Protocol, TypeVar

Handler = TypeVar("Handler")
ContravariantHandler = TypeVar("ContravariantHandler", contravariant=True)
TimerType = TypeVar("TimerType", bound="Timer")


class ExtensionPoint(Protocol[ContravariantHandler]):
	def register(self, handler: ContravariantHandler) -> object: ...
	def unregister(self, handler: ContravariantHandler) -> object: ...


class Timer(Protocol):
	def Stop(self) -> object: ...


class Lifecycle:
	def __init__(self) -> None:
		super().__init__()
		self._callbacks: list[Callable[[], object]] = []
		self._closed = False

	def add(self, callback: Callable[[], object]) -> Callable[[], object]:
		if self._closed:
			raise RuntimeError("Lifecycle is already closed")
		self._callbacks.append(callback)
		return callback

	def register(self, extension_point: ExtensionPoint[Handler], handler: Handler) -> Handler:
		_ = extension_point.register(handler)
		_ = self.add(lambda: extension_point.unregister(handler))
		return handler

	def timer(self, timer: TimerType) -> TimerType:
		_ = self.add(timer.Stop)
		return timer

	def close(self) -> None:
		if self._closed:
			return
		self._closed = True
		errors: list[Exception] = []
		while self._callbacks:
			try:
				_ = self._callbacks.pop()()
			except Exception as error:
				errors.append(error)
		if errors:
			raise ExceptionGroup("Add-on cleanup failed", errors)
