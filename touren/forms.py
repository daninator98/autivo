from django import forms
from django.contrib.auth.models import User

from .models import WOCHENTAGE, Tour


class TourForm(forms.ModelForm):
    tage = forms.MultipleChoiceField(label="Wochentage", choices=WOCHENTAGE, widget=forms.CheckboxSelectMultiple, required=False)

    class Meta:
        model = Tour
        fields = ["name", "abfahrt", "fahrer", "aktiv", "notiz"]
        widgets = {"abfahrt": forms.TimeInput(attrs={"type": "time"}, format="%H:%M")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .logik import fahrer_name

        self.fields["fahrer"].queryset = (User.objects.filter(is_active=True, groups__name="Fahrer").select_related("fahrer_profil")
                                          .order_by("fahrer_profil__kuerzel", "first_name", "username"))
        self.fields["fahrer"].label_from_instance = fahrer_name
        self.fields["fahrer"].help_text = "Standard-Fahrer dieser Tour (je Tag in der Planung änderbar)."
        self.fields["tage"].initial = self.instance.tage if self.instance.pk else ["0", "1", "2", "3", "4"]
        self.order_fields(["name", "tage", "abfahrt", "fahrer", "aktiv", "notiz"])

    def save(self, commit=True):
        self.instance.wochentage = ",".join(sorted(self.cleaned_data.get("tage") or []))
        return super().save(commit)
