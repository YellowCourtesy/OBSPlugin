import os
import threading
from copy import copy

from PIL import Image, ImageDraw

from OBSActionBase import OBSActionBase
from src.backend.DeckManagement.InputIdentifier import Input
from loguru import logger as log

# Import gtk modules
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib

LABEL_POSITIONS = ["top", "center", "bottom"]
FONT_SIZES = (14, 12, 10, 9, 8)  # Tried in this order until the text fits
MAX_PAD_LINES = 20


def label_ink_top(text: str, font, height: int, position: str, stroke: int) -> float:
    """
    Top pixel row of the drawn label text, placed the same way as StreamController
    (LabelManager.add_labels_to_image). Negative means above the top of the key.
    Measures real pixels, because Pillow counts empty lines in textbbox.
    """
    measure = ImageDraw.Draw(Image.new("L", (1, 1)))
    _, _, w, h = measure.textbbox((0, 0), text, font=font)
    if position == "top":
        y = h / 2 + 3
    elif position == "bottom":
        y = height - h / 2 - 3
    else:
        y = height / 2
    margin = int(h) + height + 10
    canvas = Image.new("L", (int(w) + 2 * stroke + 20, height + 2 * margin), 0)
    ImageDraw.Draw(canvas).text((canvas.width / 2, y + margin), text, font=font, anchor="mm",
                                align="center", fill=255, stroke_width=stroke, stroke_fill=255)
    box = canvas.getbbox()
    return 0 if box is None else box[1] - margin


def fit_label(text: str, position: str, height: int, load_font, stroke: int, fixed_size=None):
    """
    Returns (text, font_size, fits). fits is True when the text does not go above the top of the key.
    1. With no user font size: the largest size from FONT_SIZES that fits.
    2. Still too tall, or the user set a font size: empty lines go in front of the text.
       Each one moves the text down (top and center slots). The bottom border may then cut the text.
       In the bottom slot this cannot help, because that slot is anchored to the bottom border:
       then fits is False and the caller uses the top slot.
    """
    if fixed_size is None:
        for size in FONT_SIZES:
            if label_ink_top(text, load_font(size), height, position, stroke) >= 0:
                return text, size, True
        size = FONT_SIZES[-1]
    else:
        size = fixed_size
    font = load_font(size)
    if label_ink_top(text, font, height, position, stroke) >= 0:
        return text, size, True
    if position == "bottom":
        return text, size, False
    padded = text
    for _ in range(MAX_PAD_LINES):
        padded = "\n" + padded
        if label_ink_top(padded, font, height, position, stroke) >= 0:
            return padded, size, True
    return padded, size, False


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
        slot = position
        font_size = FONT_SIZES[0]
        if text:
            fitted = self.fit_to_key(text, position)
            if fitted is not None and not fitted[2] and position == "bottom":
                # Too tall for the bottom slot: the top slot starts at the top border and runs down
                fitted = self.fit_to_key(text, "top")
                slot = "top"
            if fitted is not None:
                text, font_size, _ = fitted

        # Clear the slot written last time if this text goes to another slot
        last_slot = getattr(self, "_label_slot", None)
        if last_slot is not None and last_slot != slot:
            self.set_position_label(last_slot, None)
        self.set_position_label(slot, text, font_size=font_size)
        self._label_slot = slot if text else None

    def fit_to_key(self, text, position):
        """
        Fits the text to the key with the font StreamController will use.
        Returns (text, font_size, fits), or None if it cannot measure.
        """
        if not isinstance(self.input_ident, Input.Key):
            return None
        try:
            label_manager = self.get_state().label_manager
            page_label = label_manager.page_labels.get(position)
            # A font size set in the key's own label settings covers the action's size
            fixed_size = page_label.font_size if page_label is not None and page_label.font_size is not None else None
            composed = label_manager.get_composed_label(position)
            stroke = int(composed.outline_width or 0)
            height = self.deck_controller.get_key_image_size()[1]

            def load_font(size):
                label = copy(composed)
                label.font_size = size
                return label.get_font()

            return fit_label(text, position, height, load_font, stroke, fixed_size)
        except Exception as e:
            log.error(f"Could not fit chapter label to key: {e}")
            return None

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
