# UNO Shell Implementation

## Package structure

- extension/Addons.xcu contributes the Majik Signature menu to the LibreOffice menu bar.
- extension/ProtocolHandler.xcu maps the custom command URL scheme to the Python dispatch component.
- extension/META-INF/manifest.xml registers the Addons configuration and Python component.
- extension/python/majik_signature/component.py implements the UNO protocol handler.
- extension/python/majik_signature/ui.py renders native dialogs and handles basic menu actions.

## Development status

This is the first real UNO shell, not a complete extension. The shell is deliberately limited to navigation, a branded dashboard, and accurate feature-state messaging. The bridge process is not launched yet; account controls, signing, verification, document lifecycle, and .oxt packaging remain separate integration work.

## Manual smoke test target

1. Build/install the extension package in a disposable LibreOffice profile.
2. Open Writer, Calc, or Impress and locate Majik Signature in the menu bar.
3. Open the dashboard and verify the warm background, orange wordmark, and text hierarchy.
4. Verify Manage Keys reports the bridge/account UI boundary accurately.
5. Verify Sign Document and Verify Document are visibly disabled in the dashboard.
6. Open About and close each dialog using the button and window close control.
7. Repeat with Fira Sans installed and unavailable; both cases must remain legible.

The repository does not yet contain an automated LibreOffice headless installation test. Add one once a reproducible .oxt build target is introduced.
