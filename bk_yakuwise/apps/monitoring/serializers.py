import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .alcance import plantas_visibles
from .fotos import FOTOS_MAXIMAS_ACTIVIDAD, FotoInvalida, datos_foto, procesar_foto
from .models import (
    AccionCorrectiva,
    Actividad,
    Anormalidad,
    CorreccionMonitoreo,
    Etapa,
    FotoActividad,
    FrecuenciaMonitoreo,
    HorarioMonitoreo,
    LimiteParametro,
    Monitoreo,
    Norma,
    Notificacion,
    Parametro,
    ParametroPuntoMuestreo,
    Planta,
    PuntoMuestreo,
    TipoActividad,
    TipoError,
    TipoParametro,
    TipoPlanta,
    UnidadMedida,
)
from .services import error_fecha, error_valor_imposible, puede_editar_actividad
from .textos import decimal_a_texto, nombre_de, texto_limite


class FrecuenciaMonitoreoSerializer(serializers.ModelSerializer):
    class Meta:
        model = FrecuenciaMonitoreo
        fields = '__all__'

    def _excluir_actual(self, queryset):
        if self.instance is not None:
            return queryset.exclude(pk=self.instance.pk)
        return queryset

    def validate_nombre_frecuencia(self, value):
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError(
                'El nombre de la frecuencia es requerido.'
            )
        duplicados = self._excluir_actual(
            FrecuenciaMonitoreo.objects.filter(nombre_frecuencia__iexact=nombre)
        )
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe una frecuencia con este nombre.'
            )
        return nombre

    def validate_abreviatura(self, value):
        abreviatura = ' '.join(value.split())
        if not abreviatura:
            raise serializers.ValidationError('La abreviatura es requerida.')
        duplicados = self._excluir_actual(
            FrecuenciaMonitoreo.objects.filter(abreviatura__iexact=abreviatura)
        )
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe una frecuencia con esta abreviatura.'
            )
        return abreviatura

    def validate_descripcion(self, value):
        return (value or '').strip()

    def validate_dias_semana(self, value):
        if not isinstance(value, list) or any(
            type(dia) is not int or not 1 <= dia <= 7 for dia in value
        ):
            raise serializers.ValidationError('Los días de la semana no son válidos.')
        return sorted(set(value))


class HorarioMonitoreoSerializer(serializers.ModelSerializer):
    class Meta:
        model = HorarioMonitoreo
        fields = '__all__'

    def _excluir_actual(self, queryset):
        if self.instance is not None:
            return queryset.exclude(pk=self.instance.pk)
        return queryset

    def validate_nombre_horario(self, value):
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError('El nombre del horario es requerido.')
        duplicados = self._excluir_actual(
            HorarioMonitoreo.objects.filter(nombre_horario__iexact=nombre)
        )
        if duplicados.exists():
            raise serializers.ValidationError('Ya existe un horario con este nombre.')
        return nombre

    def validate_abreviatura_horario(self, value):
        abreviatura = ' '.join(value.split())
        if not abreviatura:
            raise serializers.ValidationError('La abreviatura es requerida.')
        duplicados = self._excluir_actual(
            HorarioMonitoreo.objects.filter(abreviatura_horario__iexact=abreviatura)
        )
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe un horario con esta abreviatura.'
            )
        return abreviatura

    def validate_hora(self, value):
        duplicados = self._excluir_actual(HorarioMonitoreo.objects.filter(hora=value))
        if duplicados.exists():
            raise serializers.ValidationError('Ya existe un horario con esta hora.')
        return value

    def validate_descripcion_horario(self, value):
        return (value or '').strip()


class NormaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Norma
        fields = '__all__'

    def validate_nombre_norma(self, value):
        """Evita nombres duplicados, sin distinguir mayúsculas ni espacios extra."""
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError('El nombre de la norma es requerido.')

        duplicados = Norma.objects.filter(nombre_norma__iexact=nombre)
        if self.instance is not None:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        if duplicados.exists():
            raise serializers.ValidationError('Ya existe una norma con este nombre.')

        return nombre

    def validate_abreviatura(self, value):
        abreviatura = ' '.join(value.split())
        if not abreviatura:
            raise serializers.ValidationError('La abreviatura es requerida.')
        return abreviatura

    def validate_descripcion(self, value):
        return (value or '').strip()


