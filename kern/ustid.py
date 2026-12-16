"""USt-IdNr. beim Bundeszentralamt für Steuern bestätigen lassen (eVatR-REST-API, kostenlos, ohne Anmeldung).

Nur ausländische EU-USt-IdNrn. sind abfragbar (eine deutsche darf eine deutsche nicht abfragen). Mit Name und Ort
wird qualifiziert abgefragt; das BZSt meldet je Angabe A = stimmt, B = stimmt nicht, C = nicht angefragt,
D = vom Mitgliedstaat nicht mitgeteilt. Jede Abfrage wird als unveränderbarer Nachweis gespeichert (`UstIdPruefung`).
"""
import json
import re
import urllib.error
import urllib.request

from .models import Firma, UstIdPruefung

URL = "https://api.evatr.vies.bzst.de/app/v1/abfrage"
GUELTIG = {"evatr-0000", "evatr-2008"}
MELDUNGEN = {
    "evatr-0000": "Die USt-IdNr. ist gültig.",
    "evatr-2008": "Die USt-IdNr. ist gültig (Sonderfall bei der qualifizierten Abfrage – ggf. beim BZSt nachfragen).",
    "evatr-2002": "Die USt-IdNr. ist noch nicht gültig.",
    "evatr-2006": "Die USt-IdNr. ist nicht mehr gültig.",
    "evatr-2001": "Die USt-IdNr. ist nicht vergeben.",
    "evatr-0005": "Die USt-IdNr. ist formal falsch.",
    "evatr-0012": "Die USt-IdNr. ist formal falsch.",
    "evatr-2003": "Das Länderkennzeichen ist ungültig.",
    "evatr-0004": "Die eigene USt-IdNr. (Firmendaten) ist formal falsch.",
    "evatr-2005": "Die eigene USt-IdNr. (Firmendaten) ist derzeit nicht gültig.",
    "evatr-0006": "Deutsche USt-IdNrn. können beim BZSt nicht bestätigt werden.",
    "evatr-0008": "Zu viele qualifizierte Abfragen – später erneut versuchen.",
}
ERGEBNIS = {"A": "stimmt", "B": "stimmt nicht", "C": "nicht angefragt", "D": "nicht mitgeteilt"}


class UstIdFehler(Exception):
    pass


def normal(ust_id):
    return re.sub(r"[\s.\-]", "", (ust_id or "").upper())


def abfrage_senden(daten, timeout=15):
    """POST an das BZSt -> (http_status, json). Eigene Funktion, damit Tests sie ersetzen können."""
    anfrage = urllib.request.Request(URL, data=json.dumps(daten).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(anfrage, timeout=timeout) as antwort:
            return antwort.status, json.loads(antwort.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise UstIdFehler(f"BZSt nicht erreichbar ({e}). Bitte später erneut versuchen.") from e


def pruefen(partner, benutzer=None):
    """partner = Kunde oder Lieferant. -> UstIdPruefung (gespeichert). Wirft UstIdFehler, wenn gar nicht abgefragt wurde."""
    ust = normal(partner.ust_id)
    if not ust:
        raise UstIdFehler("Keine USt-IdNr. hinterlegt.")
    if ust.startswith("DE"):
        raise UstIdFehler("Deutsche USt-IdNrn. kann das BZSt nicht bestätigen – nur die von EU-Geschäftspartnern.")
    eigene = normal(Firma.laden().ust_id)
    if not eigene.startswith("DE"):
        raise UstIdFehler("Für die Abfrage braucht es die eigene deutsche USt-IdNr. in den Firmendaten.")
    daten = {"anfragendeUstid": eigene, "angefragteUstid": ust}
    if partner.name and partner.ort:
        daten.update({"firmenname": partner.name, "ort": partner.ort, "plz": partner.plz or "", "strasse": partner.strasse or ""})
    http, antwort = abfrage_senden(daten)
    status = str(antwort.get("status") or f"http-{http}")
    if http >= 500 or (status.startswith("evatr-1") or status in ("evatr-0011", "evatr-2004", "evatr-2011", "evatr-3011")):
        raise UstIdFehler("Das BZSt kann die Abfrage gerade nicht bearbeiten. Bitte später erneut versuchen.")
    ergebnis = {feld: antwort.get(f"erg{feld.capitalize()}") or "" for feld in ("firmenname", "strasse", "plz", "ort")}
    meldung = MELDUNGEN.get(status, f"Antwort des BZSt: {status}")
    if status == "evatr-2002" and antwort.get("gueltigAb"):
        meldung += f" Gültig ab {antwort['gueltigAb']}."
    if status == "evatr-2006" and antwort.get("gueltigBis"):
        meldung += f" Gültig bis {antwort['gueltigBis']}."
    abweichend = [f for f, w in ergebnis.items() if w == "B"]
    if status in GUELTIG and abweichend:
        meldung += " Achtung, abweichend: " + ", ".join(abweichend) + "."
    from einkauf.models import Lieferant

    return UstIdPruefung.objects.create(
        ust_id=ust, kunde=None if isinstance(partner, Lieferant) else partner,
        lieferant=partner if isinstance(partner, Lieferant) else None, qualifiziert="firmenname" in daten,
        angefragt={k: v for k, v in daten.items() if k != "anfragendeUstid"}, status=status, gueltig=status in GUELTIG,
        meldung=meldung[:300], ergebnis={k: v for k, v in ergebnis.items() if v}, antwort=antwort, benutzer=benutzer)
