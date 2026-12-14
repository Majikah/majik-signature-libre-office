# UNO Shell Implementation

## Package structure

- extension/Addons.xcu contributes the Majik Signature menu to the LibreOffice menu bar.
- extension/ProtocolHandler.xcu maps the custom command URL scheme to the Python dispatch component.
- extension/META-INF/manifest.xml registers the Addons configuration and Python component.
- extension/python/majik_signature/component.py implements the UNO protocol handler.
- extension/python/majik_signature/ui.py renders native dialogs and handles basic menu actions.

## Development status

The UNO shell connects to one persistent Rust bridge process. Its native account manager supports listing/selecting local accounts, unlocking/locking accounts, creating new 12/24-word accounts with a three-word recovery confirmation, restoring a user-supplied phrase, and importing the Rust bridge's supported files. The dashboard enables Sign Document only when the selected account is unlocked and contains both default hybrid signing keys. The first signing flow supports saved, local Writer documents: it stores pending edits, rejects remote/read-only/unsaved documents, and asks Rust to sign the exact source bytes into a detached `.mjksig` sidecar. Existing sidecars are not overwritten and the original file is not rewritten. Account creation, key derivation, import validation, encryption, storage, file streaming, and signature generation remain Rust operations; Python is the UI and document-state adapter only. The matching native binary is packaged at `bridge/bin/<os>-<arch>/` by the OXT build. PNG support is still explicitly rejected by the Rust bridge.

## Manual smoke test target

1. Build/install the extension package in a disposable LibreOffice profile.
2. Open Writer, Calc, or Impress and locate Majik Signature in the menu bar.
3. Open the dashboard and verify the warm background, orange wordmark, and text hierarchy.
4. Open Manage Keys. Verify Create Key, Enter Phrase, Import, Select, Unlock, and Lock actions behave as documented.
5. Verify Sign Document and Verify Document remain visibly disabled in the dashboard.
6. Sign a saved Writer document. Confirm pending edits are saved, an adjacent .mjksig sidecar is created, the original file bytes remain unchanged, and a second signing attempt does not overwrite that sidecar.
7. Confirm unsaved, read-only, remote, and non-Writer documents produce actionable messages.
8. Open About and close each dialog using the button and window close control.
9. Repeat with Fira Sans installed and unavailable; both cases must remain legible.

The packaging workflow installs the OXT and resolves the Home protocol handler through headless LibreOffice on Linux. Signing is covered by Rust SDK verification tests and Python document-adapter tests; an interactive GUI signing pass remains a release gate.


## Bridge process and session behavior

The Python client resolves the extension installation directory through LibreOffice's PackageInformationProvider and launches only the fixed in-package executable. It uses `shell=False`, a fixed argument list, `stdin/stdout` JSONL, and discards stderr rather than exposing bridge diagnostics in the UI. One child process is reused for the LibreOffice Python runtime so unlock state survives multiple UI actions. On Python runtime shutdown the client sends `shutdown`; the Rust bridge locks all loaded accounts before exit. The source assumes a staged helper in `bridge/bin/<os>-<arch>/` and reports the missing-binary condition rather than falling back to PATH.
