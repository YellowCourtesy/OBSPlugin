# from OBSActionBase import OBSActionBase
import threading
from OBSActionBase import OBSActionBase
from src.backend.DeckManagement.DeckController import DeckController
from src.backend.PageManagement.Page import Page
from src.backend.PluginManager.PluginBase import PluginBase

import os

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw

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
            self.set_bottom_label(None)
            self._paused_label = None
            image = "record_inactive.png"
        elif state == 1:
            image = "record_active.png"
        elif state == 2:
            image = "record_resume.png"

        self.set_media(media_path=os.path.join(self.plugin_base.PATH, "assets", image))

    def on_key_down(self):
        if self.backend is None or not self.backend.get_connected():
            self.show_error()
            return
        self.backend.toggle_record()
        self.on_tick()

    def on_tick(self):
        self.show_current_rec_status()

    def show_rec_time(self, state: int, status: dict):
        if not self.get_settings().get("show_timer", True):
            # Clear only the label this action set, not a label the user set
            if getattr(self, "_timer_shown", False):
                self.set_bottom_label(None)
                self._timer_shown = False
            return
        if status is None or not status["active"]:
            self.set_bottom_label(None)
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
            self.set_bottom_label(self._paused_label if self._blink_on else "", font_size=16)
            self._timer_shown = True
            return

        self._paused_label = None
        self._blink_on = True
        self.set_bottom_label(format_duration(status["duration"]), font_size=16)
        self._timer_shown = True

    def get_config_rows(self) -> list:
        rows = super().get_config_rows()
        self.show_timer_row = Adw.SwitchRow(title=self.plugin_base.lm.get("actions.timer.show-row.label"))
        self.show_timer_row.set_active(self.get_settings().get("show_timer", True))
        self.show_timer_row.connect("notify::active", self.on_show_timer_changed)
        rows.append(self.show_timer_row)
        return rows

    def on_show_timer_changed(self, switch, *args):
        settings = self.get_settings()
        settings["show_timer"] = switch.get_active()
        self.set_settings(settings)
        threading.Thread(target=self.on_tick, daemon=True).start()