class TipoParametroSerializer(serializers.ModelSerializer):
    class Meta:
        model = TipoParametro
        fields = '__all__'

    def validate_nombre_tipo_parametro(self, value):
        """Evita nombres duplicados, sin distinguir mayúsculas ni espacios extra."""
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError(
                'El nombre del tipo de parámetro es requerido.'
            )

        duplicados = TipoParametro.objects.filter(nombre_tipo_parametro__iexact=nombre)
        if self.instance is not None:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe un tipo de parámetro con este nombre.'
            )

        return nombre


class UnidadMedidaSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnidadMedida
        fields = '__all__'

    def _excluir_actual(self, queryset):
        if self.instance is not None:
            return queryset.exclude(pk=self.instance.pk)
        return queryset

    def validate_nombre_unidad_medida(self, value):
        """Evita nombres duplicados, sin distinguir mayúsculas ni espacios extra."""
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError(
                'El nombre de la unidad de medida es requerido.'
            )

        duplicados = self._excluir_actual(
            UnidadMedida.objects.filter(nombre_unidad_medida__iexact=nombre)
        )
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe una unidad de medida con este nombre.'
            )

        return nombre

    def validate_abreviatura(self, value):
        """Evita abreviaturas duplicadas. Distingue mayúsculas (mS no es ms)."""
        abreviatura = ' '.join(value.split())
        if not abreviatura:
            raise serializers.ValidationError('La abreviatura es requerida.')

        duplicados = self._excluir_actual(
            UnidadMedida.objects.filter(abreviatura=abreviatura)
        )
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe una unidad de medida con esta abreviatura.'
            )

        return abreviatura


class TipoErrorSerializer(serializers.ModelSerializer):
    class Meta:
        model = TipoError
        fields = '__all__'


class TipoPlantaSerializer(serializers.ModelSerializer):
    class Meta:
        model = TipoPlanta
        fields = '__all__'

    def validate_nombre_tipo_planta(self, value):
        """Evita nombres duplicados, sin distinguir mayúsculas ni espacios extra."""
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError(
                'El nombre del tipo de planta es requerido.'
            )

        duplicados = TipoPlanta.objects.filter(nombre_tipo_planta__iexact=nombre)
        if self.instance is not None:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe un tipo de planta con este nombre.'
            )

        return nombre


class ParametroSerializer(serializers.ModelSerializer):
    nombre_unidad_medida = serializers.CharField(
        source='id_unidad_medida.nombre_unidad_medida', read_only=True
    )
    abreviatura_unidad_medida = serializers.CharField(
        source='id_unidad_medida.abreviatura', read_only=True
    )
    nombre_tipo_parametro = serializers.CharField(
        source='id_tipo_parametro.nombre_tipo_parametro', read_only=True
    )

    class Meta:
        model = Parametro
        fields = '__all__'
        # La unicidad del nombre se valida abajo sin distinguir mayúsculas
        extra_kwargs = {'nombre_parametro': {'validators': []}}

    def _excluir_actual(self, queryset):
        if self.instance is not None:
            return queryset.exclude(pk=self.instance.pk)
        return queryset

    def validate_nombre_parametro(self, value):
        """Evita nombres duplicados, sin distinguir mayúsculas ni espacios extra."""
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError('El nombre del parámetro es requerido.')

        duplicados = self._excluir_actual(
            Parametro.objects.filter(nombre_parametro__iexact=nombre)
        )
        if duplicados.exists():
            raise serializers.ValidationError('Ya existe un parámetro con este nombre.')

        return nombre

    def validate_abreviatura(self, value):
        """Es opcional; si se envía no puede repetirse. Distingue mayúsculas."""
        abreviatura = ' '.join((value or '').split())
        if not abreviatura:
            return None

        duplicados = self._excluir_actual(
            Parametro.objects.filter(abreviatura=abreviatura)
        )
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe un parámetro con esta abreviatura.'
            )

        return abreviatura

    def validate(self, data):
        minimo = data.get('valor_minimo', getattr(self.instance, 'valor_minimo', None))
        maximo = data.get('valor_maximo', getattr(self.instance, 'valor_maximo', None))
        if minimo is not None and maximo is not None and minimo >= maximo:
            raise serializers.ValidationError(
                {'valor_maximo': ['El valor máximo debe ser mayor al mínimo.']}
            )
        return data


