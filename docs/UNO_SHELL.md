# Native LibreOffice UNO Shell

## Source and registration

- `extension/Addons.xcu` contributes the Majik Signature menu.
- `extension/ProtocolHandler.xcu` maps the custom URL scheme to the Python dispatch component.
- `extension/META-INF/manifest.xml` registers the configuration and Python component, plus the native bridge executable.
- `extension/python/majik_signature/component.py` implements the UNO protocol handler.
- `ui_thread.py` marshals actions onto LibreOffice's VCL/UI event loop through `com.sun.star.awt.AsyncCallback`.
- `ui.py`, `account_ui.py`, `trusted_signer_ui.py`, `sign_ui.py`, `verify_ui.py`, and `result_ui.py` implement the native panels.

## Menu locations and quick-action availability

The extension retains its own **Majik Signature** top-level menu with Open Majik Signature, Manage Keys, and About. It also contributes a nested **File → Digital Signatures → Majik Signature** menu through LibreOffice's menu-merging registration. The nested submenu contains:

1. Sign
2. Verify
3. Seal
4. Separator
5. Open Majik Signature
6. Manage Keys
7. About

The merge path follows LibreOffice's File-menu command (`.uno:PickList`) into the existing Digital Signatures popup (`.uno:SignaturesMenu`) and inserts the new submenu after the native Sign PDF entry (`.uno:SignPDF`). Because the merge point ends at an item inside that popup, `AddAfter` places Majik Signature inside **Digital Signatures**, rather than alongside it in the File menu. `AddPath` remains the fallback if a module's menu definition does not expose that exact path. The merge does not replace the File menu or the original Majik Signature top-level menu. The child entries use equal-length ordered internal keys (`m01` through `m07`). LibreOffice's configmgr set implementation enumerates entries by key length first, then lexicographically, so keeping every key exactly three characters makes the numeric order deterministic. The keys preserve the intended Sign, Verify, Seal, separator, Open, Manage Keys, About sequence.

The Sign command is available for writable supported documents even when they have not yet been saved. In that case, a confirmation appears first; only after the user agrees does LibreOffice's native Save As dialog open. The signing wizard is not shown unless Save As completes and the document has a local file URL. Existing saved documents do not receive this extra prompt; pending edits are persisted by the signing adapter before the new detached signature is created.

Verify is enabled only for a saved, unchanged supported local document. Seal is enabled only when the current document has a valid adjacent .mjksig that is unsealed, has no pending expected signers, and identifies the selected unlocked local account as the original issuer with the required hybrid signing profile. Seal eligibility is evaluated only when the local bridge is already running; opening the Home panel initializes it.
## Implemented shell behavior

The shell connects to one persistent Rust bridge process. The native account manager supports local account list/select, create, direct phrase restore, supported imports, rename, unlock, lock, and removal. The Home panel provides a local-key selector and Sign, Verify, Seal, Manage Keys, Manage Contacts, and About actions.

The signing wizard follows Choose → Configure → Review → Sign. It supports:

- Saved local Writer, Calc, Impress, and Draw documents at the adapter layer.
- New detached signing and explicit loading of a separate existing `.mjksig` envelope.
- Expected-signer contact selection/search and sequential signer append.
- Issuer-only sealing after all expected signers have completed.
- Expiry presets and editable custom local date/time.
- 12-hour input with hour clamped to 1–12 and minute clamped to 00–59; the minute dropdown uses five-minute intervals, while manual minute input remains possible.
- A review page that displays expiry relatively, with the absolute local date/time in hover help.

The verification panel offers TOFU, local Majik Key account, or trusted-contact modes and can recover a moved/renamed sidecar for one verification attempt. Result cards display signer state, technical details in structured tables, and relative date/time labels with absolute local timestamps on hover.

The project owner has confirmed that the extension installs and that signing and verification work in Writer and Calc in a real LibreOffice installation. Impress and Draw are implemented at the adapter layer but still need interactive testing.

