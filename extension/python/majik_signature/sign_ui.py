"""Four-stage native UNO wizard for detached Writer signing."""

from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

from .ui import (
    BRAND_ORANGE,
    INK,
    MUTED_INK,
    WARM_SURFACE,
    WHITE,
    _activate_dialog,
    _add_control,
    _create_dialog,
    _font_descriptor,
    _insert_list_items,
    _DIALOG_LAYOUT_SCALES,
    _DIALOG_FONT_SCALES,
    _DIALOG_THEMES,
    _resize_dialog,
    _listener,
    _set,
)
from .field_ui import (
    add_field_value_pair, clamp_numeric_text, format_file_size, pad_list_item,
    set_field_value,
    readable_font_descriptor as _readable_font_descriptor,
    semibold_font_descriptor as _semibold_font_descriptor,
)
from .time_format import format_relative_datetime
from .account_ui import _signing_algorithm_strength
from .uno_helpers import log_exception
from .ui_components import (
    WizardShell,
    add_button,
    add_description,
    add_dropdown,
    add_heading,
    add_list_item_selector,
    add_multi_select_list,
    add_search_field,
    replace_list_selector_items,
)


EXPIRATION_PRESETS = (
    ("24h", "24 hours"),
    ("3d", "3 days"),
    ("7d", "7 days"),
    ("14d", "14 days"),
    ("30d", "30 days"),
    ("90d", "90 days"),
    ("6mo", "6 months"),
    ("1y", "1 year"),
    ("3y", "3 years"),
    ("5y", "5 years"),
    ("custom", "Custom date and time"),
)

_DEFAULT_HYBRID_ALGORITHMS = {"classic:ed25519", "pq:ml-dsa-87"}


def _unique_contact_records(contacts):
    """Keep the first record for each stable contact ID and signer fingerprint."""
    unique = []
    seen_ids = set()
    seen_fingerprints = set()
    for contact in contacts or []:
        if not isinstance(contact, dict):
            continue
        contact_id = str(contact.get("id") or "").strip()
        fingerprint = str(contact.get("fingerprint") or "").strip()
        if not contact_id or contact_id in seen_ids:
            continue
        if fingerprint and fingerprint in seen_fingerprints:
            continue
        seen_ids.add(contact_id)
        if fingerprint:
            seen_fingerprints.add(fingerprint)
        unique.append(contact)
    return unique


def eligible_expected_signer_contacts(contacts, required_algorithms=None):
    """Keep unique contacts that contain every algorithm required by a profile."""
    required = set(required_algorithms or _DEFAULT_HYBRID_ALGORITHMS)
    eligible = []
    for contact in _unique_contact_records(contacts):
        algorithms = set(contact.get("algorithms") or [])
        if required.issubset(algorithms):
            eligible.append(contact)
    return eligible


def normalize_12h_time(hour_value, minute_value, meridiem):
    """Clamp editable 12-hour fields and return normalized 24-hour values."""
    try:
        hour = int(str(hour_value).strip())
        minute = int(str(minute_value).strip())
    except (TypeError, ValueError):
        raise ValueError("Enter numeric hours and minutes for the custom expiration time.")
    period = str(meridiem or "").strip().casefold()
    if period not in ("am", "pm"):
        raise ValueError("Choose AM or PM for the custom expiration time.")

    hour = max(1, min(12, hour))
    minute = max(0, min(59, minute))
    normalized_hour = hour % 12
    if period == "pm":
        normalized_hour += 12
    return normalized_hour, minute


def _add_months(value, months):
    # Match JavaScript Date.setMonth()/setFullYear() used by the desktop app:
    # overflow days roll forward into the following month instead of clamping.
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    first_of_target_month = value.replace(year=year, month=month, day=1)
    return first_of_target_month + timedelta(days=value.day - 1)