class PlantaSerializer(serializers.ModelSerializer):
    nombre_tipo_planta = serializers.CharField(
        source='tipo_planta.nombre_tipo_planta', read_only=True
    )
    nombre_proyecto = serializers.CharField(
        source='proyecto.nombre_proyecto', read_only=True
    )
    fotos_actividades = serializers.BooleanField(
        source='proyecto.fotos_actividades', read_only=True
    )
    fotos_mediciones = serializers.BooleanField(
        source='proyecto.fotos_mediciones', read_only=True
    )

    class Meta:
        model = Planta
        fields = '__all__'

    def validate_nombre_planta(self, value):
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError('El nombre de la planta es requerido.')
        return nombre

    def validate_abreviatura_planta(self, value):
        abreviatura = value.strip().upper()
        if not abreviatura:
            raise serializers.ValidationError('La abreviatura es requerida.')
        if not re.fullmatch(r'[A-Z0-9-]+', abreviatura):
            raise serializers.ValidationError(
                'La abreviatura solo admite letras, números y guiones.'
            )

        duplicados = Planta.objects.filter(abreviatura_planta__iexact=abreviatura)
        if self.instance is not None:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe una planta con esta abreviatura.'
            )

        return abreviatura

    def validate(self, data):
        """Evita dos plantas con el mismo nombre dentro de un mismo proyecto."""
        nombre = data.get(
            'nombre_planta', getattr(self.instance, 'nombre_planta', None)
        )
        proyecto = data.get('proyecto', getattr(self.instance, 'proyecto', None))

        if nombre and proyecto:
            duplicados = Planta.objects.filter(
                nombre_planta__iexact=nombre, proyecto=proyecto
            )
            if self.instance is not None:
                duplicados = duplicados.exclude(pk=self.instance.pk)
            if duplicados.exists():
                raise serializers.ValidationError(
                    {
                        'nombre_planta': [
                            'Ya existe una planta con este nombre en el proyecto.'
                        ]
                    }
                )

        return data


class EtapaSerializer(serializers.ModelSerializer):
    nombre_planta = serializers.CharField(
        source='id_planta.nombre_planta', read_only=True
    )

    class Meta:
        model = Etapa
        fields = '__all__'
        # La unicidad (planta, nombre) se valida abajo sin distinguir mayúsculas
        validators = []

    def validate_nombre_etapa(self, value):
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError('El nombre de la etapa es requerido.')
        return nombre

    def validate_orden(self, value):
        if value < 1:
            raise serializers.ValidationError('El orden debe ser mayor o igual a 1.')
        return value

    def validate(self, data):
        nombre = data.get('nombre_etapa', getattr(self.instance, 'nombre_etapa', None))
        planta = data.get('id_planta', getattr(self.instance, 'id_planta', None))
        if nombre and planta:
            duplicados = Etapa.objects.filter(
                nombre_etapa__iexact=nombre, id_planta=planta
            )
            if self.instance is not None:
                duplicados = duplicados.exclude(pk=self.instance.pk)
            if duplicados.exists():
                raise serializers.ValidationError(
                    {
                        'nombre_etapa': [
                            'Ya existe una etapa con este nombre en la planta.'
                        ]
                    }
                )
        return data


