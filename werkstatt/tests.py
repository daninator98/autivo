import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from kern.rollen import ALLE_ROLLEN, LAGER, STEUERBERATER, WERKSTATT
from kunden.models import Fahrzeug, Kunde

from . import reifen
from .models import ReifenHistorie, Reifenlagerort, Reifensatz, lies_dimension

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


def benutzer(name, *rollen):
    for r in ALLE_ROLLEN:
        Group.objects.get_or_create(name=r)
    u = User.objects.create_user(name, password="Test-Passwort-123")
    for r in rollen:
        u.groups.add(Group.objects.get(name=r))
    return u


class Grund(TestCase):
    def setUp(self):
        self.kunde = Kunde.objects.create(name="Erika Muster")
        self.fz = Fahrzeug.objects.create(kunde=self.kunde, kennzeichen="MS-AB 123", hersteller="VW", modell="Golf")
        reifen.lagerorte_anlegen("A", 1, 1, 2, 2)  # 4 Plätze: A-01-1-1 … A-01-2-2

    def satz(self, **kw):
        daten = {"kunde": self.kunde, "fahrzeug": self.fz, "saison": Reifensatz.SOMMER}
        daten.update(kw)
        return Reifensatz(**daten)


class LagerplatzTests(Grund):
    def test_code_und_suche_nach_code(self):
        ort = Reifenlagerort.objects.get(halle="A", regal=1, ebene=2, platz=1)
        self.assertEqual(ort.code, "A-01-2-1")
        self.assertEqual(Reifenlagerort.aus_code("a 1 2 1"), ort)
        self.assertEqual(Reifenlagerort.aus_code("A-01-2-1"), ort)
        self.assertIsNone(Reifenlagerort.aus_code("Quatsch"))

    def test_vorschlag_nimmt_ersten_freien_platz(self):
        s1 = reifen.einlagern(self.satz())
        s2 = reifen.einlagern(self.satz())
        self.assertEqual(s1.lagerort.code, "A-01-1-1")
        self.assertEqual(s2.lagerort.code, "A-01-1-2")
        self.assertEqual(Reifenlagerort.freie().count(), 2)

    def test_platz_nie_doppelt_belegt(self):
        ort = Reifenlagerort.objects.first()
        reifen.einlagern(self.satz(), ort)
        with self.assertRaises(reifen.PlatzBelegt):
            reifen.einlagern(self.satz(), ort)
        self.assertEqual(Reifensatz.objects.count(), 1)

    def test_datenbankregel_greift_auch_ohne_logik(self):
        ort = Reifenlagerort.objects.first()
        Reifensatz.objects.create(kunde=self.kunde, lagerort=ort, status=Reifensatz.EINGELAGERT)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Reifensatz.objects.create(kunde=self.kunde, lagerort=ort, status=Reifensatz.ABHOLBEREIT)
        # Ausgelagerte Sätze dürfen auf einen Platz verweisen, ohne ihn zu blockieren
        Reifensatz.objects.create(kunde=self.kunde, lagerort=ort, status=Reifensatz.AUSGELAGERT)

    def test_bereitstellen_haelt_platz_auslagern_gibt_frei(self):
        s = reifen.einlagern(self.satz())
        ort = s.lagerort
        reifen.bereitstellen(s)
        self.assertNotIn(ort, Reifenlagerort.freie())
        reifen.auslagern(s)
        s.refresh_from_db()
        self.assertIsNone(s.lagerort)
        self.assertIn(ort, Reifenlagerort.freie())

    def test_umlagern_auf_belegten_platz_verboten(self):
        a = reifen.einlagern(self.satz())
        b = reifen.einlagern(self.satz())
        with self.assertRaises(reifen.PlatzBelegt):
            reifen.umlagern(b, a.lagerort)
        frei = Reifenlagerort.vorschlag()
        reifen.umlagern(b, frei)
        b.refresh_from_db()
        self.assertEqual(b.lagerort, frei)

    def test_kein_freier_platz(self):
        Reifenlagerort.objects.update(aktiv=False)
        with self.assertRaises(reifen.PlatzBelegt):
            reifen.einlagern(self.satz())

    def test_inaktiver_platz_wird_nicht_vorgeschlagen(self):
        erster = Reifenlagerort.objects.first()
        erster.aktiv = False
        erster.save()
        self.assertNotEqual(Reifenlagerort.vorschlag(), erster)


