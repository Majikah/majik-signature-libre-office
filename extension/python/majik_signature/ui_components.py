"""Reusable native UNO UI components for Majik Signature dialogs.

The helpers keep typography, button variants, dropdowns, bounded list selectors,
search ranking, and wizard-shell geometry consistent across LibreOffice screens.
"""

from difflib import SequenceMatcher

from .ui import (
    BRAND_ORANGE,
    INK,
    MUTED_INK,
    WARM_BACKGROUND,
    WARM_SURFACE,
    WHITE,
    _add_control,
    _appfont_size_to_pixels,
    _center_dialog,
    _font_descriptor,
    _insert_list_items,
    _resize_dialog,
)


FIXED_TEXT = "com.sun.star.awt.UnoControlFixedTextModel"
EDIT = "com.sun.star.awt.UnoControlEditModel"
BUTTON = "com.sun.star.awt.UnoControlButtonModel"
LIST_BOX = "com.sun.star.awt.UnoControlListBoxModel"
COMBO_BOX = "com.sun.star.awt.UnoControlComboBoxModel"

_TEXT_STYLES = {
    "title": (14, True, INK),
    "heading": (11, True, INK),
    "section": (9, True, INK),
    "body": (10, False, INK),
    "description": (9, False, MUTED_INK),
    "caption": (8, False, MUTED_INK),
}

_BUTTON_VARIANTS = {
    "primary": (BRAND_ORANGE, WHITE),
    "secondary": (WARM_SURFACE, INK),
    "quiet": (WARM_BACKGROUND, INK),
    "danger": (0x9B3426, WHITE),
}


def add_text(
    dialog_model, name, text, x, y, width, height, role="body",
    color=None, font=None, multiline=False, word_wrap=False, **properties
):
    """Add a consistently styled native text component."""
    font_size, bold, default_color = _TEXT_STYLES.get(role, _TEXT_STYLES["body"])
    control_properties = {
        "TextColor": default_color if color is None else color,
        "FontDescriptor": font or _font_descriptor(font_size, bold),
        "MultiLine": bool(multiline),
        "WordBreak": bool(word_wrap),
    }
    control_properties.update(properties)
    return _add_control(
        dialog_model, name, FIXED_TEXT, x, y, width, height, str(text or ""),
        **control_properties
    )


def add_title(dialog_model, name, text, x, y, width, height, **properties):
    """Add a standard dialog title."""
    return add_text(dialog_model, name, text, x, y, width, height, role="title", **properties)


def add_heading(dialog_model, name, text, x, y, width, height, **properties):
    """Add a standard section or step heading."""
    return add_text(dialog_model, name, text, x, y, width, height, role="heading", **properties)


def add_description(dialog_model, name, text, x, y, width, height, **properties):
    """Add readable supporting copy with wrapping enabled by default."""
    properties.setdefault("multiline", True)
    properties.setdefault("word_wrap", True)
    return add_text(dialog_model, name, text, x, y, width, height, role="description", **properties)


def add_button(
    dialog_model, name, label, x, y, width, height, variant="secondary",
    enabled=True, default=False, help_text="", font=None, **properties
):
    """Add a standard button with an explicit, reusable visual variant."""
    background, foreground = _BUTTON_VARIANTS.get(variant, _BUTTON_VARIANTS["secondary"])
    control_properties = {
        "Enabled": bool(enabled),
        "BackgroundColor": background,
        "TextColor": foreground,
        "DefaultButton": bool(default),
    }
    if help_text:
        control_properties["HelpText"] = str(help_text)
    control_properties["FontDescriptor"] = (
        font if font is not None else _font_descriptor(11, False)
    )
    control_properties.update(properties)
    return _add_control(
        dialog_model, name, BUTTON, x, y, width, height, str(label or ""),
        **control_properties
    )


def _choice_label(value, padded=True):
    rendered = str(value or "")
    if not padded:
        return rendered
    inset = "\u00a0\u00a0"
    return "{}{}{}".format(inset, rendered, inset)


