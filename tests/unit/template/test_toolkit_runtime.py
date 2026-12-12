"""Exercise the toolkit against explicit, isolated NVDA stand-ins."""

import importlib
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TypeVar, override
from unittest.mock import Mock, patch

from addon_toolkit_testing import (
	FakeAddon,
	FakeApiVersion,
	FakeArguments,
	FakeConfiguration,
	FakeExtensionPoint,
	FakeNVDA,
	FakeTimer,
	fake_nvda,
)

ROOT = Path(__file__).parents[3]


class TestToolkitRuntime(unittest.TestCase):
	def __init__(self, methodName: str = "runTest") -> None:
		super().__init__(methodName)
		self.root = Path()
		self.nvda = fake_nvda()
		self.fake = FakeNVDA(FakeConfiguration(), Mock(), FakeArguments(), FakeApiVersion("addonAPIVersion"))

	@override
	def setUp(self) -> None:
		temp = tempfile.TemporaryDirectory()
		self.addCleanup(temp.cleanup)
		self.root = Path(temp.name)
		self.nvda = fake_nvda()
		self.fake = self.nvda.__enter__()
		self.addCleanup(self.nvda.__exit__, None, None, None)

	def load(self, name: str, mode: str = "debug"):
		package = self.root / name
		_ = shutil.copytree(ROOT / "addon" / "nvda_addon_toolkit", package)
		_ = (package / "_build_mode.txt").write_text(mode, encoding="ascii")
		spec = importlib.util.spec_from_file_location(
			name,
			package / "__init__.py",
			submodule_search_locations=[str(package)],
		)
		assert spec is not None and spec.loader is not None
		module = importlib.util.module_from_spec(spec)
		sys.modules[name] = module
		self.addCleanup(self.removeModules, name)
		spec.loader.exec_module(module)
		return module

	@staticmethod
	def removeModules(name: str) -> None:
		for key in list(sys.modules):
			if key == name or key.startswith(name + "."):
				del sys.modules[key]

	def test_diagnostic_gates_and_per_addon_consent(self) -> None:
		module = self.load("toolkit_one")
		addon = SimpleNamespace(name="one", version="1.2.3", path=str(self.root))
		toolkit = module.Toolkit(addon)
		supplier = Mock(return_value="private")
		toolkit.log.debug("hello")
		self.assertIn("[one v1.2.3] DEBUG: hello", self.fake.log.info.call_args.args[0])
		self.assertIn("test_diagnostic_gates", self.fake.log.info.call_args.kwargs["codepath"])
		toolkit.log.content(supplier)
		supplier.assert_not_called()
		self.assertFalse(toolkit.config.available(toolkit.config.diagnostics_section))
		self.fake.config.restart()
		toolkit.config.section(toolkit.config.consent_section)["contentLogging"] = True
		toolkit.log.content(supplier)
		supplier.assert_called_once()
		self.fake.config.switch_profile("another")
		self.assertTrue(toolkit.config.content_enabled)
		toolkit.config.section(toolkit.config.diagnostics_section)["enabled"] = False
		toolkit.log.content(supplier)
		supplier.assert_called_once()
		other = module.Toolkit(SimpleNamespace(name="two", version="1", path=str(self.root)))
		self.fake.config.restart()
		self.assertFalse(other.config.content_enabled)
		other.config.unregister()
		self.assertNotIn(other.config.consent_section, self.fake.config.pending)
		self.fake.appArgs.secure = True
		toolkit.log.debug(supplier)
		supplier.assert_called_once()

	def test_release_and_logging_off_are_lazy(self) -> None:
		module = self.load("toolkit_release", "release")
		toolkit = module.Toolkit(SimpleNamespace(name="test", version="1", path=str(self.root)))
		supplier = Mock(return_value="not logged")
		toolkit.log.debug(supplier)
		supplier.assert_not_called()
		toolkit.log.debug_build = True
		self.fake.log.isEnabledFor.return_value = False
		toolkit.log.debug(supplier)
		toolkit.log.content(supplier)
		supplier.assert_not_called()

	def test_registration_survives_uninstall_task_during_update(self) -> None:
		module = self.load("toolkit_update")
		addon = FakeAddon("test", "1", str(self.root))
		old = module.Toolkit(addon)
		old.config.register_settings({"greeting": "string(default='Hello')"})
		self.fake.config.restart()
		old.config.settings["greeting"] = "Customized"
		old.config.section(old.config.diagnostics_section)["enabled"] = False
		old.config.section(old.config.consent_section)["contentLogging"] = True

		old.config.unregister()
		new = module.Toolkit(addon)
		new.config.register_settings({"greeting": "string(default='Hello')"})
		self.fake.config.restart()
		self.assertEqual(new.config.settings["greeting"], "Customized")
		self.assertFalse(new.config.diagnostics_enabled)
		self.assertTrue(new.config.content_enabled)
		self.fake.config.restart()
		self.assertEqual(new.config.settings["greeting"], "Customized")
		self.assertFalse(new.config.diagnostics_enabled)
		self.assertTrue(new.config.content_enabled)

	def test_changed_settings_spec_is_available_after_restart(self) -> None:
		module = self.load("toolkit_settings_update")
		addon = FakeAddon("test", "1", str(self.root))
		old = module.Toolkit(addon)
		old.config.register_settings({"greeting": "string(default='Hello')"})
		self.fake.config.restart()
		old.config.settings["greeting"] = "Customized"
		self.fake.config.switch_profile("another")
		old.config.settings["greeting"] = "Another profile"
		self.fake.config.switch_profile("default")
		new = module.Toolkit(addon)
		new.config.register_settings({"greeting": "string(default='Hello')", "count": "integer(default=1)"})
		with self.assertRaises(KeyError):
			_ = new.config.settings["count"]
		self.fake.config.restart()
		self.assertEqual(new.config.settings["greeting"], "Customized")
		self.assertEqual(new.config.settings["count"], 1)
		self.fake.config.switch_profile("another")
		self.assertEqual(new.config.settings["greeting"], "Another profile")
		self.assertEqual(new.config.settings["count"], 1)

	def test_fake_restart_removes_unregistered_sections(self) -> None:
		config = self.fake.config
		config.register("example", {"enabled": "boolean(default=True)"}, isBaseOnly=True)
		config.restart()
		config.unregister("example")
		self.assertIn("example", config.spec)
		config.restart()
		self.assertNotIn("example", config.spec)
		self.assertNotIn("example", config.base_only)
		with self.assertRaises(KeyError):
			_ = config["example"]

	def test_timing_exception_and_resources(self) -> None:
		module = self.load("toolkit_timing")
		toolkit = module.Toolkit(SimpleNamespace(name="test", version="1", path=str(self.root)))
		resource = self.root / "resource.txt"
		_ = resource.write_text("ok", encoding="utf-8")
		self.assertEqual(toolkit.metadata.resource("resource.txt"), resource.resolve())
		with self.assertRaises(ValueError):
			toolkit.metadata.resource("../outside")
		with patch("toolkit_timing.logging.time.perf_counter", side_effect=[1.0, 1.012]):
			with toolkit.log.timing("load"):
				pass
		self.assertEqual(self.fake.log.info.call_args.args[1], "load")
		self.assertAlmostEqual(self.fake.log.info.call_args.args[2], 12.0)
		try:
			raise ValueError("problem")
		except ValueError:
			toolkit.log.exception("failed")
		self.fake.log.exception.assert_called_once()

	def test_lifecycle_runs_all_cleanup_once(self) -> None:
		module = self.load("toolkit_lifecycle")
		lifecycle = module.Lifecycle()
		cleanup = Mock()
		lifecycle.add(cleanup)
		lifecycle.add(Mock(side_effect=ValueError("cleanup failed")))
		with self.assertRaises(ExceptionGroup):
			lifecycle.close()
		cleanup.assert_called_once()
		lifecycle.close()
		cleanup.assert_called_once()

	def test_lifecycle_unregisters_events_and_stops_timers(self) -> None:
		module = self.load("toolkit_events")
		toolkit = module.Toolkit(FakeAddon("test", "1", str(self.root)))
		event = FakeExtensionPoint()
		timer = FakeTimer()
		handler = Mock()
		_ = toolkit.lifecycle.register(event, handler)
		_ = toolkit.lifecycle.timer(timer)
		self.assertIn(handler, event.handlers)
		toolkit.lifecycle.close()
		self.assertNotIn(handler, event.handlers)
		self.assertTrue(timer.stopped)

	def test_independently_loaded_copies(self) -> None:
		first = self.load("first_copy")
		second = self.load("second_copy")
		self.assertIsNot(first.Configuration, second.Configuration)

	def test_unsupported_nvda_is_reported(self) -> None:
		self.fake.apiVersion.CURRENT = (2026, 3, 1)
		with self.assertRaisesRegex(RuntimeError, "requires NVDA 2026.3.2"):
			_ = self.load("toolkit_old_nvda")

	def test_diagnostics_ui_saves_only_available_sections(self) -> None:
		class Control:
			def __init__(self, _parent: object, label: str = "") -> None:
				super().__init__()
				self.label = label
				self.value = False
				self.enabled = True

			def SetValue(self, value: bool) -> None:
				self.value = value

			def GetValue(self) -> bool:
				return self.value

			def Enable(self, value: bool) -> None:
				self.enabled = value

			def IsEnabled(self) -> bool:
				return self.enabled

		class FakeWx(ModuleType):
			CheckBox = Control
			StaticText = Control

		Item = TypeVar("Item")

		class Helper:
			def addItem(self, item: Item) -> Item:
				return item

		def translate(text: str) -> str:
			return text

		wx = FakeWx("wx")
		helper = Helper()
		module = self.load("toolkit_ui")
		toolkit = module.Toolkit(SimpleNamespace(name="test", version="1", path=str(self.root)))
		with patch.dict(sys.modules, {"wx": wx}):
			ui = importlib.import_module("toolkit_ui.ui")
			DiagnosticsSettings = getattr(ui, "DiagnosticsSettings")

			initial = DiagnosticsSettings(None, helper, toolkit, translate)
			self.assertTrue(initial.diagnostics.value)
			self.assertFalse(initial.diagnostics.enabled)
			initial.save()
			self.fake.config.restart()
			settings = DiagnosticsSettings(None, helper, toolkit, translate)
			self.assertTrue(settings.diagnostics.enabled)
			self.assertFalse(settings.content.value)
			settings.diagnostics.SetValue(False)
			settings.content.SetValue(True)
			settings.save()
			self.assertFalse(toolkit.config.diagnostics_enabled)
			self.assertTrue(toolkit.config.content_enabled)
