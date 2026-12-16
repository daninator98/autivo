from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def euro(wert):
    """1234.5 -> 1.234,50 €"""
    try:
        d = Decimal(wert).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        return ""
    text = f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{text} €"


@register.filter
def plus(a, b):
    """Dezimal-Addition (Djangos add-Filter schneidet Nachkommastellen ab)."""
    try:
        return Decimal(a) + Decimal(b)
    except (InvalidOperation, TypeError, ValueError):
        return ""


@register.filter
def brutto(netto, steuersatz):
    """Nettobetrag -> Brutto (für die Anzeige an der Kasse)."""
    try:
        from artikel.kalkulation import brutto as brutto_rechnen

        return brutto_rechnen(netto, steuersatz)
    except (InvalidOperation, TypeError, ValueError):
        return ""


@register.filter
def zahl(wert):
    """Mengen ohne unnötige Nachkommastellen: 2.000 -> 2, 1.500 -> 1,5"""
    try:
        d = Decimal(wert)
    except (InvalidOperation, TypeError, ValueError):
        return ""
    if d == d.to_integral_value():
        return str(d.quantize(Decimal(1)))
    return f"{d.normalize():f}".replace(".", ",")


@register.filter
def mm(wert):
    """Profiltiefe mit einer Nachkommastelle: 3.5 -> 3,5 ; None -> –"""
    try:
        return f"{Decimal(wert).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}".replace(".", ",")
    except (InvalidOperation, TypeError, ValueError):
        return "–"


class _InternNode(template.Node):
    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        # Nur bei ausdrücklich intern=True (Mitarbeiter ohne Kundenansicht). Fehlt der Wert, wird nichts ausgegeben.
        return self.nodelist.render(context) if context.get("intern") is True else ""


@register.tag(name="intern")
def intern_block(parser, token):
    """{% intern %}…{% endintern %}: interne Zahlen (EK, Rohertrag, Marge …) nur ohne Kundenansicht rendern.

    In der Kundenansicht wird der Inhalt serverseitig weggelassen – er steht dann auch nicht im HTML-Quelltext.
    """
    nodelist = parser.parse(("endintern",))
    parser.delete_first_token()
    return _InternNode(nodelist)


@register.filter
def prozent(wert):
    """12.5 -> '12,5 %'; None -> '–'."""
    if wert is None or wert == "":
        return "–"
    return f"{Decimal(wert):.1f}".replace(".", ",") + " %"


@register.filter
def einwilligung_fuer(kunde, kanal):
    """Gültige Einwilligung des Kunden für den Kanal (oder None)."""
    return kunde.einwilligung(kanal)


@register.filter
def get_item(werte, schluessel):
    """dict-Zugriff im Template: {{ d|get_item:key }}"""
    try:
        return werte.get(schluessel)
    except AttributeError:
        return None


@register.filter
def monatlich(tageswert):
    """Tagesabsatz -> Ø je Monat (30,4 Tage)."""
    from decimal import Decimal

    try:
        return (Decimal(tageswert) * Decimal("30.4")).quantize(Decimal("0.1"))
    except (TypeError, ArithmeticError):
        return tageswert


@register.filter
def marge_zu(ek, vk):
    """Marge in % aus EK und VK netto: {{ ek|marge_zu:vk }}"""
    from artikel.kalkulation import marge

    return prozent(marge(ek, vk))


@register.filter
def verdeckt(wert, aktiv):
    """{{ betrag|euro|verdeckt:verdeckt }}: in der Kundenansicht „•••“ statt Betrag/Name (serverseitig, nicht im Quelltext)."""
    return "•••" if aktiv else wert


@register.simple_tag
def beleg_design():
    """Firmen-Design für Druck/PDF (auch ohne Request-Kontext): Hauptfarbe (wenn „auf Belegen“) und Autivo-Hinweis."""
    from django.conf import settings

    from kern.models import Design
    d = Design.laden()
    return {"farbe": d.hauptfarbe if d.auf_belegen else "", "hinweis": d.belege_autivo_hinweis,
            "version": getattr(settings, "AUTIVO_VERSION", "")}
