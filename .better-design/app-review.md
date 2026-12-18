# Whole-app native UI audit

**Project:** Majik Signature for LibreOffice  
**Audit type:** source-level review plus Better Design copy checks  
**Date:** 2026-12-17  
**Repository scope:** 89 tracked paths; native interface modules under `extension/python/majik_signature/` and their Python tests.

## Coverage inventory

| Product area | Entry points / screens reviewed |
|---|---|
| Home and launch | `ui.py`, `component.py`: Home panel, account selector, Sign / Verify / Seal, management links |
| Document signing | `sign_ui.py`: Choose, Configure, Review, Sign; `result_ui.py`: Signature created |
| Signature sealing | `component.py`, `result_ui.py`: sidecar selection/issuer flow and Signature sealed |
| Signature verification | `verify_ui.py`: verification-source selection; `result_ui.py`: integrity, identity, signer, seal and technical results |
| Account management | `account_ui.py`: account list, native forms, recovery phrase reveal and confirmation |
| Trusted contacts | `trusted_signer_ui.py`: contact list, import/export, removal confirmation |
| Startup and support | `startup_ui.py`, `ui.py`, `uno_helpers.py`: startup overlay, information/error/diagnostic dialogs |
| Shared foundations | `ui.py`, `field_ui.py`, `time_format.py`: host theme, control construction, field/value presentation and formatting |

A product flow map with component references is maintained in `.better-design/feature-map.json`.

## Design system and consistency findings

| Finding | Severity | State | Source / change |
|---|---|---|---|
| Signing, sealing and verification results used different text scales. | Serious | Fixed | `result_ui.py`: all three now use the 1.6x summary type scale and responsive geometry. |
| Field/value pairs were implemented separately and did not share horizontal value padding. | Serious | Fixed | `field_ui.py`: one native field/value builder creates a secondary surface and inset value text; used by Step 1, Step 3 and result summaries. |
| Step 3 review summary used multiline text blocks instead of the clearer Step 1 label/value rhythm. | Moderate | Fixed | `sign_ui.py`: account, profile, output, expiration and expected signers are shared field/value pairs. |
| Technical details exposed redundant `Signing Result` wrapper names and opaque list-count values. | Moderate | Fixed | `result_ui.py` and `field_ui.py`: result-root wrappers are removed and record/list values are summarized with identity/status information. |
| File size in Step 1 was shown as raw bytes. | Moderate | Fixed | `field_ui.py`: binary KB/MB/GB display, at most two decimal places, minimum unit KB, and `<0.01 KB` for very small files. |
| Expiration choices and signer list items had little horizontal breathing room. | Minor | Fixed | `sign_ui.py`: padded option/item labels use non-breaking-space insets. |
| Editable custom hour/minute values were normalized only at the final Continue action. | Moderate | Fixed | `sign_ui.py`: Enter and focus loss now clamp hour to 1–12 and minute to 0–59 immediately; final validation remains as a second guard. |
| Some account/contact forms are intentionally input/list workflows and do not use a read-only field/value row. | Informational | Retained | `account_ui.py`, `trusted_signer_ui.py`: retain native label/input and list semantics rather than coercing editable controls into display-only surfaces. |
| Result tables and signer lists need interactive visual review at different work-area and DPI sizes. | Validation gap | Open | Requires a running LibreOffice session and native screenshots/control trees. |

## Reusable component contract

`field_ui.py:add_field_value_pair` is the common primitive for read-only metadata:

1. A fixed label column with stable alignment.
2. One value control that owns the host-theme secondary background.
3. Horizontal padding embedded in the value text using narrow non-breaking spaces; no separate overlapping background control is created.
4. Shared type descriptors, helper text and line-wrapping options.

Editable inputs, dropdowns, list boxes, buttons and status tables remain native UNO controls. The helper is not used to disguise interactive fields as read-only values.

## Better Design checks

