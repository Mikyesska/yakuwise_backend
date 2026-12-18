from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from apps.project.models import Proyecto

from .fotos import borrar_archivos


def todos_los_dias():
    return [1, 2, 3, 4, 5, 6, 7]


def _ruta_foto(carpeta, nombre):
    # Nombre al azar: no revela de qué planta ni de quién es la foto
    extension = Path(nombre).suffix.lower() or '.jpg'
    return f'{carpeta}/{timezone.localdate():%Y/%m}/{uuid4().hex}{extension}'


def ruta_foto_medicion(instance, filename):
    return _ruta_foto('mediciones', filename)


def ruta_foto_actividad(instance, filename):
    return _ruta_foto('actividades', filename)


# Modelo frecuencia de monitoreo
class FrecuenciaMonitoreo(models.Model):
    id_frecuencia = models.AutoField(primary_key=True)
    nombre_frecuencia = models.CharField(max_length=100)
    abreviatura = models.CharField(max_length=10)
    descripcion = models.TextField(blank=True)
    # Días ISO en que toca medir (1 = lunes … 7 = domingo). Vacío = sin día fijo.
    dias_semana = models.JSONField(default=todos_los_dias, blank=True)
    estado = models.BooleanField()

    class Meta:
        db_table = 'frecuencia_monitoreo'
        verbose_name = "Frecuencia de monitoreo"
        verbose_name_plural = "Frecuencias de monitoreo"

    def __str__(self):
        return self.nombre_frecuencia


# Modelo de horario de monitoreo
class HorarioMonitoreo(models.Model):
    id_horario = models.AutoField(primary_key=True)
    nombre_horario = models.CharField(max_length=100)
    abreviatura_horario = models.CharField(max_length=10)
    descripcion_horario = models.TextField(blank=True)
    hora = models.TimeField()
    estado = models.BooleanField()

    class Meta:
        db_table = 'horario_monitoreo'
        verbose_name = "Horario de monitoreo"
        verbose_name_plural = "Horarios de monitoreo"

    def __str__(self):
        return self.nombre_horario


# Modelo tipo de parametro
class TipoParametro(models.Model):
    id_tipo_parametro = models.AutoField(primary_key=True)
    nombre_tipo_parametro = models.CharField(max_length=50)
    estado = models.BooleanField()

    class Meta:
        db_table = 'tipo_parametro'
        verbose_name = "Tipo de parametro"
        verbose_name_plural = "Tipos de parametro"

    def __str__(self):
        return self.nombre_tipo_parametro


# Modelo unidad de medida
class UnidadMedida(models.Model):
    id_unidad_medida = models.AutoField(primary_key=True)
    nombre_unidad_medida = models.CharField(max_length=100)
    abreviatura = models.CharField(max_length=15)
    estado = models.BooleanField()

    class Meta:
        db_table = 'unidad_medida'
        verbose_name = "Unidad de medida"
        verbose_name_plural = "Unidades de medida"

    def __str__(self):
        return self.nombre_unidad_medida


# Modelo de parametro
class Parametro(models.Model):
    id_parametro = models.AutoField(primary_key=True)
    nombre_parametro = models.CharField(max_length=100, unique=True)
    abreviatura = models.CharField(max_length=20, null=True, blank=True)
    id_unidad_medida = models.ForeignKey(
        "UnidadMedida", on_delete=models.PROTECT, db_column="id_unidad_medida"
    )
    id_tipo_parametro = models.ForeignKey(
        "TipoParametro", on_delete=models.PROTECT, db_column="id_tipo_parametro"
    )
    # Rango físicamente posible (p. ej. pH 0 a 14): fuera de él es error de digitación.
    # No confundir con LimiteParametro, que es el rango permisible en cada punto.
    valor_minimo = models.DecimalField(
        max_digits=14, decimal_places=4, null=True, blank=True
    )
    valor_maximo = models.DecimalField(
        max_digits=14, decimal_places=4, null=True, blank=True
    )
    estado = models.BooleanField(default=True)

    class Meta:
        db_table = "parametro"
        ordering = ["id_parametro"]

    def __str__(self):
        return f"{self.nombre_parametro} ({self.abreviatura})"