class HistorieTests(Grund):
    def test_historie_mit_profil_und_unveraenderbar(self):
        s = reifen.einlagern(self.satz(profil_vl=Decimal("6.0")))
        reifen.profil_messen(s, {"profil_vl": Decimal("2.5"), "profil_vr": Decimal("3.0")})
        reifen.auslagern(s, notiz="Kunde abgeholt")
        aktionen = list(s.historie.order_by("id").values_list("aktion", flat=True))
        self.assertEqual(aktionen, [ReifenHistorie.EINGELAGERT, ReifenHistorie.PROFIL, ReifenHistorie.AUSGELAGERT])
        letzte = s.historie.order_by("id").last()
        self.assertEqual(letzte.lagerort, "A-01-1-1")  # Platz bleibt in der Historie sichtbar
        self.assertEqual(letzte.profil_vl, Decimal("2.5"))
        with self.assertRaises(ValueError):
            letzte.save()
        with self.assertRaises(ValueError):
            letzte.delete()

    def test_profil_zu_gering_je_saison(self):
        s = self.satz(saison=Reifensatz.SOMMER, profil_vl=Decimal("2.9"))
        self.assertTrue(s.profil_zu_gering())
        w = self.satz(saison=Reifensatz.WINTER, profil_vl=Decimal("3.5"), profil_vr=Decimal("5"))
        self.assertTrue(w.profil_zu_gering())
        w.profil_vl = Decimal("4.0")
        self.assertFalse(w.profil_zu_gering())


class DimensionUndSucheTests(Grund):
    def test_dimension_lesen(self):
        d = lies_dimension("205/55 R16 91V")
        self.assertEqual((d["breite"], d["querschnitt"], d["zoll"], d["lastindex"], d["speedindex"]),
                         (205, 55, Decimal("16"), "91", "V"))
        self.assertEqual(lies_dimension("225/45ZR17 94W")["speedindex"], "W")
        self.assertEqual(lies_dimension("nix"), {})
        s = self.satz(**lies_dimension("205/55 R16 91V"))
        self.assertEqual(s.dimension, "205/55 R16 91V")

    def test_suche(self):
        s = reifen.einlagern(self.satz())
        andere = Kunde.objects.create(name="Hans Anders")
        reifen.einlagern(Reifensatz(kunde=andere))
        self.assertEqual(list(reifen.suche("msab123")), [s])
        self.assertEqual(list(reifen.suche("MS AB-123")), [s])
        self.assertEqual(list(reifen.suche("A-01-1-1")), [s])
        self.assertEqual(list(reifen.suche(f"R{s.pk}")), [s])
        self.assertEqual(list(reifen.suche("Erika Muster")), [s])
        self.assertEqual(reifen.suche("Anders").count(), 1)


class EinwilligungTests(TestCase):
    def test_erteilen_und_widerrufen(self):
        k = Kunde.objects.create(name="Test", kontaktkanal="whatsapp")
        self.assertFalse(k.darf_kontaktieren("whatsapp"))
        k.einwilligung_erteilen("whatsapp", "theke")
        k.einwilligung_erteilen("whatsapp", "theke")  # doppelt -> keine zweite
        self.assertEqual(k.einwilligungen.count(), 1)
        self.assertTrue(k.darf_kontaktieren("whatsapp"))
        self.assertEqual(k.einwilligung_widerrufen("whatsapp", "link"), 1)
        k.refresh_from_db()
        self.assertFalse(k.darf_kontaktieren("whatsapp"))
        self.assertEqual(k.kontaktkanal, "keiner")
        self.assertIsNotNone(k.einwilligungen.first().widerrufen_am)  # Nachweis bleibt erhalten


