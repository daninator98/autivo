"""Eigene Domain für den Shop: anlegen, prüfen (DNS → Zertifikat → verbunden), Anleitungen je Anbieter.

Ablauf: Kunde trägt beim Domain-Anbieter einen CNAME auf shops.<Basis> ein (bzw. A/AAAA auf die Server-IP bei einer
Domain ohne „www.“). „Jetzt prüfen“ (und der Befehl shop_domains_pruefen alle 15 Minuten) schaut nach:
  nicht verbunden → DNS gefunden → Zertifikat wird erstellt (Webserver holt es bei Let's Encrypt, sobald die Domain
  aufgerufen wird; erlaubt nur über /_shop/tls-freigabe) → verbunden (HTTPS antwortet mit gültigem Zertifikat).
"""
import re
import socket
import ssl

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from plattform.models import ShopDomain

from . import hosts

DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")

ANBIETER = {
    "ionos": ("IONOS", [
        "Bei IONOS anmelden → „Domains & SSL“ → Ihre Domain → Zahnrad → „DNS“.",
        "„Record hinzufügen“ → Typ CNAME. Hostname: www (bzw. shop). Zeigt auf: {ziel}. Speichern.",
        "Domain ohne www: A-Record mit Hostname @ und der IP {ip} anlegen (vorhandenen A-Record ersetzen).",
    ]),
    "strato": ("Strato", [
        "Im Strato-Kundenlogin → „Domains“ → „Domainverwaltung“ → bei der Domain „Einstellungen“.",
        "Unter „DNS“ → „CNAME-Record“ verwalten: Subdomain www (bzw. shop) → Ziel {ziel}.",
        "Domain ohne www: „A-Record“ auf {ip} setzen.",
    ]),
    "allinkl": ("All-Inkl", [
        "KAS (kas.all-inkl.com) öffnen → „Tools“ → „DNS-Einstellungen“ → Domain „bearbeiten“.",
        "„Neuen DNS-Eintrag erstellen“: Name www (bzw. shop), Typ CNAME, Data {ziel}.",
        "Domain ohne www: Typ A, Name leer, Data {ip}.",
    ]),
    "godaddy": ("GoDaddy", [
        "Bei GoDaddy anmelden → „Meine Produkte“ → bei der Domain „DNS“.",
        "„Hinzufügen“ → Typ CNAME, Name www (bzw. shop), Wert {ziel}, TTL 1 Stunde.",
        "Domain ohne www: A-Eintrag „@“ auf {ip} ändern.",
    ]),
    "andere": ("Anderer Anbieter", [
        "Im Kundenbereich Ihres Domain-Anbieters die DNS-Einstellungen der Domain öffnen.",
        "CNAME-Eintrag anlegen: Name www (bzw. shop) → Ziel {ziel}.",
        "Für die Domain ohne www einen A-Eintrag auf {ip}{ipv6} setzen.",
    ]),
}


class DomainFehler(Exception):
    pass


def normalisieren(text):
    d = (text or "").strip().lower()
    d = re.sub(r"^https?://", "", d).split("/")[0].split(":")[0].rstrip(".")
    try:
        d = d.encode("idna").decode()
    except UnicodeError as e:
        raise DomainFehler("Ungültige Domain.") from e
    if not DOMAIN_RE.match(d):
        raise DomainFehler("Bitte eine Domain wie www.ihr-teileshop.de eingeben.")
    basis = settings.AUTIVO_SHOP_BASIS
    if basis and (d == basis or d.endswith("." + basis)):
        raise DomainFehler("Diese Domain gehört zu Autivo – bitte Ihre eigene Domain eingeben.")
    return d


def ist_apex(domain):
    return domain.count(".") == 1


def anleitung(domain, anbieter):
    name, schritte = ANBIETER.get(anbieter, ANBIETER["andere"])
    ip = settings.AUTIVO_SERVER_IP or "(Server-IP, siehe Betreiber)"
    ipv6 = f" (und AAAA auf {settings.AUTIVO_SERVER_IPV6})" if settings.AUTIVO_SERVER_IPV6 else ""
    return name, [s.format(ziel=settings.AUTIVO_SHOP_ZIEL or "shops.<Autivo-Domain>", ip=ip, ipv6=ipv6) for s in schritte]


@transaction.atomic(using="zentrale")
def anlegen(mandant, text):
    d = normalisieren(text)
    vorhanden = ShopDomain.objects.filter(domain=d).first()
    if vorhanden is not None:
        if vorhanden.mandant_id != mandant.pk:
            raise DomainFehler("Diese Domain ist bereits bei einer anderen Firma eingetragen.")
        return vorhanden
    haupt = not ShopDomain.objects.filter(mandant=mandant, haupt=True).exists()
    try:
        sd = ShopDomain.objects.create(mandant=mandant, domain=d, haupt=haupt)
    except IntegrityError as e:
        raise DomainFehler("Diese Domain ist bereits eingetragen.") from e
    hosts.vergessen(d, mandant)
    return sd