# Modelo parametro punto de muestreo
class ParametroPuntoMuestreo(models.Model):
    id_parametro_punto_muestreo = models.AutoField(primary_key=True)
    id_parametro = models.ForeignKey(
        'Parametro', on_delete=models.CASCADE, db_column='id_parametro'
    )
    id_punto_muestreo = models.ForeignKey(
        'PuntoMuestreo', on_delete=models.CASCADE, db_column='id_punto_muestreo'
    )
    id_frecuencia = models.ForeignKey(
        FrecuenciaMonitoreo, on_delete=models.CASCADE, db_column='id_frecuencia'
    )
    id_horario = models.ForeignKey(
        HorarioMonitoreo, on_delete=models.CASCADE, db_column='id_horario'
    )

    class Meta:
        db_table = 'parametro_punto_muestreo'
        verbose_name = "Parametro punto de muestreo"
        verbose_name_plural = "Parametros puntos de muestreo"
        constraints = [
            # Un parámetro puede medirse varias veces al día en un punto,
            # pero no dos veces en el mismo horario.
            models.UniqueConstraint(
                fields=['id_parametro', 'id_punto_muestreo', 'id_horario'],
                name='uq_parametro_punto_horario',
            ),
        ]

    def __str__(self):
        return f"{self.id_parametro} – {self.id_punto_muestreo} ({self.id_horario})"


# Modelo de monitoreo: valor medido por el operador en un punto, horario y día
class Monitoreo(models.Model):
    id_monitoreo = models.AutoField(primary_key=True)
    valor_monitoreo = models.DecimalField(max_digits=14, decimal_places=4)
    # Día al que corresponde la medición; fecha_monitoreo es cuándo se registró
    fecha_programada = models.DateField(default=timezone.localdate)
    fecha_monitoreo = models.DateTimeField(auto_now_add=True)
    observacion = models.CharField(max_length=500, blank=True, default='')
    # Límites vigentes al registrar: el historial no cambia si luego se editan
    limite_inferior = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    limite_superior = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    fuera_de_rango = models.BooleanField(default=False)
    # Foto opcional de la lectura, si el proyecto tiene activadas las fotos
    foto = models.ImageField(upload_to=ruta_foto_medicion, blank=True, default='')
    foto_miniatura = models.ImageField(
        upload_to=ruta_foto_medicion, blank=True, default=''
    )
    id_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='monitoreos',
        db_column='id_usuario',
        null=True,
    )
    id_parametro_punto_muestreo = models.ForeignKey(
        'ParametroPuntoMuestreo',
        on_delete=models.CASCADE,
        db_column='id_parametro_punto_muestreo',
    )

    class Meta:
        db_table = 'monitoreo'
        verbose_name = "Monitoreo"
        verbose_name_plural = "Monitoreos"
        constraints = [
            models.UniqueConstraint(
                fields=['id_parametro_punto_muestreo', 'fecha_programada'],
                name='uq_monitoreo_asignacion_fecha',
            ),
        ]
        indexes = [
            models.Index(fields=['fecha_programada'], name='ix_monitoreo_fecha'),
        ]

    def __str__(self):
        return f"Monitoreo {self.id_monitoreo}: {self.valor_monitoreo}"

    def evaluar_rango(self):
        """Actualiza fuera_de_rango según los límites guardados en el registro."""
        inferior, superior = self.limite_inferior, self.limite_superior
        self.fuera_de_rango = (
            inferior is not None and self.valor_monitoreo < inferior
        ) or (superior is not None and self.valor_monitoreo > superior)


# Modelo corrección de monitoreo: deja rastro de cada cambio de valor
class CorreccionMonitoreo(models.Model):
    id_correccion = models.AutoField(primary_key=True)
    id_monitoreo = models.ForeignKey(
        Monitoreo,
        on_delete=models.CASCADE,
        related_name='correcciones',
        db_column='id_monitoreo',
    )
    valor_anterior = models.DecimalField(max_digits=14, decimal_places=4)
    valor_nuevo = models.DecimalField(max_digits=14, decimal_places=4)
    motivo = models.CharField(max_length=300)
    id_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, db_column='id_usuario'
    )
    fecha_correccion = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'correccion_monitoreo'
        verbose_name = "Corrección de monitoreo"
        verbose_name_plural = "Correcciones de monitoreo"
        ordering = ['id_correccion']

    def __str__(self):
        return f"{self.valor_anterior} → {self.valor_nuevo}"


