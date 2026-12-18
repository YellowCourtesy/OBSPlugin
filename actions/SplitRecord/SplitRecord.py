import os
import threading

from OBSActionBase import OBSActionBase
from loguru import logger as log

# Import gtk modules
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib


class SplitRecord(OBSActionBase):
    """
    Closes the current recording file and continues the recording in a new file.
    Needs OBS 30.2+, the "Advanced" output mode and "Automatic File Splitting" on
    (Settings > Output > Recording). The split type can be "Only split manually".
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._feedback_timer = None
        self._feedback_active = False
        self._label_shown = False

    def on_ready(self):
        if self.backend is not None:
            if not self.plugin_base.get_connected():
                self.reconnect_obs()
        self.set_media(media_path=os.path.join(self.plugin_base.PATH, "assets", "record_split.png"), size=0.75, valign=-0.15)
        threading.Thread(target=self.show_file_number, daemon=True, name="split_record_status").start()

    def on_tick(self):
        if not self._feedback_active:
            self.show_file_number()

    def get_file_index(self):
        if self.backend is None or not self.backend.get_connected():
            return None
        try:
            return self.backend.get_record_file_index()
        except Exception as e:
            log.error(f"Error reading record file number: {e}")
            return None

    def show_file_number(self):
        """Bottom label: number of the file the recording writes to now. Empty when not recording."""
        if not self.get_settings().get("show_file_number", True):
            # Clear only the label this action set, not a label the user set
            if self._label_shown:
                self.set_bottom_label(None)
                self._label_shown = False
            return
        index = self.get_file_index()
        if index is None:
            if self._label_shown:
                self.set_bottom_label(None)
                self._label_shown = False
            return
        self.set_bottom_label(self.plugin_base.lm.get("actions.split-record.file").format(index), font_size=14)
        self._label_shown = True

    def get_config_rows(self) -> list:
        rows = super().get_config_rows()
        self.show_number_row = Adw.SwitchRow(
            title=self.plugin_base.lm.get("actions.split-record.show-number-row.label"),
            subtitle=self.plugin_base.lm.get("actions.split-record.show-number-row.subtitle"),
        )
        self.show_number_row.set_active(self.get_settings().get("show_file_number", True))
        self.show_number_row.connect("notify::active", self.on_show_number_changed)
        rows.append(self.show_number_row)
        return rows

    def on_show_number_changed(self, switch, *args):
        settings = self.get_settings()
        settings["show_file_number"] = switch.get_active()
        self.set_settings(settings)
        threading.Thread(target=self.show_file_number, daemon=True).start()

    def on_key_down(self):
        if self.backend is None or not self.backend.get_connected():
            self.show_error(duration=1)
            return
        threading.Thread(target=self._split, daemon=True, name="split_record_file").start()

    def _split(self):
        try:
            ok = self.backend.split_record_file()
        except Exception as e:
            log.error(f"Error splitting recording: {e}")
            ok = False

        if not ok:
            # Not recording, OBS older than 30.2, Simple output mode or file splitting is off
            GLib.idle_add(self.show_error, 1)
            return

        # Short confirmation, then the file number (OBS sends the file change event a moment later)
        self._feedback_active = True
        self.set_bottom_label(self.plugin_base.lm.get("actions.split-record.done"), font_size=14)
        self._label_shown = True
        if self._feedback_timer is not None:
            self._feedback_timer.cancel()
        self._feedback_timer = threading.Timer(1.5, self._end_feedback)
        self._feedback_timer.daemon = True
        self._feedback_timer.start()

    def _end_feedback(self):
        self._feedback_active = False
        self.show_file_number()
