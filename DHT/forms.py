from django import forms

from .models import Configuration


class ConfigurationForm(forms.ModelForm):
    class Meta:
        model = Configuration
        fields = [
            "temp_min",
            "temp_max",
            "hum_min",
            "hum_max",
            "confirmations",
            "delai_escalade_minutes",
            "surveiller_hors_ligne",
            "delai_hors_ligne_minutes",
        ]
        widgets = {
            "temp_min": forms.NumberInput(attrs={"step": "0.1"}),
            "temp_max": forms.NumberInput(attrs={"step": "0.1"}),
            "hum_min": forms.NumberInput(attrs={"step": "1"}),
            "hum_max": forms.NumberInput(attrs={"step": "1"}),
        }


class ValidationForm(forms.Form):
    commentaire = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.TextInput(attrs={"placeholder": "Action menée (facultatif) – ex. porte refermée"}),
    )
    recu = forms.BooleanField(
        required=True,
        label="J’ai bien vu et reçu cet incident",
        error_messages={"required": "Coche « J’ai bien vu et reçu cet incident » pour valider."},
    )
