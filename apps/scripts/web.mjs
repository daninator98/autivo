// build:web – die Web-Version ist Django auf dem Server. Hier: lokal prüfen und statische Dateien sammeln.
// Auf den Server kommt sie wie bisher über server/aktualisieren.sh (siehe LIESMICH.md).
import { execFileSync } from "node:child_process";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
const WURZEL = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const py = join(WURZEL, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const lauf = (...a) => execFileSync(py, ["manage.py", ...a], { cwd: WURZEL, stdio: "inherit" });
lauf("check");
lauf("collectstatic", "--noinput", "-v", "0");
console.log("\nWeb-Version geprüft. Auf den Server bringen: git push, dann server/aktualisieren.sh (siehe LIESMICH.md).");
