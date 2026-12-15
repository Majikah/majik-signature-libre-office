# UNO Shell Implementation

## Package structure

- extension/Addons.xcu contributes the Majik Signature menu to the LibreOffice menu bar.
- extension/ProtocolHandler.xcu maps the custom command URL scheme to the Python dispatch component.
- extension/META-INF/manifest.xml registers the Addons configuration and Python component.
- extension/python/majik_signature/component.py implements the UNO protocol handler.
- extension/python/majik_signature/ui_thread.py marshals protocol commands onto LibreOffice's VCL/UI event loop through `com.sun.star.awt.AsyncCallback`.
- extension/python/majik_signature/ui.py renders native dialogs and handles basic menu actions.

## Development status

The UNO shell connects to one persistent Rust bridge process. Its native account manager supports listing/selecting local accounts, unlocking/locking accounts, creating new 12/24-word accounts with a three-word recovery confirmation, restoring a user-supplied phrase, and importing the Rust bridge's supported files. The dashboard enables Sign Document only when the selected account is unlocked and contains both default hybrid signing keys. The first signing flow supports saved, local Writer documents: it stores pending edits, rejects remote/read-only/unsaved documents, and asks Rust to sign the exact source bytes into a detached `.mjksig` sidecar. Existing sidecars are not overwritten and the original file is not rewritten. Verify Document is enabled for saved, unchanged local Writer documents; it does not save or modify the document and checks the adjacent sidecar through bounded-memory Rust verification. The result separates cryptographic integrity from independently pinned signer identity; embedded-only public keys are labeled untrusted. Account creation, key derivation, import validation, encryption, storage, file streaming, signature generation, and verification remain Rust operations; Python is the UI and document-state adapter only. The matching native binary is packaged at `bridge/bin/<os>-<arch>/` by the OXT build and is explicitly registered in `META-INF/manifest.xml` as `application/vnd.sun.star.executable`. This manifest media type tells LibreOffice to preserve/set the Unix executable bit when extracting the installed extension; placing the binary in the ZIP alone is insufficient. The extension descriptor declares the documented minimum version dependency of 2.4 for this executable media type. The binary resolver obtains the installed extension root from the `/singletons/com.sun.star.deployment.PackageInformationProvider` component-context singleton; it does not attempt to instantiate that singleton as a regular service. PNG support is still explicitly rejected by the Rust bridge.

## UI-thread dispatch

Protocol-handler `dispatch()` calls must not construct or execute native controls directly on the dispatch callback thread. The handler posts every menu command through `com.sun.star.awt.AsyncCallback`, and the callback runs the complete command (including bridge access and dialog creation) on the LibreOffice UI event loop. `XInitialization` supplies the `XFrame` directly as its first argument; the handler retains that frame and checks whether its container exposes the `XWindowPeer.getToolkit()` capability. The reported Windows runtime raised `AttributeError` in the old `uno.queryInterface()` path, so peer detection no longer calls that helper. When the frame container is not an `XWindowPeer`, the dialog passes a null parent to `XControl.createPeer()`; LibreOffice's API contract specifies that this uses the toolkit's desktop window. After peer creation, the dialog must expose a native peer and positive dimensions before execution. Parent mode, peer creation, bounds, and modal execution are recorded as non-sensitive lifecycle checkpoints in `majik-signature-libreoffice.log`. Unexpected Python exceptions are also logged, while document contents, key material, and passphrases are intentionally omitted. The installed-OXT integration smoke test attempts frame-peer capability detection through a live UNO context and dispatches a non-visual probe through the asynchronous callback path. Because CI runs LibreOffice with `--headless`, native dialog creation is not part of that smoke test; interactive dialog rendering is validated separately on desktop hosts.

