import "dotenv/config";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { lstatSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { MajikKey } from "@majikah/majik-key";
import { MajikSignature } from "@majikah/majik-signature";

const root = process.cwd();
const versionMatch = readFileSync(
  path.join(root, "extension", "description.xml"),
  "utf8",
).match(/<version\s+value="([^"]+)"/);

if (!versionMatch) {
  throw new Error("Could not read the extension version from extension/description.xml.");
}

const version = versionMatch[1];
const expectedTag = "v" + version;
const cliDryRun = process.argv.includes("--dry-run");
const dryRun = cliDryRun || process.env.RELEASE_DRY_RUN === "true";
const suppliedRefName = process.env.GITHUB_REF_NAME;
const tag = dryRun && suppliedRefName && !/^v\d/.test(suppliedRefName)
  ? expectedTag
  : suppliedRefName || expectedTag;

if (!dryRun && tag !== expectedTag) {
  throw new Error(
    "The release ref " + tag + " does not match extension version " + version + ". Expected " + expectedTag + ".",
  );
}

if (
  !dryRun &&
  process.env.GITHUB_EVENT_NAME === "workflow_dispatch" &&
  process.env.GITHUB_REF_TYPE !== "tag"
) {
  throw new Error("A manually published release must be dispatched from the matching version tag.");
}

const stagingRoot = path.join(root, "release-staging");
const outputDirectory = path.join(stagingRoot, version);
mkdirSync(outputDirectory, { recursive: true });

const releaseAssets = readdirSync(outputDirectory)
  .filter((name) => name.toLowerCase().endsWith(".oxt"))
  .map((name) => path.join(outputDirectory, name));

if (releaseAssets.length !== 1) {
  throw new Error(
    "Expected exactly one universal OXT in " + path.relative(root, outputDirectory) +
      ", found " + releaseAssets.length + ".",
  );
}

const oxtPath = releaseAssets[0];
const changelogPath = path.join(outputDirectory, "CHANGELOG.md");
const changelogText = readFileSync(changelogPath, "utf8");
const escapedVersion = version.replace(/\./g, "\\.");
const heading = new RegExp("^##\\s+\\[?" + escapedVersion + "\\]?(?:\\s|$)", "m");

if (!changelogText.trim() || !heading.test(changelogText)) {
  throw new Error("The staged CHANGELOG.md must be non-empty and contain a heading for " + version + ".");
}

const requiredFiles = [
  oxtPath,
  oxtPath + ".sha256",
  changelogPath,
  path.join(outputDirectory, "SBOM.spdx.json"),
  path.join(outputDirectory, "SBOM_REPORT.md"),
];

for (const file of requiredFiles) {
  try {
    const info = lstatSync(file);
    if (!info.isFile() || info.isSymbolicLink()) {
      throw new Error("not a regular file");
    }
    readFileSync(file);
  } catch {
    throw new Error("Required release asset is missing or invalid: " + path.basename(file));
  }
}

const gitCommit = execFileSync("git", ["rev-parse", "HEAD"], {
  cwd: root,
  encoding: "utf8",
}).trim();

const targetDirectories = [
  "windows-x86_64",
  "linux-x86_64",
  "macos-aarch64",
].filter((target) => {
  try {
    const info = lstatSync(path.join(root, "bin", target));
    return info.isDirectory() && !info.isSymbolicLink();
  } catch {
    return false;
  }
});

if (!targetDirectories.includes("windows-x86_64") || !targetDirectories.includes("linux-x86_64")) {
  throw new Error("Release finalization requires both Windows x64 and Linux x64 bridge binaries.");
}

function sha256(filePath: string): string {
  return createHash("sha256").update(readFileSync(filePath)).digest("hex");
}