def add_dropdown(
    dialog_model, name, items, x, y, width, height, service=LIST_BOX,
    selected_index=-1, editable=False, max_visible_items=8,
    padded=True, help_text="", **properties
):
    """Add a theme-aware native dropdown or editable combo box."""
    if editable and service == LIST_BOX:
        service = COMBO_BOX
    labels = tuple(_choice_label(item, padded) for item in (items or ()))
    control_properties = {
        "Dropdown": True,
        "MultiSelection": False,
        "LineCount": max(1, min(int(max_visible_items), max(1, len(labels)))),
        "Border": 1,
        "BackgroundColor": WARM_SURFACE,
        "TextColor": INK,
        "Enabled": True,
    }
    if service == COMBO_BOX:
        # ComboBoxes may be read-only to prevent free typing while remaining
        # selectable from their drop-down list. A ListBox's ReadOnly property
        # blocks selection itself and makes the entire drop-down look disabled.
        control_properties["ReadOnly"] = not bool(editable)
    else:
        control_properties["ReadOnly"] = False
    if help_text:
        control_properties["HelpText"] = str(help_text)
    control_properties.update(properties)
    model = _add_control(
        dialog_model, name, service, x, y, width, height, "",
        **control_properties
    )
    _insert_list_items(model, labels)
    if selected_index >= 0 and selected_index < len(labels):
        try:
            # The control is not peer-backed yet; set the model's initial selection.
            model.setPropertyValue("SelectedItems", (int(selected_index),))
        except Exception:
            try:
                model.SelectedItems = (int(selected_index),)
            except Exception:
                pass
    return model


def add_list_item_selector(
    dialog_model, name, items, x, y, width, max_height=108,
    max_visible_items=6, row_height=18, min_height=24,
    help_text="", selected_index=-1, padded=True, **properties
):
    """Add a bounded native list viewport.

    The viewport never grows beyond max_height. LibreOffice's native list box
    scrolls through additional items inside that fixed viewport.
    """
    labels = tuple(_choice_label(item, padded) for item in (items or ()))
    max_rows = max(1, int(max_visible_items))
    visible_rows = min(max_rows, max(1, len(labels)))
    requested_height = visible_rows * max(1, int(row_height)) + 6
    height = min(max(1, int(max_height)), max(int(min_height), requested_height))
    control_properties = {
        "MultiSelection": False,
        "LineCount": max_rows,
        "Border": 1,
        "BackgroundColor": WARM_SURFACE,
        "TextColor": INK,
    }
    if help_text:
        control_properties["HelpText"] = str(help_text)
    control_properties.update(properties)
    model = _add_control(
        dialog_model, name, LIST_BOX, x, y, width, height, "",
        **control_properties
    )
    _insert_list_items(model, labels)
    if selected_index >= 0 and selected_index < len(labels):
        try:
            model.setPropertyValue("SelectedItems", (int(selected_index),))
        except Exception:
            pass
    return model


def add_multi_select_list(
    dialog_model, name, items, x, y, width, height,
    max_visible_items=8, selected_indices=(), help_text="", padded=False, **properties
):
    """Add a bounded native multi-select list for custom signature mixes."""
    labels = tuple(_choice_label(item, padded) for item in (items or ()))
    control_properties = {
        "MultiSelection": True,
        "Dropdown": False,
        "LineCount": max(1, min(int(max_visible_items), max(1, len(labels)))),
        "Border": 1,
        "BackgroundColor": WARM_SURFACE,
        "TextColor": INK,
    }
    if help_text:
        control_properties["HelpText"] = str(help_text)
    control_properties.update(properties)
    model = _add_control(
        dialog_model, name, LIST_BOX, x, y, width, height, "",
        **control_properties
    )
    _insert_list_items(model, labels)
    selected = tuple(
        int(index) for index in selected_indices
        if 0 <= int(index) < len(labels)
    )
    if selected:
        try:
            model.setPropertyValue("SelectedItems", selected)
        except Exception:
            try:
                model.SelectedItems = selected
            except Exception:
                pass
    return model


def replace_list_selector_items(control, items, padded=True, clear_selection=True):
    """Replace a selector's rows without growing its viewport."""
    labels = tuple(_choice_label(item, padded) for item in (items or ()))
    model = control.getModel()
    remove_all = getattr(model, "removeAllItems", None)
    if callable(remove_all):
        remove_all()
        _insert_list_items(model, labels)
    else:
        try:
            model.setPropertyValue("StringItemList", labels)
        except Exception:
            try:
                model.StringItemList = labels
            except Exception:
                raise RuntimeError("LibreOffice cannot replace the list selector contents.")
    if clear_selection:
        try:
            control.selectItemPos(-1, True)
        except Exception:
            pass
    return len(labels)