| Screen / flow | Result | Notes |
|---|---|---|
| Signing wizard — Choose | Pass | 3 visible fields; 24 words; about 11 seconds estimated. |
| Signing wizard — Configure | Pass | 3 baseline fields; expiration custom controls are conditional; one contextual signer action is counted once. 28 words; about 12 seconds estimated. |
| Signing wizard — Review | Pass | Read-only rows were treated as records, not editable form inputs. 13 words; about 4 seconds estimated. |
| Signing success | Pass | Read-only rows treated as records; Close treated as the standard modal dismissal, not a task action. 24 words; about 14 seconds estimated. |
| Sealing and verification results | Pass | Read-only summary rows and technical detail are treated as records. 20 words; about 10 seconds estimated. |

These are text-comprehension heuristics, not user studies or rendered UI approvals. The signing success check counts task actions and treats the standard modal Close button as a dismissal control; the actual panel still exposes Seal signature, Open Signature Folder and Show technical details when applicable.

## Accessibility and visual validation status

The source continues to use native UNO label, edit, list, checkbox and button controls; the existing host-theme adapter maps semantic colors to LibreOffice `XStyleSettings`, including dark and high-contrast palettes. The new value surfaces use the same theme mapping as existing secondary surfaces.

**Not measured in this audit:**
- Native screen-reader names, reading order, announcements and focus return.
- Keyboard-only traversal and Enter/Space behavior in a running LibreOffice build.
- Actual control rendering, text clipping and line wrapping on Windows and Linux.
- Small work areas, high-DPI display scaling and large application fonts.
- LibreOffice light, dark, automatic and high-contrast visual screenshots.
- Native spacing measurements from live control trees.

Better Design's `inspect_spacing` native-state measurement requires an `axe describe-ui` tree or a native accessibility/control dump from the running app. No such runtime capture was available in this source-only pass, so no visual-spacing score is claimed.

## Validation follow-up

