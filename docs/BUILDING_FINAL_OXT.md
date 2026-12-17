# Build the Final Universal OXT

The final OXT builder combines native bridge executables built on their matching operating systems. It can run on Windows, Linux, or macOS; the host used for packaging does not determine which target binaries are included.

## Input layout

Place the native binaries in the Git-ignored repository bin/ directory:

~~~text
bin/
├── windows-x86_64/
│   └── majik-signature-office-bridge.exe
├── linux-x86_64/
│   └── majik-signature-office-bridge
└── macos-aarch64/
    └── majik-signature-office-bridge   (optional)
~~~

Windows and Linux executables are mandatory. The Mac Apple Silicon executable is optional and is included automatically when it is present. A known target folder that exists but lacks its expected executable causes packaging to fail rather than silently creating an incomplete package.

The packager inspects executable headers and architecture. Renaming a Windows executable to the Linux filename does not make it a Linux executable.

## Run

Install the Node.js development tooling once, then run:

~~~powershell
npm install
npm run build:final-oxt
~~~

Equivalent direct command:

~~~powershell
pwsh -NoProfile -File scripts/build-final-oxt.ps1 -BinDirectory bin -OutputDirectory dist
~~~

Require macOS too:

~~~powershell
pwsh -NoProfile -File scripts/build-final-oxt.ps1 -RequireMacOS
~~~

The script detects the packaging host, calls the Python packager, and produces one OXT with only the platform declarations matching included native binaries.

## Output

~~~text
dist/
├── majik-signature-libreoffice-<version>-universal.oxt
└── majik-signature-libreoffice-<version>-universal.oxt.sha256
~~~

The validator checks all native binary headers, executable manifest registrations, Unix execute permissions in the ZIP, project LICENSE, manifest targets, descriptor platform metadata, safe archive paths, duplicate entries, and ZIP CRC integrity.

A valid package archive is not a substitute for installed LibreOffice tests on Windows and Linux.