def add_search_field(dialog_model, name, x, y, width, height, help_text="Search by name or key…", **properties):
    """Add a consistently styled single-line search input."""
    control_properties = {
        "Text": "",
        "Border": 1,
        "BackgroundColor": WHITE,
        "TextColor": INK,
        "HelpText": str(help_text),
    }
    control_properties.update(properties)
    return _add_control(
        dialog_model, name, EDIT, x, y, width, height, "",
        **control_properties
    )


def _flatten_search_values(value):
    """Extract display-safe text from metadata without traversing secret-key fields."""
    if value is None:
        return []
    if isinstance(value, (str, int, float)):
        return [str(value)]
    if isinstance(value, (tuple, list, set)):
        output = []
        for item in value:
            output.extend(_flatten_search_values(item))
        return output
    if isinstance(value, dict):
        allowed = (
            "label", "name", "id", "fingerprint", "signer_id", "algorithm",
            "key_id", "public_key_id", "public_key_fingerprint", "value",
        )
        output = []
        for key in allowed:
            if key in value:
                output.extend(_flatten_search_values(value.get(key)))
        return output
    return []


def _match_rank(candidate, query, identifier=False):
    candidate_text = str(candidate or "").strip()
    query_text = str(query or "").strip()
    if not candidate_text or not query_text:
        return None

    if identifier:
        haystack, needle = candidate_text, query_text
    else:
        haystack, needle = candidate_text.casefold(), query_text.casefold()

    if haystack == needle:
        return (0, 0.0)
    if haystack.startswith(needle):
        return (1, 0.0)
    position = haystack.find(needle)
    if position >= 0:
        return (2, float(position))

    if len(needle) < 4:
        return None

    # Fuzzy key matching is deliberately stricter than name matching because
    # fingerprints and key identifiers are case-sensitive identity material.
    threshold = 0.76 if identifier else 0.56
    candidates = [haystack]
    if not identifier:
        candidates.extend(haystack.split())
    else:
        candidates.extend(
            part for part in haystack.replace("_", "-").split("-") if len(part) >= 4
        )
    best = max(
        (SequenceMatcher(None, needle, item, autojunk=False).ratio() for item in candidates),
        default=0.0,
    )
    if best >= threshold:
        return (3, -best)
    return None


def fuzzy_search_indices(
    records, query, name_fields=("label", "name"),
    key_fields=("fingerprint", "signer_id", "id", "public_key_fingerprint"),
):
    """Return source indices ranked by safe name and public-identifier matching."""
    source = list(records or ())
    raw_query = str(query or "").strip()
    if not raw_query:
        return list(range(len(source)))

    ranked = []
    for index, record in enumerate(source):
        if not isinstance(record, dict):
            continue
        best = None
        for field in name_fields:
            for candidate in _flatten_search_values(record.get(field)):
                rank = _match_rank(candidate, raw_query, identifier=False)
                if rank is not None:
                    candidate_rank = (0,) + rank
                    best = candidate_rank if best is None else min(best, candidate_rank)
        for field in key_fields:
            for candidate in _flatten_search_values(record.get(field)):
                rank = _match_rank(candidate, raw_query, identifier=True)
                if rank is not None:
                    candidate_rank = (1,) + rank
                    best = candidate_rank if best is None else min(best, candidate_rank)
        if best is not None:
            ranked.append((best, index))
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [index for _, index in ranked]


def fuzzy_search_records(
    records, query, name_fields=("label", "name"),
    key_fields=("fingerprint", "signer_id", "id", "public_key_fingerprint"),
):
    """Return matching records ranked like a compact Fuse-style name/key search.

    Names use case-insensitive exact, prefix, substring and fuzzy matching.
    Key identifiers preserve case, support exact/prefix/substring matching,
    and allow only high-confidence fuzzy matches. Original order breaks ties.
    """
    source = list(records or ())
    return [
        source[index]
        for index in fuzzy_search_indices(
            source, query, name_fields=name_fields, key_fields=key_fields
        )
    ]


