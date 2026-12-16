from django.utils import timezone

from kern.dienste import ProtokollBefehl


class Command(ProtokollBefehl):
    dienst = "shop_domains_pruefen"
    nur_firma_eins = True  # Domains liegen zentral – ein Lauf für alle Firmen
    help = "Shop-Domains prüfen (DNS, Zertifikat) – nicht verbundene alle 15 Minuten, verbundene einmal täglich."

    def handle(self, *args, **options):
        from datetime import timedelta

        from plattform.models import ShopDomain
        from shop import domains

        jetzt = timezone.now()
        n = 0
        for sd in ShopDomain.objects.select_related("mandant"):
            if sd.status == ShopDomain.VERBUNDEN and sd.geprueft_am and sd.geprueft_am > jetzt - timedelta(hours=23):
                continue
            alt = sd.status
            domains.pruefen(sd)
            n += 1
            if sd.status != alt:
                self.stdout.write(f"{sd.domain} ({sd.mandant.name}): {alt} → {sd.status}")
        self.stdout.write(f"{n} Domain(s) geprüft.")