The Windows crash dump supplied during development showed a fail-fast inside LibreOffice's Skia raster window-surface creation while a custom UNO dialog was being painted. This does not by itself prove a LibreOffice defect or establish the precise invalid native-window condition. The explicit-parent and positive-peer-bounds checks are intended to prevent a dialog from entering the paint loop with an unresolved parent/native peer and to provide actionable diagnostics if the host cannot create one. Interactive Windows validation on LibreOffice 26.8 remains required.

## Structured error reporting

Expected Writer-adapter and Rust-bridge failures use a branded error dialog with a stable support code, a user-facing explanation, subsystem/operation details, and the diagnostic-log path. The dialog provides an **Open Log Folder** action. Unexpected Python/UNO exceptions are logged with a traceback and lifecycle context, then shown as MSLO-UI-0001; after that dialog closes, the extension opens the directory containing majik-signature-libreoffice.log. If the error dialog itself cannot be created, the handler does not recurse: it records the secondary failure and attempts to open the diagnostics directory directly. If the UI-thread callback service itself cannot be queued, a modal dialog is unsafe on that dispatch thread, so the extension logs the failure and opens the diagnostics directory without trying to create UNO controls.

Dashboard, account-manager, recovery-confirmation, and trusted-signer control callbacks are guarded as well, including callbacks that run after a modal dialog is already open. The log is written to the operating system's temporary directory. On Windows the extension asks the OS to open that directory; on macOS and Linux it launches the platform folder opener with an argument array and without a shell. Failure to open the folder is logged and never allowed to escape into LibreOffice. Error dialogs do not include document contents, key material, recovery phrases, or passphrases. Local diagnostics record exception types and stack locations, but deliberately omit exception messages and source-code lines to reduce the risk of copying sensitive values into logs.

## Manual smoke test target

1. Build/install the extension package in a disposable LibreOffice profile.
2. Open Writer, Calc, or Impress and locate Majik Signature in the menu bar.
3. Open the dashboard and verify the warm background, orange wordmark, and text hierarchy.
4. Open Manage Keys. Verify Create Key, Enter Phrase, Import, Select, Unlock, and Lock actions behave as documented.
5. With an unlocked hybrid-ready account, confirm Sign Document is enabled. Confirm Verify Document is enabled only for a saved, unchanged local Writer document.
6. Sign a saved Writer document. Confirm pending edits are saved, an adjacent .mjksig sidecar is created, the original file bytes remain unchanged, and a second signing attempt does not overwrite that sidecar.
7. Confirm unsaved, read-only, remote, and non-Writer documents produce actionable messages for signing. For verification, confirm unsaved changes, remote, and non-Writer documents are rejected, while read-only saved Writer files remain verifiable.
8. Verify a matching local signer is labeled identity-pinned; verify the same sidecar without a matching selected account is labeled integrity-only, not identity-trusted. Tamper with a copy of the Writer document and confirm verification fails.
9. Open About and close each dialog using the button and window close control.
10. On Windows, test the dashboard, About, Manage Keys, and Trusted Signers dialogs with the default Skia raster renderer. Confirm the log records either the Writer-frame peer or `parent_default=toolkit_desktop`, followed by a positive native dialog size.
11. Repeat with Fira Sans installed and unavailable; both cases must remain legible.

The packaging workflow installs the OXT and resolves the Home protocol handler through headless LibreOffice on Linux. Signing and detached verification are covered by Rust streaming tests and Python document-adapter tests; interactive GUI validation remains a release gate.


## Bridge process and session behavior

The Python client resolves the extension installation directory through LibreOffice's PackageInformationProvider and launches only the fixed in-package executable. It uses `shell=False`, a fixed argument list, `stdin/stdout` JSONL, and discards stderr rather than exposing bridge diagnostics in the UI. One child process is reused for the LibreOffice Python runtime so unlock state survives multiple UI actions. On Python runtime shutdown the client sends `shutdown`; the Rust bridge locks all loaded accounts before exit. The source assumes a staged helper in `bridge/bin/<os>-<arch>/` and reports the missing-binary condition rather than falling back to PATH.
