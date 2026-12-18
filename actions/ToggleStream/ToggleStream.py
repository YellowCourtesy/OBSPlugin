# from ...OBSActionbase import OBSActionBase
import threading
from OBSActionBase import OBSActionBase
from src.backend.DeckManagement.DeckController import DeckController
from src.backend.PageManagement.Page import Page
from src.backend.PluginManager.PluginBase import PluginBase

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


# Key background for each state. The same colors the old icons had as their image background.
# A background set in the key's own "Background" settings covers these.
STATE_BACKGROUNDS = {
    0: [0, 0, 0, 0],        # Not streaming: no color
    1: [0, 174, 0, 255],    # Streaming: green
    2: [195, 192, 0, 255],  # Reconnecting: yellow
}


class ToggleStream(OBSActionBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_state = -1
    
    def on_ready(self):
        self.current_state = -1
        if self.backend is not None:
            if not self.plugin_base.get_connected():
                self.reconnect_obs()
        
        threading.Thread(target=self.show_current_stream_status, daemon=True, name="show_current_stream_status").start()
    
    def show_current_stream_status(self, new_paused = False):
        if self.backend is None or not self.backend.get_connected():
            self.hide_error()
            self.show_for_state(0)
            return
        status = self.backend.get_stream_status()
        if status is None:
            self.hide_error()
            self.show_for_state(0)
            return
        self.hide_error()
        if status["active"]:
            if status["reconnecting"]:
                self.show_for_state(2, status)
            else:
                self.show_for_state(1, status)
        else:
            self.show_for_state(0)
    
    def show_for_state(self, state: int, status: dict = None):
        """
        0: Not Streaming
        1: Streaming Connected
        2: Streaming Reconnecting
        """
        if state in [1, 2]:
            self.show_stream_time(status)
        
        if state == self.current_state:
            return
        
        self.current_state = state
        image = "stream_inactive.png"
        if state == 0:
            if getattr(self, "_timer_shown", False):
                self.set_timer_label(None)
                self._timer_shown = False
        elif state == 1:
            image = "stream_active.png"
        elif state == 2:
            image = "stream_reconnecting.png"
        
        self.set_media(media_path=os.path.join(self.plugin_base.PATH, "assets", image))
        self.set_background_color(STATE_BACKGROUNDS.get(state, STATE_BACKGROUNDS[0]))
    
    def event_callback(self, event, data: dict = None):
        # Default: long press, so a stray press cannot end a live stream
        if self.is_trigger_event(event, self.get_settings().get("long_press", True)):
            self.on_key_down()

    def on_key_down(self):
        if self.backend is None or not self.backend.get_connected():
            self.show_error()
            return
        self.backend.toggle_stream()
        self.on_tick()
    
    def on_tick(self):
        self.show_current_stream_status()
    
    def show_stream_time(self, status: dict):
        if not self.get_settings().get("show_timer", True):
            # Clear only the label this action set, not a label the user set
            if getattr(self, "_timer_shown", False):
                self.set_timer_label(None)
                self._timer_shown = False
            return
        if status is None or not status["active"]:
            self.set_timer_label(None)
            self._timer_shown = False
            return
        self.set_timer_label(format_duration(status["duration"]))
        self._timer_shown = True

    def get_timer_position(self) -> str:
        position = self.get_settings().get("timer_position", "bottom")
        return position if position in self.LABEL_POSITIONS else "bottom"

    def set_timer_label(self, text):
        self.set_position_label(self.get_timer_position(), text, font_size=16)

    def get_config_rows(self) -> list:
        rows = super().get_config_rows()
        self.show_timer_row = Adw.SwitchRow(title=self.plugin_base.lm.get("actions.timer.show-row.label"))
        self.show_timer_row.set_active(self.get_settings().get("show_timer", True))
        self.show_timer_row.connect("notify::active", self.on_show_timer_changed)
        rows.append(self.show_timer_row)
        rows.append(self.make_long_press_row("long_press", True, "actions.toggle-stream.long-press-row.label",
                                             "actions.toggle-stream.long-press-row.subtitle"))

        lm = self.plugin_base.lm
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

    def on_show_timer_changed(self, switch, *args):
        settings = self.get_settings()
        settings["show_timer"] = switch.get_active()
        self.set_settings(settings)
        threading.Thread(target=self.on_tick, daemon=True).start()