class SeitenTests(Grund):
    def setUp(self):
        super().setUp()
        self.medien = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.medien, ignore_errors=True)
        self.mech = benutzer("mechaniker", WERKSTATT)
        self.client.force_login(self.mech)

    def test_einlagern_ueber_formular_mit_foto_und_etikett(self):
        ort = Reifenlagerort.objects.get(halle="A", regal=1, ebene=2, platz=2)
        with override_settings(MEDIA_ROOT=self.medien):
            antwort = self.client.post(reverse("werkstatt:reifen_neu", args=[self.kunde.pk]), {
                "lagerort": ort.pk, "fahrzeug": self.fz.pk, "saison": "winter", "dimension": "195/65 R15 91T",
                "anzahl": 4, "dot": "2321", "profil_vl": "5.5", "felgenart": "stahl",
                "fotos": [SimpleUploadedFile("reifen.png", PNG, "image/png")],
            })
            s = Reifensatz.objects.get()
            self.assertRedirects(antwort, reverse("werkstatt:reifen_detail", args=[s.pk]) + "?etikett=1")
            self.assertEqual((s.lagerort, s.breite, s.zoll, s.saison), (ort, 195, Decimal("15"), "winter"))
            self.assertTrue(s.mit_felgen)
            self.assertEqual(s.lagergebuehr, Decimal("25.00"))
            self.assertEqual(s.fotos.count(), 1)
            foto = self.client.get(reverse("werkstatt:reifen_foto", args=[s.fotos.get().pk]))
            self.assertEqual(foto.status_code, 200)
            b"".join(foto.streaming_content)
        etikett = self.client.get(reverse("werkstatt:reifen_etikett", args=[s.pk]))
        self.assertContains(etikett, "<svg")
        self.assertContains(etikett, "A-01-2-2")
        self.assertContains(etikett, "MS-AB 123")
        self.assertContains(self.client.get(reverse("werkstatt:reifen_detail", args=[s.pk])), "Etikett")

    def test_kein_bild_wird_abgelehnt(self):
        antwort = self.client.post(reverse("werkstatt:reifen_neu", args=[self.kunde.pk]), {
            "lagerort": Reifenlagerort.objects.first().pk, "saison": "sommer", "anzahl": 4,
            "fotos": [SimpleUploadedFile("boese.png", b"<script>alert(1)</script>", "image/png")]})
        self.assertEqual(antwort.status_code, 200)
        self.assertFalse(Reifensatz.objects.exists())

    def test_liste_suche_springt_direkt(self):
        s = reifen.einlagern(self.satz())
        self.assertContains(self.client.get(reverse("werkstatt:reifen")), "MS-AB 123")
        self.assertRedirects(self.client.get(reverse("werkstatt:reifen"), {"q": "MSAB123"}),
                             reverse("werkstatt:reifen_detail", args=[s.pk]))

    def test_aktionen(self):
        s = reifen.einlagern(self.satz())
        url = reverse("werkstatt:reifen_aktion", args=[s.pk])
        self.client.post(url, {"aktion": "profil", "profil_vl": "2.0"})
        self.client.post(url, {"aktion": "auslagern"})
        s.refresh_from_db()
        self.assertEqual((s.status, s.profil_vl), (Reifensatz.AUSGELAGERT, Decimal("2.0")))
        self.client.post(url, {"aktion": "einlagern", "lagerort": Reifenlagerort.objects.last().pk})
        s.refresh_from_db()
        self.assertEqual((s.status, s.lagerort), (Reifensatz.EINGELAGERT, Reifenlagerort.objects.last()))

    def test_lagerplaetze_nur_fuer_lager(self):
        self.assertEqual(self.client.get(reverse("werkstatt:reifen_plaetze")).status_code, 302)
        self.client.force_login(benutzer("lagerist", LAGER))
        self.client.post(reverse("werkstatt:reifen_plaetze"),
                         {"halle": "b", "regal_von": 1, "regal_bis": 2, "ebenen": 2, "plaetze": 3})
        self.assertEqual(Reifenlagerort.objects.filter(halle="B").count(), 12)

    def test_steuerberater_kein_zugriff(self):
        self.client.force_login(benutzer("stb", STEUERBERATER))
        antwort = self.client.get(reverse("werkstatt:reifen"))
        self.assertEqual(antwort.status_code, 302)

    def test_menue_zeigt_reifenlager(self):
        self.assertContains(self.client.get(reverse("start")), "Reifenlager")
