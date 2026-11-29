from OBSActionBase import OBSActionBase
from src.backend.DeckManagement.DeckController import DeckController
from src.backend.PageManagement.Page import Page
from src.backend.PluginManager.PluginBase import PluginBase

from ..mixins import State, MixinBase

from GtkHelper.ColorButtonRow import ColorButtonRow

from abc import ABC
import os
import threading
from PIL import Image, ImageChops
from loguru import logger as log

# Import gtk modules
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw


# White means "no color change": the default icons are white, and white times the icon gives the icon
NO_TINT = (255, 255, 255, 255)


def tint_image(img: Image.Image, color) -> Image.Image:
    """Multiplies each pixel with the color. White icons take the color, the alpha is kept."""
    img = img.convert("RGBA")
    solid = Image.new("RGBA", img.size, tuple(int(c) for c in color))
    return ImageChops.multiply(img, solid)


class SceneItemBase(OBSActionBase, MixinBase, ABC):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_state = State.UNKNOWN

        self.image_path_map = {
            State.UNKNOWN: os.path.join(self.plugin_base.PATH, "assets", "scene_item_disabled.png"),
            State.ENABLED: os.path.join(self.plugin_base.PATH, "assets", "scene_item_enabled.png"),
            State.DISABLED: os.path.join(self.plugin_base.PATH, "assets", "scene_item_disabled.png")
        }

    def on_ready(self):
        self.current_state = State.UNKNOWN
        # Connect to obs if not connected
        if self.backend is not None:
            if not self.plugin_base.get_connected():
                self.reconnect_obs()

        # Show current scene item status
        threading.Thread(target=self.show_current_scene_item_status, daemon=True, name="show_current_scene_item_status").start()

    # Copy-paste count: 1
    def set_media(self, *args, **kwargs):
        path = self.image_path_map.get(self.current_state)
        color = self.get_state_color(self.current_state)
        if path is None or color == NO_TINT:
            super().set_media(media_path=path, *args, **kwargs)
            return

        # Use the custom icon if the user set one, else the default icon
        if not getattr(self, "custom_icon_cache_initialized", False) and getattr(self, "on_ready_called", False):
            self.update_custom_icon_cache()
        source = self.validated_custom_icons.get(os.path.basename(path), path)
        image = self.get_tinted_image(source, color)
        if image is None:
            super().set_media(media_path=path, *args, **kwargs)
            return
        super().set_media(image=image, *args, **kwargs)

    def get_state_color(self, state) -> tuple:
        key = {State.ENABLED: "enabled_color", State.DISABLED: "disabled_color"}.get(state)
        if key is None:
            return NO_TINT  # Unknown state (no connection): no color
        color = self.get_settings().get(key)
        if not isinstance(color, (list, tuple)) or len(color) != 4:
            return NO_TINT
        return tuple(int(c) for c in color)

    def get_tinted_image(self, path, color):
        cache = getattr(self, "_tint_cache", None)
        if cache is None:
            cache = self._tint_cache = {}
        key = (path, color)
        if key not in cache:
            try:
                with Image.open(path) as raw:
                    cache[key] = tint_image(raw, color)
            except Exception as e:
                log.error(f"Error coloring icon {path}: {e}")
                return None
        # set_media runs later on the GTK thread: give it a copy
        return cache[key].copy()

    def show_current_scene_item_status(self):
        if not self.plugin_base.get_connected():
            self.current_state = State.UNKNOWN
            self.hide_error()
            self.set_media()
            return
        if not self.get_settings().get("item"):
            self.current_state = State.UNKNOWN
            self.show_error()
            self.set_media()
            return

        settings = self.get_settings()
        status = self.backend.get_scene_item_enabled(settings.get("scene"), settings.get("item"), settings.get("group", ""))
        if status is None:
            self.current_state = State.UNKNOWN
            self.hide_error()
            self.set_media()
            return
        self.hide_error()
        if status["enabled"]:
            self.show_for_state(State.ENABLED)
        else:
            self.show_for_state(State.DISABLED)

    def show_for_state(self, state: State):
        if state == self.current_state:
            return

        self.current_state = state

        self.set_media(size=0.75)

    def get_config_rows(self) -> list:
        super_rows = super().get_config_rows()

        self.scene_model = Gtk.StringList()
        self.scene_row = Adw.ComboRow(model=self.scene_model, title=self.plugin_base.lm.get("actions.switch.scene-row.label"))

        self.item_model = Gtk.StringList()
        self.item_row = Adw.ComboRow(model=self.item_model, title=self.plugin_base.lm.get("actions.toggle-scene-item-enabled-row.label"))

        self.connect_signals()

        self.load_item_model()

        super_rows.append(self.scene_row)
        super_rows.append(self.item_row)
        super_rows.append(self.make_color_row("enabled_color", "actions.scene-item.enabled-color.label"))
        super_rows.append(self.make_color_row("disabled_color", "actions.scene-item.disabled-color.label"))
        super_rows.append(self.make_long_press_row("long_press", False, "actions.scene-item.long-press-row.label",
                                                   "actions.scene-item.long-press-row.subtitle"))
        return super_rows + self.mixin_config_rows()

    def make_color_row(self, key: str, title_key: str):
        row = ColorButtonRow(
            title=self.plugin_base.lm.get(title_key),
            subtitle=self.plugin_base.lm.get("actions.scene-item.color.subtitle"),
            default_color=NO_TINT,
        )
        current = self.get_settings().get(key)
        if isinstance(current, (list, tuple)) and len(current) == 4:
            row.color = tuple(current)  # Before connect: the setter emits "color-set"

        reset_btn = Gtk.Button.new_from_icon_name("edit-clear-symbolic")
        reset_btn.set_valign(Gtk.Align.CENTER)
        reset_btn.set_tooltip_text(self.plugin_base.lm.get("actions.scene-item.color.reset"))
        row.add_suffix(reset_btn)

        def on_color_set(*args):
            settings = self.get_settings()
            settings[key] = list(row.color)
            self.set_settings(settings)
            self.redraw()

        def on_reset(*args):
            row.color = NO_TINT  # Emits "color-set", which saves and redraws

        row.color_button.connect("color-set", on_color_set)
        reset_btn.connect("clicked", on_reset)
        return row

    def redraw(self):
        self.set_media(size=0.75)

    def connect_signals(self):
        self.scene_row.connect("notify::selected", self.on_scene_selected)
        self.item_row.connect("notify::selected", self.on_item_selected)

    def disconnect_signals(self):
        try:
            self.scene_row.disconnect_by_func(self.on_scene_selected)
            self.item_row.disconnect_by_func(self.on_item_selected)
        except TypeError:
            pass

    def load_item_model(self):
        self.disconnect_signals()
        while self.scene_model.get_n_items() > 0:
            self.scene_model.remove(0)
        while self.item_model.get_n_items() > 0:
            self.item_model.remove(0)

        self.scene_model.append("")
        self.item_model.append("")

        try:
            if self.backend.get_connected():
                scenes = self.backend.get_scene_names()
                if scenes is not None:
                    for scene in scenes:
                        self.scene_model.append(scene)
        except Exception as e:
            log.exception("Error in SceneItem load_item_model")

        self.load_configs()
        self.connect_signals()

    def load_items_for_scene(self, scene_name, on_done=None):
        self.disconnect_signals()
        while self.item_model.get_n_items() > 0:
            self.item_model.remove(0)

        self.item_model.append("")
        # (group, source) for each row of item_model. group is "" for a source directly in the scene.
        self.item_entries = [("", "")]

        if not scene_name:
            if on_done:
                on_done()
            self.connect_signals()
            return

        try:
            if self.backend.get_connected():
                items = self.backend.get_scene_items_with_groups(scene_name)
                for group, source in items or ():
                    group, source = str(group), str(source)
                    # Sources inside a group show as "Group / Source"
                    self.item_model.append(f"{group} / {source}" if group else source)
                    self.item_entries.append((group, source))
        except Exception as e:
            log.exception("Error in SceneItem load_items_for_scene")

        if on_done:
            on_done()
        self.connect_signals()

    def load_configs(self):
        self.load_selected_device()

    def load_selected_device(self):
        self.disconnect_signals()
        settings = self.get_settings()
        configured_scene = settings.get("scene")
        configured_item = settings.get("item")
        configured_group = settings.get("group", "")

        scene_found = False
        if configured_scene:
            for i, scene_name in enumerate(self.scene_model):
                if scene_name.get_string() == configured_scene:
                    self.scene_row.set_selected(i)
                    
                    def select_item():
                        self.disconnect_signals()
                        item_found = False
                        if configured_item:
                            for j, entry in enumerate(self.item_entries):
                                if entry == (configured_group, configured_item):
                                    self.item_row.set_selected(j)
                                    item_found = True
                                    break
                        if not item_found:
                            self.item_row.set_selected(0)
                        self.connect_signals()

                    self.load_items_for_scene(configured_scene, on_done=select_item)
                    scene_found = True
                    break
        
        if not scene_found:
            self.scene_row.set_selected(0)
            self.load_items_for_scene("", on_done=lambda: self.item_row.set_selected(0))

    def on_scene_selected(self, *args):
        settings = self.get_settings()
        selected_index_scene = self.scene_row.get_selected()
        if selected_index_scene == Gtk.INVALID_LIST_POSITION or selected_index_scene < 0 or selected_index_scene >= self.scene_model.get_n_items():
            scene_name = ""
        else:
            scene_name = self.scene_model[selected_index_scene].get_string()
        
        settings["scene"] = scene_name
        settings["item"] = ""
        settings["group"] = ""
        self.set_settings(settings)
        
        self.disconnect_signals()
        self.load_items_for_scene(scene_name, on_done=lambda: self.item_row.set_selected(0))

    def on_item_selected(self, *args):
        settings = self.get_settings()
        selected_index_item = self.item_row.get_selected()
        entries = getattr(self, "item_entries", [("", "")])
        if selected_index_item == Gtk.INVALID_LIST_POSITION or selected_index_item < 0 or selected_index_item >= len(entries):
            settings["group"], settings["item"] = "", ""
        else:
            settings["group"], settings["item"] = entries[selected_index_item]
        self.set_settings(settings)
        threading.Thread(target=self.show_current_scene_item_status, daemon=True).start()

    def event_callback(self, event, data: dict = None):
        if self.is_trigger_event(event, self.get_settings().get("long_press", False)):
            self.on_key_down()

    def on_key_down(self):
        if not self.plugin_base.get_connected():
            self.show_error()
            return

        scene_name = self.get_settings().get("scene")
        item_name = self.get_settings().get("item")
        if scene_name in [None, ""]:
            self.set_media()
            return
        if item_name in [None, ""]:
            self.set_media()
            return

        next_bool = bool(self.next_state().value)
        self.backend.set_scene_item_enabled(scene_name, item_name, next_bool, self.get_settings().get("group", ""))
        self.on_tick()

    def on_tick(self):
        self.show_current_scene_item_status()

    def on_connection_established(self):
        if hasattr(self, "scene_model") and hasattr(self, "item_model"):
            self.load_item_model()
