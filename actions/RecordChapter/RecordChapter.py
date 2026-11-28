import os
import threading

from OBSActionBase import OBSActionBase
from loguru import logger as log

# Import gtk modules
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib


class RecordChapter(OBSActionBase):
    """
    Adds a chapter marker with a custom name to the current OBS recording.
    Needs OBS 30.2+ and the "Hybrid MP4" recording format.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._feedback_timer = None

    def on_ready(self):
        if self.backend is not None:
            if not self.plugin_base.get_connected():
                self.reconnect_obs()
        self.set_media(media_path=os.path.join(self.plugin_base.PATH, "assets", "record_chapter.png"), size=0.75, valign=-0.15)
        self.show_name_label()

    def show_name_label(self):
        if self.get_settings().get("show_name", True):
            self.set_bottom_label(self.get_chapter_name() or None, font_size=14)
        else:
            self.set_bottom_label(None)

    def get_chapter_name(self) -> str:
        return (self.get_settings().get("chapter_name") or "").strip()

    def get_config_rows(self) -> list:
        rows = super().get_config_rows()

        self.name_row = Adw.EntryRow(title=self.plugin_base.lm.get("actions.record-chapter.name-row.label"))
        self.name_row.set_text(self.get_settings().get("chapter_name", ""))
        self.name_row.connect("changed", self.on_name_changed)

        self.show_name_row = Adw.SwitchRow(title=self.plugin_base.lm.get("actions.record-chapter.show-name-row.label"))
        self.show_name_row.set_active(self.get_settings().get("show_name", True))
        self.show_name_row.connect("notify::active", self.on_show_name_changed)

        rows.append(self.name_row)
        rows.append(self.show_name_row)
        return rows

    def on_name_changed(self, entry, *args):
        settings = self.get_settings()
        settings["chapter_name"] = entry.get_text()
        self.set_settings(settings)
        self.show_name_label()

    def on_show_name_changed(self, switch, *args):
        settings = self.get_settings()
        settings["show_name"] = switch.get_active()
        self.set_settings(settings)
        self.show_name_label()

    def on_key_down(self):
        if self.backend is None or not self.backend.get_connected():
            self.show_error(duration=1)
            return
        threading.Thread(target=self._create_chapter, daemon=True, name="create_record_chapter").start()

    def _create_chapter(self):
        name = self.get_chapter_name()
        try:
            ok = self.backend.create_record_chapter(name or None)
        except Exception as e:
            log.error(f"Error creating chapter marker: {e}")
            ok = False

        if not ok:
            # Not recording, OBS older than 30.2 or the recording format is not Hybrid MP4
            GLib.idle_add(self.show_error, 1)
            return

        # Short confirmation on the key
        self.set_bottom_label(self.plugin_base.lm.get("actions.record-chapter.added"), font_size=14)
        if self._feedback_timer is not None:
            self._feedback_timer.cancel()
        self._feedback_timer = threading.Timer(1.5, self.show_name_label)
        self._feedback_timer.daemon = True
        self._feedback_timer.start()