def expiration_to_utc(enabled, preset_id, custom_value="", now=None):
    """Resolve one desktop-style quick preset or a local custom date into UTC ISO 8601."""
    if not enabled:
        return None
    local_now = now or datetime.now().astimezone()
    if local_now.tzinfo is None:
        local_now = local_now.astimezone()

    if preset_id == "24h":
        expiry = local_now + timedelta(hours=24)
    elif preset_id == "3d":
        expiry = local_now + timedelta(days=3)
    elif preset_id == "7d":
        expiry = local_now + timedelta(days=7)
    elif preset_id == "14d":
        expiry = local_now + timedelta(days=14)
    elif preset_id == "30d":
        expiry = local_now + timedelta(days=30)
    elif preset_id == "90d":
        expiry = local_now + timedelta(days=90)
    elif preset_id == "6mo":
        expiry = _add_months(local_now, 6)
    elif preset_id == "1y":
        expiry = _add_months(local_now, 12)
    elif preset_id == "3y":
        expiry = _add_months(local_now, 36)
    elif preset_id == "5y":
        expiry = _add_months(local_now, 60)
    elif preset_id == "custom":
        if isinstance(custom_value, dict):
            try:
                parsed = datetime(
                    int(custom_value["year"]),
                    int(custom_value["month"]),
                    int(custom_value["day"]),
                    int(custom_value.get("hour", 0)),
                    int(custom_value.get("minute", 0)),
                    int(custom_value.get("second", 0)),
                )
            except (KeyError, TypeError, ValueError):
                raise ValueError("Choose a valid custom expiration date and time.")
        else:
            raw = str(custom_value or "").strip()
            parsed = None
            for pattern in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
                try:
                    parsed = datetime.strptime(raw, pattern)
                    break
                except ValueError:
                    continue
            if parsed is None:
                raise ValueError("Enter a custom expiration as YYYY-MM-DD HH:MM using your local time.")
        expiry = parsed.replace(tzinfo=local_now.tzinfo)
    else:
        raise ValueError("Choose an expiration preset or turn expiration off.")

    if expiry <= local_now:
        raise ValueError("The expiration date and time must be in the future.")
    return expiry.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _live_listener(callback, operation):
    """A non-modal button listener for wizard navigation and inline control updates."""
    import unohelper
    from com.sun.star.awt import XActionListener

    class ActionListener(unohelper.Base, XActionListener):
        def actionPerformed(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.sign_wizard.failure operation={!r}".format(operation), error)

        def disposing(self, event):
            return None

    return ActionListener()


def _live_item_listener(callback, operation):
    """A non-modal UNO item listener for ListBox and CheckBox selection changes."""
    import unohelper
    from com.sun.star.awt import XItemListener

    class ItemListener(unohelper.Base, XItemListener):
        def itemStateChanged(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.sign_wizard_item.failure operation={!r}".format(operation), error)

        def disposing(self, event):
            return None

    return ItemListener()


def _contact_label(contact):
    label = str(contact.get("label") or "Trusted contact")
    fingerprint = str(contact.get("fingerprint") or "")
    return "{}  ·  {}".format(label, fingerprint[:16] or "No fingerprint")


def _normalized_search_text(value):
    return " ".join(str(value or "").casefold().split())


def _contact_search_rank(contact, query, public_key_matches=()):
    """Rank exact, prefix, substring, then Fuse-like fuzzy contact matches."""
    normalized_query = _normalized_search_text(query)
    if not normalized_query:
        return (0, 0)

    contact_id = str(contact.get("id") or "")
    if contact_id in public_key_matches:
        return (0, 0)

    label = str(contact.get("label") or "")
    fingerprint = str(contact.get("fingerprint") or "")
    # Human-readable names are case-insensitive; fingerprints are Base64-like
    # identifiers and must retain their case to avoid false-positive matches.
    name_candidate = _normalized_search_text(label)
    name_query = normalized_query
    for field_rank, candidate, candidate_query in (
        (0, name_candidate, name_query),
        (1, fingerprint.strip(), str(query).strip()),
        (2, _normalized_search_text(contact_id), normalized_query),
    ):
        if not candidate or not candidate_query:
            continue
        if candidate == candidate_query:
            return (1, field_rank, 0)
        if candidate.startswith(candidate_query):
            return (2, field_rank, 0)
        position = candidate.find(candidate_query)
        if position >= 0:
            return (3, field_rank, position)

    # Fuzzy matching is limited to human-readable names and tokens. Fingerprints
    # and public keys are high-entropy identifiers and should match exactly.
    name = name_candidate
    tokens = name.split()
    ratios = [SequenceMatcher(None, normalized_query, name).ratio()] if name else []
    ratios.extend(
        SequenceMatcher(None, normalized_query, token).ratio()
        for token in tokens
    )
    ratios.extend(
        SequenceMatcher(None, normalized_query, " ".join(tokens[index:index + 2])).ratio()
        for index in range(max(0, len(tokens) - 1))
    )
    best_ratio = max(ratios or [0.0])
    if best_ratio >= 0.54:
        return (4, -best_ratio, 0)
    return None


def search_expected_signer_contacts(contacts, query, selected_ids=(), public_key_matches=()):
    """Filter unique, unselected contacts using deterministic Fuse-like ranking."""
    selected = set(str(item) for item in (selected_ids or ()))
    public_key_ids = set(str(item) for item in (public_key_matches or ()))
    ranked = []
    for index, contact in enumerate(_unique_contact_records(contacts)):
        contact_id = str(contact.get("id") or "")
        if not contact_id or contact_id in selected:
            continue
        rank = _contact_search_rank(contact, query, public_key_ids)
        if rank is not None:
            ranked.append((rank, index, contact))
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in ranked]


def _replace_list_items(control, items):
    """Replace selector rows without changing the shared bounded viewport."""
    return replace_list_selector_items(
        control, items, padded=False, clear_selection=True
    )


def _live_text_listener(callback, operation):
    """Observe search text changes without leaving the dialog's modal loop."""
    import unohelper
    from com.sun.star.awt import XTextListener

    class TextListener(unohelper.Base, XTextListener):
        def textChanged(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.sign_wizard_text.failure operation={!r}".format(operation), error)

        def disposing(self, event):
            return None

    return TextListener()


def _live_focus_listener(callback, operation):
    """Commit editable field values when the user leaves a native UNO control."""
    import unohelper
    from com.sun.star.awt import XFocusListener

    class FocusListener(unohelper.Base, XFocusListener):
        def focusGained(self, event):
            return None

        def focusLost(self, event):
            try:
                callback()
            except Exception as error:
                log_exception("ui.sign_wizard_focus.failure operation={!r}".format(operation), error)

        def disposing(self, event):
            return None

    return FocusListener()


def _live_mouse_listener(callback, operation):
    """Translate list-box double-clicks into the same actions as explicit buttons."""
    import unohelper
    from com.sun.star.awt import XMouseListener

    class MouseListener(unohelper.Base, XMouseListener):
        def mousePressed(self, event):
            if int(getattr(event, "ClickCount", 0) or 0) >= 2:
                try:
                    callback()
                except Exception as error:
                    log_exception("ui.sign_wizard_mouse.failure operation={!r}".format(operation), error)

        def mouseReleased(self, event):
            return None

        def mouseEntered(self, event):
            return None

        def mouseExited(self, event):
            return None

        def disposing(self, event):
            return None

    return MouseListener()


def _selected_positions(control):
    try:
        return [int(index) for index in control.getSelectedItemsPos()]
    except Exception:
        try:
            index = int(control.getSelectedItemPos())
            return [index] if index >= 0 else []
        except Exception:
            return []


def _set_visible(dialog, names, visible):
    for name in names:
        try:
            dialog.getControl(name).setVisible(bool(visible))
        except Exception:
            pass



def _wizard_action_callbacks(state, go_back, go_next, update_expiry_controls):
    """Build every button/item callback used by the Writer signing wizard."""

    def finish():
        state["action"] = "sign"

    def cancel():
        state["action"] = "cancel"

    def seal_existing():
        state["action"] = "seal_existing"

    return {
        "back": go_back,
        "next": go_next,
        "sign": finish,
        "cancel": cancel,
        "seal_existing": seal_existing,
        "expiry_enabled": update_expiry_controls,
        "expiry_preset": update_expiry_controls,
    }


def _execute_with_disposal(dialog, callback):
    """Dispose a native dialog even when listener registration or execution fails."""
    try:
        return callback()
    finally:
        try:
            model = dialog.getModel()
            _DIALOG_FONT_SCALES.pop(id(model), None)
            _DIALOG_LAYOUT_SCALES.pop(id(model), None)
            _DIALOG_THEMES.pop(id(model), None)
        except Exception:
            pass
        dialog.dispose()



def _estimated_text_lines(text, characters_per_line=78):
    """Estimate wrapped display lines in a fixed-width native UNO text control."""
    rendered = str(text or "")
    if not rendered:
        return 1
    return sum(
        max(1, (len(line) + characters_per_line - 1) // characters_per_line)
        for line in rendered.splitlines()
    )


def _has_optional_signing_algorithms(algorithms):
    """Return whether the account has signing algorithms beyond the required core pair."""
    core = {"classic:ed25519", "pq:ml-dsa-87"}
    for item in algorithms or ():
        algorithm_id = item.get("id") if isinstance(item, dict) else item
        if str(algorithm_id or "") not in core:
            return True
    return False


def sign_wizard_page_geometry(
    page, review_text="", sign_text="", configure_state=None, choose_state=None, review_fields=None
):
    """Return content-sized AppFont geometry for each signing-wizard step."""
    configure_state = configure_state or {}
    choose_state = choose_state or {}

    if page == 0:
        fields = (
            ("document", str(choose_state.get("document") or "Active local document"), 66),
            ("location", str(choose_state.get("location") or "Saved local file"), 58),
            ("size", str(choose_state.get("size") or "Size checked when signing"), 66),
        )
        cursor = 52
        bounds = {}
        for name, value, chars_per_line in fields:
            value_lines = max(1, min(4, _estimated_text_lines(value, chars_per_line)))
            value_height = max(32, value_lines * 24)
            bounds["choose_{}_label".format(name)] = (14, cursor, 132, value_height)
            bounds["choose_{}_value".format(name)] = (146, cursor, 460, value_height)
            cursor += value_height + 14

        note = str(choose_state.get("note") or "")
        note_height = max(34, min(88, _estimated_text_lines(note, 76) * 22))
        bounds["choose_note"] = (14, cursor + 2, 592, note_height)
        cursor += note_height + 10

        if choose_state.get("can_continue"):
            bounds["continue_existing"] = (14, cursor, 592, 32)
            cursor += 40
        if choose_state.get("can_seal"):
            bounds["seal_existing"] = (14, cursor, 212, 34)
            cursor += 42
        if choose_state.get("load_existing"):
            bounds["load_existing"] = (14, cursor, 212, 34)
            bounds["load_info"] = (238, cursor, 368, 42)
            cursor += 46

        footer_y = cursor + 10
        return {
            "width": 620,
            "height": footer_y + 48,
            "footer_y": footer_y,
            "content_bounds": bounds,
        }

    if page == 1:
        expiration_enabled = bool(configure_state.get("expiration_enabled"))
        custom_expiry = expiration_enabled and bool(configure_state.get("custom_expiry"))
        continuing_existing = bool(configure_state.get("continuing_existing"))
        custom_profile = bool(configure_state.get("custom_profile")) and not continuing_existing
        error_visible = bool(configure_state.get("error_visible"))
        bounds = {}

        # Profile area: preset mode shows only the profile selector and its
        # description; custom mode shows the algorithm lists and their note.
        if continuing_existing:
            profile_content_bottom = 52
        elif custom_profile:
            bounds.update({
                "custom_profile": (14, 52, 286, 22),
                "profile_description": (14, 80, 592, 26),
                "classical_algorithms_label": (14, 112, 286, 12),
                "post_quantum_algorithms_label": (320, 112, 286, 12),
                "classical_algorithms": (14, 127, 286, 88),
                "post_quantum_algorithms": (320, 127, 286, 88),
                "core_profile_note": (14, 220, 592, 24),
            })
            profile_content_bottom = 244
        else:
            bounds.update({
                "profile_label": (14, 52, 286, 12),
                "signature_profile": (14, 68, 286, 22),
                "custom_profile": (320, 68, 286, 22),
                "profile_description": (14, 96, 592, 26),
            })
            profile_content_bottom = 122

        # Expiration controls share one compact row. Date/time controls receive
        # their own row only when expiration is enabled and Custom is selected.
        expiry_row_y = profile_content_bottom + 8
        bounds["expiry_enabled"] = (14, expiry_row_y, 280, 18)
        bounds["expiry_preset"] = (300, expiry_row_y - 2, 306, 22)
        cursor = expiry_row_y + 28

        if custom_expiry:
            date_heading_y = cursor + 2
            date_input_y = date_heading_y + 15
            bounds.update({
                "custom_expiry_label": (14, date_heading_y, 190, 12),
                "custom_time_label": (230, date_heading_y, 300, 12),
                "custom_expiry_date": (14, date_input_y, 204, 22),
                "custom_expiry_hour": (230, date_input_y, 66, 22),
                "custom_expiry_minute": (306, date_input_y, 70, 22),
                "custom_expiry_meridiem": (386, date_input_y, 76, 22),
            })
            cursor = date_input_y + 22

        hint_y = cursor + 5
        bounds["expiry_hint"] = (14, hint_y, 592, 14)
        contacts_top = hint_y + 24

        if continuing_existing:
            info_lines = max(4, _estimated_text_lines(
                configure_state.get("continue_info", ""), 68
            ))
            info_height = min(250, max(100, info_lines * 22))
            bounds["continue_info"] = (16, contacts_top, 588, info_height)
            content_bottom = contacts_top + info_height
            if error_visible:
                bounds["config_error"] = (14, content_bottom + 8, 592, 24)
                content_bottom += 32
        else:
            list_height = 72
            manage_y = contacts_top + 150
            policy_y = manage_y + 30
            error_y = policy_y + 40
            bounds.update({
                "contact_label": (14, contacts_top, 592, 14),
                "contact_search_label": (14, contacts_top + 18, 592, 12),
                "contact_search": (14, contacts_top + 32, 592, 22),
                "available_label": (14, contacts_top + 58, 286, 12),
                "selected_label": (320, contacts_top + 58, 286, 12),
                "available_contacts": (14, contacts_top + 72, 286, list_height),
                "selected_contacts": (320, contacts_top + 72, 286, list_height),
                "contacts_empty": (18, contacts_top + 76, 278, max(1, list_height - 6)),
                "selected_empty": (324, contacts_top + 76, 278, max(1, list_height - 6)),
                "manage_expected": (218, manage_y, 184, 24),
                "signer_policy_note": (14, policy_y, 592, 34),
                "config_error": (14, error_y, 592, 24),
            })
            content_bottom = error_y + 24

        footer_y = content_bottom + (10 if error_visible else 8)
        return {
            "width": 620, "height": max(460, footer_y + 38),
            "footer_y": footer_y, "content_bounds": bounds,
            "contacts_top": contacts_top,
        }

    if page == 2:
        review_fields = review_fields or {
            "account": review_text or "Signing account details",
            "profile": "Ed25519 + ML-DSA-87",
            "output": "Detached .mjksig sidecar",
            "expiration": "No expiration",
            "expected_signers": sign_text or "No additional expected signers",
        }
        cursor = 51
        bounds = {}
        for field_name in ("account", "profile", "output", "expiration", "expected_signers"):
            value = str(review_fields.get(field_name) or "—")
            value_lines = max(1, min(5, _estimated_text_lines(value, 58)))
            field_height = max(34, min(104, value_lines * 22))
            bounds["review_{}_label".format(field_name)] = (14, cursor, 132, field_height)
            bounds["review_{}_value".format(field_name)] = (146, cursor, 460, field_height)
            cursor += field_height + 10
        footer_y = cursor + 8
        return {
            "width": 620,
            "height": min(620, footer_y + 48),
            "footer_y": min(570, footer_y),
            "content_bounds": bounds,
        }

    if page == 3:
        lines = max(5, _estimated_text_lines(sign_text, 82))
        content_height = max(140, min(260, lines * 16))
        footer_y = 51 + content_height + 18
        return {
            "width": 620, "height": min(430, footer_y + 52),
            "footer_y": min(380, footer_y),
            "content_bounds": {
                "sign_summary": (14, 51, 592, content_height),
            },
        }
    raise ValueError("Unknown signing wizard page: {}".format(page))


def open_sign_wizard(
    context, frame, document_summary, account, contacts,
    contact_search_callback=None, load_sidecar_callback=None,
    signing_capabilities=None,
):
    """Run Choose → Configure → Review → Sign and return the signed configuration."""
    contacts = _unique_contact_records(contacts)
    signing_capabilities = signing_capabilities or {}
    available_key_ids = set(str(item) for item in (account.get("available_keys") or ()))
    if not available_key_ids:
        available_key_ids = set(_DEFAULT_HYBRID_ALGORITHMS)
    algorithm_catalog = [
        item for item in (signing_capabilities.get("supported_signing_algorithms") or [])
        if isinstance(item, dict) and str(item.get("id") or "") in available_key_ids
    ]
    all_profiles = [
        item for item in (signing_capabilities.get("signature_profiles") or [])
        if isinstance(item, dict) and item.get("id") and item.get("algorithms")
    ]
    profiles = [
        item for item in all_profiles
        if set(str(value) for value in item.get("algorithms") or []).issubset(available_key_ids)
    ]
    if not profiles:
        profiles = [{
            "id": "hybrid-standard",
            "label": "Hybrid Standard",
            "description": "Recommended hybrid signing using Ed25519 and ML-DSA-87.",
            "algorithms": ["classic:ed25519", "pq:ml-dsa-87"],
        }]
    profile_ids = [str(item.get("id")) for item in profiles]
    profile_labels = [str(item.get("label") or item.get("id")) for item in profiles]
    algorithm_by_id = {str(item.get("id") or ""): item for item in algorithm_catalog}
    classical_ids = [
        str(item.get("id")) for item in algorithm_catalog
        if str(item.get("id") or "").startswith("classic:")
    ]
    post_quantum_ids = [
        str(item.get("id")) for item in algorithm_catalog
        if str(item.get("id") or "").startswith("pq:")
    ]
    custom_profile_available = _has_optional_signing_algorithms(algorithm_catalog)
    strength_order = {
        "Classical · Strong": 0,
        "NIST Category 1 · Strong": 1,
        "NIST Category 2 · Strong": 2,
        "NIST Category 3 · Very strong": 3,
        "NIST Category 5 · Very strong": 4,
        "Experimental · Post-quantum": 5,
    }

    def algorithm_order(algorithm_id):
        item = algorithm_by_id.get(algorithm_id, {})
        return (
            strength_order.get(_signing_algorithm_strength(algorithm_id), 99),
            str(item.get("name") or algorithm_id).casefold(),
        )

    classical_ids.sort(key=algorithm_order)
    post_quantum_ids.sort(key=algorithm_order)
    default_profile_algorithms = list(
        next((item.get("algorithms") for item in profiles if item.get("id") == "hybrid-standard"),
             profiles[0].get("algorithms") or _DEFAULT_HYBRID_ALGORITHMS)
    )

    def algorithm_choice_label(algorithm_id):
        item = algorithm_by_id.get(algorithm_id, {})
        name = str(item.get("name") or algorithm_id)
        strength = _signing_algorithm_strength(algorithm_id)
        standard = str(item.get("standard") or "Signature algorithm").replace("NIST ", "")
        return "{}  ·  {}  ·  {}".format(name, strength, standard)

    classical_labels = [algorithm_choice_label(item) for item in classical_ids]
    post_quantum_labels = [algorithm_choice_label(item) for item in post_quantum_ids]
    classical_default_indices = [
        index for index, item in enumerate(classical_ids) if item in default_profile_algorithms
    ]
    pq_default_indices = [
        index for index, item in enumerate(post_quantum_ids) if item in default_profile_algorithms
    ]
    dialog, model, toolkit, parent = _create_dialog(
        context, frame, "Sign document", width=620, height=620
    )
    _DIALOG_FONT_SCALES[id(model)] = 1.6
    add_heading(
        model, "brand", "MAJIK SIGNATURE  ·  DETACHED FILE SIGNING",
        14, 8, 592, 15, color=BRAND_ORANGE,
        font=_readable_font_descriptor(11, True),
    )
    add_heading(
        model, "step", "STEP 1 OF 4  ·  CHOOSE",
        12, 27, 576, 16, font=_readable_font_descriptor(10, True),
    )

    display_name = str(document_summary.get("title") or "Active local document")
    display_path = str(document_summary.get("path") or "Saved local file")
    file_size = document_summary.get("size")
    size_line = format_file_size(file_size)
    choose_note = (
        "This envelope already exists. Add an authorized signer or seal it when complete."
        if document_summary.get("has_sidecar") else
        "A Signed_ copy and detached .mjksig sidecar will be created. The original stays unchanged."
    )
    choose_field_controls = []
    for field_name, field_label, field_value, help_text in (
        ("document", "DOCUMENT", display_name, ""),
        ("location", "LOCATION", display_path, display_path),
        ("size", "SIZE", size_line, ""),
    ):
        choose_field_controls.extend(add_field_value_pair(
            model,
            "choose_{}".format(field_name),
            field_label,
            field_value,
            14, 52, 592, 32,
            label_width=132,
            label_font=_readable_font_descriptor(9, True),
            value_font=_semibold_font_descriptor(10),
            help_text=help_text,
            horizontal_padding=10,
            multiline=True,
            word_wrap=True,
        ))
    add_description(
        model, "choose_note", choose_note, 14, 170, 592, 44,
        font=_readable_font_descriptor(9, False),
    )
    _add_control(
        model, "continue_existing", "com.sun.star.awt.UnoControlCheckBoxModel",
        14, 218, 572, 18, "Continue existing .mjksig envelope (append my signature)",
        State=1 if document_summary.get("can_continue_existing") else 0,
        Enabled=bool(document_summary.get("can_continue_existing")),
        TextColor=INK,
    )
    add_button(
        model, "seal_existing", "Seal completed envelope", 14, 243, 184, 20,
        variant="primary", enabled=bool(document_summary.get("can_seal_existing")),
    )
    add_button(
        model, "load_existing", "Load existing .mjksig…", 14, 272, 202, 22,
        variant="secondary", enabled=callable(load_sidecar_callback),
    )
    add_description(
        model, "load_info",
        "Load the issuer's .mjksig file to append your signature, even when it is stored separately from the document.",
        226, 271, 380, 46, color=MUTED_INK,
    )

    add_heading(
        model, "profile_label", "SIGNATURE PROFILE", 14, 52, 286, 12,
        font=_readable_font_descriptor(9, True),
    )
    add_dropdown(
        model, "signature_profile", profile_labels, 14, 68, 286, 22,
        selected_index=0, max_visible_items=6,
        help_text="Choose a recommended signature profile supported by this Majik Key.",
    )
    _add_control(
        model, "custom_profile", "com.sun.star.awt.UnoControlCheckBoxModel",
        320, 68, 286, 22, "Use a custom algorithm mix", State=0,
        Enabled=custom_profile_available,
        TextColor=INK,
        HelpText=(
            "Enable this to select multiple signing algorithms by family and strength."
            if custom_profile_available else
            "Custom profiles are unavailable because this Majik Key has only the core signing algorithms."
        ),
    )
    add_description(
        model, "profile_description", str(profiles[0].get("description") or ""),
        14, 96, 592, 26,
    )
    add_heading(
        model, "classical_algorithms_label", "CLASSICAL SIGNATURES",
        14, 128, 286, 12, color=MUTED_INK,
        font=_readable_font_descriptor(8, True),
    )
    add_heading(
        model, "post_quantum_algorithms_label", "POST-QUANTUM SIGNATURES",
        320, 128, 286, 12, color=MUTED_INK,
        font=_readable_font_descriptor(8, True),
    )
    add_multi_select_list(
        model, "classical_algorithms", classical_labels,
        14, 143, 286, 88, max_visible_items=5,
        selected_indices=classical_default_indices,
        help_text="Use Ctrl-click to select or clear multiple classical signing algorithms. Items show strength and standard.",
    )
    add_multi_select_list(
        model, "post_quantum_algorithms", post_quantum_labels,
        320, 143, 286, 88, max_visible_items=5,
        selected_indices=pq_default_indices,
        help_text="Use Ctrl-click to select or clear multiple post-quantum algorithms. Items show NIST category and strength.",
    )
    add_description(
        model, "core_profile_note",
        "Only signature algorithms are shown. Core key availability does not force an algorithm into the selected signature profile.",
        14, 236, 592, 24, color=MUTED_INK,
    )
    _add_control(
        model, "expiry_enabled", "com.sun.star.awt.UnoControlCheckBoxModel",
        14, 270, 280, 18, "Set signature expiration", State=0,
        TextColor=INK,
    )
    preset_model = add_dropdown(
        model, "expiry_preset",
        [label for _preset_id, label in EXPIRATION_PRESETS],
        300, 268, 306, 22, max_visible_items=11,
        help_text="Check 'Set signature expiration' to enable and choose an expiration preset.",
    )

    add_heading(
        model, "custom_expiry_label", "CUSTOM DATE (LOCAL)",
        14, 300, 190, 12, color=MUTED_INK,
        font=_readable_font_descriptor(8, True),
    )
    add_heading(
        model, "custom_time_label", "TIME · 12-HOUR FORMAT",
        230, 300, 190, 12, color=MUTED_INK,
        font=_readable_font_descriptor(8, True),
    )
    _add_control(
        model, "custom_expiry_date", "com.sun.star.awt.UnoControlDateFieldModel",
        14, 315, 204, 22, "",
        DateFormat=2, Dropdown=True, StrictFormat=True, Border=1,
        BackgroundColor=WARM_SURFACE, TextColor=INK,
    )
    hour_model = add_dropdown(
        model, "custom_expiry_hour", [str(value) for value in range(1, 13)],
        230, 315, 54, 22, service="com.sun.star.awt.UnoControlComboBoxModel",
        editable=True, max_visible_items=12, MaxTextLen=2,
    )
    minute_model = add_dropdown(
        model, "custom_expiry_minute",
        ["{:02d}".format(value) for value in range(0, 60, 5)],
        292, 315, 60, 22, service="com.sun.star.awt.UnoControlComboBoxModel",
        editable=True, max_visible_items=12, MaxTextLen=2,
    )
    meridiem_model = add_dropdown(
        model, "custom_expiry_meridiem", ["AM", "PM"],
        360, 315, 66, 22, max_visible_items=2,
    )
    add_description(
        model, "expiry_hint", "Minutes: 00–59. Hours: 1–12.",
        14, 344, 592, 14,
    )

    add_heading(
        model, "contact_label", "EXPECTED SIGNERS",
        14, 368, 592, 14, font=_readable_font_descriptor(9, True),
    )
    add_heading(
        model, "contact_search_label", "SEARCH CONTACTS",
        14, 386, 592, 12, color=MUTED_INK,
        font=_readable_font_descriptor(8, True),
    )
    add_search_field(
        model, "contact_search", 14, 400, 592, 22,
        help_text="Search names, fingerprints, or a fragment of a public key.",
    )
    add_heading(
        model, "available_label", "AVAILABLE CONTACTS",
        14, 426, 286, 12, color=MUTED_INK,
        font=_readable_font_descriptor(8, True),
    )
    add_heading(
        model, "selected_label", "SELECTED SIGNERS",
        320, 426, 286, 12, color=MUTED_INK,
        font=_readable_font_descriptor(8, True),
    )
    add_list_item_selector(
        model, "available_contacts", (), 14, 440, 286,
        max_height=72, min_height=72, max_visible_items=4,
    )
    add_list_item_selector(
        model, "selected_contacts", (), 320, 440, 286,
        max_height=72, min_height=72, max_visible_items=4,
    )
    add_description(
        model, "contacts_empty",
        "No compatible saved contacts match this search. Add or import a contact, or continue with open signing.",
        18, 444, 278, 66,
    )
    add_description(
        model, "selected_empty", "No expected signers selected.",
        324, 444, 278, 66,
    )
    add_button(
        model, "manage_expected", "Manage contacts", 218, 518, 184, 24,
        variant="secondary", enabled=True,
        help_text="Select an available contact to add it, select a selected signer to remove it, or manage contacts when no row is selected.",
    )
    add_description(
        model, "signer_policy_note",
        "OPEN SIGNING: When no expected signers are selected, any compatible Majik Key may sign while the envelope remains unsealed.",
        14, 548, 592, 34,
    )
    add_description(
        model, "continue_info", "", 16, 181, 588, 150,
    )
    add_description(
        model, "config_error", "", 14, 588, 592, 24,
        color=BRAND_ORANGE,
    )

    review_field_controls = []
    for field_name, field_label in (
        ("account", "SIGNING ACCOUNT"),
        ("profile", "SIGNATURE PROFILE"),
        ("output", "OUTPUT"),
        ("expiration", "EXPIRATION"),
        ("expected_signers", "EXPECTED SIGNERS"),
    ):
        review_field_controls.extend(add_field_value_pair(
            model,
            "review_{}".format(field_name),
            field_label,
            "",
            14, 51, 592, 34,
            label_width=132,
            label_font=_readable_font_descriptor(9, True),
            value_font=_semibold_font_descriptor(10),
            horizontal_padding=10,
            multiline=True,
            word_wrap=True,
        ))
    add_description(
        model, "sign_summary", "", 14, 51, 592, 440,
        color=INK,
    )

    add_button(model, "back", "Back", 14, 512, 72, 22, variant="secondary")
    add_button(model, "next", "Continue", 426, 512, 90, 22, variant="primary")
    add_button(
        model, "sign", "Sign", 416, 512, 100, 22,
        variant="primary", default=True,
    )
    add_button(model, "cancel", "Cancel", 526, 512, 80, 22, variant="secondary")

    layout_scale = float(_DIALOG_LAYOUT_SCALES.get(id(model), 1.0))
    _activate_dialog(dialog, model, toolkit, parent)
    wizard_shell = WizardShell(dialog, toolkit, parent, layout_scale)
    import uno
    local_now = datetime.now().astimezone()
    date_value = uno.createUnoStruct("com.sun.star.util.Date")
    date_value.Year = local_now.year
    date_value.Month = local_now.month
    date_value.Day = local_now.day
    dialog.getControl("custom_expiry_date").setDate(date_value)
    local_hour_12 = local_now.hour % 12 or 12
    dialog.getControl("custom_expiry_hour").setText(str(local_hour_12))
    dialog.getControl("custom_expiry_minute").setText("{:02d}".format(local_now.minute))
    dialog.getControl("custom_expiry_meridiem").selectItemPos(
        1 if local_now.hour >= 12 else 0, True
    )
    default_expiry_index = next(
        index for index, (preset_id, _label) in enumerate(EXPIRATION_PRESETS)
        if preset_id == "7d"
    )
    dialog.getControl("expiry_preset").selectItemPos(default_expiry_index, True)
    state = {
        "page": 0,
        "action": "cancel",
        "expected_contact_ids": [],
        "selected_contact_ids": [],
        "available_contact_ids": [],
        "signature_algorithms": list(default_profile_algorithms),
        "signature_profile": profile_ids[0],
        "expiry_preset": "7d",
        "valid_until": None,
        "existing_sidecar_path": document_summary.get("sidecar_path"),
        "sidecar_status_message": "",
        "config_error_visible": False,
    }

    def expiry_enabled():
        try:
            return int(dialog.getControl("expiry_enabled").getState()) == 1
        except Exception:
            return False

    def chosen_expiry():
        if not expiry_enabled():
            return None
        preset_id = state["expiry_preset"]
        if preset_id == "custom":
            selected_date = dialog.getControl("custom_expiry_date").getDate()
            hour_control = dialog.getControl("custom_expiry_hour")
            minute_control = dialog.getControl("custom_expiry_minute")
            hour_24, minute = normalize_12h_time(
                hour_control.getText(),
                minute_control.getText(),
                dialog.getControl("custom_expiry_meridiem").getSelectedItem(),
            )
            # Reflect the clamped values back into the editable controls as well.
            hour_control.setText(str(hour_24 % 12 or 12))
            minute_control.setText("{:02d}".format(minute))
            custom_value = {
                "year": selected_date.Year,
                "month": selected_date.Month,
                "day": selected_date.Day,
                "hour": hour_24,
                "minute": minute,
                "second": 0,
            }
        else:
            custom_value = ""
        return expiration_to_utc(True, preset_id, custom_value)

    def continuing_existing():
        try:
            return int(dialog.getControl("continue_existing").getState()) == 1
        except Exception:
            return False

    def chosen_contacts():
        if continuing_existing():
            return []
        return list(state["selected_contact_ids"])

    def expiry_preset_changed():
        selected_index = int(dialog.getControl("expiry_preset").getSelectedItemPos())
        if 0 <= selected_index < len(EXPIRATION_PRESETS):
            state["expiry_preset"] = EXPIRATION_PRESETS[selected_index][0]
        update_page()

    def update_expiry_controls():
        on_configure_page = state["page"] == 1
        enabled = on_configure_page and expiry_enabled()
        preset_control = dialog.getControl("expiry_preset")
        preset_control.setVisible(on_configure_page)
        preset_control.setEnable(enabled)
        if on_configure_page:
            selected_index = next(
                index for index, (preset_id, _label) in enumerate(EXPIRATION_PRESETS)
                if preset_id == state["expiry_preset"]
            )
            if int(preset_control.getSelectedItemPos()) != selected_index:
                preset_control.selectItemPos(selected_index, True)
        custom = enabled and state["expiry_preset"] == "custom"
        dialog.getControl("custom_expiry_label").setVisible(custom)
        dialog.getControl("custom_expiry_date").setVisible(custom)
        dialog.getControl("custom_time_label").setVisible(custom)
        dialog.getControl("custom_expiry_hour").setVisible(custom)
        dialog.getControl("custom_expiry_minute").setVisible(custom)
        dialog.getControl("custom_expiry_meridiem").setVisible(custom)
        hint = dialog.getControl("expiry_hint")
        if not enabled:
            hint.setText("No expiration will be added to this signature.")
        elif custom:
            hint.setText("Minutes: 00–59. Hours: 1–12.")
        else:
            hint.setText("The selected expiration preset will apply to this signature.")
        hint.setVisible(on_configure_page)

    def commit_custom_time_fields():
        for name, minimum, maximum, zero_pad in (
            ("custom_expiry_hour", 1, 12, 0),
            ("custom_expiry_minute", 0, 59, 2),
        ):
            control = dialog.getControl(name)
            normalized = clamp_numeric_text(
                control.getText(), minimum, maximum, zero_pad=zero_pad
            )
            if normalized is not None and normalized != control.getText().strip():
                control.setText(normalized)

    def _selected_algorithm_ids(control_name, ids):
        control = dialog.getControl(control_name)
        try:
            positions = [int(index) for index in control.getSelectedItemsPos()]
        except Exception:
            positions = []
        return [
            ids[index] for index in positions
            if 0 <= index < len(ids)
        ]

    def _set_multi_selection(control_name, ids, selected_ids):
        control = dialog.getControl(control_name)
        indexes = tuple(
            index for index, algorithm_id in enumerate(ids)
            if algorithm_id in selected_ids
        )
        try:
            control.selectItemsPos(indexes, True)
            return
        except Exception:
            pass
        try:
            control.getModel().setPropertyValue("SelectedItems", indexes)
        except Exception:
            pass

    def selected_profile_record():
        selected_index = int(dialog.getControl("signature_profile").getSelectedItemPos())
        if 0 <= selected_index < len(profiles):
            return profiles[selected_index]
        return profiles[0]

    def selected_signing_algorithms():
        if continuing_existing():
            return []
        custom = (
            custom_profile_available
            and int(dialog.getControl("custom_profile").getState()) == 1
        )
        if custom:
            selected = (
                _selected_algorithm_ids("classical_algorithms", classical_ids)
                + _selected_algorithm_ids("post_quantum_algorithms", post_quantum_ids)
            )
        else:
            selected = [
                str(item) for item in (selected_profile_record().get("algorithms") or [])
            ]
        return list(dict.fromkeys(selected))

    def update_profile_selection():
        append_existing = state["page"] == 1 and continuing_existing()
        custom_control = dialog.getControl("custom_profile")
        custom_control.setEnable(custom_profile_available and state["page"] == 1 and not append_existing)
        custom = (
            custom_profile_available and state["page"] == 1 and not append_existing
            and int(custom_control.getState()) == 1
        )
        profile_control = dialog.getControl("signature_profile")
        profile_selector_visible = state["page"] == 1 and not append_existing and not custom
        profile_control.setVisible(profile_selector_visible)
        profile_control.setEnable(profile_selector_visible)
        dialog.getControl("profile_label").setVisible(profile_selector_visible)
        dialog.getControl("custom_profile").setVisible(state["page"] == 1 and not append_existing)
        profile = selected_profile_record()
        description = (
            "Choose a custom combination below. Select at least one post-quantum "
            "signature algorithm; every selection must be available on this Majik Key."
            if custom else str(profile.get("description") or "")
        )
        dialog.getControl("profile_description").setText(description)
        dialog.getControl("profile_description").setVisible(state["page"] == 1 and not append_existing)
        for name in (
            "classical_algorithms_label", "post_quantum_algorithms_label",
            "classical_algorithms", "post_quantum_algorithms", "core_profile_note",
        ):
            control = dialog.getControl(name)
            control.setVisible(custom)
            control.setEnable(custom)
        if state["page"] == 1 and not append_existing and not custom:
            chosen = list(profile.get("algorithms") or [])
            _set_multi_selection("classical_algorithms", classical_ids, chosen)
            _set_multi_selection("post_quantum_algorithms", post_quantum_ids, chosen)
        if state["page"] == 1 and not append_existing:
            try:
                refresh_expected_signers()
            except NameError:
                pass

    def profile_selection_changed():
        if int(dialog.getControl("custom_profile").getState()) != 1:
            selected = list(selected_profile_record().get("algorithms") or [])
            _set_multi_selection("classical_algorithms", classical_ids, selected)
            _set_multi_selection("post_quantum_algorithms", post_quantum_ids, selected)
        update_profile_selection()

    def update_expected_signer_buttons():
        available_index = int(dialog.getControl("available_contacts").getSelectedItemPos())
        selected_index = int(dialog.getControl("selected_contacts").getSelectedItemPos())
        action_control = dialog.getControl("manage_expected")
        if 0 <= selected_index < len(state["selected_contact_ids"]):
            action_control.setLabel("Remove signer")
            action_control.setEnable(True)
        elif 0 <= available_index < len(state["available_contact_ids"]):
            action_control.setLabel("Add signer")
            action_control.setEnable(True)
        else:
            action_control.setLabel("Manage contacts")
            action_control.setEnable(True)

    contact_by_id = {
        str(contact.get("id") or ""): contact for contact in contacts
    }

    public_key_search_cache = {}

    def refresh_expected_signers():
        search_query = dialog.getControl("contact_search").getText()
        normalized_query = str(search_query or "").strip()
        public_key_matches = ()
        if normalized_query and len(normalized_query) >= 8 and callable(contact_search_callback):
            if normalized_query not in public_key_search_cache:
                try:
                    found_ids = contact_search_callback(normalized_query) or ()
                    public_key_search_cache[normalized_query] = tuple(
                        dict.fromkeys(str(item) for item in found_ids if str(item))
                    )
                except Exception as error:
                    log_exception("ui.sign_wizard.public_key_search_failed", error)
                    public_key_search_cache[normalized_query] = ()
            public_key_matches = public_key_search_cache[normalized_query]
        required_algorithms = selected_signing_algorithms() or default_profile_algorithms
        compatible_contacts = eligible_expected_signer_contacts(
            contacts, required_algorithms
        )
        compatible_ids = {
            str(contact.get("id") or "") for contact in compatible_contacts
        }
        state["selected_contact_ids"] = [
            item for item in state["selected_contact_ids"] if item in compatible_ids
        ]
        matches = search_expected_signer_contacts(
            compatible_contacts,
            search_query,
            state["selected_contact_ids"],
            public_key_matches,
        )
        state["available_contact_ids"] = [
            str(contact.get("id") or "") for contact in matches
        ]
        _replace_list_items(
            dialog.getControl("available_contacts"),
            [pad_list_item(_contact_label(contact)) for contact in matches],
        )
        selected_contacts = [
            contact_by_id[item]
            for item in state["selected_contact_ids"]
            if item in contact_by_id
        ]
        _replace_list_items(
            dialog.getControl("selected_contacts"),
            [pad_list_item(_contact_label(contact)) for contact in selected_contacts],
        )
        dialog.getControl("contacts_empty").setVisible(not bool(matches))
        dialog.getControl("selected_empty").setVisible(not bool(selected_contacts))
        dialog.getControl("available_contacts").setVisible(bool(matches))
        dialog.getControl("selected_contacts").setVisible(bool(selected_contacts))
        if selected_contacts:
            dialog.getControl("signer_policy_note").setText(
                "RESTRICTED SIGNING: Only selected expected signers may append signatures."
            )
        else:
            dialog.getControl("signer_policy_note").setText(
                "OPEN SIGNING: Any compatible Majik Key may sign until the envelope is sealed."
            )
        update_expected_signer_buttons()

    def add_expected_signer():
        selected_index = int(dialog.getControl("available_contacts").getSelectedItemPos())
        available_ids = state["available_contact_ids"]
        if 0 <= selected_index < len(available_ids):
            contact_id = available_ids[selected_index]
            if contact_id not in state["selected_contact_ids"]:
                state["selected_contact_ids"].append(contact_id)
                refresh_expected_signers()

    def remove_expected_signer():
        selected_index = int(dialog.getControl("selected_contacts").getSelectedItemPos())
        selected_ids = state["selected_contact_ids"]
        if 0 <= selected_index < len(selected_ids):
            selected_ids.pop(selected_index)
            refresh_expected_signers()

    def manage_expected_signer():
        selected_index = int(dialog.getControl("selected_contacts").getSelectedItemPos())
        selected_ids = state["selected_contact_ids"]
        if 0 <= selected_index < len(selected_ids):
            remove_expected_signer()
            return
        available_index = int(dialog.getControl("available_contacts").getSelectedItemPos())
        if 0 <= available_index < len(state["available_contact_ids"]):
            add_expected_signer()
            return
        state["action"] = "manage_contacts"
        dialog.endExecute()

    def build_review():
        expiry = chosen_expiry()
        append_existing = continuing_existing()
        expected_ids = chosen_contacts()
        labels = [
            _contact_label(contact)
            for contact in contacts
            if str(contact.get("id") or "") in expected_ids
        ]
        signing_algorithms = selected_signing_algorithms()
        if not append_existing:
            if not signing_algorithms:
                raise ValueError("Choose at least one signing algorithm.")
            if not any(item.startswith("pq:") for item in signing_algorithms):
                raise ValueError("A signing profile must include at least one post-quantum signature algorithm.")
        state["signature_algorithms"] = signing_algorithms
        state["signature_profile"] = (
            "existing-envelope" if append_existing else
            ("custom" if int(dialog.getControl("custom_profile").getState()) == 1
             else str(selected_profile_record().get("id") or ""))
        )
        state["expected_contact_ids"] = expected_ids
        state["valid_until"] = expiry
        state["existing_sidecar_path"] = (
            document_summary.get("sidecar_path") if append_existing else None
        )
        expiry_display = "No expiration"
        expiry_tooltip = ""
        if expiry:
            formatted_expiry = format_relative_datetime(expiry)
            if formatted_expiry:
                expiry_display, expiry_tooltip = formatted_expiry
        signer_display = (
            "Existing allowlist retained. The selected Majik Key must match one of the pending expected signers."
            if append_existing
            else ("\n".join("•  " + label for label in labels) or "No additional expected signers (open signer policy).")
        )
        selected_names = [
            str(algorithm_by_id.get(item, {}).get("name") or item)
            for item in signing_algorithms
        ]
        if append_existing:
            profile_display = "Existing envelope profile (unchanged)"
        elif state["signature_profile"] == "custom":
            profile_display = "Custom · " + " + ".join(selected_names)
        else:
            profile_display = "{} · {}".format(
                selected_profile_record().get("label") or "Signature profile",
                " + ".join(selected_names),
            )
        review_values = {
            "account": "{}  ·  {}".format(
                account.get("label") or "Majik Key",
                str(account.get("fingerprint") or "")[:24],
            ),
            "profile": profile_display,
            "output": "Detached .mjksig sidecar next to a Signed_ file copy",
            "expiration": expiry_display,
            "expected_signers": signer_display,
        }
        for field_name, field_value in review_values.items():
            value_control = dialog.getControl("review_{}_value".format(field_name))
            set_field_value(value_control, field_value, horizontal_padding=10)
            _set(value_control.getModel(), "HelpText", expiry_tooltip if field_name == "expiration" else "")
        dialog.getControl("sign_summary").setText(
            (
                "READY TO APPEND SIGNATURE\n\n"
                "The selected local Majik Key will append a signature to the existing V2 envelope. "
                "The issuer's expected-signer allowlist is retained and only the selected sidecar is replaced atomically. "
                "The open document content must still match the original signed bytes.\n\n"
            ) if append_existing else (
                "READY TO SIGN\n\n"
                "The saved document will be copied byte-for-byte to a Signed_ output. "
                "Its detached signature will include the selected expiration and expected-signer policy. "
                "The original source document will not be overwritten.\n\n"
            )
            + "The resulting .mjksig sidecar can be sealed after all expected signers have completed."
        )

    configure_controls = (
        "profile_label", "signature_profile", "custom_profile", "profile_description",
        "classical_algorithms_label", "post_quantum_algorithms_label",
        "classical_algorithms", "post_quantum_algorithms", "core_profile_note",
        "expiry_enabled", "expiry_preset", "custom_expiry_label", "custom_time_label",
        "custom_expiry_date", "custom_expiry_hour", "custom_expiry_minute",
        "custom_expiry_meridiem", "expiry_hint", "contact_label",
        "contact_search_label", "contact_search", "available_label",
        "selected_label", "available_contacts", "selected_contacts",
        "contacts_empty", "selected_empty", "manage_expected",
        "signer_policy_note",
        "continue_info", "config_error",
    )
    pages = {
        0: ("STEP 1 OF 4  ·  CHOOSE", (
            *choose_field_controls, "choose_note",
            "continue_existing", "seal_existing", "load_existing", "load_info",
        )),
        1: ("STEP 2 OF 4  ·  CONFIGURE", configure_controls),
        2: ("STEP 3 OF 4  ·  REVIEW", tuple(review_field_controls)),
        3: ("STEP 4 OF 4  ·  SIGN", ("sign_summary",)),
    }

    def update_page():
        page = state["page"]
        dialog.getControl("step").setText(pages[page][0])
        for page_controls in pages.values():
            _set_visible(dialog, page_controls[1], False)
        _set_visible(dialog, pages[page][1], True)
        dialog.getControl("back").setVisible(page > 0)
        dialog.getControl("next").setVisible(page < 3)
        dialog.getControl("sign").setVisible(page == 3)
        dialog.getControl("cancel").setVisible(True)
        next_labels = {
            0: "Configure signature",
            1: "Review signature",
            2: "Continue to sign",
        }
        if page in next_labels:
            dialog.getControl("next").setLabel(next_labels[page])
        if page == 0:
            can_continue = bool(document_summary.get("can_continue_existing"))
            can_seal = bool(document_summary.get("can_seal_existing"))
            can_load = callable(load_sidecar_callback)
            dialog.getControl("continue_existing").setVisible(can_continue)
            dialog.getControl("continue_existing").setEnable(can_continue)
            dialog.getControl("seal_existing").setVisible(can_seal)
            dialog.getControl("seal_existing").setEnable(can_seal)
            dialog.getControl("load_existing").setVisible(can_load)
            dialog.getControl("load_info").setVisible(can_load)
            if state.get("sidecar_status_message"):
                dialog.getControl("load_info").setText(state["sidecar_status_message"][:420])
            elif document_summary.get("sidecar_path") and document_summary.get("has_sidecar"):
                dialog.getControl("load_info").setText(
                    "Detected adjacent sidecar: {}".format(document_summary.get("sidecar_path"))
                )
        update_expiry_controls()
        if page == 1:
            append_existing = continuing_existing()
            update_profile_selection()
            custom = (
                custom_profile_available
                and int(dialog.getControl("custom_profile").getState()) == 1
            )
            profile_controls = (
                "profile_label", "signature_profile", "custom_profile",
                "profile_description", "classical_algorithms_label",
                "post_quantum_algorithms_label", "classical_algorithms",
                "post_quantum_algorithms", "core_profile_note",
            )
            for name in profile_controls:
                if name in ("profile_label", "signature_profile"):
                    visible = not append_existing and not custom
                elif name == "custom_profile":
                    visible = not append_existing
                elif name in (
                    "classical_algorithms_label", "post_quantum_algorithms_label",
                    "classical_algorithms", "post_quantum_algorithms", "core_profile_note",
                ):
                    visible = not append_existing and custom
                else:
                    visible = not append_existing
                dialog.getControl(name).setVisible(visible)
            contact_controls = (
                "contact_label", "contact_search_label", "contact_search",
                "available_label", "selected_label", "available_contacts",
                "selected_contacts", "contacts_empty", "selected_empty",
                "manage_expected", "signer_policy_note",
            )
            for name in contact_controls:
                dialog.getControl(name).setVisible(not append_existing)
            dialog.getControl("continue_info").setVisible(append_existing)
            inspection = document_summary.get("envelope_inspection") or {}
            if append_existing:
                contact_by_fingerprint = {
                    str(contact.get("fingerprint") or ""): str(contact.get("label") or "Trusted contact")
                    for contact in contacts
                }
                signed = inspection.get("signed_signers") or []
                pending = inspection.get("pending_signers") or []
                def format_signer(item, state_label):
                    signer_id = str(item.get("signer_id") or "unknown")
                    label = contact_by_fingerprint.get(signer_id, signer_id[:18])
                    return "{} · {}".format(state_label, label)
                signer_state = ["SIGNED"] + [format_signer(item, "✓") for item in signed]
                signer_state += ["PENDING"] + [format_signer(item, "○") for item in pending]
                dialog.getControl("continue_info").setText("\\n".join(signer_state)[:900])
            else:
                refresh_expected_signers()
            dialog.getControl("seal_existing").setVisible(bool(document_summary.get("can_seal_existing")))
        if page == 1:
            dialog.getControl("config_error").setVisible(
                bool(state.get("config_error_visible"))
            )
        else:
            dialog.getControl("config_error").setVisible(False)
            state["config_error_visible"] = False

        append_existing = continuing_existing() if page == 1 else False
        configure_state = {
            "expiration_enabled": expiry_enabled(),
            "custom_expiry": state["expiry_preset"] == "custom",
            "custom_profile": page == 1 and not append_existing
            and custom_profile_available
            and int(dialog.getControl("custom_profile").getState()) == 1,
            "continuing_existing": append_existing,
            "continue_info": dialog.getControl("continue_info").getText(),
            "error_visible": bool(state.get("config_error_visible")),
        }
        choose_state = {
            "document": display_name,
            "location": display_path,
            "size": size_line,
            "note": choose_note,
            "can_continue": bool(document_summary.get("can_continue_existing")),
            "can_seal": bool(document_summary.get("can_seal_existing")),
            "load_existing": callable(load_sidecar_callback),
        }
        review_fields = {
            field_name: dialog.getControl("review_{}_value".format(field_name)).getText()
            for field_name in ("account", "profile", "output", "expiration", "expected_signers")
        }
        geometry = sign_wizard_page_geometry(
            page,
            configure_state=configure_state,
            choose_state=choose_state,
            review_fields=review_fields,
        )
        footer_y = geometry["footer_y"]
        control_bounds = dict(geometry["content_bounds"])
        control_bounds.update({
            "back": (14, footer_y, 100, 34),
            "next": (382, footer_y, 132, 34),
            "sign": (382, footer_y, 132, 34),
            "cancel": (524, footer_y, 82, 34),
        })
        wizard_shell.set_page_geometry(
            geometry["width"], geometry["height"], control_bounds
        )

    def load_existing_sidecar():
        if not callable(load_sidecar_callback):
            return
        try:
            loaded = load_sidecar_callback()
            if not loaded:
                return
            if not isinstance(loaded, dict) or not loaded.get("sidecar_path"):
                raise ValueError("The selected sidecar could not be inspected.")
            document_summary["sidecar_path"] = loaded["sidecar_path"]
            document_summary["has_sidecar"] = True
            document_summary["envelope_inspection"] = loaded.get("envelope_inspection") or {}
            document_summary["can_continue_existing"] = loaded.get("can_continue_existing") is True
            document_summary["can_seal_existing"] = loaded.get("can_seal_existing") is True
            state["existing_sidecar_path"] = loaded["sidecar_path"]
            dialog.getControl("continue_existing").setState(
                1 if document_summary["can_continue_existing"] else 0
            )
            dialog.getControl("continue_existing").setEnable(
                document_summary["can_continue_existing"]
            )
            dialog.getControl("seal_existing").setEnable(
                document_summary["can_seal_existing"]
            )
            message = str(loaded.get("load_message") or "")
            inspection = document_summary["envelope_inspection"]
            if document_summary["can_continue_existing"]:
                pending_count = int(inspection.get("pending_signer_count") or 0)
                message = "Loaded {} · {} pending signer(s). Enable Continue existing to append your signature.".format(
                    loaded["sidecar_path"], pending_count
                )
            elif document_summary["can_seal_existing"]:
                message = "Loaded {} · complete and ready for the original issuer to seal.".format(
                    loaded["sidecar_path"]
                )
            elif not message:
                if inspection.get("is_sealed") is True:
                    message = "This envelope is already sealed and cannot accept more signatures."
                elif int(inspection.get("pending_signer_count") or 0) == 0:
                    message = "All expected signers have completed. Only the original issuer can seal this envelope."
                else:
                    message = "This envelope is not ready for the selected signing account."
            state["sidecar_status_message"] = message
            dialog.getControl("load_info").setText(message[:420])
            update_page()
        except Exception as error:
            log_exception("ui.sign_wizard.sidecar_load_failed", error)
            state["sidecar_status_message"] = str(error)
            dialog.getControl("load_info").setText(str(error)[:420])
            dialog.getControl("config_error").setText(str(error)[:420])
            dialog.getControl("config_error").setVisible(True)
            state["config_error_visible"] = True
            update_page()

    def go_next():
        if state["page"] == 1:
            try:
                build_review()
                dialog.getControl("config_error").setText("")
                dialog.getControl("config_error").setVisible(False)
                state["config_error_visible"] = False
            except ValueError as error:
                dialog.getControl("config_error").setText(str(error))
                dialog.getControl("config_error").setVisible(True)
                state["config_error_visible"] = True
                update_page()
                return
        state["page"] = min(3, state["page"] + 1)
        update_page()

    def go_back():
        state["page"] = max(0, state["page"] - 1)
        update_page()

    callbacks = _wizard_action_callbacks(
        state, go_back, go_next, update_expiry_controls
    )
    callbacks["manage_expected"] = manage_expected_signer
    callbacks["load_existing"] = load_existing_sidecar
    listeners = []

    def execute_wizard():
        # Commit numeric time values on Enter and when focus leaves either field.
        for name in ("custom_expiry_hour", "custom_expiry_minute"):
            control = dialog.getControl(name)
            action_listener = _live_listener(
                commit_custom_time_fields, "commit {}".format(name)
            )
            focus_listener = _live_focus_listener(
                commit_custom_time_fields, "focus loss {}".format(name)
            )
            listeners.extend((action_listener, focus_listener))
            control.addActionListener(action_listener)
            control.addFocusListener(focus_listener)

        # Keep every UNO listener alive for the modal dialog and inside the
        # disposal guard. A registration failure must never strand a native window.
        for name in ("back", "next"):
            listener = _live_listener(callbacks[name], "sign wizard {}".format(name))
            listeners.append(listener)
            dialog.getControl(name).addActionListener(listener)

        expiry_listener = _live_item_listener(
            update_page, "sign wizard expiration toggle"
        )
        listeners.append(expiry_listener)
        dialog.getControl("expiry_enabled").addItemListener(expiry_listener)

        search_listener = _live_text_listener(
            refresh_expected_signers, "expected signer search"
        )
        listeners.append(search_listener)
        dialog.getControl("contact_search").addTextListener(search_listener)

        expiry_preset_listener = _live_item_listener(
            expiry_preset_changed, "sign wizard expiration preset"
        )
        listeners.append(expiry_preset_listener)
        dialog.getControl("expiry_preset").addItemListener(expiry_preset_listener)

        signature_profile_listener = _live_item_listener(
            profile_selection_changed, "signature profile preset"
        )
        custom_profile_listener = _live_item_listener(
            lambda: update_page(), "custom signature profile toggle"
        )
        classical_selection_listener = _live_item_listener(
            refresh_expected_signers, "classical signature selection"
        )
        post_quantum_selection_listener = _live_item_listener(
            refresh_expected_signers, "post-quantum signature selection"
        )
        listeners.extend((
            signature_profile_listener, custom_profile_listener,
            classical_selection_listener, post_quantum_selection_listener,
        ))
        dialog.getControl("signature_profile").addItemListener(signature_profile_listener)
        dialog.getControl("custom_profile").addItemListener(custom_profile_listener)
        dialog.getControl("classical_algorithms").addItemListener(classical_selection_listener)
        dialog.getControl("post_quantum_algorithms").addItemListener(post_quantum_selection_listener)

        def available_selection_changed():
            if int(dialog.getControl("available_contacts").getSelectedItemPos()) >= 0:
                dialog.getControl("selected_contacts").selectItemPos(-1, True)
            update_expected_signer_buttons()

        def selected_selection_changed():
            if int(dialog.getControl("selected_contacts").getSelectedItemPos()) >= 0:
                dialog.getControl("available_contacts").selectItemPos(-1, True)
            update_expected_signer_buttons()

        available_selection_listener = _live_item_listener(
            available_selection_changed, "available signer selection"
        )
        selected_selection_listener = _live_item_listener(
            selected_selection_changed, "selected signer selection"
        )
        listeners.extend((available_selection_listener, selected_selection_listener))
        dialog.getControl("available_contacts").addItemListener(available_selection_listener)
        dialog.getControl("selected_contacts").addItemListener(selected_selection_listener)

        available_mouse_listener = _live_mouse_listener(
            add_expected_signer, "double-click add expected signer"
        )
        selected_mouse_listener = _live_mouse_listener(
            remove_expected_signer, "double-click remove expected signer"
        )
        listeners.extend((available_mouse_listener, selected_mouse_listener))
        dialog.getControl("available_contacts").addMouseListener(available_mouse_listener)
        dialog.getControl("selected_contacts").addMouseListener(selected_mouse_listener)

        for name in ("manage_expected", "load_existing", "back", "next"):
            if name in ("back", "next"):
                continue
            listener = _live_listener(callbacks[name], "sign wizard {}".format(name))
            listeners.append(listener)
            dialog.getControl(name).addActionListener(listener)

        for name in ("sign", "cancel", "seal_existing"):
            dialog.getControl(name).addActionListener(
                _listener(dialog, callbacks[name], context, frame, "sign wizard {}".format(name))
            )

        update_profile_selection()
        refresh_expected_signers()
        update_page()
        dialog.execute()
        return dict(state)

    return _execute_with_disposal(dialog, execute_wizard)
