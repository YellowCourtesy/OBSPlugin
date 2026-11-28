import os
import threading

from OBSActionBase import OBSActionBase
from loguru import logger as log

# Import gtk modules
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib

LABEL_POSITIONS = ["top", "center", "bottom"]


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
        self.show_icon()
        self.show_name_label()

    def show_icon(self):
        # Move the icon away from the label slot
        valign = {"top": 0.15, "center": 0.0, "bottom": -0.15}[self.get_label_position()]
        self.set_media(media_path=os.path.join(self.plugin_base.PATH, "assets", "record_chapter.png"), size=0.75, valign=valign)

    def get_label_position(self) -> str:
        position = self.get_settings().get("label_position", "bottom")
        return position if position in LABEL_POSITIONS else "bottom"

    def set_chapter_label(self, text, position=None):
        position = position or self.get_label_position()
        # Smaller font for more lines, so 3 lines still fit on a key
        lines = text.count("\n") + 1 if text else 1
        font_size = 14 if lines <= 2 else 12 if lines == 3 else 10
        self.set_position_label(position, text, font_size=font_size)

    @staticmethod
    def name_to_label(name: str) -> str:
        """Each comma starts a new line on the key: "Bossfight, Dialogue" -> "Bossfight\nDialogue"."""
        lines = [part.strip() for part in name.split(",")]
        return "\n".join(line for line in lines if line)

    def show_name_label(self):
        name = self.get_chapter_name()
        if self.get_settings().get("show_name", True) and name:
            self.set_chapter_label(self.name_to_label(name) or None)
        else:
            self.set_chapter_label(None)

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

        lm = self.plugin_base.lm
        self.position_model = Gtk.StringList()
        for position in LABEL_POSITIONS:
            self.position_model.append(lm.get(f"actions.record-chapter.position.{position}"))
        self.position_row = Adw.ComboRow(model=self.position_model, title=lm.get("actions.record-chapter.position-row.label"))
        self.position_row.set_selected(LABEL_POSITIONS.index(self.get_label_position()))
        self.position_row.connect("notify::selected", self.on_position_changed)

        rows.append(self.name_row)
        rows.append(self.show_name_row)
        rows.append(self.position_row)
        return rows

    def on_position_changed(self, *args):
        index = self.position_row.get_selected()
        if index < 0 or index >= len(LABEL_POSITIONS):
            return
        old_position = self.get_label_position()
        settings = self.get_settings()
        settings["label_position"] = LABEL_POSITIONS[index]
        self.set_settings(settings)
        if old_position != LABEL_POSITIONS[index]:
            # Remove the name from the old slot
            self.set_chapter_label(None, old_position)
        self.show_icon()
        self.show_name_label()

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
        self.set_chapter_label(self.plugin_base.lm.get("actions.record-chapter.added"))
        if self._feedback_timer is not None:
            self._feedback_timer.cancel()
        self._feedback_timer = threading.Timer(1.5, self.show_name_label)
        self._feedback_timer.daemon = True
        self._feedback_timer.start()
