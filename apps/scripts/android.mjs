// build:android – Test-App (APK, sofort installierbar) und, wenn eine Signatur eingerichtet ist,
// das Paket für Google Play (AAB). Signatur-Daten nur in ../daten/android-signatur.properties (nie im Repo).
import { execSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const APPS = join(dirname(fileURLToPath(import.meta.url)), "..");
const DATEN = join(APPS, "..", "daten");
const version = readFileSync(join(APPS, "..", "VERSION"), "utf8").trim();
const gradlew = process.platform === "win32" ? ".\\gradlew.bat" : "./gradlew";
const signatur = join(DATEN, "android-signatur.properties");
const aufgaben = existsSync(signatur) ? "assembleDebug bundleRelease" : "assembleDebug";
execSync(`${gradlew} ${aufgaben}`, { cwd: join(APPS, "android"), stdio: "inherit",
  env: { ...process.env, AUTIVO_SIGNATUR: existsSync(signatur) ? signatur : "" } });
const ziel = join(DATEN, "downloads", "android");
mkdirSync(ziel, { recursive: true });
const apk = join(APPS, "android", "app", "build", "outputs", "apk", "debug", "app-debug.apk");
copyFileSync(apk, join(ziel, `Autivo-${version}-test.apk`));
console.log(`\nTest-App: daten/downloads/android/Autivo-${version}-test.apk`);
const aab = join(APPS, "android", "app", "build", "outputs", "bundle", "release", "app-release.aab");
if (existsSync(aab)) { copyFileSync(aab, join(ziel, `Autivo-${version}.aab`)); console.log(`Google Play: daten/downloads/android/Autivo-${version}.aab`); }
else console.log("Für Google Play fehlt noch die Signatur (daten/android-signatur.properties) – siehe ANLEITUNG-APPS.md.");