const filesToDescribe = requiredFiles;
const releaseManifest = {
  schemaVersion: 1,
  product: "Majik Signature for LibreOffice",
  version,
  tag,
  sourceCommit: gitCommit,
  platforms: targetDirectories,
  changelog: {
    filename: "CHANGELOG.md",
    size: readFileSync(changelogPath).byteLength,
    sha256: sha256(changelogPath),
  },
  generatedAt: new Date().toISOString(),
  artifacts: filesToDescribe.map((file) => ({
    filename: path.basename(file),
    size: readFileSync(file).byteLength,
    sha256: sha256(file),
  })),
};

const manifestPath = path.join(outputDirectory, "release-manifest.json");
writeFileSync(manifestPath, JSON.stringify(releaseManifest, null, 2) + "\n", "utf8");

const checksumPath = path.join(outputDirectory, "SHA256SUMS.txt");
const checksumInputs = [...filesToDescribe, manifestPath];
const checksumLines = checksumInputs
  .map((file) => sha256(file) + "  " + path.basename(file))
  .sort((left, right) => left.localeCompare(right));
writeFileSync(checksumPath, checksumLines.join("\n") + "\n", "utf8");

function resolveSigningKeyJson(): any {
  const base64Json = process.env.MAJIK_RELEASE_KEY_JSON_BASE64;
  if (base64Json) {
    return JSON.parse(Buffer.from(base64Json, "base64").toString("utf8"));
  }

  const configuredPath = process.env.MAJIK_RELEASE_KEY_PATH || "_key/__SIGNING_KEY.json";
  const keyPath = path.resolve(root, configuredPath);
  let info;

  try {
    info = lstatSync(keyPath);
  } catch {
    throw new Error(
      "Release signing key not found. Set MAJIK_RELEASE_KEY_PATH or place the safe Majik Key JSON at _key/__SIGNING_KEY.json.",
    );
  }

  if (!info.isFile() || info.isSymbolicLink()) {
    throw new Error("The release signing key path must point to a regular, non-symlink JSON file.");
  }

  const raw = readFileSync(keyPath, "utf8");
  if (!raw.trim()) {
    throw new Error("The release signing key JSON file is empty.");
  }

  return JSON.parse(raw);
}

const keyPassphrase = process.env.MAJIK_RELEASE_KEY_PASSPHRASE;
if (!keyPassphrase) {
  throw new Error(
    "MAJIK_RELEASE_KEY_PASSPHRASE is required. Set it in your local ignored .env file or as a protected GitHub Environment secret.",
  );
}

let key: any;

try {
  key = MajikKey.fromJSON(resolveSigningKeyJson());
  await key.unlock(keyPassphrase);

  const filesToSign = [...checksumInputs, checksumPath].map((file) => ({
    path: path.basename(file),
    blob: new Blob([new Uint8Array(readFileSync(file))]),
  }));

  const result = await MajikSignature.signBatchDetached(filesToSign, key, {
    mode: "map",
  });

  if (result.mode !== "map" || !result.mapBlob) {
    throw new Error("Majik Signature did not return a .mjksmap release signature.");
  }

  const signaturePath = path.join(outputDirectory, "MAJIK-SIGNATURE.mjksmap");
  writeFileSync(signaturePath, Buffer.from(await result.mapBlob.arrayBuffer()));

  console.log("Release package prepared and signed.");
  console.log("Version: " + version);
  console.log("Tag: " + tag);
  console.log("Staging: " + path.relative(root, outputDirectory));
  console.log("OXT SHA-256: " + sha256(oxtPath));
  console.log("CHANGELOG.md SHA-256: " + sha256(changelogPath));
  console.log("Release manifest SHA-256: " + sha256(manifestPath));
  console.log("MJKSMAP SHA-256: " + sha256(signaturePath));

  if (dryRun) {
    console.log("");
    console.log("DRY RUN: no Git tag, push, GitHub Release, or public publication was created.");
  } else {
    console.log("");
    console.log("Signing and release staging completed. GitHub publication is performed by the tag workflow.");
  }
} finally {
  key?.lock();
}
