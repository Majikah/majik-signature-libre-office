# Build the Windows OXT Locally

This guide builds a Windows x86-64 LibreOffice extension package (.oxt) from the repository source. The package includes the matching Windows Rust bridge executable.

The local build script is **scripts/build-windows.ps1**. It runs the repository's Rust checks, Python unit tests, extension XML validation, and OXT packaging/validation before reporting the generated package.

Every run starts with a clean packaging state: it deletes the selected output directory (by default, `dist`), removes repository-local Python bytecode and test/lint caches, and uses a temporary Python cache outside the source tree. The temporary cache is removed after the Python checks. The Rust `bridge/target` directory and Cargo's downloaded dependency cache are intentionally preserved so subsequent builds can use incremental compilation.

## 1. Supported local build environment

Use a 64-bit Windows 10 or Windows 11 machine.

Install these requirements before building:

| Requirement | What to install / why |
| --- | --- |
| Rust toolchain | Install Rust using [rustup](https://rustup.rs/). The script selects the stable toolchain and adds x86_64-pc-windows-msvc. It reuses the committed `bridge/Cargo.lock` and uses locked Cargo commands. |
| Microsoft C++ toolchain | Install [Visual Studio 2022 Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) or Visual Studio 2022, including the **Desktop development with C++** workload. |
| MSVC linker and Windows SDK | Include the x64 MSVC build tools (v143 for Visual Studio 2022) and a Windows 10 or Windows 11 SDK. These are required by Rust's MSVC target. |
| Python | Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/windows/) and enable Add Python to PATH. The repository CI currently uses Python 3.11. |
| Git | Install [Git for Windows](https://git-scm.com/download/win/) if you need to clone or update the repository. |
| Network access | Cargo may need to download Rust crates from the configured registry on the first build. |

The build script uses Python's standard library; no third-party Python packages are required.

## 2. Open the correct PowerShell environment

After installing Visual Studio Build Tools, open **Developer PowerShell for VS 2022** from the Start menu. This supplies the Visual Studio build environment used by native Windows builds.

Check that the tools are available:

~~~powershell
rustc --version
cargo --version
rustup --version
python --version
~~~

Python must report version 3.11 or newer. Rust must be available through rustup.

If a command is not recognized, fix its installation or PATH and open a new Developer PowerShell window.

## 3. Clone or update the repository

For a new checkout:

~~~powershell
git clone https://github.com/Majikah/majik-signature-libre-office.git
Set-Location .\majik-signature-libre-office
~~~

For an existing checkout, switch to the branch you intend to build and update it. For the latest merged implementation on main:

~~~powershell
git switch main
git pull --ff-only
~~~

You need permission to clone the private Majikah repository.

## 4. Run the build script

From the repository root:

~~~powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\scripts\build-windows.ps1
~~~

The execution-policy change applies only to the current PowerShell process. It does not change the machine-wide or user-wide policy.

To choose a different output directory:

~~~powershell
.\scripts\build-windows.ps1 -OutputDirectory "artifacts\windows"
~~~

**Important:** The selected output directory is deleted recursively at the beginning of each run. Use a dedicated build-output directory that contains no files you need to keep. The script refuses to clear a drive root, the repository root, its parent directories, or protected source and metadata directories such as `bridge`, `extension`, `tests`, `scripts`, and `.git`.

The script performs these steps and stops immediately if a command fails:

1. Deletes the selected output directory and clears repository-local Python bytecode, `__pycache__`, pytest, mypy, Ruff, and Hypothesis caches.
2. Checks that it is running on 64-bit Windows and finds Rust and Python.
3. Requires Python 3.11 or newer.
4. Installs/selects the stable Rust toolchain with rustfmt and clippy, and adds the Windows x86-64 MSVC target.
5. Generates bridge/Cargo.lock only when it does not already exist. It then uses Cargo's --locked mode for the checks and build.
6. Runs Rust formatting, tests, and Clippy.
7. Builds the release bridge executable for x86_64-pc-windows-msvc.
8. Compiles Python sources using an external temporary bytecode cache, disables import-time bytecode writes, runs the Python unit suite, and validates the extension XML files.
9. Removes the temporary Python cache and performs a final repository-local cache cleanup.
10. Packages the extension with the Windows bridge and validates the resulting OXT archive.
11. Writes a SHA-256 checksum sidecar.

## 5. Find the generated package

The default output directory is **dist**. The package name includes the extension version declared in extension/description.xml:

~~~text
dist/
  majik-signature-libreoffice-<version>-windows-x86_64.oxt
  majik-signature-libreoffice-<version>-windows-x86_64.oxt.sha256
~~~

The script lists generated packages when it finishes. A failed build does not produce a success message.

The repository includes a reviewed `bridge/Cargo.lock`. Keep it committed and do not regenerate it as part of a release build; the script uses `--locked` for Cargo tests, Clippy, and release compilation.

## 6. Verify the package checksum

Run this from the repository root:

~~~powershell
$Package = Get-ChildItem .\dist\*.oxt -File |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1

if (-not $Package) {
    throw "No OXT package found in .\dist"
}

$ChecksumFile = Get-Content ($Package.FullName + ".sha256") -Raw
$ExpectedHash = ($ChecksumFile -split '\s+')[0]
$ActualHash = (Get-FileHash $Package.FullName -Algorithm SHA256).Hash

if ($ActualHash -ine $ExpectedHash) {
    throw "SHA-256 mismatch for $($Package.Name)"
}

Write-Host "SHA-256 verified: $ActualHash" -ForegroundColor Green
~~~

## 7. Install it in LibreOffice

1. Close any running LibreOffice windows before installing or updating the extension.
2. Open LibreOffice.
3. Select **Tools → Extensions** (or **Extensions → Manage Extensions**, depending on the LibreOffice version).
4. Choose **Add**, select the generated .oxt, and complete the installation prompts.
5. Restart LibreOffice if requested.
6. Open a Writer or Calc document and look for the **Majik Signature** menu.

For an update, remove the previous development build through Extension Manager before installing the new package if LibreOffice does not replace it cleanly.

## 8. What this build does and does not validate

A successful local build confirms that the Windows bridge compiled, Rust checks passed, the Python unit suite passed, extension XML parsed, and the OXT package passed the repository's archive/target validation.

It does **not** replace interactive testing in LibreOffice on Windows. Manually exercise the extension menu, dashboard, account creation/import, account unlock/lock, Writer signing/verification, and Calc signing/verification on your machine. The project owner has confirmed that installation plus Writer and Calc signing/verification work in a real installed LibreOffice environment; record the exact tested LibreOffice/Windows versions and OXT checksum in the release validation matrix.

The repository contains headless UNO/OXT integration scripts, but the current GitHub Actions workflows do not execute them or build a full OXT matrix. A successful Windows package build is not proof that every dialog, file picker, module, or LibreOffice release has been interactively validated.

The adapter supports Writer, Calc, Impress, and Draw saved local documents by hashing their exact file bytes. Writer and Calc signing/verification have owner-confirmed interactive evidence. Impress and Draw still need interactive testing. MajikByte PNG account-recovery import and ZIP archives containing PNG remain unsupported.

## Troubleshooting

### link.exe or MSVC linker errors

Install or modify Visual Studio 2022 Build Tools and select **Desktop development with C++**, the x64 MSVC build tools, and a Windows SDK. Reopen **Developer PowerShell for VS 2022** after installation.

### python is not recognized or is too old

Install Python 3.11 or newer, enable Add Python to PATH, open a new PowerShell window, and confirm python --version.

### Cargo cannot download dependencies

Check network access and any proxy or registry configuration used by your environment, then rerun the script. Cargo caches successfully downloaded crates locally.

### The generated OXT is missing its bridge executable

Do not copy a Linux or macOS bridge binary into the Windows package. Run the script on Windows x86-64 so it builds and packages the x86_64-pc-windows-msvc executable.

### The package exists but LibreOffice does not show the menu

Confirm the extension is enabled in Extension Manager, restart LibreOffice, and check that the package was built from the intended repository branch. Interactive menu and UNO registration behavior must be tested in the installed desktop application.