class PuntoMuestreoSerializer(serializers.ModelSerializer):
    nombre_etapa = serializers.CharField(source='id_etapa.nombre_etapa', read_only=True)
    id_planta = serializers.IntegerField(source='id_etapa.id_planta_id', read_only=True)
    nombre_planta = serializers.CharField(
        source='id_etapa.id_planta.nombre_planta', read_only=True
    )

    class Meta:
        model = PuntoMuestreo
        fields = '__all__'
        # La unicidad (etapa, nombre) se valida abajo sin distinguir mayúsculas
        validators = []

    def validate_nombre_punto_muestreo(self, value):
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError(
                'El nombre del punto de muestreo es requerido.'
            )
        return nombre

    def validate_orden(self, value):
        if value < 1:
            raise serializers.ValidationError('El orden debe ser mayor o igual a 1.')
        return value

    def validate(self, data):
        nombre = data.get(
            'nombre_punto_muestreo',
            getattr(self.instance, 'nombre_punto_muestreo', None),
        )
        etapa = data.get('id_etapa', getattr(self.instance, 'id_etapa', None))
        if nombre and etapa:
            duplicados = PuntoMuestreo.objects.filter(
                nombre_punto_muestreo__iexact=nombre, id_etapa=etapa
            )
            if self.instance is not None:
                duplicados = duplicados.exclude(pk=self.instance.pk)
            if duplicados.exists():
                raise serializers.ValidationError(
                    {
                        'nombre_punto_muestreo': [
                            'Ya existe un punto de muestreo con este nombre '
                            'en la etapa.'
                        ]
                    }
                )
        return data


class AsignarParametroSerializer(serializers.Serializer):
    """Asigna un parámetro a un punto: su límite y/o sus horarios de medición.

    Con una frecuencia se pueden indicar varios horarios a la vez
    (p. ej. Diaria en Mañana, Tarde y Noche).
    """

    id_parametro = serializers.PrimaryKeyRelatedField(queryset=Parametro.objects.all())
    limite_inferior = serializers.DecimalField(
        max_digits=10, decimal_places=2, allow_null=True, required=False
    )
    limite_superior = serializers.DecimalField(
        max_digits=10, decimal_places=2, allow_null=True, required=False
    )
    # NORMA exige id_norma; TEC es un límite técnico-operativo, sin normativa
    fuente = serializers.ChoiceField(
        choices=['NORMA', 'TEC'], allow_null=True, required=False
    )
    id_norma = serializers.PrimaryKeyRelatedField(
        queryset=Norma.objects.all(), allow_null=True, required=False
    )
    id_frecuencia = serializers.PrimaryKeyRelatedField(
        queryset=FrecuenciaMonitoreo.objects.all(), allow_null=True, required=False
    )
    id_horarios = serializers.PrimaryKeyRelatedField(
        queryset=HorarioMonitoreo.objects.all(), many=True, required=False
    )

    def validate(self, data):
        punto = self.context['punto']
        parametro = data['id_parametro']
        inferior = data.get('limite_inferior')
        superior = data.get('limite_superior')
        fuente = data.get('fuente')
        norma = data.get('id_norma') if fuente == 'NORMA' else None
        frecuencia = data.get('id_frecuencia')
        # Sin repetir y en el orden en que llegan
        horarios = list(dict.fromkeys(data.get('id_horarios') or []))
        errores = {}

        tiene_limite = inferior is not None or superior is not None
        if tiene_limite and not fuente:
            errores['fuente'] = ['Seleccione la fuente del límite.']
        elif tiene_limite and fuente == 'NORMA':
            if norma is None:
                errores['fuente'] = ['Seleccione la norma del límite.']
            # Una norma inactiva solo se conserva si el límite ya la usaba
            elif (
                not norma.estado
                and not LimiteParametro.objects.filter(
                    id_parametro=parametro, id_punto_muestreo=punto, id_norma=norma
                ).exists()
            ):
                errores['fuente'] = ['La norma seleccionada está inactiva.']
        if inferior is not None and superior is not None and inferior > superior:
            errores['limite_superior'] = [
                'El límite superior debe ser mayor o igual al inferior.'
            ]

        if frecuencia and not horarios:
            errores['id_horarios'] = ['Seleccione al menos un horario.']
        elif horarios and not frecuencia:
            errores['id_frecuencia'] = ['Seleccione la frecuencia de los horarios.']
        elif horarios:
            repetidos = ParametroPuntoMuestreo.objects.filter(
                id_parametro=parametro,
                id_punto_muestreo=punto,
                id_horario__in=horarios,
            ).select_related('id_horario')
            if repetidos:
                nombres = ', '.join(r.id_horario.nombre_horario for r in repetidos)
                errores['id_horarios'] = [
                    f'El parámetro ya se mide en este punto en: {nombres}.'
                ]

        ya_asignado = (
            LimiteParametro.objects.filter(
                id_parametro=parametro, id_punto_muestreo=punto
            ).exists()
            or ParametroPuntoMuestreo.objects.filter(
                id_parametro=parametro, id_punto_muestreo=punto
            ).exists()
        )
        if not ya_asignado and not tiene_limite and not horarios:
            errores['id_parametro'] = [
                'Indique al menos un límite o un horario de medición.'
            ]

        if errores:
            raise serializers.ValidationError(errores)
        data['id_norma'] = norma
        data['id_horarios'] = horarios
        return data


