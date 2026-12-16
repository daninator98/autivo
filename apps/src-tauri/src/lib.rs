//! Autivo als PC-Programm: ein Fenster mit der Autivo-Web-Oberfläche vom Server.
//!
//! - Startseite `www/index.html` prüft die Verbindung und öffnet dann den Server (Adresse aus `autivo.config.json`)
//! - Browser-Tastenkürzel von WebView2 sind aus (F5, Strg+W, Strg+P … gehören Autivo; siehe `browserAcceleratorKeys`)
//! - Fenstergröße und -position werden gemerkt (window-state)
//! - beim Start: Update prüfen und nach Rückfrage installieren (updater, signiert)
//! - Bondruck ohne Druckdialog auf den gewählten Bondrucker (`still_drucken`)
//! - nur eine Instanz: zweiter Start holt das vorhandene Fenster nach vorn

use tauri::{Manager, WebviewWindow};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_updater::UpdaterExt;

/// Name und Version des Programms (für „Meine Geräte“ und Anzeige)
#[tauri::command]
fn programm_info(app: tauri::AppHandle) -> serde_json::Value {
    serde_json::json!({ "name": "Autivo", "version": app.package_info().version.to_string(), "plattform": std::env::consts::OS })
}

/// Installierte Drucker (Windows), damit einmal der Bondrucker gewählt werden kann.
#[tauri::command]
fn drucker_liste() -> Result<Vec<String>, String> {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const OHNE_FENSTER: u32 = 0x0800_0000;
        let aus = std::process::Command::new("powershell")
            .args(["-NoProfile", "-NonInteractive", "-Command", "Get-Printer | Select-Object -ExpandProperty Name"])
            .creation_flags(OHNE_FENSTER)
            .output()
            .map_err(|e| e.to_string())?;
        let text = String::from_utf8_lossy(&aus.stdout);
        Ok(text.lines().map(|z| z.trim().to_string()).filter(|z| !z.is_empty()).collect())
    }
    #[cfg(not(windows))]
    {
        Ok(vec![])
    }
}

/// Aktuelle Seite (z. B. Kassenbon) ohne Druckdialog drucken. Leerer Druckername = Standarddrucker.
#[tauri::command]
fn still_drucken(fenster: WebviewWindow, drucker: String) -> Result<(), String> {
    #[cfg(windows)]
    {
        use webview2_com::Microsoft::Web::WebView2::Win32::{
            ICoreWebView2Environment6, ICoreWebView2PrintSettings2, ICoreWebView2_16, COREWEBVIEW2_PRINT_STATUS_SUCCEEDED,
        };
        use webview2_com::PrintCompletedHandler;
        use windows_core::{Interface, HSTRING};

        let (tx, rx) = std::sync::mpsc::channel::<Result<(), String>>();
        let tx2 = tx.clone();
        fenster
            .with_webview(move |w| {
                let ergebnis = (|| -> windows_core::Result<()> {
                    unsafe {
                        let kern = w.controller().CoreWebView2()?;
                        let wv: ICoreWebView2_16 = kern.cast()?;
                        let umgebung: ICoreWebView2Environment6 = w.environment().cast()?;
                        let einst = umgebung.CreatePrintSettings()?;
                        einst.SetShouldPrintHeaderAndFooter(false)?;
                        einst.SetShouldPrintBackgrounds(true)?;
                        if !drucker.is_empty() {
                            let e2: ICoreWebView2PrintSettings2 = einst.cast()?;
                            e2.SetPrinterName(&HSTRING::from(drucker.as_str()))?;
                        }
                        let tx3 = tx2.clone();
                        let fertig = PrintCompletedHandler::create(Box::new(move |res, status| {
                            let ok = res.is_ok() && status == COREWEBVIEW2_PRINT_STATUS_SUCCEEDED;
                            let _ = tx3.send(if ok { Ok(()) } else { Err(format!("Drucken fehlgeschlagen ({:?})", status)) });
                            Ok(())
                        }));
                        wv.Print(&einst, &fertig)
                    }
                })();
                if let Err(e) = ergebnis {
                    let _ = tx2.send(Err(format!("Drucken nicht möglich: {e}")));
                }
            })
            .map_err(|e| e.to_string())?;
        drop(tx);
        rx.recv_timeout(std::time::Duration::from_secs(60)).map_err(|_| "Drucker antwortet nicht".to_string())?
    }
    #[cfg(not(windows))]
    {
        let _ = (fenster, drucker);
        Err("Direktdruck gibt es nur unter Windows – bitte normal drucken.".into())
    }
}

/// Beim Start: neue Version auf dem Server? Dann fragen, laden, installieren, neu starten.
async fn update_pruefen(app: tauri::AppHandle) {
    let Ok(pruefer) = app.updater() else { return };
    let Ok(Some(update)) = pruefer.check().await else { return };
    let (tx, rx) = std::sync::mpsc::channel();
    app.dialog()
        .message(format!(
            "Eine neue Autivo-Version ist da: {} (installiert: {}).\n\nJetzt aktualisieren? Das Programm startet danach neu.",
            update.version, update.current_version
        ))
        .title("Autivo-Update")
        .kind(MessageDialogKind::Info)
        .buttons(MessageDialogButtons::OkCancelCustom("Jetzt aktualisieren".into(), "Später".into()))
        .show(move |ja| {
            let _ = tx.send(ja);
        });
    let ja = tauri::async_runtime::spawn_blocking(move || rx.recv().unwrap_or(false)).await.unwrap_or(false);
    if !ja {
        return;
    }
    match update.download_and_install(|_, _| {}, || {}).await {
        Ok(()) => app.restart(),
        Err(e) => {
            app.dialog()
                .message(format!("Das Update konnte nicht installiert werden:\n{e}\n\nAutivo läuft mit der bisherigen Version weiter."))
                .title("Autivo-Update")
                .kind(MessageDialogKind::Warning)
                .show(|_| {});
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(f) = app.get_webview_window("main") {
                let _ = f.unminimize();
                let _ = f.set_focus();
            }
        }))
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![programm_info, drucker_liste, still_drucken])
        .setup(|app| {
            let handle = app.handle().clone();
            tauri::async_runtime::spawn(update_pruefen(handle));
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("Autivo konnte nicht gestartet werden");
}
