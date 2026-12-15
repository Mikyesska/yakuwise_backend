from django.db import transaction
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.security.views import CustomPagination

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
from .serializers import (
    AccionCorrectivaSerializer,
    AnormalidadSerializer,
    AsignarParametroSerializer,
    EtapaSerializer,
    FrecuenciaMonitoreoSerializer,
    HorarioMonitoreoSerializer,
    LimiteParametroSerializer,
    MonitoreoSerializer,
    NormaSerializer,
    ParametroPuntoMuestreoSerializer,
    ParametroSerializer,
    PlantaSerializer,
    PuntoMuestreoSerializer,
    TipoErrorSerializer,
    TipoParametroSerializer,
    TipoPlantaSerializer,
    UnidadMedidaSerializer,
)


def eliminar_puntos_muestreo(puntos):
    """Elimina puntos de muestreo con sus límites y horarios asignados.

    Devuelve un Response de error si alguno ya tiene mediciones registradas
    (Monitoreo cuelga de ParametroPuntoMuestreo con CASCADE y se perderían);
    si no, elimina todo en una transacción y devuelve None.
    """
    if Monitoreo.objects.filter(
        id_parametro_punto_muestreo__id_punto_muestreo__in=puntos
    ).exists():
        return Response(
            {
                'error': (
                    'No se puede eliminar: ya tiene mediciones registradas '
                    'en sus puntos de muestreo.'
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    with transaction.atomic():
        # LimiteParametro protege al punto (PROTECT): se borra primero
        LimiteParametro.objects.filter(id_punto_muestreo__in=puntos).delete()
        ParametroPuntoMuestreo.objects.filter(id_punto_muestreo__in=puntos).delete()
        PuntoMuestreo.objects.filter(pk__in=puntos).delete()
    return None


class FrecuenciaMonitoreoViewSet(viewsets.ModelViewSet):
    queryset = FrecuenciaMonitoreo.objects.all()
    serializer_class = FrecuenciaMonitoreoSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_frecuencia', 'abreviatura', 'descripcion']
    ordering_fields = ['id_frecuencia', 'nombre_frecuencia', 'abreviatura', 'estado']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class HorarioMonitoreoViewSet(viewsets.ModelViewSet):
    queryset = HorarioMonitoreo.objects.all()
    serializer_class = HorarioMonitoreoSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_horario', 'abreviatura_horario', 'descripcion_horario']
    ordering_fields = [
        'id_horario',
        'nombre_horario',
        'abreviatura_horario',
        'hora',
        'estado',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class NormaViewSet(viewsets.ModelViewSet):
    queryset = Norma.objects.all()
    serializer_class = NormaSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_norma', 'abreviatura', 'descripcion']
    ordering_fields = ['id_norma', 'nombre_norma', 'abreviatura', 'estado']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {
                    'error': (
                        'No se puede eliminar: la norma es fuente de límites '
                        'registrados. Puede desactivarla.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


class TipoParametroViewSet(viewsets.ModelViewSet):
    queryset = TipoParametro.objects.all()
    serializer_class = TipoParametroSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_tipo_parametro']
    ordering_fields = ['id_tipo_parametro', 'nombre_tipo_parametro', 'estado']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class UnidadMedidaViewSet(viewsets.ModelViewSet):
    queryset = UnidadMedida.objects.all()
    serializer_class = UnidadMedidaSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_unidad_medida', 'abreviatura']
    ordering_fields = [
        'id_unidad_medida',
        'nombre_unidad_medida',
        'abreviatura',
        'estado',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class TipoErrorViewSet(viewsets.ModelViewSet):
    queryset = TipoError.objects.all()
    serializer_class = TipoErrorSerializer


class TipoPlantaViewSet(viewsets.ModelViewSet):
    queryset = TipoPlanta.objects.all()
    serializer_class = TipoPlantaSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_tipo_planta']
    ordering_fields = ['id_tipo_planta', 'nombre_tipo_planta', 'estado']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class ParametroViewSet(viewsets.ModelViewSet):
    queryset = Parametro.objects.select_related(
        'id_unidad_medida', 'id_tipo_parametro'
    ).all()
    serializer_class = ParametroSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado', 'id_unidad_medida', 'id_tipo_parametro']
    search_fields = [
        'nombre_parametro',
        'abreviatura',
        'id_unidad_medida__nombre_unidad_medida',
        'id_unidad_medida__abreviatura',
        'id_tipo_parametro__nombre_tipo_parametro',
    ]
    ordering_fields = [
        'id_parametro',
        'nombre_parametro',
        'abreviatura',
        'id_unidad_medida__abreviatura',
        'id_tipo_parametro__nombre_tipo_parametro',
        'estado',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class PlantaViewSet(viewsets.ModelViewSet):
    queryset = Planta.objects.select_related('tipo_planta', 'proyecto').all()
    serializer_class = PlantaSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado', 'tipo_planta', 'proyecto']
    search_fields = [
        'nombre_planta',
        'abreviatura_planta',
        'tipo_planta__nombre_tipo_planta',
        'proyecto__nombre_proyecto',
    ]
    ordering_fields = [
        'id_planta',
        'nombre_planta',
        'abreviatura_planta',
        'tipo_planta__nombre_tipo_planta',
        'proyecto__nombre_proyecto',
        'estado',
        'fecha_creacion',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    @action(detail=True, methods=['get'])
    def flujo(self, request, pk=None):
        """Planta con etapas → puntos de muestreo → parámetros, en una respuesta."""
        planta = get_object_or_404(
            Planta.objects.select_related('tipo_planta', 'proyecto'), pk=pk
        )
        etapas = list(planta.etapas.order_by('orden', 'id_etapa'))
        puntos = PuntoMuestreo.objects.filter(id_etapa__in=etapas).order_by(
            'orden', 'id_punto_muestreo'
        )
        limites = LimiteParametro.objects.filter(
            id_punto_muestreo__in=puntos
        ).select_related('id_parametro__id_unidad_medida', 'id_norma')
        asignaciones = (
            ParametroPuntoMuestreo.objects.filter(id_punto_muestreo__in=puntos)
            .select_related(
                'id_parametro__id_unidad_medida', 'id_frecuencia', 'id_horario'
            )
            .order_by('id_horario__hora')
        )

        # parametros[id_punto][id_parametro] = fila del panel
        parametros = {}

        def fila(punto_id, parametro):
            filas = parametros.setdefault(punto_id, {})
            if parametro.pk not in filas:
                filas[parametro.pk] = {
                    'id_parametro': parametro.pk,
                    'nombre_parametro': parametro.nombre_parametro,
                    'abreviatura': parametro.abreviatura,
                    'abreviatura_unidad_medida': parametro.id_unidad_medida.abreviatura,
                    'limite': None,
                    'horarios': [],
                }
            return filas[parametro.pk]

        def decimal(valor):
            return None if valor is None else str(valor)

        for limite in limites:
            fila(limite.id_punto_muestreo_id, limite.id_parametro)['limite'] = {
                'id_limite_parametro': limite.pk,
                'limite_inferior': decimal(limite.limite_inferior),
                'limite_superior': decimal(limite.limite_superior),
                'id_norma': limite.id_norma_id,
                'fuente': limite.fuente,
                'fuente_display': limite.fuente_display,
            }
        for asignacion in asignaciones:
            fila(asignacion.id_punto_muestreo_id, asignacion.id_parametro)[
                'horarios'
            ].append(
                {
                    'id_parametro_punto_muestreo': asignacion.pk,
                    'id_frecuencia': asignacion.id_frecuencia_id,
                    'nombre_frecuencia': asignacion.id_frecuencia.nombre_frecuencia,
                    'abreviatura_frecuencia': asignacion.id_frecuencia.abreviatura,
                    'id_horario': asignacion.id_horario_id,
                    'nombre_horario': asignacion.id_horario.nombre_horario,
                    'hora': asignacion.id_horario.hora.strftime('%H:%M'),
                }
            )

        puntos_por_etapa = {}
        for punto in puntos:
            puntos_por_etapa.setdefault(punto.id_etapa_id, []).append(
                {
                    'id_punto_muestreo': punto.pk,
                    'nombre_punto_muestreo': punto.nombre_punto_muestreo,
                    'orden': punto.orden,
                    'estado': punto.estado,
                    'parametros': sorted(
                        parametros.get(punto.pk, {}).values(),
                        key=lambda p: p['nombre_parametro'].lower(),
                    ),
                }
            )

        return Response(
            {
                'id_planta': planta.pk,
                'nombre_planta': planta.nombre_planta,
                'abreviatura_planta': planta.abreviatura_planta,
                'nombre_tipo_planta': planta.tipo_planta.nombre_tipo_planta,
                'nombre_proyecto': planta.proyecto.nombre_proyecto,
                'estado': planta.estado,
                'etapas': [
                    {
                        'id_etapa': etapa.pk,
                        'nombre_etapa': etapa.nombre_etapa,
                        'orden': etapa.orden,
                        'estado': etapa.estado,
                        'imagen_etapa': etapa.imagen_etapa,
                        'puntos': puntos_por_etapa.get(etapa.pk, []),
                    }
                    for etapa in etapas
                ],
            }
        )


class EtapaViewSet(viewsets.ModelViewSet):
    queryset = Etapa.objects.select_related('id_planta').all()
    serializer_class = EtapaSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado', 'id_planta']
    search_fields = ['nombre_etapa', 'id_planta__nombre_planta']
    ordering_fields = [
        'id_etapa',
        'nombre_etapa',
        'orden',
        'id_planta__nombre_planta',
        'estado',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def destroy(self, request, *args, **kwargs):
        """Elimina la etapa junto con sus puntos de muestreo, límites y horarios."""
        etapa = self.get_object()
        puntos = list(etapa.puntos_muestreo.values_list('pk', flat=True))
        error = eliminar_puntos_muestreo(puntos)
        if error:
            return error
        etapa.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PuntoMuestreoViewSet(viewsets.ModelViewSet):
    queryset = PuntoMuestreo.objects.select_related('id_etapa__id_planta').all()
    serializer_class = PuntoMuestreoSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado', 'id_etapa', 'id_etapa__id_planta']
    search_fields = [
        'nombre_punto_muestreo',
        'id_etapa__nombre_etapa',
        'id_etapa__id_planta__nombre_planta',
    ]
    ordering_fields = [
        'id_punto_muestreo',
        'nombre_punto_muestreo',
        'orden',
        'id_etapa__nombre_etapa',
        'id_etapa__id_planta__nombre_planta',
        'estado',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def destroy(self, request, *args, **kwargs):
        """Elimina el punto junto con sus límites y horarios de medición."""
        error = eliminar_puntos_muestreo([self.get_object().pk])
        return error or Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='asignar-parametro')
    def asignar_parametro(self, request, pk=None):
        """Guarda el límite del parámetro en el punto y, si se indican, sus horarios."""
        punto = self.get_object()
        serializer = AsignarParametroSerializer(
            data=request.data, context={'punto': punto}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        parametro = data['id_parametro']
        inferior = data.get('limite_inferior')
        superior = data.get('limite_superior')

        with transaction.atomic():
            if inferior is None and superior is None:
                LimiteParametro.objects.filter(
                    id_parametro=parametro, id_punto_muestreo=punto
                ).delete()
            else:
                LimiteParametro.objects.update_or_create(
                    id_parametro=parametro,
                    id_punto_muestreo=punto,
                    defaults={
                        'limite_inferior': inferior,
                        'limite_superior': superior,
                        'id_norma': data['id_norma'],
                        'estado': True,
                    },
                )
            ParametroPuntoMuestreo.objects.bulk_create(
                [
                    ParametroPuntoMuestreo(
                        id_parametro=parametro,
                        id_punto_muestreo=punto,
                        id_frecuencia=data['id_frecuencia'],
                        id_horario=horario,
                    )
                    for horario in data['id_horarios']
                ]
            )

        return Response({'mensaje': 'Parámetro asignado.'}, status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=['delete'],
        url_path=r'parametros/(?P<id_parametro>\d+)',
    )
    def quitar_parametro(self, request, pk=None, id_parametro=None):
        """Quita el parámetro del punto (límite y horarios) si no tiene mediciones."""
        punto = self.get_object()
        asignaciones = ParametroPuntoMuestreo.objects.filter(
            id_punto_muestreo=punto, id_parametro_id=id_parametro
        )
        if Monitoreo.objects.filter(
            id_parametro_punto_muestreo__in=asignaciones
        ).exists():
            return Response(
                {
                    'error': (
                        'No se puede quitar: el parámetro ya tiene mediciones '
                        'registradas en este punto.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            asignaciones.delete()
            LimiteParametro.objects.filter(
                id_punto_muestreo=punto, id_parametro_id=id_parametro
            ).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class LimiteParametroViewSet(viewsets.ModelViewSet):
    queryset = LimiteParametro.objects.all()
    serializer_class = LimiteParametroSerializer


class ParametroPuntoMuestreoViewSet(viewsets.ModelViewSet):
    queryset = ParametroPuntoMuestreo.objects.select_related(
        'id_parametro', 'id_frecuencia', 'id_horario'
    ).all()
    serializer_class = ParametroPuntoMuestreoSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = [
        'id_parametro',
        'id_punto_muestreo',
        'id_frecuencia',
        'id_horario',
    ]
    ordering_fields = ['id_parametro_punto_muestreo', 'id_horario__hora']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def destroy(self, request, *args, **kwargs):
        # Monitoreo cuelga de esta tabla con CASCADE: no borrar mediciones sin querer
        if Monitoreo.objects.filter(
            id_parametro_punto_muestreo=self.get_object()
        ).exists():
            return Response(
                {
                    'error': (
                        'No se puede quitar: este horario ya tiene '
                        'mediciones registradas.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class MonitoreoViewSet(viewsets.ModelViewSet):
    queryset = Monitoreo.objects.all()
    serializer_class = MonitoreoSerializer


class AnormalidadViewSet(viewsets.ModelViewSet):
    queryset = Anormalidad.objects.all()
    serializer_class = AnormalidadSerializer


class AccionCorrectivaViewSet(viewsets.ModelViewSet):
    queryset = AccionCorrectiva.objects.all()
    serializer_class = AccionCorrectivaSerializer
