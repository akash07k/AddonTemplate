"""Accessible NVDA settings controls and the diagnostics settings component."""

from collections.abc import Callable
from importlib import import_module
from typing import Protocol, TypeVar, cast

from . import Toolkit
from ._nvda import GlobalVars


class CheckBox(Protocol):
	def SetValue(self, value: bool) -> None: ...
	def GetValue(self) -> bool: ...
	def Enable(self, value: bool) -> object: ...
	def IsEnabled(self) -> bool: ...


class TextControl(Protocol):
	def GetValue(self) -> str: ...
	def SetValue(self, value: str) -> None: ...


class IntegerControl(Protocol):
	def GetValue(self) -> int: ...
	def SetValue(self, value: int) -> None: ...


class ChoiceControl(Protocol):
	def GetSelection(self) -> int: ...
	def SetSelection(self, selection: int) -> None: ...


class WxControls(Protocol):
	CheckBox: Callable[..., CheckBox]
	StaticText: Callable[..., object]
	TextCtrl: Callable[..., TextControl]
	SpinCtrl: Callable[..., IntegerControl]
	Choice: Callable[..., ChoiceControl]
	Slider: Callable[..., IntegerControl]


Control = TypeVar("Control")


class SizerHelper(Protocol):
	def addItem(self, item: Control) -> Control: ...
	def addLabeledControl(
		self, labelText: str, wxCtrlClass: Callable[..., Control], **kwargs: object
	) -> Control: ...


wx = cast(WxControls, import_module("wx"))
globalVars = cast(GlobalVars, import_module("globalVars"))


def _add_item(helper: SizerHelper, item: object) -> None:
	_ = helper.addItem(item)


def _enable(control: CheckBox, enabled: bool) -> None:
	_ = control.Enable(enabled)


def checkbox(parent: object, helper: SizerHelper, label: str, value: bool) -> CheckBox:
	control = helper.addItem(wx.CheckBox(parent, label=label))
	control.SetValue(value)
	return control


def text(helper: SizerHelper, label: str, value: str) -> TextControl:
	return helper.addLabeledControl(label, wx.TextCtrl, value=value)


def integer(helper: SizerHelper, label: str, value: int, minimum: int, maximum: int) -> IntegerControl:
	return helper.addLabeledControl(label, wx.SpinCtrl, initial=value, min=minimum, max=maximum)


def choice(helper: SizerHelper, label: str, choices: list[str], selection: int) -> ChoiceControl:
	control = helper.addLabeledControl(label, wx.Choice, choices=choices)
	control.SetSelection(selection)
	return control


def slider(helper: SizerHelper, label: str, value: int, minimum: int, maximum: int) -> IntegerControl:
	return helper.addLabeledControl(label, wx.Slider, value=value, minValue=minimum, maxValue=maximum)


class DiagnosticsSettings:
	"""Embed controls in an author's SettingsPanel; call save from onSave."""

	def __init__(
		self, parent: object, helper: SizerHelper, toolkit: Toolkit, translate: Callable[[str], str]
	) -> None:
		super().__init__()
		self._config = toolkit.config
		debug = toolkit.log.debug_build
		_ = translate
		_add_item(
			helper,
			wx.StaticText(
				parent,
				label=_("Build mode: debug") if debug else _("Build mode: release"),
			),
		)
		self.diagnostics = checkbox(
			parent,
			helper,
			_("Enable add-on diagnostics"),
			self._config.diagnostics_enabled,
		)
		self.content = checkbox(
			parent,
			helper,
			_("Allow logging potentially sensitive UI content"),
			self._config.content_enabled,
		)
		_add_item(
			helper,
			wx.StaticText(
				parent,
				label=_("Content logs can contain personal information. Never log passwords."),
			),
		)
		diagnostics_ready = self._config.available(self._config.diagnostics_section)
		consent_ready = self._config.available(self._config.consent_section)
		writable = not globalVars.appArgs.secure
		_enable(self.diagnostics, debug and diagnostics_ready and writable)
		_enable(self.content, debug and consent_ready and writable)
		if not diagnostics_ready or not consent_ready:
			_add_item(helper, wx.StaticText(parent, label=_("Restart NVDA to change these settings.")))

	def save(self) -> None:
		if self.diagnostics.IsEnabled():
			self._config.section(self._config.diagnostics_section)["enabled"] = self.diagnostics.GetValue()
		if self.content.IsEnabled():
			self._config.section(self._config.consent_section)["contentLogging"] = self.content.GetValue()
