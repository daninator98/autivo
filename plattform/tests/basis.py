from django.contrib.auth.models import Group, User
from django.test import TestCase

from kern.models import Zugang
from kern.rollen import CHEF
from plattform import mandant as mandanten
from plattform.bereitstellung import anlegen
from plattform.models import Mandant
from plattform.testhilfe import firmen_ordner_leeren

PW = "Sehr-geheim-Test-2026!"


class FirmenTestfall(TestCase):
    """Firma 1 (Testdatenbank) + echte weitere Firmen mit eigener Datenbank (einmal je Testklasse angelegt)."""
    firmen = [("Autohaus Handel GmbH", "chef@handel.test", "handel"),
              ("Werkstatt Werner", "chef@werner.test", "werkstatt")]

    @classmethod
    def setUpClass(cls):
        firmen_ordner_leeren()
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.f = []
        for name, mail, paket in cls.firmen:
            m, benutzer, _pw = anlegen(name, ansprechpartner="Max Muster", email=mail, grundpaket=paket,
                                       status=Mandant.AKTIV)
            with mandanten.aktiv(m):
                u = User.objects.get(username=benutzer)
                u.set_password(PW)
                u.save()
                Zugang.objects.filter(benutzer=u).update(muss_aendern=False)
            cls.f.append(m)
        Group.objects.get_or_create(name=CHEF)
        cls.chef1 = User.objects.create_user("chef1", password=PW)
        cls.chef1.groups.add(Group.objects.get(name=CHEF))

    def anmelden(self, name, client=None):
        c = client or self.client
        antwort = c.post("/anmelden/", {"username": name, "password": PW})
        self.assertEqual(antwort.status_code, 302, getattr(antwort, "context", None) and antwort.context["form"].errors)
        return c