class LimiteParametroSerializer(serializers.ModelSerializer):
    class Meta:
        model = LimiteParametro
        fields = '__all__'

    def validate(self, data):
        limite_inferior = data.get('limite_inferior')
        limite_superior = data.get('limite_superior')

        if limite_inferior is None and limite_superior is None:
            raise serializers.ValidationError(
                "Debe definir al menos un límite (inferior o superior)."
            )

        if limite_inferior is not None and limite_superior is not None:
            if limite_inferior > limite_superior:
                raise serializers.ValidationError(
                    "El límite inferior no puede ser mayor al límite superior."
                )

        return data


class ParametroPuntoMuestreoSerializer(serializers.ModelSerializer):
    nombre_parametro = serializers.CharField(
        source='id_parametro.nombre_parametro', read_only=True
    )
    nombre_frecuencia = serializers.CharField(
        source='id_frecuencia.nombre_frecuencia', read_only=True
    )
    nombre_horario = serializers.CharField(
        source='id_horario.nombre_horario', read_only=True
    )
    hora = serializers.TimeField(source='id_horario.hora', read_only=True)

    class Meta:
        model = ParametroPuntoMuestreo
        fields = '__all__'


class CorreccionMonitoreoSerializer(serializers.ModelSerializer):
    valor_anterior = serializers.SerializerMethodField()
    valor_nuevo = serializers.SerializerMethodField()
    usuario = serializers.SerializerMethodField()

    class Meta:
        model = CorreccionMonitoreo
        fields = [
            'valor_anterior',
            'valor_nuevo',
            'motivo',
            'usuario',
            'fecha_correccion',
        ]

    def get_valor_anterior(self, obj):
        return decimal_a_texto(obj.valor_anterior)

    def get_valor_nuevo(self, obj):
        return decimal_a_texto(obj.valor_nuevo)

    def get_usuario(self, obj):
        return nombre_de(obj.id_usuario)