def entfernen(sd):
    d, mandant, war_haupt = sd.domain, sd.mandant, sd.haupt
    sd.delete()
    hosts.vergessen(d, mandant)
    if war_haupt:
        naechste = ShopDomain.objects.filter(mandant=mandant).first()
        if naechste:
            naechste.haupt = True
            naechste.save(update_fields=["haupt"])
            hosts.vergessen(naechste.domain)


def haupt_setzen(sd):
    ShopDomain.objects.filter(mandant=sd.mandant).update(haupt=False)
    sd.haupt = True
    sd.save(update_fields=["haupt"])
    for x in ShopDomain.objects.filter(mandant=sd.mandant):
        hosts.vergessen(x.domain, sd.mandant)


# --- Prüfungen (in Tests ersetzbar) ------------------------------------------------------------------------------

def _aufloesen(name):
    """-> (kanonischer Name, {IP-Adressen}) oder (None, set())"""
    try:
        kanon, _aliase, ips = socket.gethostbyname_ex(name)
    except OSError:
        return None, set()
    ips = set(ips)
    try:
        ips |= {i[4][0] for i in socket.getaddrinfo(name, 443, socket.AF_INET6)}
    except OSError:
        pass
    return kanon.lower().rstrip("."), ips


def dns_pruefen(domain):
    """-> (ok, meldung). Ok, wenn die Domain per CNAME auf das Ziel zeigt oder auf dieselben IPs wie das Ziel/der Server."""
    kanon, ips = _aufloesen(domain)
    if not ips:
        return False, "Die Domain ist (noch) nicht erreichbar – DNS-Eintrag fehlt oder ist noch nicht verteilt (bis zu 24 Std.)."
    ziel = settings.AUTIVO_SHOP_ZIEL
    if ziel and kanon == ziel:
        return True, f"CNAME auf {ziel} gefunden."
    erwartet = set()
    if ziel:
        erwartet |= _aufloesen(ziel)[1]
    erwartet |= {i for i in (settings.AUTIVO_SERVER_IP, settings.AUTIVO_SERVER_IPV6) if i}
    if erwartet and ips & erwartet:
        return True, "A/AAAA-Eintrag zeigt auf den Autivo-Server."
    return False, f"Die Domain zeigt auf {', '.join(sorted(ips))} – erwartet: {ziel or ', '.join(sorted(erwartet)) or 'Autivo-Server'}."


def tls_pruefen(domain):
    """-> (ok, meldung). Ok, wenn HTTPS mit gültigem Zertifikat für die Domain antwortet."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((domain, 443), timeout=8) as roh, ctx.wrap_socket(roh, server_hostname=domain):
            return True, "Zertifikat gültig."
    except ssl.SSLError as e:
        return False, f"Zertifikat noch nicht fertig ({e.reason or 'SSL'})."
    except OSError as e:
        return False, f"HTTPS noch nicht erreichbar ({e.__class__.__name__})."


def pruefen(sd, dns=None, tls=None):
    """Status einer Domain neu bestimmen. -> ShopDomain"""
    dns, tls = dns or dns_pruefen, tls or tls_pruefen
    ok, meldung = dns(sd.domain)
    if not ok:
        sd.status, sd.meldung = ShopDomain.OFFEN, meldung
    else:
        ok_tls, meldung_tls = tls(sd.domain)
        if ok_tls:
            if sd.status != ShopDomain.VERBUNDEN:
                sd.verbunden_seit = timezone.now()
            sd.status, sd.meldung = ShopDomain.VERBUNDEN, "Verbunden – der Shop ist unter dieser Domain erreichbar."
        else:
            # DNS stimmt: ab jetzt darf der Webserver das Zertifikat holen (tls_erlaubt)
            sd.status = ShopDomain.ZERTIFIKAT if sd.status in (ShopDomain.DNS, ShopDomain.ZERTIFIKAT) else ShopDomain.DNS
            sd.meldung = f"{meldung} {meldung_tls}"
    sd.geprueft_am = timezone.now()
    sd.save(update_fields=["status", "meldung", "geprueft_am", "verbunden_seit"])
    hosts.vergessen(sd.domain, sd.mandant)
    return sd


def verbunden(mandant):
    return ShopDomain.objects.filter(mandant=mandant, haupt=True, status=ShopDomain.VERBUNDEN).first()
