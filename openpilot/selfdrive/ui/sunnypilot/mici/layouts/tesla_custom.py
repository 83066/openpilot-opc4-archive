from openpilot.selfdrive.controls.lib.tesla_custom_config import (
  LEVEL_LABELS,
  get_coexist_enabled,
  get_tlssc_enabled,
  load_config,
  set_coexist_enabled,
  set_level,
  set_tlssc_enabled,
)
from openpilot.selfdrive.ui.mici.widgets.button import BigMultiToggle, BigToggle
from openpilot.system.ui.widgets.scroller import NavScroller


class TeslaCustomLayoutMici(NavScroller):
  """特斯拉专属定制设置（中文界面 + 3 档实时热生效）。"""

  def __init__(self):
    super().__init__()

    self._tlssc_toggle = BigToggle(
      "红绿灯辅助",
      initial_state=get_tlssc_enabled(),
      toggle_callback=self._on_tlssc_toggle,
      description="读取特斯拉 0x25D 红绿灯与停止线距离，红灯提前柔滑停线、绿灯自动起步，高速自动拦截。\n修改后 1 秒内生效。",
    )
    self._launch_toggle = BigMultiToggle(
      "红绿灯起步",
      LEVEL_LABELS,
      select_callback=lambda val: self._on_level_select("launch_level", val),
      description="绿灯起步与点油门确认起步的加速度：\n柔和：0.35→1.00 m/s²\n标准：0.50→1.35 m/s²\n积极：0.65→1.65 m/s²",
    )
    self._brake_toggle = BigMultiToggle(
      "红绿灯刹停",
      LEVEL_LABELS,
      select_callback=lambda val: self._on_level_select("brake_level", val),
      description="红灯预判距离与最大舒适减速度：\n柔和：150m / -2.0 m/s²\n标准：135m / -2.4 m/s²\n积极：110m / -2.8 m/s²",
    )
    self._follow_toggle = BigMultiToggle(
      "低速跟车",
      LEVEL_LABELS,
      select_callback=lambda val: self._on_level_select("follow_level", val),
      description="市区低速跟车防加塞起效速度：\n柔和：18~29 km/h（原厂）\n标准：9~20 km/h（平衡）\n积极：5~16 km/h（最紧凑）",
    )
    self._coast_toggle = BigMultiToggle(
      "松油门滑行",
      LEVEL_LABELS,
      select_callback=lambda val: self._on_level_select("coast_level", val),
      description="OP 下踩油门超速后松脚的滑行回速力度：\n柔和：-0.12 m/s²（超长滑行）\n标准：-0.20 m/s²（仿原厂EAP）\n积极：-0.35 m/s²（回速较快）",
    )
    self._coexist_toggle = BigToggle(
      "OP/EAP共存",
      initial_state=get_coexist_enabled(),
      toggle_callback=self._on_coexist_toggle,
      description="单拉进 OP，双拉切原厂 EAP，自动泊车与召唤自动放行。\n修改此开关后需重启设备生效。",
    )

    self._scroller.add_widgets([
      self._tlssc_toggle,
      self._launch_toggle,
      self._brake_toggle,
      self._follow_toggle,
      self._coast_toggle,
      self._coexist_toggle,
    ])
    self._refresh()

  def show_event(self):
    super().show_event()
    self._refresh()

  def _refresh(self):
    cfg = load_config()
    self._tlssc_toggle.set_checked(get_tlssc_enabled())
    self._launch_toggle.set_value(LEVEL_LABELS[cfg["launch_level"]])
    self._brake_toggle.set_value(LEVEL_LABELS[cfg["brake_level"]])
    self._follow_toggle.set_value(LEVEL_LABELS[cfg["follow_level"]])
    self._coast_toggle.set_value(LEVEL_LABELS[cfg["coast_level"]])
    self._coexist_toggle.set_checked(get_coexist_enabled())

  def _on_tlssc_toggle(self, checked: bool):
    set_tlssc_enabled(checked)

  def _on_coexist_toggle(self, checked: bool):
    set_coexist_enabled(checked)

  def _on_level_select(self, key: str, label: str):
    if label in LEVEL_LABELS:
      set_level(key, LEVEL_LABELS.index(label))
