# from OBSActionBase import OBSActionBase
import threading
from OBSActionBase import OBSActionBase
from src.backend.DeckManagement.DeckController import DeckController
from src.backend.PageManagement.Page import Page
from src.backend.PluginManager.PluginBase import PluginBase
from src.backend.DeckManagement.InputIdentifier import Input, InputEvent

import os

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw

def format_duration(ms) -> str:
    try:
        seconds = int(ms) // 1000
    except (TypeError, ValueError):
        seconds = 0
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


class ToggleRecord(OBSActionBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_state = -1
        self._paused_label = None  # time shown while paused (frozen)
        self._blink_on = True

    def on_ready(self):
        self.current_state = -1
        # Connect to obs if not connected
        if self.backend is not None:
            if not self.plugin_base.get_connected():            # self.plugin_base.obs.connect_to(host="localhost", port=4444, timeout=3, legacy=False)
                self.reconnect_obs()

        # Show current rec status
        threading.Thread(target=self.show_current_rec_status, daemon=True, name="show_current_rec_status").start()

    def show_current_rec_status(self, new_paused = False):
        if self.backend is None or not self.backend.get_connected():
            self.hide_error()
            self.show_for_state(0)
            return
        status = self.backend.get_record_status()
        if status is None:
            self.hide_error()
            self.show_for_state(0)
            return
        self.hide_error()
        if status["paused"]:
            self.show_for_state(2, status)
        elif status["active"]:
            self.show_for_state(1, status)
        else:
            self.show_for_state(0)

    def show_for_state(self, state: int, status: dict = None):
        """
        0: Not Recording
        1: Recording
        2: Paused
        3: Stopping in progress
        """
        if state in [1, 2]:
            self.show_rec_time(state, status)

        if state == self.current_state:
            return
        
        self.current_state = state
        image = "record_inactive.png"
        if state == 0:
            if getattr(self, "_timer_shown", False):
                self.set_timer_label(None)
                self._timer_shown = False
            self._paused_label = None
            image = "record_inactive.png"
        elif state == 1:
            image = "record_active.png"
        elif state == 2:
            image = "record_resume.png"

        self.set_media(media_path=os.path.join(self.plugin_base.PATH, "assets", image))

    def event_callback(self, event: InputEvent, data: dict = None):
        settings = self.get_settings()
        if not settings.get("pause_on_short_press", True):
            # Old behavior: every press starts or stops the recording
            if event == Input.Key.Events.DOWN or event == Input.Dial.Events.DOWN:
                self.toggle_record()
            return

        short = event == Input.Key.Events.SHORT_UP or event == Input.Dial.Events.SHORT_UP
        long = event == Input.Key.Events.HOLD_START or event == Input.Dial.Events.HOLD_START
        if settings.get("swap_press", False):
            short, long = long, short
        if long:
            self.toggle_record()
        elif short:
            self.toggle_pause()

    def on_key_down(self):
        self.toggle_record()

    def toggle_record(self):
        if self.backend is None or not self.backend.get_connected():
            self.show_error(duration=1)
            return
        self.backend.toggle_record()
        self.on_tick()

    def toggle_pause(self):
        if self.backend is None or not self.backend.get_connected():
            self.show_error(duration=1)
            return
        status = self.backend.get_record_status()
        if status is None or not status["active"]:
            # Nothing to pause: the recording starts and stops with the other press
            self.show_error(duration=1)
            return
        self.backend.toggle_record_pause()
        self.on_tick()

    def on_tick(self):
        self.show_current_rec_status()

    def show_rec_time(self, state: int, status: dict):
        if not self.get_settings().get("show_timer", True):
            # Clear only the label this action set, not a label the user set
            if getattr(self, "_timer_shown", False):
                self.set_timer_label(None)
                self._timer_shown = False
            return
        if status is None or not status["active"]:
            self.set_timer_label(None)
            self._timer_shown = False
            self._paused_label = None
            return

        if state == 2:
            # OBS does not count paused frames, so its time already stops.
            # The plugin also freezes the first paused value, so a late frame cannot move it,
            # and blinks the time (one tick on, one tick off) to show the pause.
            if self._paused_label is None:
                self._paused_label = format_duration(status["duration"])
            self._blink_on = not self._blink_on
            self.set_timer_label(self._paused_label if self._blink_on else "")
            self._timer_shown = True
            return

        self._paused_label = None
        self._blink_on = True
        self.set_timer_label(format_duration(status["duration"]))
        self._timer_shown = True

    def get_timer_position(self) -> str:
        position = self.get_settings().get("timer_position", "bottom")
        return position if position in self.LABEL_POSITIONS else "bottom"

    def set_timer_label(self, text):
        self.set_position_label(self.get_timer_position(), text, font_size=16)

    def get_config_rows(self) -> list:
        rows = super().get_config_rows()
        lm = self.plugin_base.lm
        self.show_timer_row = Adw.SwitchRow(title=self.plugin_base.lm.get("actions.timer.show-row.label"))
        self.show_timer_row.set_active(self.get_settings().get("show_timer", True))
        self.show_timer_row.connect("notify::active", self.on_show_timer_changed)
        rows.append(self.show_timer_row)

        self.pause_short_row = Adw.SwitchRow(title=lm.get("actions.toggle-record.pause-short-row.label"),
                                             subtitle=lm.get("actions.toggle-record.pause-short-row.subtitle"))
        self.pause_short_row.set_active(self.get_settings().get("pause_on_short_press", True))
        self.pause_short_row.connect("notify::active", self.on_pause_short_changed)
        rows.append(self.pause_short_row)

        self.swap_press_row = Adw.SwitchRow(title=lm.get("actions.toggle-record.swap-press-row.label"),
                                            subtitle=lm.get("actions.toggle-record.swap-press-row.subtitle"))
        self.swap_press_row.set_active(self.get_settings().get("swap_press", False))
        self.swap_press_row.set_sensitive(self.pause_short_row.get_active())
        self.swap_press_row.connect("notify::active", self.on_swap_press_changed)
        rows.append(self.swap_press_row)

        self.timer_position_model = Gtk.StringList()
        for position in self.LABEL_POSITIONS:
            self.timer_position_model.append(lm.get(f"actions.label-position.{position}"))
        self.timer_position_row = Adw.ComboRow(model=self.timer_position_model, title=lm.get("actions.timer.position-row.label"),
                                               subtitle=lm.get("actions.timer.position-row.subtitle"))
        self.timer_position_row.set_selected(self.LABEL_POSITIONS.index(self.get_timer_position()))
        self.timer_position_row.connect("notify::selected", self.on_timer_position_changed)
        rows.append(self.timer_position_row)
        return rows

    def on_timer_position_changed(self, *args):
        index = self.timer_position_row.get_selected()
        if index < 0 or index >= len(self.LABEL_POSITIONS):
            return
        old_position = self.get_timer_position()
        settings = self.get_settings()
        settings["timer_position"] = self.LABEL_POSITIONS[index]
        self.set_settings(settings)
        if old_position != self.LABEL_POSITIONS[index] and getattr(self, "_timer_shown", False):
            # Remove the time from the old slot
            self.set_position_label(old_position, None)
        threading.Thread(target=self.on_tick, daemon=True).start()

    def on_pause_short_changed(self, switch, *args):
        settings = self.get_settings()
        settings["pause_on_short_press"] = switch.get_active()
        self.set_settings(settings)
        self.swap_press_row.set_sensitive(switch.get_active())

    def on_swap_press_changed(self, switch, *args):
        settings = self.get_settings()
        settings["swap_press"] = switch.get_active()
        self.set_settings(settings)

    def on_show_timer_changed(self, switch, *args):
        settings = self.get_settings()
        settings["show_timer"] = switch.get_active()
        self.set_settings(settings)
        threading.Thread(target=self.on_tick, daemon=True).start()