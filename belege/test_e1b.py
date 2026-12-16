"""E1b: Proforma/Packschein, Textbausteine, Vorgangsleiste, F-Tasten."""
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from kern.models import Firma
from kern.rollen import THEKE
from kunden.models import Kunde
from lager.models import Lagerbewegung, Lagerplatz, buchen

from . import logik
from .models import Beleg, Textbaustein


class E1bTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.name = "Demo"
        f.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Werkstatt Müller")
        platz = Lagerplatz.objects.create(bezeichnung="A-01-03")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("12.34"),
                                             standard_lagerplatz=platz)
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)

    def beleg(self, typ=Beleg.AUFTRAG, abschliessen=True):
        b = Beleg.objects.create(typ=typ, kunde=self.kunde, erstellt_von=self.chef)
        logik.artikel_hinzufuegen(b, self.filter, D("2"))
        return logik.abschliessen(b, self.chef) if abschliessen else b

    # ---- Druckvarianten ----
    def test_proforma(self):
        au = self.beleg()
        r = self.client.get(reverse("belege:druck", args=[au.pk]) + "?variante=proforma")
        self.assertContains(r, "Proforma-Rechnung zu Auftrag")
        self.assertContains(r, "§ 14 UStG")
        self.assertContains(r, "12,34")
        self.assertContains(self.client.get(reverse("belege:detail", args=[au.pk]), follow=True), "variante=proforma")

    def test_packschein_ohne_preise_mit_lagerplatz(self):
        au = self.beleg()
        r = self.client.get(reverse("belege:druck", args=[au.pk]) + "?variante=packschein")
        self.assertContains(r, "Packschein zu Auftrag")
        self.assertContains(r, "A-01-03")
        self.assertNotContains(r, "12,34")
        self.assertNotContains(r, "Gesamt")

    def test_unerlaubte_variante_wird_ignoriert(self):
        re = self.beleg(typ=Beleg.RECHNUNG)
        r = self.client.get(reverse("belege:druck", args=[re.pk]) + "?variante=proforma")
        self.assertNotContains(r, "Proforma")
        self.assertContains(r, "12,34")

    # ---- Textbausteine ----
    def test_textbausteine_pflegen_und_im_editor(self):
        r = self.client.post(reverse("belege:textbaustein_neu"),
                             {"titel": "Altteil", "text": "Bitte Altteil zurückbringen.", "belegtypen": "au, re",
                              "sortierung": "0", "aktiv": "on"})
        self.assertRedirects(r, reverse("belege:textbausteine"))
        t = Textbaustein.objects.get()
        self.assertEqual(t.belegtypen, "AU RE")
        Textbaustein.objects.create(titel="Nur Angebot", text="x", belegtypen="AN")
        seite = self.client.get(reverse("belege:detail", args=[self.beleg(abschliessen=False).pk]) + "?details=1")
        self.assertContains(seite, "<option value=\"0\">Altteil</option>", html=False)
        self.assertNotContains(seite, "Nur Angebot")

    def test_textbaustein_falsches_kuerzel(self):
        r = self.client.post(reverse("belege:textbaustein_neu"), {"titel": "X", "text": "y", "belegtypen": "XY", "sortierung": "0"})
        self.assertContains(r, "Unbekannte Kürzel")

    def test_textbausteine_nur_buero(self):
        theke = User.objects.create_user("theke", password="x")
        theke.groups.add(Group.objects.get_or_create(name=THEKE)[0])
        self.client.force_login(theke)
        self.assertNotEqual(self.client.get(reverse("belege:textbausteine")).status_code, 200)

    # ---- Vorgangsleiste & F-Tasten ----
    def test_vorgangsleiste_zeigt_entwuerfe(self):
        entwurf = self.beleg(abschliessen=False)
        self.beleg()                                       # abgeschlossen: nicht in der Leiste
        r = self.client.get(reverse("belege:liste"))
        self.assertContains(r, 'class="vorgangsleiste"')
        self.assertContains(r, reverse("belege:detail", args=[entwurf.pk]))
        self.assertEqual(len(r.context["offene_vorgaenge"]()), 1)

    def test_f_tasten(self):
        r = self.client.get(reverse("start"))
        self.assertContains(r, 'data-taste="F2"')
        self.assertContains(r, 'data-taste="F3"')
        self.assertContains(r, "js/tasten.js")
