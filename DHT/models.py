import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Dht11(models.Model):
    temperature = models.FloatField()
    humidity = models.FloatField()
    date = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Mesure"
        verbose_name_plural = "Mesures"

    def __str__(self):
        return f"{self.temperature} °C / {self.humidity} %"


class Configuration(models.Model):
    """Seuils et réglages de surveillance (une seule ligne, id=1)."""

    temp_min = models.FloatField("Température minimale (°C)", default=2.0)
    temp_max = models.FloatField("Température maximale (°C)", default=8.0)
    hum_min = models.FloatField("Humidité minimale (%)", default=30.0)
    hum_max = models.FloatField("Humidité maximale (%)", default=80.0)
    confirmations = models.PositiveSmallIntegerField(
        "Mesures consécutives hors limites avant alerte",
        default=3,
        help_text="Évite les fausses alertes dues à une mesure isolée du capteur.",
    )
    delai_escalade_minutes = models.PositiveIntegerField(
        "Délai avant escalade (minutes)",
        default=120,
        help_text="Sans validation pendant ce délai, l'alerte passe au niveau supérieur.",
    )
    surveiller_hors_ligne = models.BooleanField("Alerter si le capteur ne répond plus", default=True)
    delai_hors_ligne_minutes = models.PositiveIntegerField(
        "Capteur considéré hors ligne après (minutes)", default=5
    )
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Configuration"
        verbose_name_plural = "Configuration"

    def __str__(self):
        return "Configuration de la surveillance"

    def clean(self):
        errors = {}
        if self.temp_min >= self.temp_max:
            errors["temp_max"] = "Doit être supérieure à la température minimale."
        if self.hum_min >= self.hum_max:
            errors["hum_max"] = "Doit être supérieure à l'humidité minimale."
        if self.confirmations < 1:
            errors["confirmations"] = "Au moins 1."
        if self.delai_escalade_minutes < 1:
            errors["delai_escalade_minutes"] = "Au moins 1 minute."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    # --- statut d'une mesure -------------------------------------------------
    def temp_ok(self, value):
        return self.temp_min <= value <= self.temp_max

    def hum_ok(self, value):
        return self.hum_min <= value <= self.hum_max

    def statut_mesure(self, temperature, humidity):
        """Retourne la liste des écarts ('temp_haute', 'hum_basse', ...)."""
        ecarts = []
        if temperature > self.temp_max:
            ecarts.append("temp_haute")
        elif temperature < self.temp_min:
            ecarts.append("temp_basse")
        if humidity > self.hum_max:
            ecarts.append("hum_haute")
        elif humidity < self.hum_min:
            ecarts.append("hum_basse")
        return ecarts


