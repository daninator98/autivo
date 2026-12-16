fn main() {
    // Eigene Befehle bekommen Berechtigungen (allow-…), damit sie auch von der Server-Seite aus erlaubt werden können
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(&["drucker_liste", "still_drucken", "programm_info"])),
    )
    .expect("Tauri-Build fehlgeschlagen");
}