class MonitoreoSerializer(serializers.ModelSerializer):
    """Fila del historial de mediciones (solo lectura)."""

    nombre_parametro = serializers.CharField(
        source='id_parametro_punto_muestreo.id_parametro.nombre_parametro'
    )
    unidad = serializers.CharField(
        source='id_parametro_punto_muestreo.id_parametro.id_unidad_medida.abreviatura'
    )
    nombre_punto_muestreo = serializers.CharField(
        source='id_parametro_punto_muestreo.id_punto_muestreo.nombre_punto_muestreo'
    )
    nombre_etapa = serializers.CharField(
        source='id_parametro_punto_muestreo.id_punto_muestreo.id_etapa.nombre_etapa'
    )
    nombre_horario = serializers.CharField(
        source='id_parametro_punto_muestreo.id_horario.nombre_horario'
    )
    hora = serializers.TimeField(
        source='id_parametro_punto_muestreo.id_horario.hora', format='%H:%M'
    )
    valor = serializers.SerializerMethodField()
    limite_inferior = serializers.SerializerMethodField()
    limite_superior = serializers.SerializerMethodField()
    usuario = serializers.SerializerMethodField()
    correcciones = CorreccionMonitoreoSerializer(many=True)
    foto = serializers.SerializerMethodField()

    class Meta:
        model = Monitoreo
        fields = [
            'id_monitoreo',
            'fecha_programada',
            'fecha_monitoreo',
            'nombre_horario',
            'hora',
            'nombre_etapa',
            'nombre_punto_muestreo',
            'nombre_parametro',
            'unidad',
            'valor',
            'limite_inferior',
            'limite_superior',
            'fuera_de_rango',
            'observacion',
            'usuario',
            'correcciones',
            'foto',
        ]

    def get_foto(self, obj):
        return datos_foto(self.context.get('request'), obj.foto, obj.foto_miniatura)

    def get_valor(self, obj):
        return decimal_a_texto(obj.valor_monitoreo)

    def get_limite_inferior(self, obj):
        return decimal_a_texto(obj.limite_inferior)

    def get_limite_superior(self, obj):
        return decimal_a_texto(obj.limite_superior)

    def get_usuario(self, obj):
        return nombre_de(obj.id_usuario)


class MedicionSerializer(serializers.Serializer):
    id_parametro_punto_muestreo = serializers.IntegerField()
    valor = serializers.DecimalField(max_digits=14, decimal_places=4)
    observacion = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default=''
    )


class RegistrarMonitoreoSerializer(serializers.Serializer):
    fecha = serializers.DateField()
    registros = MedicionSerializer(many=True, allow_empty=False, max_length=200)

    def validate_fecha(self, value):
        error = error_fecha(value)
        if error:
            raise serializers.ValidationError(error)
        return value

    def validate_registros(self, value):
        ids = [r['id_parametro_punto_muestreo'] for r in value]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError('Hay parámetros repetidos en el envío.')
        return value


class CorregirMonitoreoSerializer(serializers.Serializer):
    valor = serializers.DecimalField(max_digits=14, decimal_places=4)
    motivo = serializers.CharField(max_length=300)

    def validate_valor(self, value):
        monitoreo = self.context['monitoreo']
        if value == monitoreo.valor_monitoreo:
            raise serializers.ValidationError('El valor es igual al ya registrado.')
        error = error_valor_imposible(
            monitoreo.id_parametro_punto_muestreo.id_parametro, value
        )
        if error:
            raise serializers.ValidationError(error)
        return value


class AccionCorrectivaSerializer(serializers.ModelSerializer):
    usuario = serializers.SerializerMethodField()

    class Meta:
        model = AccionCorrectiva
        fields = [
            'id_accion_correctiva',
            'descripcion',
            'fecha_accion_correctiva',
            'fecha_creacion',
            'usuario',
        ]

    def get_usuario(self, obj):
        return nombre_de(obj.id_usuario)


class AnormalidadSerializer(serializers.ModelSerializer):
    """Anormalidad con su medición y su seguimiento (solo lectura)."""

    RUTA_PLANTA = 'id_monitoreo.id_parametro_punto_muestreo.id_punto_muestreo.id_etapa'

    id_anormalidad = serializers.IntegerField(source='id_anormmalidad')
    tipo_error = serializers.CharField(source='id_tipo_error.nombre_tipo_error')
    estado_display = serializers.CharField(source='get_estado_display')
    nombre_planta = serializers.CharField(
        source=f'{RUTA_PLANTA}.id_planta.nombre_planta'
    )
    nombre_proyecto = serializers.CharField(
        source=f'{RUTA_PLANTA}.id_planta.proyecto.nombre_proyecto'
    )
    medicion = MonitoreoSerializer(source='id_monitoreo')
    acciones = AccionCorrectivaSerializer(source='accioncorrectiva_set', many=True)

    class Meta:
        model = Anormalidad
        fields = [
            'id_anormalidad',
            'fecha_anormalidad',
            'tipo_error',
            'estado',
            'estado_display',
            'fecha_cierre',
            'nombre_proyecto',
            'nombre_planta',
            'medicion',
            'acciones',
        ]


