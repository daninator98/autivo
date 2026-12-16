// Überträgt die zentrale Versionsnummer (../VERSION) und die Server-Adresse (autivo.config.json)
// in alle Projektdateien: Tauri, Capacitor, Android, iOS, Startseite. Wird von jedem build:* zuerst ausgeführt.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const APPS = join(dirname(fileURLToPath(import.meta.url)), "..");
const WURZEL = join(APPS, "..");
const lies = (p) => readFileSync(p, "utf8");
const json = (p) => JSON.parse(lies(p));
const schreibe = (p, text) => { if (!existsSync(p) || lies(p) !== text) { writeFileSync(p, text); console.log("  aktualisiert:", p.replace(APPS, "apps")); } };
const schreibeJson = (p, d) => schreibe(p, JSON.stringify(d, null, 2) + "\n");

const version = lies(join(WURZEL, "VERSION")).trim();
if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error(`VERSION muss die Form 1.2.3 haben, ist aber „${version}“`);
const [ma, mi, pa] = version.split(".").map(Number);
const versionCode = ma * 10000 + mi * 100 + pa;
const k = json(join(APPS, "autivo.config.json"));
// AUTIVO_SERVER=http://127.0.0.1:8000 (PC) bzw. http://10.0.2.2:8000 (Android-Emulator) nur zum Testen gegen den
// Entwicklungsserver auf diesem PC
const server = (process.env.AUTIVO_SERVER || k.server).replace(/\/$/, "");
const lokal = /^http:\/\/(127\.0\.0\.1|localhost|10\.0\.2\.2)(:\d+)?$/.test(server);
if (!server.startsWith("https://") && !lokal) throw new Error("Die Server-Adresse muss mit https:// beginnen (nur verschlüsselte Verbindungen).");
if (lokal) console.warn("  ACHTUNG: Test-Einstellung gegen den lokalen Server – vor dem echten Build ohne AUTIVO_SERVER erneut ausführen.");
console.log(`Autivo ${version} → ${server}`);

// Startseite (www) – PC-Programm und Handy-App
schreibe(join(APPS, "www", "konfig.js"),
  `// automatisch erzeugt von scripts/konfig.mjs – nicht von Hand ändern\nwindow.AUTIVO = ${JSON.stringify({ name: k.name, server, version })};\n`);

// package.json
const pkg = json(join(APPS, "package.json")); pkg.version = version; schreibeJson(join(APPS, "package.json"), pkg);

// Capacitor (Handy-Apps): lädt die Oberfläche direkt vom Server; ohne Verbindung die Startseite (Offline-Meldung)
schreibeJson(join(APPS, "capacitor.config.json"), {
  appId: k.appId,
  appName: k.name,
  webDir: "www",
  server: { url: server, errorPath: "index.html", androidScheme: "https", cleartext: lokal },
  android: { allowMixedContent: false, webContentsDebuggingEnabled: lokal },
  ios: { contentInset: "never", limitsNavigationsToAppBoundDomains: false },
  plugins: {
    FirebaseMessaging: { presentationOptions: ["alert", "badge", "sound"] },
    SplashScreen: { launchShowDuration: 800, backgroundColor: "#1f5fae" },
  },
});

// Tauri (PC-Programm)
const tc = json(join(APPS, "src-tauri", "tauri.conf.json"));
tc.version = version; tc.identifier = k.appId; tc.productName = k.name;
tc.plugins.updater.endpoints = [k.updateUrl];
const pub = join(APPS, "src-tauri", "update-schluessel.pub");
if (existsSync(pub)) tc.plugins.updater.pubkey = lies(pub).trim();
else console.warn("  Hinweis: src-tauri/update-schluessel.pub fehlt – automatische Updates erst nach `npm run schluessel` möglich.");
schreibeJson(join(APPS, "src-tauri", "tauri.conf.json"), tc);
const cargo = join(APPS, "src-tauri", "Cargo.toml");
schreibe(cargo, lies(cargo).replace(/^version = ".*"$/m, `version = "${version}"`));
const cap = join(APPS, "src-tauri", "capabilities", "autivo.json");
const c = json(cap); c.remote.urls = [`${server}/*`]; schreibeJson(cap, c);

// Android
const gradle = join(APPS, "android", "app", "build.gradle");
if (existsSync(gradle)) schreibe(gradle, lies(gradle)
  .replace(/versionCode \d+/, `versionCode ${versionCode}`).replace(/versionName "[^"]*"/, `versionName "${version}"`));

// iOS
const pbx = join(APPS, "ios", "App", "App.xcodeproj", "project.pbxproj");
if (existsSync(pbx)) schreibe(pbx, lies(pbx)
  .replace(/MARKETING_VERSION = [^;]+;/g, `MARKETING_VERSION = ${version};`)
  .replace(/CURRENT_PROJECT_VERSION = [^;]+;/g, `CURRENT_PROJECT_VERSION = ${versionCode};`));
