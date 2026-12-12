"""Opt-in NVDA stand-ins for add-on unit tests, never imported by the toolkit."""

from contextlib import contextmanager
from collections.abc import Callable, Generator
from dataclasses import dataclass
import ast
from types import FrameType, ModuleType, SimpleNamespace
from unittest.mock import Mock, patch


class FakeConfiguration:
	"""Small configuration fake with explicit restart and profile switching."""

	def __init__(self) -> None:
		super().__init__()
		self.spec: dict[str, dict[str, str]] = {}
		self.pending: dict[str, tuple[dict[str, str], bool]] = {}
		self.base: dict[str, dict[str, bool | int | str]] = {}
		self.profiles: dict[str, dict[str, dict[str, bool | int | str]]] = {"default": {}}
		self.profile = "default"
		self.base_only: set[str] = set()

	def register(self, name: str, spec: dict[str, str], isBaseOnly: bool = False) -> None:
		self.pending[name] = (spec.copy(), isBaseOnly)

	def unregister(self, name: str) -> None:
		_ = self.pending.pop(name, None)

	def restart(self) -> None:
		self.spec = {name: spec.copy() for name, (spec, _) in self.pending.items()}
		self.base_only = {name for name, (_, base_only) in self.pending.items() if base_only}
		for name, (spec, base_only) in self.pending.items():
			target = self.base if base_only else self.profiles[self.profile]
			section = target.setdefault(name, {})
			for key, value in self._defaults(spec).items():
				_ = section.setdefault(key, value)

	@staticmethod
	def _defaults(spec: dict[str, str]) -> dict[str, bool | int | str]:
		result: dict[str, bool | int | str] = {}
		for key, value in spec.items():
			expression = ast.parse(value, mode="eval").body
			if not isinstance(expression, ast.Call):
				raise ValueError(f"FakeConfiguration requires a default in {value!r}")
			default = next(
				(keyword.value for keyword in expression.keywords if keyword.arg == "default"), None
			)
			if default is None:
				raise ValueError(f"FakeConfiguration requires a default in {value!r}")
			if isinstance(default, ast.Name) and default.id.lower() in ("true", "false"):
				parsed: object = default.id.lower() == "true"
			else:
				parsed = ast.literal_eval(default)
			if not isinstance(parsed, (bool, int, str)):
				raise ValueError(f"FakeConfiguration does not support the default in {value!r}")
			result[key] = parsed
		return result

	def switch_profile(self, name: str) -> None:
		self.profile = name
		_ = self.profiles.setdefault(name, {})

	def __getitem__(self, name: str) -> dict[str, bool | int | str]:
		spec = self.spec[name]
		target = self.base if name in self.base_only else self.profiles[self.profile]
		section = target.setdefault(name, {})
		for key, value in self._defaults(spec).items():
			_ = section.setdefault(key, value)
		return section


@dataclass
class FakeArguments:
	secure: bool = False


@dataclass
class FakeAddon:
	name: str
	version: str
	path: str


class FakeExtensionPoint:
	def __init__(self) -> None:
		super().__init__()
		self.handlers: list[Callable[..., object]] = []

	def register(self, handler: Callable[..., object]) -> None:
		self.handlers.append(handler)

	def unregister(self, handler: Callable[..., object]) -> None:
		self.handlers.remove(handler)


class FakeTimer:
	def __init__(self) -> None:
		super().__init__()
		self.stopped = False

	def Stop(self) -> None:
		self.stopped = True


class FakeApiVersion(ModuleType):
	CURRENT: tuple[int, int, int] = (2026, 3, 2)


class FakeConfigModule(ModuleType):
	def __init__(self, conf: FakeConfiguration) -> None:
		super().__init__("config")
		self.conf = conf
		self.configSections = SimpleNamespace(
			registerSection=conf.register, unregisterSection=conf.unregister
		)


class FakeLogHandler(ModuleType):
	def __init__(self, logger: Mock) -> None:
		super().__init__("logHandler")
		self.log = logger

	@staticmethod
	def getCodePath(frame: FrameType) -> str:
		return f"{frame.f_globals['__name__']}.{frame.f_code.co_name}"


class FakeGlobalVars(ModuleType):
	def __init__(self, args: FakeArguments) -> None:
		super().__init__("globalVars")
		self.appArgs = args


@dataclass
class FakeNVDA:
	config: FakeConfiguration
	log: Mock
	appArgs: FakeArguments
	apiVersion: FakeApiVersion


@contextmanager
def fake_nvda() -> Generator[FakeNVDA, None, None]:
	"""Temporarily provide fake NVDA modules and return their state."""
	conf = FakeConfiguration()
	configuration = FakeConfigModule(conf)
	logger = Mock()
	logger.INFO = 20
	logger.isEnabledFor.return_value = True
	log_handler = FakeLogHandler(logger)
	args = FakeArguments()
	global_vars = FakeGlobalVars(args)
	api_version = FakeApiVersion("addonAPIVersion")
	with patch.dict(
		"sys.modules",
		{
			"addonAPIVersion": api_version,
			"config": configuration,
			"logHandler": log_handler,
			"globalVars": global_vars,
		},
	):
		yield FakeNVDA(config=conf, log=logger, appArgs=args, apiVersion=api_version)
