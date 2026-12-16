// build:windows – PC-Programm bauen (Installer .exe + .msi) und das Update für den Server vorbereiten.
// Der private Update-Schlüssel liegt nur in ../daten/tauri-update.key (nie im Repo).
import { execSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const APPS = join(dirname(fileURLToPath(import.meta.url)), "..");
const DATEN = join(APPS, "..", "daten");
const k = JSON.parse(readFileSync(join(APPS, "autivo.config.json"), "utf8"));
const version = readFileSync(join(APPS, "..", "VERSION"), "utf8").trim();
const schluessel = join(DATEN, "tauri-update.key");
const env = { ...process.env };
// Kurzer Build-Ordner: der Windows-Linker scheitert an sehr langen Pfaden (260 Zeichen)
env.CARGO_TARGET_DIR = env.CARGO_TARGET_DIR || join(homedir(), ".autivo-build");
if (existsSync(schluessel)) {
  env.TAURI_SIGNING_PRIVATE_KEY = readFileSync(schluessel, "utf8").trim();
  env.TAURI_SIGNING_PRIVATE_KEY_PASSWORD = env.TAURI_SIGNING_PRIVATE_KEY_PASSWORD || "";
} else {
  console.warn("Kein Update-Schlüssel (daten/tauri-update.key): Installer wird gebaut, aber ohne Update-Signatur. → npm run schluessel");
}
execSync("npx tauri build" + (existsSync(schluessel) ? "" : " --config \"{\\\"bundle\\\":{\\\"createUpdaterArtifacts\\\":false}}\""),
  { cwd: APPS, stdio: "inherit", env });

const nsis = join(env.CARGO_TARGET_DIR, "release", "bundle", "nsis");
const msi = join(env.CARGO_TARGET_DIR, "release", "bundle", "msi");
const setup = readdirSync(nsis).find((d) => d.includes(version) && d.endsWith("-setup.exe"));
const ziel = join(DATEN, "downloads", "pc");
mkdirSync(ziel, { recursive: true });
copyFileSync(join(nsis, setup), join(ziel, setup));
const msiDatei = existsSync(msi) && readdirSync(msi).find((d) => d.includes(version) && d.endsWith(".msi"));
if (msiDatei) copyFileSync(join(msi, msiDatei), join(ziel, msiDatei));
const sig = join(nsis, setup + ".sig");
if (existsSync(sig)) {
  const basis = k.updateUrl.replace(/\/[^/]*$/, "");
  writeFileSync(join(ziel, "latest.json"), JSON.stringify({
    version, notes: `Autivo ${version}`, pub_date: new Date().toISOString(),
    platforms: { "windows-x86_64": { signature: readFileSync(sig, "utf8").trim(), url: `${basis}/${encodeURIComponent(setup)}` } },
  }, null, 2));
}
writeFileSync(join(ziel, "aktuell.txt"), setup + "\n");
console.log(`\nFertig: daten/downloads/pc/${setup}${msiDatei ? " und " + msiDatei : ""}` +
  (existsSync(sig) ? " + latest.json (Update)" : "") + "\nAuf den Server laden: siehe ANLEITUNG-APPS.md, Abschnitt „Update verteilen“.");
