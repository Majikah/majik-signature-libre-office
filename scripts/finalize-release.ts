import "dotenv/config";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { MajikKey } from "@majikah/majik-key";
import { MajikSignature } from "@majikah/majik-signature";

const root = process.cwd();
const outputDirectory = path.join(root, "dist");
const extensionDescriptor = readFileSync(
  path.join(root, "extension", "description.xml"),
  "utf8",
);

const versionMatch = extensionDescriptor.match(/<version\s+value="([^"]+)"/);
if (!versionMatch) {
  throw new Error("Could not read the extension version from extension/description.xml.");
}
const version = versionMatch[1];
const expectedTag = "v" + version;
const tag = process.env.GITHUB_REF_NAME || expectedTag;

if (tag !== expectedTag) {
  throw new Error(
    "The pushed tag " + tag + " does not match extension version " + version + ".",
  );
}

const releaseAssets = readdirSync(outputDirectory)
  .filter((name) => name.endsWith(".oxt"))
  .map((name) => path.join(outputDirectory, name));

if (releaseAssets.length !== 1) {
  throw new Error(
    "Expected exactly one universal OXT in dist/, found " + releaseAssets.length + ".",
  );
}

const requiredFiles = [
  releaseAssets[0],
  path.join(outputDirectory, "SBOM.spdx.json"),
  path.join(outputDirectory, "SBOM_REPORT.md"),
  releaseAssets[0] + ".sha256",
];
for (const file of requiredFiles) {
  try {
    readFileSync(file);
  } catch {
    throw new Error("Required release asset is missing: " + path.basename(file));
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
].filter((target) =>
  readdirSync(path.join(root, "bin"), { withFileTypes: true }).some(
    (entry) => entry.isDirectory() && entry.name === target,
  ),
);

if (!targetDirectories.includes("windows-x86_64") || !targetDirectories.includes("linux-x86_64")) {
  throw new Error("Release finalization requires both Windows x64 and Linux x64 bridge binaries.");
}

function sha256(filePath: string): string {
  return createHash("sha256").update(readFileSync(filePath)).digest("hex");
}

const changelogPath = path.join(root, "CHANGELOG.md");
const changelogExists = (() => {
  try {
    readFileSync(changelogPath);
    return true;
  } catch {
    return false;
  }
})();

const filesToDescribe = [
  ...requiredFiles,
  ...(changelogExists ? [changelogPath] : []),
];

const releaseManifest = {
  schemaVersion: 1,
  product: "Majik Signature for LibreOffice",
  version,
  tag,
  sourceCommit: gitCommit,
  platforms: targetDirectories,
  generatedAt: new Date().toISOString(),
  artifacts: filesToDescribe.map((file) => ({
    filename: path.basename(file),
    size: readFileSync(file).byteLength,
    sha256: sha256(file),
  })),
};

const manifestPath = path.join(outputDirectory, "release-manifest.json");
writeFileSync(manifestPath, JSON.stringify(releaseManifest, null, 2) + "\n", "utf8");

const checksumInputs = [...filesToDescribe, manifestPath];
const checksumPath = path.join(outputDirectory, "SHA256SUMS.txt");
const checksumLines = checksumInputs
  .map((file) => sha256(file) + "  " + path.basename(file))
  .sort((a, b) => a.localeCompare(b));
writeFileSync(checksumPath, checksumLines.join("\n") + "\n", "utf8");

const keyJsonBase64 = process.env.MAJIK_RELEASE_KEY_JSON_BASE64;
const keyPassphrase = process.env.MAJIK_RELEASE_KEY_PASSPHRASE;

if (!keyJsonBase64 || !keyPassphrase) {
  throw new Error(
    "Release signing credentials are missing. Configure MAJIK_RELEASE_KEY_JSON_BASE64 and MAJIK_RELEASE_KEY_PASSPHRASE in the protected release-signing environment.",
  );
}

const keyJsonText = Buffer.from(keyJsonBase64, "base64").toString("utf8");
let key: any;

try {
  key = MajikKey.fromJSON(JSON.parse(keyJsonText));
  await key.unlock(keyPassphrase);

  const filesToSign = [...checksumInputs, checksumPath].map((file) => {
    const bytes = new Uint8Array(readFileSync(file));
    return {
      path: path.basename(file),
      blob: new Blob([bytes]),
    };
  });

  const result = await MajikSignature.signBatchDetached(filesToSign, key, {
    mode: "map",
  });

  if (result.mode !== "map") {
    throw new Error("Majik Signature did not return a .mjksmap release signature.");
  }

  const signaturePath = path.join(outputDirectory, "MAJIK-SIGNATURE.mjksmap");
  writeFileSync(signaturePath, Buffer.from(await result.mapBlob.arrayBuffer()));
  console.log("Generated release manifest, SHA256SUMS.txt, and MAJIK-SIGNATURE.mjksmap.");
} finally {
  key?.lock();
}