class RegistrarAccionSerializer(serializers.Serializer):
    descripcion = serializers.CharField(max_length=2000)
    fecha = serializers.DateTimeField(required=False)
    cerrar = serializers.BooleanField(default=False)

    def validate_fecha(self, value):
        # Margen por si el reloj del equipo está algo adelantado
        if value > timezone.now() + timedelta(minutes=5):
            raise serializers.ValidationError('La fecha no puede ser futura.')
        medicion = self.context['anormalidad'].id_monitoreo
        if timezone.localdate(value) < medicion.fecha_programada:
            raise serializers.ValidationError(
                'La acción no puede ser anterior al día de la medición.'
            )
        return value

    def validate(self, data):
        data.setdefault('fecha', timezone.now())
        return data


class ReabrirAnormalidadSerializer(serializers.Serializer):
    motivo = serializers.CharField(max_length=300)


class LeerNotificacionesSerializer(serializers.Serializer):
    id_anormalidad = serializers.IntegerField(required=False)


class NotificacionSerializer(serializers.ModelSerializer):
    id_anormalidad = serializers.IntegerField(source='id_anormalidad_id')
    titulo = serializers.SerializerMethodField()
    detalle = serializers.SerializerMethodField()

    class Meta:
        model = Notificacion
        fields = [
            'id_notificacion',
            'id_anormalidad',
            'titulo',
            'detalle',
            'leida',
            'fecha_creacion',
        ]

    def get_titulo(self, obj):
        asignacion = obj.id_anormalidad.id_monitoreo.id_parametro_punto_muestreo
        return f'{asignacion.id_parametro.nombre_parametro} fuera del límite'

    def get_detalle(self, obj):
        monitoreo = obj.id_anormalidad.id_monitoreo
        asignacion = monitoreo.id_parametro_punto_muestreo
        punto = asignacion.id_punto_muestreo
        unidad = asignacion.id_parametro.id_unidad_medida.abreviatura
        limite = texto_limite(monitoreo.limite_inferior, monitoreo.limite_superior)
        return (
            f'{decimal_a_texto(monitoreo.valor_monitoreo)} {unidad} ({limite}) en '
            f'{punto.nombre_punto_muestreo}, {punto.id_etapa.id_planta.nombre_planta}'
        )


class TipoActividadSerializer(serializers.ModelSerializer):
    class Meta:
        model = TipoActividad
        fields = '__all__'

    def validate_nombre_tipo_actividad(self, value):
        """Evita nombres duplicados, sin distinguir mayúsculas ni espacios extra."""
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError('El nombre es requerido.')
        duplicados = TipoActividad.objects.filter(nombre_tipo_actividad__iexact=nombre)
        if self.instance is not None:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        if duplicados.exists():
            raise serializers.ValidationError(
                'Ya existe un tipo de actividad con este nombre.'
            )
        return nombre


def preparar_fotos_actividad(proyecto, archivos, actuales=0):
    """Valida las fotos según el proyecto y las devuelve listas para guardar."""
    total = actuales + len(archivos)
    if archivos and not proyecto.fotos_actividades:
        error = 'Este proyecto no tiene activadas las fotos de actividades.'
    elif proyecto.fotos_actividades and total == 0:
        error = 'Adjunte al menos una foto de la actividad.'
    elif total > FOTOS_MAXIMAS_ACTIVIDAD:
        error = f'Se permiten hasta {FOTOS_MAXIMAS_ACTIVIDAD} fotos por actividad.'
    else:
        error = None
    if error:
        raise serializers.ValidationError({'fotos': [error]})
    procesadas = []
    for archivo in archivos:
        try:
            procesadas.append(procesar_foto(archivo))
        except FotoInvalida as e:
            raise serializers.ValidationError({'fotos': [f'{archivo.name}: {e}']})
    return procesadas


