import re

from rest_framework import serializers

from .models import (
    AccionCorrectiva,
    Anormalidad,
    Etapa,
    FrecuenciaMonitoreo,
    HorarioMonitoreo,
    LimiteParametro,
    Monitoreo,
    Norma,
    Parametro,
    ParametroPuntoMuestreo,
    Planta,
    PuntoMuestreo,
    TipoError,
    TipoParametro,
    TipoPlanta,
    UnidadMedida,
)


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


class PlantaSerializer(serializers.ModelSerializer):
    nombre_tipo_planta = serializers.CharField(
        source='tipo_planta.nombre_tipo_planta', read_only=True
    )
    nombre_proyecto = serializers.CharField(
        source='proyecto.nombre_proyecto', read_only=True
    )

    class Meta:
        model = Planta
        fields = '__all__'

    def validate_nombre_planta(self, value):
        nombre = ' '.join(value.split())
        if not nombre:
            raise serializers.ValidationError(
                'El nombre de la planta es requerido.'
            )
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


class MonitoreoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Monitoreo
        fields = '__all__'


class AnormalidadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Anormalidad
        fields = '__all__'


class AccionCorrectivaSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccionCorrectiva
        fields = '__all__'