class SearchableList:
    """Reusable live-search input and bounded list with stable source-index selection."""

    def __init__(
        self, dialog_model, name, records, label_getter,
        x, search_y, list_y, width, list_height=88,
        max_visible_items=5, search_height=22, row_height=18,
        search_name=None, no_results_name=None,
        help_text="Search by name or public key identifier…",
        no_results_text="No items match this search. Try a different name or key fragment.",
        name_fields=("label", "name"),
        key_fields=("fingerprint", "signer_id", "id", "public_key_fingerprint"),
        selected_index=-1, padded=False,
    ):
        self.name = str(name)
        self.records = list(records or ())
        self.label_getter = label_getter
        self.name_fields = tuple(name_fields)
        self.key_fields = tuple(key_fields)
        self.search_name = search_name or "{}_search".format(self.name)
        self.no_results_name = no_results_name or "{}_no_results".format(self.name)
        self._filtered_indices = list(range(len(self.records)))
        self._preferred_source_index = (
            int(selected_index)
            if isinstance(selected_index, int) and 0 <= selected_index < len(self.records)
            else -1
        )
        self._updating = False
        self._dialog = None
        self._search_control = None
        self._list_control = None
        self._no_results_control = None
        self._listeners = []
        self._on_change = None
        self._padded = bool(padded)

        add_search_field(
            dialog_model, self.search_name,
            x, search_y, width, search_height,
            help_text=help_text,
        )
        add_list_item_selector(
            dialog_model, self.name,
            (self.label_getter(record) for record in self.records),
            x, list_y, width, max_height=list_height,
            max_visible_items=max_visible_items,
            row_height=row_height,
            selected_index=self._preferred_source_index,
            padded=self._padded,
        )
        add_description(
            dialog_model, self.no_results_name, no_results_text,
            x, list_y, width, list_height,
            color=MUTED_INK,
        )

    def attach(self, dialog, on_change=None):
        """Attach text and selection listeners after the dialog has a native peer."""
        import unohelper
        from com.sun.star.awt import XItemListener, XTextListener

        self._dialog = dialog
        self._search_control = dialog.getControl(self.search_name)
        self._list_control = dialog.getControl(self.name)
        self._no_results_control = dialog.getControl(self.no_results_name)
        self._on_change = on_change

        component = self

        class SearchListener(unohelper.Base, XTextListener):
            def textChanged(self, event):
                component.refresh()

            def disposing(self, event):
                return None

        class SelectionListener(unohelper.Base, XItemListener):
            def itemStateChanged(self, event):
                if component._updating:
                    return
                position = component.selected_position()
                if 0 <= position < len(component._filtered_indices):
                    component._preferred_source_index = component._filtered_indices[position]
                else:
                    component._preferred_source_index = -1
                component._notify_change()

            def disposing(self, event):
                return None

        self._listeners = [SearchListener(), SelectionListener()]
        self._search_control.addTextListener(self._listeners[0])
        self._list_control.addItemListener(self._listeners[1])
        self.refresh(notify=False)
        return self

    def _notify_change(self):
        if callable(self._on_change):
            self._on_change()

    def refresh(self, query=None, notify=True):
        """Apply the query to the original records and update the live list viewport."""
        if self._search_control is None or self._list_control is None:
            return self.filtered_records()
        if query is None:
            query = self._search_control.getText()

        self._filtered_indices = fuzzy_search_indices(
            self.records, query,
            name_fields=self.name_fields,
            key_fields=self.key_fields,
        )
        labels = (
            self.label_getter(self.records[index])
            for index in self._filtered_indices
        )

        self._updating = True
        try:
            replace_list_selector_items(
                self._list_control, labels,
                padded=self._padded,
                clear_selection=True,
            )
            selected_position = next(
                (
                    position
                    for position, source_index in enumerate(self._filtered_indices)
                    if source_index == self._preferred_source_index
                ),
                -1,
            )
            if selected_position >= 0:
                self._list_control.selectItemPos(selected_position, True)

            has_records = bool(self.records)
            has_matches = bool(self._filtered_indices)
            self._search_control.setVisible(has_records)
            self._list_control.setVisible(has_records and has_matches)
            self._no_results_control.setVisible(has_records and not has_matches)
        finally:
            self._updating = False

        if notify:
            self._notify_change()
        return self.filtered_records()

    def filtered_records(self):
        """Return the currently visible records in ranked display order."""
        return [self.records[index] for index in self._filtered_indices]

    def filtered_source_indices(self):
        """Return original source indices for the current visible rows."""
        return list(self._filtered_indices)

    def selected_position(self):
        """Return the selected row's position in the currently filtered list."""
        if self._list_control is None:
            return -1
        try:
            return int(self._list_control.getSelectedItemPos())
        except Exception:
            return -1

    def selected_source_index(self):
        """Return the selected row's original source index, or -1 if not visible/selected."""
        position = self.selected_position()
        if 0 <= position < len(self._filtered_indices):
            return self._filtered_indices[position]
        return -1

    def selected_record(self):
        """Return the selected original record, or None when no visible row is selected."""
        source_index = self.selected_source_index()
        return self.records[source_index] if 0 <= source_index < len(self.records) else None