# Modelo tipo de error
class TipoError(models.Model):
    id_tipo_error = models.AutoField(primary_key=True)
    nombre_tipo_error = models.CharField(max_length=150)

    class Meta:
        db_table = 'tipo_error'
        verbose_name = "Tipo de error"
        verbose_name_plural = "Tipos de errores"

    def __str__(self):
        return self.nombre_tipo_error


class AnormalidadQuerySet(models.QuerySet):
    def con_detalle(self):
        """Trae en una consulta lo necesario para describir la medición."""
        asignacion = 'id_monitoreo__id_parametro_punto_muestreo'
        return self.select_related(
            'id_tipo_error',
            'id_monitoreo__id_usuario__id_persona',
            f'{asignacion}__id_parametro__id_unidad_medida',
            f'{asignacion}__id_horario',
            f'{asignacion}__id_punto_muestreo__id_etapa__id_planta__proyecto',
        )


# Modelo anormalidad
class Anormalidad(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Pendiente'
        EN_ATENCION = 'EN_ATENCION', 'En atención'
        CERRADA = 'CERRADA', 'Cerrada'

    id_anormmalidad = models.AutoField(primary_key=True)
    fecha_anormalidad = models.DateTimeField()
    id_tipo_error = models.ForeignKey(
        'TipoError', on_delete=models.CASCADE, db_column='id_tipo_error'
    )
    id_monitoreo = models.ForeignKey(
        'Monitoreo', on_delete=models.CASCADE, db_column='id_monitoreo'
    )
    estado = models.CharField(
        max_length=15, choices=Estado.choices, default=Estado.PENDIENTE
    )
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    objects = AnormalidadQuerySet.as_manager()

    class Meta:
        db_table = 'anormalidad'
        verbose_name = "Anormalidad"
        verbose_name_plural = "Anormalidades"

    def __str__(self):
        return f"Anormalidad {self.id_anormmalidad}"


# Modelo accion correctiva
class AccionCorrectiva(models.Model):
    id_accion_correctiva = models.AutoField(primary_key=True)
    descripcion = models.TextField(blank=True)
    fecha_accion_correctiva = models.DateTimeField()
    id_anormalidad = models.ForeignKey(
        'Anormalidad', on_delete=models.CASCADE, db_column='id_anormalidad'
    )
    id_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        db_column='id_usuario',
        null=True,
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'accion_correctiva'
        verbose_name = "Accion correctiva"
        verbose_name_plural = "Acciones correctivas"

    def __str__(self):
        return f"Acción correctiva {self.id_accion_correctiva}"


# Modelo notificación: aviso de una anormalidad a una persona
class Notificacion(models.Model):
    id_notificacion = models.AutoField(primary_key=True)
    id_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notificaciones',
        db_column='id_usuario',
    )
    # Si la anormalidad se retira por una corrección, su aviso también
    id_anormalidad = models.ForeignKey(
        'Anormalidad',
        on_delete=models.CASCADE,
        related_name='notificaciones',
        db_column='id_anormalidad',
    )
    leida = models.BooleanField(default=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'notificacion'
        verbose_name = "Notificación"
        verbose_name_plural = "Notificaciones"
        ordering = ['-id_notificacion']
        constraints = [
            models.UniqueConstraint(
                fields=['id_usuario', 'id_anormalidad'],
                name='uq_notificacion_usuario_anormalidad',
            ),
        ]

    def __str__(self):
        return f"Notificación {self.id_notificacion}"


# Modelo tipo de planta
class TipoPlanta(models.Model):
    id_tipo_planta = models.AutoField(primary_key=True)
    nombre_tipo_planta = models.CharField(max_length=250)
    estado = models.BooleanField()

    class Meta:
        db_table = 'tipo_planta'
        verbose_name = "Tipo de planta"
        verbose_name_plural = "Tipos de plantas"
        ordering = ['id_tipo_planta']

    def __str__(self):
        return self.nombre_tipo_planta


# Modelo planta
class Planta(models.Model):
    id_planta = models.AutoField(primary_key=True)
    tipo_planta = models.ForeignKey(
        'TipoPlanta', on_delete=models.CASCADE, db_column='tipo_planta'
    )
    nombre_planta = models.CharField(max_length=300)
    abreviatura_planta = models.CharField(max_length=20)
    descripcion = models.TextField(blank=True)
    estado = models.BooleanField()
    proyecto = models.ForeignKey(
        Proyecto, on_delete=models.CASCADE, db_column='proyecto'
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'planta'
        verbose_name = "Planta"
        verbose_name_plural = "Plantas"

    def __str__(self):
        return self.nombre_planta


# Modelo etapa
class Etapa(models.Model):
    id_etapa = models.AutoField(primary_key=True)
    nombre_etapa = models.CharField(max_length=255)
    imagen_etapa = models.TextField(blank=True)  # ruta/URL; evita base64
    orden = models.PositiveSmallIntegerField(default=1)  # NUEVO
    id_planta = models.ForeignKey(
        "Planta",
        on_delete=models.PROTECT,  # antes CASCADE
        related_name="etapas",
        db_column="id_planta",
    )
    estado = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "etapa"
        verbose_name = "Etapa"
        verbose_name_plural = "Etapas"
        ordering = ["id_planta", "orden"]
        constraints = [
            models.UniqueConstraint(
                fields=["id_planta", "nombre_etapa"],
                name="uq_etapa_planta_nombre",
            ),
        ]

    def __str__(self):
        return self.nombre_etapa


# Modelo punto de muestreo
class PuntoMuestreo(models.Model):
    id_punto_muestreo = models.AutoField(primary_key=True)
    nombre_punto_muestreo = models.CharField(max_length=255)
    orden = models.PositiveSmallIntegerField(default=1)  # NUEVO
    id_etapa = models.ForeignKey(
        Etapa,
        on_delete=models.PROTECT,  # antes CASCADE
        related_name="puntos_muestreo",
        db_column="id_etapa",
    )
    estado = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "punto_muestreo"
        verbose_name = "Punto de muestreo"
        verbose_name_plural = "Puntos de muestreo"
        ordering = ["id_etapa", "orden"]
        constraints = [
            models.UniqueConstraint(
                fields=["id_etapa", "nombre_punto_muestreo"],
                name="uq_punto_etapa_nombre",
            ),
        ]

    def __str__(self):
        return f"{self.id_etapa} – {self.nombre_punto_muestreo}"


# Modelo norma: normativa que respalda los límites (ECA, LMP, etc.)
class Norma(models.Model):
    id_norma = models.AutoField(primary_key=True)
    nombre_norma = models.CharField(max_length=150)
    # Se puede repetir: hay varias normas LMP según el sector
    abreviatura = models.CharField(max_length=20)
    descripcion = models.TextField(blank=True)
    estado = models.BooleanField(default=True)

    class Meta:
        db_table = 'norma'
        verbose_name = "Norma"
        verbose_name_plural = "Normas"
        ordering = ['id_norma']

    def __str__(self):
        return f"{self.abreviatura} – {self.nombre_norma}"


# Modelo LimiteParametro: rango permisible de un parámetro en un punto de muestreo.
class LimiteParametro(models.Model):
    id_limite_parametro = models.AutoField(primary_key=True)
    id_parametro = models.ForeignKey(
        Parametro,
        on_delete=models.PROTECT,
        related_name="limites",
        db_column="id_parametro",
    )
    id_punto_muestreo = models.ForeignKey(
        PuntoMuestreo,
        on_delete=models.PROTECT,
        related_name="limites",
        db_column="id_punto_muestreo",
    )
    # Null = sin límite en ese extremo (p. ej. "máx. 35 °C").
    limite_inferior = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    limite_superior = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    # Null = parámetro técnico-operativo de la planta (sin normativa).
    id_norma = models.ForeignKey(
        Norma,
        on_delete=models.PROTECT,
        related_name="limites",
        db_column="id_norma",
        null=True,
        blank=True,
    )
    estado = models.BooleanField(default=True)

    class Meta:
        db_table = "limite_parametro"
        ordering = ["id_limite_parametro"]
        constraints = [
            models.UniqueConstraint(
                fields=["id_parametro", "id_punto_muestreo"],
                name="uq_limite_parametro_punto",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(limite_inferior__isnull=True)
                    | models.Q(limite_superior__isnull=True)
                    | models.Q(limite_inferior__lte=models.F("limite_superior"))
                ),
                name="ck_limite_inferior_lte_superior",
            ),
        ]

    def __str__(self):
        inf = self.limite_inferior if self.limite_inferior is not None else "—"
        sup = self.limite_superior if self.limite_superior is not None else "—"
        return (
            f"{self.id_parametro.abreviatura} – {self.id_punto_muestreo}: {inf} a {sup}"
        )

    @property
    def fuente(self) -> str:
        return self.id_norma.abreviatura if self.id_norma else "TEC"

    @property
    def fuente_display(self) -> str:
        return str(self.id_norma) if self.id_norma else "Técnico-operativo de la planta"

    def clean(self):
        if self.limite_inferior is None and self.limite_superior is None:
            raise ValidationError("Debe definir al menos un límite.")

    def esta_fuera_de_rango(self, valor) -> bool:
        """True si el valor medido es una anomalía (dispara alerta)."""
        valor = Decimal(str(valor))
        if self.limite_inferior is not None and valor < self.limite_inferior:
            return True
        if self.limite_superior is not None and valor > self.limite_superior:
            return True
        return False


# Plantas en las que trabaja un supervisor, operador o cliente
class UsuarioPlanta(models.Model):
    id_usuario_planta = models.AutoField(primary_key=True)
    id_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        db_column='id_usuario',
        related_name='plantas_asignadas',
    )
    id_planta = models.ForeignKey(
        Planta,
        on_delete=models.CASCADE,
        db_column='id_planta',
        related_name='usuarios_asignados',
    )

    class Meta:
        db_table = 'usuario_planta'
        verbose_name = "Planta de usuario"
        verbose_name_plural = "Plantas de usuarios"
        constraints = [
            models.UniqueConstraint(
                fields=['id_usuario', 'id_planta'], name='uq_usuario_planta'
            )
        ]

    def __str__(self):
        return f"{self.id_usuario_id} → {self.id_planta}"