GitHub Actions **UNO shell checks** passed on both `ubuntu-latest` and `windows-latest` on commit `f689427847b446917549fea5d03db98d3e3b8e5b`: [run #12](https://github.com/Majikah-Dev-Test/majik-signature-libre-office/actions/runs/49964706941). Python compilation, all 239 Python tests, and extension XML validation passed on both platforms. This validates source and tests; it does not close the native GUI validation gaps listed above.


## Follow-up: value visibility and timestamp source labels

A report of blank field values identified a potential flaw in the previous shared component: it inserted a separate filled background control in the same area as the value text control. The component has been changed to use only a label control and one background-filled value control. Horizontal padding is now part of the value text, and dynamic Step 3 updates go through the same padded-value setter. Step 1, Step 3, result summaries and technical-detail rows all use this single-control pattern.

Verification time-source labels are normalized to **Local Clock** or **Majikah Timestamp** in both signer-status rows and technical metadata.


## Follow-up: reusable native component system and wizard shell

**Date:** 2026-12-17  
**Branch:** `refactor/dry-native-ui-components`

The repeated UNO construction patterns identified in the next source audit have been consolidated in `ui_components.py`:

| Shared primitive | Contract | Adopted by |
|---|---|---|
| `add_button` | Primary, secondary, quiet and danger variants; explicit enabled/default/help-text/font options | Home, signing wizard, account forms and manager, trusted-contact manager, verification, result and utility dialogs |
| `add_dropdown` | Native ListBox or editable ComboBox with consistent theme, padding, dropdown count and help text | Signing expiration presets and editable hour/minute controls; verification mode |
| `add_list_item_selector` | Bounded native list viewport; row capacity is independent of later item replacement | Home account picker, account manager, trusted-contact manager, expected signers, verification account and contact |
| `add_title`, `add_heading`, `add_description`, `add_text` | Shared typography roles while allowing screen-specific fonts, colors, wrapping and alignment | Home, startup overlay, signing wizard, verification, account/contact managers, result and utility dialogs |
| `WizardShell` | Centralizes page content bounds and sizes/recenters the existing native peer to the current page geometry | Four-stage signing wizard |

List rows remain in the native UNO list model; the component caps the control's height and row capacity rather than adding an expanding list of child controls. The signing wizard's two expected-signer lists reserve the full 96-AppFont-unit viewport before asynchronous/search results are populated, avoiding a tiny empty-state control that later clips the list. Verification uses bounded 104-unit list viewports.

Verification now provides separate live search fields for Majik Key accounts and trusted signer contacts. Search ranks case-insensitive name exact/prefix/substring/fuzzy matches, then key/fingerprint exact/prefix/substring matches while preserving identifier case. Fuzzy identifier matching is stricter than name matching. Search never selects a result automatically; a user must explicitly select the intended account/contact before Verify is enabled. The filtered row-to-record mapping is retained so the selected bridge identity is the same record shown in the list.

The Home, startup, account, trusted-contact, signing, verification, result and utility dialog modules now use the shared typography roles; all targeted button construction routes through `add_button`, and all repeated account/contact/expected-signer pickers route through the bounded selector factory. Existing field/value rows remain on `field_ui.py`.

### Comprehension-check notes

Better Design's copy checks read the Wizard and Verification controls across their conditional states as a single set of actions, which over-counts navigation buttons that are never visible together. Only one wizard forward action is visible per step (Continue or Sign), and identity-management actions appear only when their corresponding account/contact set is empty. Those alternatives were retained because they are distinct task paths. The Home panel is intentionally an action hub; it retains Sign, Verify and Seal as primary workflows and groups account/contact/support utilities below them. This check is a copy heuristic, not proof that the action hierarchy is optimal.

### Source validation status

Added unit coverage for bounded selector geometry, reserved viewports, name fuzzy matching, case-sensitive key matching and filtered verification empty states. The PR's UNO shell workflow runs Python compilation, the full Python test suite and extension XML validation on both `windows-latest` and `ubuntu-latest`; see the [PR checks](https://github.com/Majikah-Dev-Test/majik-signature-libre-office/pull/2/checks) for the result on the latest branch head.

**Still requires a running LibreOffice session:** actual screenshots and native control-tree measurements for Home, each wizard step, account/contact management, verification modes and result dialogs at standard/high-DPI/small-work-area sizes; keyboard and screen-reader checks; confirmation that native list scrolling and the wizard's direct peer resize look correct on both Windows and Linux. No claim of rendered visual approval is made until those captures are available.


## Follow-up: dropdown interactivity and button typography

**Date:** 2026-12-17

The shared dropdown factory previously applied `ReadOnly=True` to every dropdown. LibreOffice exposes a `ReadOnly` property on ListBox models as well as ComboBox models, but on a selection-only ListBox dropdown that blocks changing the selected item. The verification-mode and expiration-preset dropdowns were both affected. The factory now explicitly keeps ListBox dropdowns enabled and writable for selection; ComboBoxes retain read-only text entry when they are not editable.

The signature-expiration preset remains intentionally disabled until **Set signature expiration** is checked. Its help text now explains that dependency.

Shared buttons now use an 11-unit default font, while result-panel actions use a 12-unit base font before the existing result typography scale. This makes Wizard and result actions visually closer to the surrounding headings and content while preserving per-dialog font overrides.

Regression coverage now checks:
- ListBox dropdowns are enabled and not read-only.
- Non-editable ComboBoxes remain read-only to free typing while keeping their drop-down enabled.
- Editable time ComboBoxes remain editable.
- Shared buttons use the standard readable font and respect custom font overrides.
- Signing and verification result actions use the larger result-button font.


## Follow-up: reusable searchable lists for key and contact management

**Date:** 2026-12-17

The search field and fuzzy matcher were already shared primitives, but live filtering, list replacement, listener lifetime and visible-to-source selection mapping were still implemented inside the verification panel. These responsibilities are now consolidated in a reusable `SearchableList` component.

The component provides a consistent search field, bounded native list, no-results state and live text listener. It ranks name matches case-insensitively, searches public key/fingerprint identifiers without changing their case, preserves the original source index for each displayed row, and does not silently choose a different record when the current selection is filtered out.

The component is now used in:
- **Manage Keys:** search account names, fingerprints, account/key identifiers and available-key metadata.
- **Manage Contacts:** search contact names, fingerprints, signer IDs, public-key identifiers and algorithm metadata.
- **Verify:** reuse the same searchable-list behavior for both the local account and trusted-contact selectors.

Regression tests cover original-index mapping, empty-query behavior, the shared component factory, and use across all three screens. Native LibreOffice visual, typing, list-scroll and selection interaction checks still require a running desktop session.