def add_searchable_list(
    dialog_model, name, records, label_getter,
    x, search_y, list_y, width, **options
):
    """Create a reusable search field + filtered native list as one component."""
    return SearchableList(
        dialog_model, name, records, label_getter,
        x, search_y, list_y, width, **options
    )


class WizardShell:
    """Reusable page shell for native multi-step dialogs.

    It owns page sizing, content placement and footer alignment. The native peer
    is resized directly (without mutating the dialog model) to avoid triggering
    LibreOffice's full model re-layout on every step transition.
    """

    def __init__(self, dialog, toolkit, parent, layout_scale=1.0, padding=8):
        self.dialog = dialog
        self.toolkit = toolkit
        self.parent = parent
        self.layout_scale = max(0.1, min(1.0, float(layout_scale or 1.0)))
        self.padding = max(0, int(padding))
        self._last_size = None
        # The dialog is already peer-backed when WizardShell is created. Remember
        # its live size so the first page render does not issue a redundant resize.
        try:
            current_size = dialog.getPosSize()
            self._last_size = (
                int(current_size.Width),
                int(current_size.Height),
            )
        except Exception:
            pass

    def _padded_control_bounds(self, width, control_bounds):
        """Inset footer controls from the shell edges without changing their vertical layout."""
        bounds = {
            name: tuple(int(value) for value in control_bounds[name])
            for name in (control_bounds or {})
        }
        padding = min(self.padding, max(0, int(width) // 8))
        if not padding or not bounds:
            return bounds

        left_edge = any(
            x < int(width) // 2 and x <= padding * 2
            for x, _y, _control_width, _control_height in bounds.values()
        )
        right_edge = any(
            x >= int(width) // 2
            and int(width) - (x + control_width) <= padding * 2
            for x, _y, control_width, _control_height in bounds.values()
        )

        padded = {}
        for name, (x, y, control_width, control_height) in bounds.items():
            left_margin = x
            right_margin = int(width) - (x + control_width)
            if left_margin <= padding * 2 and right_margin <= padding * 2:
                # Full-width footer messages receive an inset on both sides.
                x += padding
                control_width = max(1, control_width - padding * 2)
            elif x < int(width) // 2 and left_edge:
                # Keep the left action (Back) aligned with the padded content edge.
                x += padding
            elif x >= int(width) // 2 and right_edge:
                # Move the complete right-hand action group inward together.
                x -= padding
            padded[name] = (x, y, control_width, control_height)
        return padded

    def set_page_geometry(self, width, height, control_bounds=None):
        width = max(1, int(width))
        height = max(1, int(height))
        padded_bounds = self._padded_control_bounds(width, control_bounds or {})
        _resize_dialog(
            self.dialog, self.toolkit, self.parent,
            width, height, self.layout_scale, padded_bounds,
            resize_window=False,
        )
        scaled_width = max(1, int(round(width * self.layout_scale)))
        scaled_height = max(1, int(round(height * self.layout_scale)))
        size = _appfont_size_to_pixels(self.toolkit, scaled_width, scaled_height)
        if size != self._last_size:
            # Apply the size/centering change in one native peer operation. Do
            # not mutate the dialog model or call a second recenter operation:
            # both can trigger VCL re-layout flashes while a wizard is open.
            try:
                current = self.dialog.getPosSize()
                x = int(current.X) + (int(current.Width) - size[0]) // 2
                y = int(current.Y) + (int(current.Height) - size[1]) // 2
                self.dialog.setPosSize(x, y, size[0], size[1], 15)
            except Exception:
                # WIDTH|HEIGHT only; preserve the peer's existing position.
                self.dialog.setPosSize(0, 0, size[0], size[1], 12)
            self._last_size = size
        return {"width": scaled_width, "height": scaled_height, "pixels": size}