# Modelo tipo de actividad: catálogo de tareas operativas (limpieza, purga...)
class TipoActividad(models.Model):
    id_tipo_actividad = models.AutoField(primary_key=True)
    nombre_tipo_actividad = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True)
    estado = models.BooleanField(default=True)

    class Meta:
        db_table = 'tipo_actividad'
        verbose_name = "Tipo de actividad"
        verbose_name_plural = "Tipos de actividad"

    def __str__(self):
        return self.nombre_tipo_actividad


# Modelo actividad: bitácora de lo que hizo el personal en la planta
class Actividad(models.Model):
    id_actividad = models.AutoField(primary_key=True)
    id_planta = models.ForeignKey(
        Planta,
        on_delete=models.CASCADE,
        related_name='actividades',
        db_column='id_planta',
    )
    id_tipo_actividad = models.ForeignKey(
        TipoActividad,
        on_delete=models.PROTECT,
        related_name='actividades',
        db_column='id_tipo_actividad',
    )
    descripcion = models.TextField()
    # Día en que se hizo; fecha_registro es cuándo se anotó
    fecha_actividad = models.DateField(default=timezone.localdate)
    id_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='actividades',
        db_column='id_usuario',
        null=True,
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'actividad'
        verbose_name = "Actividad"
        verbose_name_plural = "Actividades"
        ordering = ['-fecha_actividad', '-id_actividad']
        indexes = [
            models.Index(fields=['fecha_actividad'], name='ix_actividad_fecha'),
        ]

    def __str__(self):
        return f"{self.id_tipo_actividad} ({self.fecha_actividad})"


# Modelo foto de actividad: evidencia, reducida y sin datos de ubicación
class FotoActividad(models.Model):
    id_foto_actividad = models.AutoField(primary_key=True)
    id_actividad = models.ForeignKey(
        Actividad,
        on_delete=models.CASCADE,
        related_name='fotos',
        db_column='id_actividad',
    )
    archivo = models.ImageField(upload_to=ruta_foto_actividad)
    miniatura = models.ImageField(upload_to=ruta_foto_actividad)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'foto_actividad'
        verbose_name = "Foto de actividad"
        verbose_name_plural = "Fotos de actividad"
        ordering = ['id_foto_actividad']

    def __str__(self):
        return self.archivo.name


# Al borrar el registro (también en cascada) se borran sus archivos
@receiver(post_delete, sender=FotoActividad)
def _borrar_foto_actividad(sender, instance, **kwargs):
    borrar_archivos(instance.archivo.name, instance.miniatura.name)


@receiver(post_delete, sender=Monitoreo)
def _borrar_foto_medicion(sender, instance, **kwargs):
    borrar_archivos(instance.foto.name, instance.foto_miniatura.name)