class Profil(models.Model):
    """Place d'un utilisateur dans la hiérarchie d'alerte + liaison Telegram."""

    ADMIN = 1
    SUPERVISEUR = 2
    OPERATEUR = 3
    NIVEAUX = [
        (ADMIN, "Administrateur"),
        (SUPERVISEUR, "Superviseur"),
        (OPERATEUR, "Opérateur"),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profil")
    niveau = models.PositiveSmallIntegerField(
        "Niveau dans la hiérarchie",
        choices=NIVEAUX,
        null=True,
        blank=True,
        help_text="Les opérateurs sont prévenus en premier, puis le superviseur, puis l'administrateur. "
        "Vide = consultation seulement, jamais notifié.",
    )
    telephone = models.CharField("Téléphone", max_length=30, blank=True)
    telegram_chat_id = models.CharField("Telegram chat id", max_length=40, blank=True)
    telegram_nom = models.CharField("Compte Telegram", max_length=100, blank=True)
    code_liaison = models.CharField(max_length=16, unique=True, blank=True)
    notifier_email = models.BooleanField("Recevoir aussi les alertes par email", default=False)

    class Meta:
        verbose_name = "Profil d'alerte"
        verbose_name_plural = "Profils d'alerte"

    def __str__(self):
        return f"{self.user.get_username()} ({self.get_niveau_display() or 'consultation'})"

    def save(self, *args, **kwargs):
        if not self.code_liaison:
            self.code_liaison = secrets.token_urlsafe(9)[:12]
        super().save(*args, **kwargs)

    @property
    def telegram_lie(self):
        return bool(self.telegram_chat_id)

    @property
    def peut_valider(self):
        return self.niveau is not None or self.user.is_superuser

    @property
    def peut_configurer(self):
        return self.niveau == self.ADMIN or self.user.is_superuser

    def nouveau_code(self):
        self.code_liaison = secrets.token_urlsafe(9)[:12]
        self.save(update_fields=["code_liaison"])


class Alerte(models.Model):
    TEMP_HAUTE = "temp_haute"
    TEMP_BASSE = "temp_basse"
    HUM_HAUTE = "hum_haute"
    HUM_BASSE = "hum_basse"
    HORS_LIGNE = "hors_ligne"
    TEST = "test"
    TYPES = [
        (TEMP_HAUTE, "Température trop haute"),
        (TEMP_BASSE, "Température trop basse"),
        (HUM_HAUTE, "Humidité trop haute"),
        (HUM_BASSE, "Humidité trop basse"),
        (HORS_LIGNE, "Capteur hors ligne"),
        (TEST, "Alerte de test"),
    ]

    OUVERTE = "ouverte"
    VALIDEE = "validee"
    STATUTS = [(OUVERTE, "Ouverte"), (VALIDEE, "Validée")]

    type = models.CharField(max_length=20, choices=TYPES)
    statut = models.CharField(max_length=10, choices=STATUTS, default=OUVERTE, db_index=True)
    cree_le = models.DateTimeField(auto_now_add=True, db_index=True)
    valeur = models.FloatField("Valeur au déclenchement", null=True, blank=True)
    valeur_extreme = models.FloatField("Pire valeur relevée", null=True, blank=True)
    seuil = models.FloatField(null=True, blank=True)
    niveau_actuel = models.PositiveSmallIntegerField(choices=Profil.NIVEAUX, null=True, blank=True)
    derniere_notification = models.DateTimeField(null=True, blank=True)
    retour_normale_le = models.DateTimeField("Retour à la normale", null=True, blank=True)
    validee_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="alertes_validees"
    )
    validee_le = models.DateTimeField(null=True, blank=True)
    commentaire = models.TextField(blank=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "Alerte"
        verbose_name_plural = "Alertes"

    def __str__(self):
        return f"#{self.pk} {self.get_type_display()} ({self.get_statut_display()})"

    @property
    def unite(self):
        if self.type in (self.TEMP_HAUTE, self.TEMP_BASSE):
            return "°C"
        if self.type in (self.HUM_HAUTE, self.HUM_BASSE):
            return "%"
        if self.type == self.HORS_LIGNE:
            return "min"
        return ""

    @property
    def est_ouverte(self):
        return self.statut == self.OUVERTE

    @property
    def gravite(self):
        """critical si en cours, serious si revenue à la normale mais non validée, good si validée."""
        if self.statut == self.VALIDEE:
            return "good"
        return "serious" if self.retour_normale_le else "critical"

    @property
    def fin(self):
        return self.retour_normale_le or self.validee_le


class EvenementAlerte(models.Model):
    CREATION = "creation"
    NOTIFICATION = "notification"
    ECHEC = "echec"
    ESCALADE = "escalade"
    RETOUR = "retour"
    VALIDATION = "validation"
    INFO = "info"
    TYPES = [
        (CREATION, "Déclenchement"),
        (NOTIFICATION, "Notification envoyée"),
        (ECHEC, "Échec d'envoi"),
        (ESCALADE, "Escalade"),
        (RETOUR, "Retour à la normale"),
        (VALIDATION, "Validation"),
        (INFO, "Information"),
    ]

    alerte = models.ForeignKey(Alerte, on_delete=models.CASCADE, related_name="evenements")
    date = models.DateTimeField(auto_now_add=True)
    type = models.CharField(max_length=20, choices=TYPES)
    destinataire = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    canal = models.CharField(max_length=20, blank=True)
    message = models.TextField(blank=True)
    tg_chat_id = models.CharField(max_length=40, blank=True)
    tg_message_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["date", "id"]

    def __str__(self):
        return f"{self.get_type_display()} – {self.message[:60]}"