def guardar_fotos_actividad(actividad, procesadas):
    for foto, miniatura in procesadas:
        FotoActividad.objects.create(
            id_actividad=actividad, archivo=foto, miniatura=miniatura
        )


class FotoActividadSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()
    miniatura = serializers.SerializerMethodField()

    class Meta:
        model = FotoActividad
        fields = ['id_foto_actividad', 'url', 'miniatura']

    def _datos(self, obj):
        return datos_foto(self.context.get('request'), obj.archivo, obj.miniatura)

    def get_url(self, obj):
        return self._datos(obj)['url']

    def get_miniatura(self, obj):
        return self._datos(obj)['miniatura']


class ActividadSerializer(serializers.ModelSerializer):
    """Bitácora de actividades. Las fotos llegan aparte, en el campo "fotos"."""

    nombre_planta = serializers.CharField(
        source='id_planta.nombre_planta', read_only=True
    )
    nombre_tipo_actividad = serializers.CharField(
        source='id_tipo_actividad.nombre_tipo_actividad', read_only=True
    )
    descripcion = serializers.CharField(max_length=1000)
    usuario = serializers.SerializerMethodField()
    fotos = FotoActividadSerializer(many=True, read_only=True)
    fotos_requeridas = serializers.BooleanField(
        source='id_planta.proyecto.fotos_actividades', read_only=True
    )
    puede_editar = serializers.SerializerMethodField()

    class Meta:
        model = Actividad
        fields = [
            'id_actividad',
            'id_planta',
            'nombre_planta',
            'id_tipo_actividad',
            'nombre_tipo_actividad',
            'descripcion',
            'fecha_actividad',
            'fecha_registro',
            'usuario',
            'fotos',
            'fotos_requeridas',
            'puede_editar',
        ]
        read_only_fields = ['fecha_registro']

    def get_usuario(self, obj):
        return nombre_de(obj.id_usuario)

    def get_puede_editar(self, obj):
        request = self.context.get('request')
        return bool(request) and puede_editar_actividad(
            obj, request.user, self.context.get('corrige_todo', False)
        )

    def validate_id_planta(self, planta):
        if self.instance is not None:
            if planta != self.instance.id_planta:
                raise serializers.ValidationError(
                    'No se puede cambiar la planta de una actividad.'
                )
            return planta
        usuario = self.context['request'].user
        if (
            not planta.estado
            or not plantas_visibles(usuario).filter(pk=planta.pk).exists()
        ):
            raise serializers.ValidationError(
                'Solo puede registrar en las plantas que tiene asignadas.'
            )
        return planta

    def validate_id_tipo_actividad(self, tipo):
        sin_cambio = (
            self.instance is not None and tipo == self.instance.id_tipo_actividad
        )
        if not tipo.estado and not sin_cambio:
            raise serializers.ValidationError(
                'Este tipo de actividad está desactivado.'
            )
        return tipo

    def validate_descripcion(self, value):
        descripcion = value.strip()
        if not descripcion:
            raise serializers.ValidationError('Describa la actividad realizada.')
        return descripcion

    def validate_fecha_actividad(self, value):
        if self.instance is not None and value == self.instance.fecha_actividad:
            return value
        error = error_fecha(value)
        if error:
            raise serializers.ValidationError(error)
        return value

    def validate(self, data):
        if self.instance is None:
            self._fotos = preparar_fotos_actividad(
                data['id_planta'].proyecto, self.context.get('fotos', [])
            )
        return data

    @transaction.atomic
    def create(self, validated_data):
        actividad = super().create(validated_data)
        guardar_fotos_actividad(actividad, self._fotos)
        return actividad
