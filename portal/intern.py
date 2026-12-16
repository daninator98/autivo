"""Interne Verwaltung der Portalzugänge (Rolle Büro)."""
import re

from django.contrib import messages
from django.contrib.auth.models import User
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from kern.passwort import startpasswort_setzen
from kern.rollen import BUERO, rolle
from kunden.models import Kunde

from .models import PortalZugang


@require_POST
@rolle(BUERO)
def zugang(request, kunde_pk):
    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    aktion = request.POST.get("aktion")
    if aktion == "anlegen":
        name = re.sub(r"[^\w.@+-]", "", request.POST.get("benutzername", "").strip()) or kunde.kundennummer.lower()
        if User.objects.filter(username__iexact=name).exists():
            messages.error(request, f"Der Benutzername „{name}“ ist schon vergeben.")
            return redirect("kunden:detail", pk=kunde.pk)
        with transaction.atomic():
            user = User.objects.create_user(name, email=kunde.email,
                                            first_name=(request.POST.get("ansprechpartner") or kunde.zusatz)[:150])
            PortalZugang.objects.create(user=user, kunde=kunde, angelegt_von=request.user)
            # Startpasswort: begrenzt gültig, bei der ersten Anmeldung muss ein eigenes festgelegt werden
            passwort = startpasswort_setzen(user, request.user, neu=True)
        messages.success(request, f"Portalzugang angelegt. Benutzername: {name} · Start-Passwort: {passwort} "
                                  "– bitte jetzt notieren und dem Kunden persönlich/telefonisch mitteilen. "
                                  "Es wird nicht noch einmal angezeigt.")
    else:
        z = get_object_or_404(PortalZugang, pk=request.POST.get("zugang"), kunde=kunde)
        if aktion == "sperren":
            z.aktiv = False
            z.save(update_fields=["aktiv"])
            messages.success(request, f"Zugang {z.user.username} gesperrt.")
        elif aktion == "entsperren":
            z.aktiv = True
            z.save(update_fields=["aktiv"])
            messages.success(request, f"Zugang {z.user.username} wieder freigeschaltet.")
        elif aktion == "passwort":
            passwort = startpasswort_setzen(z.user, request.user)
            messages.success(request, f"Neues Start-Passwort für {z.user.username}: {passwort} – bitte notieren und weitergeben.")
    return redirect("kunden:detail", pk=kunde.pk)