## Dialog sizing and display

Dialogs use LibreOffice's taskbar-aware work area. A panel is limited to 80% of the usable work-area width and height. When the requested size exceeds that cap, its control positions, sizes, and fonts are scaled together before peer creation, then the dialog is centered in the usable work area. This is designed to keep wizard navigation above the taskbar and to avoid native controls extending past the desktop bounds.

Timestamp presentation uses a small Python-standard-library formatter rather than Luxon/Moment or a third-party Python dependency. It parses ISO timestamps, converts them to the local display timezone, renders relative labels (for example, “9 mins ago”), and attaches the absolute date/time as UNO HelpText for hover display. Month names and 12/24-hour clock style follow available locale data. The signed timestamp source remains the local system clock; hover details are display formatting, not a trusted timestamp.

## UI-thread and native peer behavior

Protocol-handler `dispatch()` calls must not create or execute native controls on the dispatch callback thread. The handler posts menu actions through `com.sun.star.awt.AsyncCallback`, and the callback performs bridge access and dialog creation on LibreOffice's UI event loop.

The handler retains the `XFrame` supplied by `XInitialization`. It checks whether the frame container exposes the `XWindowPeer.getToolkit()` capability. When it does not, a null parent is passed to `XControl.createPeer()`; the LibreOffice API contract makes the toolkit desktop window the fallback parent.

Before `createPeer()`, the dialog receives verified pixel bounds converted from AppFont units through LibreOffice's own conversion API. Native peer bounds are checked after creation; unexpected dimensions are repaired once and then rejected if they still do not match. This guards against entering the modal paint loop with invalid native bounds.

## Bridge and secret boundary

The UNO client launches the fixed executable inside the installed extension package and never searches PATH or invokes a shell. It uses versioned JSONL over stdin/stdout. Stderr is not surfaced as protocol output; logs must not contain file contents, recovery words, passphrases, or key material.

Python owns UI and document lifecycle only. Rust owns account derivation, vault encryption, key material, streaming file operations, envelope handling, signing, sealing, and cryptographic verification. Python cannot guarantee full memory zeroization of immutable strings or parser copies.

## Current validation

The active CI workflows run the Python/UNO shell unit tests and Rust bridge checks on Windows and Ubuntu. They do not currently launch a GUI LibreOffice session or execute the scripts under `tests/integration/`.

The project owner has confirmed a successful installed-build workflow for Writer and Calc. The following still require recorded interactive evidence:

- Impress and Draw signing/verification.
- Representative actual office files/formats for every declared module.
- Multiple screen resolutions, scaling factors, and taskbar placements.
- Keyboard navigation, focus order, file picker behavior, screen-reader labels, and tooltip rendering across supported LibreOffice versions.

## Suggested manual smoke test

1. Install the OXT into a clean LibreOffice profile and restart LibreOffice.
2. Open Home, verify the account selector, and confirm selecting an account does not unlock it.
3. Open Manage Keys and exercise account create, phrase restore, supported imports, rename, unlock, lock, and removal with synthetic test accounts.
4. Sign and verify a saved Writer document; confirm the original source remains unchanged.
5. Repeat sign and verify with a saved Calc document.
6. Create an envelope with expected signers, append as an authorized signer from a separately stored sidecar, and confirm unauthorized signers are rejected.
7. Seal a completed envelope as its original issuer; confirm the unsealed sidecar remains available.
8. Verify the document with TOFU, account, and trusted-contact modes. Confirm integrity-only is not labeled identity-trusted.
9. Verify an altered document fails and a moved sidecar can be selected explicitly.
10. Check custom expiry clamping, minute-step choices, relative timestamp labels, and absolute hover text.
11. Repeat in Impress and Draw before adding those modules to the release-tested matrix.
12. Test smaller screens, high-DPI scaling, keyboard-only use, and long paths/contact labels.
