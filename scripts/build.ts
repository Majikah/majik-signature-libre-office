import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const scriptDirectory = path.dirname(fileURLToPath(import.meta.url));
const repositoryRoot = path.resolve(scriptDirectory, "..");

const action = process.argv[2];
const forwardedArguments = process.argv.slice(3);

const scripts: Record<string, string> = {
  windows: "build-windows.ps1",
  linux: "build-linux.ps1",
  macos: "build-macos.ps1",
  "final-oxt": "build-final-oxt.ps1",
};

if (action === "sbom" || action === "python-test") {
  const candidates = process.platform === "win32" ? ["python"] : ["python3", "python"];
  const pythonArguments =
    action === "sbom"
      ? ["scripts/generate_sbom.py", ...forwardedArguments]
      : ["-B", "-m", "unittest", "discover", "-s", "tests/python", "-v", ...forwardedArguments];
  let lastError: Error | undefined;

  for (const executable of candidates) {
    const result = spawnSync(
      executable,
      pythonArguments,
      { cwd: repositoryRoot, stdio: "inherit", env: process.env },
    );
    if (!result.error) {
      process.exit(result.status ?? 1);
    }
    lastError = result.error;
  }

  console.error("Could not start Python 3.11 or newer.");
  if (lastError) console.error(lastError.message);
  process.exit(1);
}

function detectCurrentBuild(): string {
  if (process.platform === "win32" && process.arch === "x64") return "windows";
  if (process.platform === "linux" && process.arch === "x64") return "linux";
  if (process.platform === "darwin" && process.arch === "arm64") return "macos";

  throw new Error(
    "No native build script is configured for " + process.platform + "/" + process.arch +
      ". Use a matching Windows x64, Linux x64, or Apple Silicon macOS host.",
  );
}

const selectedAction = action === "current" ? detectCurrentBuild() : action;
const scriptName = selectedAction ? scripts[selectedAction] : undefined;

if (!scriptName) {
  console.error(
    "Usage: npm run build:windows | build:linux | build:macos | build:current | build:final-oxt | release:sbom | test:python",
  );
  process.exit(2);
}

const powershell = process.env.POWERSHELL_EXE || "pwsh";
const scriptPath = path.join(scriptDirectory, scriptName);

const result = spawnSync(
  powershell,
  ["-NoLogo", "-NoProfile", "-File", scriptPath, ...forwardedArguments],
  {
    cwd: repositoryRoot,
    stdio: "inherit",
    env: process.env,
  },
);

if (result.error) {
  console.error(
    "Could not start PowerShell 7 (" + powershell +
      "). Install PowerShell 7 and ensure 'pwsh' is on PATH.",
  );
  console.error(result.error.message);
  process.exit(1);
}

process.exit(result.status ?? 1);
