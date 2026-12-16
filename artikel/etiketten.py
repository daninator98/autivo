"""Etiketten: Code-128-Strichcode (SVG, ohne Fremdbibliothek) und QR-Code (segno) für Artikel."""
from html import escape

import segno

# Code 128: Breiten von Strich/Lücke je Symbolwert 0–106 (Stopp hat 7 Elemente)
MUSTER = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 "
    "113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 "
    "212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 "
    "113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
    "314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 "
    "241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 "
    "214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 "
    "211232 2331112"
).split()
START_B, STOPP = 104, 106


def code128_werte(text):
    """Code-128-B-Symbolwerte inkl. Start, Prüfzeichen und Stopp. Nicht druckbare Zeichen werden zu „?“."""
    zeichen = [c if 32 <= ord(c) <= 126 else "?" for c in text]
    werte = [START_B] + [ord(c) - 32 for c in zeichen]
    pruef = (werte[0] + sum(i * w for i, w in enumerate(werte[1:], start=1))) % 103
    return werte + [pruef, STOPP]


def code128_svg(text, modul=1.0, hoehe=40):
    """SVG-Strichcode (Ruhezone 10 Module links/rechts)."""
    x, balken = 10 * modul, []
    for w in code128_werte(text):
        for i, breite in enumerate(MUSTER[w]):
            b = int(breite) * modul
            if i % 2 == 0:
                balken.append(f'<rect x="{x:g}" y="0" width="{b:g}" height="{hoehe}"/>')
            x += b
    gesamt = x + 10 * modul
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {gesamt:g} {hoehe}" preserveAspectRatio="none" '
            f'class="strichcode" role="img" aria-label="Strichcode {escape(text)}">{"".join(balken)}</svg>')


def qr_svg(text):
    return segno.make(text, error="m").svg_inline(scale=3, border=0)


def girocode(firma, betrag, verwendungszweck):
    """EPC-QR („GiroCode“) für Überweisungen: Banking-App scannt Empfänger, IBAN, Betrag und Zweck. None ohne IBAN."""
    iban = (firma.iban or "").replace(" ", "").upper()
    if not iban or betrag is None or betrag <= 0 or betrag > 999999999:
        return None
    daten = "\n".join(["BCD", "002", "1", "SCT", (firma.bic or "").replace(" ", ""), firma.name[:70], iban,
                        f"EUR{betrag:.2f}", "", "", verwendungszweck[:140]])
    return segno.make(daten, error="m").svg_inline(scale=3, border=0)
