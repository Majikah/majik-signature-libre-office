# UNO Shell Implementation

## Package structure

- extension/Addons.xcu contributes the Majik Signature menu to the LibreOffice menu bar.
- extension/ProtocolHandler.xcu maps the custom command URL scheme to the Python dispatch component.
- extension/META-INF/manifest.xml registers the Addons configuration and Python component.
- extension/python/majik_signature/component.py implements the UNO protocol handler.
- extension/python/majik_signature/ui.py renders native dialogs and handles basic menu actions.

## Development status

The UNO shell now connects to one persistent Rust bridge process. Its native account manager supports listing/selecting local accounts, unlocking/locking accounts, creating new 12/24-word accounts with a three-word recovery confirmation, restoring a user-supplied phrase, and importing the Rust bridge's supported files. Account creation, import, key derivation, validation, encryption, and storage remain Rust operations; Python is only the UI and JSONL transport layer. The extension package must include the platform-matched bridge binary at `bridge/bin/<os>-<arch>/majik-signature-office-bridge[.exe]`; binary staging and OXT packaging are still pending. PNG support is still explicitly rejected by the Rust bridge.

## Manual smoke test target

1. Build/install the extension package in a disposable LibreOffice profile.
2. Open Writer, Calc, or Impress and locate Majik Signature in the menu bar.
3. Open the dashboard and verify the warm background, orange wordmark, and text hierarchy.
4. Open Manage Keys. With a correctly staged bridge binary, verify the account list is populated and Create Key, Enter Phrase, Import, Select, Unlock, and Lock actions behave as documented. Without a staged binary, verify a clear bridge-unavailable message is shown.
5. Verify Sign Document and Verify Document remain visibly disabled in the dashboard.
6. Open About and close each dialog using the button and window close control.
7. Repeat with Fira Sans installed and unavailable; both cases must remain legible.

The repository does not yet contain an automated LibreOffice headless installation test. Add one once a reproducible .oxt build target is introduced.


## Bridge process and session behavior

The Python client resolves the extension installation directory through LibreOffice's PackageInformationProvider and launches only the fixed in-package executable. It uses `shell=False`, a fixed argument list, `stdin/stdout` JSONL, and discards stderr rather than exposing bridge diagnostics in the UI. One child process is reused for the LibreOffice Python runtime so unlock state survives multiple UI actions. On Python runtime shutdown the client sends `shutdown`; the Rust bridge locks all loaded accounts before exit. The source assumes a staged helper in `bridge/bin/<os>-<arch>/` and reports the missing-binary condition rather than falling back to PATH.
