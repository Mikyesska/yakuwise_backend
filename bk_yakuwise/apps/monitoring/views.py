from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Prefetch, ProtectedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django_filters.rest_framework import (
    DateFilter,
    DjangoFilterBackend,
    FilterSet,
    NumberFilter,
)
from rest_framework import filters, mixins, status, viewsets
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from apps.security.models import RolMenus, UsuarioRol
from apps.security.views import CustomPagination

from .alcance import (
    AlcancePlantaMixin,
    exigir_proyecto_administrado,
    plantas_visibles,
)
from .avisos import RUTA_ANORMALIDADES
from .excel import libro_tendencias
from .fotos import FotoInvalida, borrar_archivos, datos_foto, procesar_foto
from .models import (
    AccionCorrectiva,
    Actividad,
    Anormalidad,
    Etapa,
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
from .serializers import (
    ActividadSerializer,
    AnormalidadSerializer,
    AsignarParametroSerializer,
    CorregirMonitoreoSerializer,
    EtapaSerializer,
    FrecuenciaMonitoreoSerializer,
    HorarioMonitoreoSerializer,
    LeerNotificacionesSerializer,
    LimiteParametroSerializer,
    MonitoreoSerializer,
    NormaSerializer,
    NotificacionSerializer,
    ParametroPuntoMuestreoSerializer,
    ParametroSerializer,
    PlantaSerializer,
    PuntoMuestreoSerializer,
    ReabrirAnormalidadSerializer,
    RegistrarAccionSerializer,
    RegistrarMonitoreoSerializer,
    TipoActividadSerializer,
    TipoErrorSerializer,
    TipoParametroSerializer,
    TipoPlantaSerializer,
    UnidadMedidaSerializer,
    guardar_fotos_actividad,
    preparar_fotos_actividad,
)
from .services import (
    DIAS_TENDENCIA_MAXIMO,
    construir_jornada,
    construir_cumplimiento,
    construir_gestion_anormalidades,
    construir_tendencias,
    corregir_medicion,
    puede_corregir,
    puede_corregir_todo,
    puede_editar_actividad,
    reabrir_anormalidad,
    registrar_accion,
    registrar_mediciones,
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
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]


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


class PlantaViewSet(AlcancePlantaMixin, viewsets.ModelViewSet):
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
    ruta_planta = 'pk'

    def perform_create(self, serializer):
        exigir_proyecto_administrado(
            self.request.user, serializer.validated_data['proyecto']
        )
        serializer.save()

    def perform_update(self, serializer):
        proyecto = serializer.validated_data.get('proyecto')
        if proyecto is not None:
            exigir_proyecto_administrado(self.request.user, proyecto)
        serializer.save()

    @action(detail=True, methods=['get'])
    def flujo(self, request, pk=None):
        """Planta con etapas → puntos de muestreo → parámetros, en una respuesta."""
        planta = get_object_or_404(
            plantas_visibles(request.user).select_related('tipo_planta', 'proyecto'),
            pk=pk,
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


class EtapaViewSet(AlcancePlantaMixin, viewsets.ModelViewSet):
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
    ruta_planta = 'id_planta'

    def planta_de(self, datos):
        return datos['id_planta']

    def destroy(self, request, *args, **kwargs):
        """Elimina la etapa junto con sus puntos de muestreo, límites y horarios."""
        etapa = self.get_object()
        puntos = list(etapa.puntos_muestreo.values_list('pk', flat=True))
        error = eliminar_puntos_muestreo(puntos)
        if error:
            return error
        etapa.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PuntoMuestreoViewSet(AlcancePlantaMixin, viewsets.ModelViewSet):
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
    ruta_planta = 'id_etapa__id_planta'

    def planta_de(self, datos):
        return datos['id_etapa'].id_planta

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


class PlantaDelPuntoMixin(AlcancePlantaMixin):
    ruta_planta = 'id_punto_muestreo__id_etapa__id_planta'

    def planta_de(self, datos):
        return datos['id_punto_muestreo'].id_etapa.id_planta


class LimiteParametroViewSet(PlantaDelPuntoMixin, viewsets.ModelViewSet):
    queryset = LimiteParametro.objects.all()
    serializer_class = LimiteParametroSerializer
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]


class ParametroPuntoMuestreoViewSet(PlantaDelPuntoMixin, viewsets.ModelViewSet):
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


class AccesoMonitoreo(BasePermission):
    """Permite el acceso a quien tiene el menú Monitoreos en alguno de sus roles."""

    message = 'Tu rol no tiene acceso al registro de monitoreo.'
    RUTA = '/api/monitoreo/monitoreos'

    def has_permission(self, request, view):
        if request.user.is_superuser:
            return True
        roles = UsuarioRol.objects.filter(
            id_usuario=request.user, estado=True, id_rol__estado=True
        ).values('id_rol')
        return RolMenus.objects.filter(
            id_rol__in=roles, id_menu__ruta=self.RUTA, id_menu__estado=True
        ).exists()


class MonitoreoFilter(FilterSet):
    planta = NumberFilter(
        field_name='id_parametro_punto_muestreo__id_punto_muestreo__id_etapa__id_planta'
    )
    desde = DateFilter(field_name='fecha_programada', lookup_expr='gte')
    hasta = DateFilter(field_name='fecha_programada', lookup_expr='lte')

    class Meta:
        model = Monitoreo
        fields = ['fuera_de_rango']


class MonitoreoViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Registro de mediciones en campo y su historial.

    No hay edición ni borrado libres: un valor solo cambia con una corrección,
    que guarda el valor anterior, el motivo y quién la hizo.
    """

    queryset = (
        Monitoreo.objects.select_related(
            'id_parametro_punto_muestreo__id_parametro__id_unidad_medida',
            'id_parametro_punto_muestreo__id_punto_muestreo__id_etapa',
            'id_parametro_punto_muestreo__id_horario',
            'id_usuario__id_persona',
        )
        .prefetch_related('correcciones__id_usuario__id_persona')
        .order_by(
            '-fecha_programada',
            '-id_parametro_punto_muestreo__id_horario__hora',
            'id_monitoreo',
        )
    )
    serializer_class = MonitoreoSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = MonitoreoFilter
    search_fields = [
        'id_parametro_punto_muestreo__id_parametro__nombre_parametro',
        'id_parametro_punto_muestreo__id_parametro__abreviatura',
        'id_parametro_punto_muestreo__id_punto_muestreo__nombre_punto_muestreo',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated, AccesoMonitoreo]
    pagination_class = CustomPagination

    def get_queryset(self):
        ruta = 'id_parametro_punto_muestreo__id_punto_muestreo__id_etapa__id_planta'
        return (
            super()
            .get_queryset()
            .filter(**{f'{ruta}__in': plantas_visibles(self.request.user)})
        )

    @action(detail=False, methods=['get'])
    def jornada(self, request):
        """Hoja de registro de una planta en un día: ?planta=1&fecha=2026-12-15."""
        hoy = timezone.localdate()
        try:
            id_planta = int(request.query_params.get('planta', ''))
            fecha = parse_date(request.query_params.get('fecha', hoy.isoformat()))
        except ValueError:
            id_planta = fecha = None
        if id_planta is None or fecha is None:
            return Response(
                {'error': 'Indique una planta y una fecha válidas.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        planta = get_object_or_404(plantas_visibles(request.user), pk=id_planta)
        return Response(construir_jornada(planta, fecha, request.user, request))

    @action(detail=False, methods=['post'])
    def registrar(self, request):
        """Guarda las mediciones enviadas: todas o ninguna."""
        serializer = RegistrarMonitoreoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = {
            r['id_parametro_punto_muestreo']
            for r in serializer.validated_data['registros']
        }
        propias = ParametroPuntoMuestreo.objects.filter(
            pk__in=ids,
            id_punto_muestreo__id_etapa__id_planta__in=plantas_visibles(request.user),
        ).count()
        if propias != len(ids):
            return Response(
                {'error': 'Solo puede registrar en las plantas que tiene asignadas.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        creados, errores, avisados = registrar_mediciones(
            serializer.validated_data['fecha'],
            serializer.validated_data['registros'],
            request.user,
        )
        if errores:
            return Response(
                {
                    'error': 'No se guardó. Revise los valores marcados.',
                    'detalles': errores,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                'registrados': len(creados),
                'fuera_de_rango': sum(m.fuera_de_rango for m in creados),
                'avisados': avisados,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['post'])
    def corregir(self, request, pk=None):
        monitoreo = self.get_object()
        if not puede_corregir(
            monitoreo, request.user, puede_corregir_todo(request.user)
        ):
            return Response(
                {
                    'error': (
                        'Solo puede corregir sus propias mediciones el mismo día. '
                        'Solicite la corrección a supervisión.'
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = CorregirMonitoreoSerializer(
            data=request.data, context={'monitoreo': monitoreo}
        )
        serializer.is_valid(raise_exception=True)
        corregir_medicion(monitoreo, **serializer.validated_data, usuario=request.user)
        return Response(self.get_serializer(self.get_object()).data)

    @action(
        detail=True,
        methods=['post', 'delete'],
        parser_classes=[MultiPartParser, FormParser, JSONParser],
    )
    def foto(self, request, pk=None):
        """Adjunta (o reemplaza) la foto de la lectura, o la quita."""
        monitoreo = self.get_object()
        if not puede_corregir(
            monitoreo, request.user, puede_corregir_todo(request.user)
        ):
            return Response(
                {
                    'error': (
                        'Solo puede cambiar la foto de sus propias mediciones '
                        'el mismo día.'
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        anteriores = (monitoreo.foto.name, monitoreo.foto_miniatura.name)
        if request.method == 'POST':
            planta = monitoreo.id_parametro_punto_muestreo.id_punto_muestreo.id_etapa
            if not planta.id_planta.proyecto.fotos_mediciones:
                return self._error_foto(
                    'Este proyecto no tiene activadas las fotos de mediciones.'
                )
            archivo = request.FILES.get('foto')
            if archivo is None:
                return self._error_foto('Adjunte una foto.')
            try:
                foto, miniatura = procesar_foto(archivo)
            except FotoInvalida as error:
                return self._error_foto(str(error))
            with transaction.atomic():
                monitoreo.foto.save(foto.name, foto, save=False)
                monitoreo.foto_miniatura.save(miniatura.name, miniatura, save=False)
                monitoreo.save(update_fields=['foto', 'foto_miniatura'])
                borrar_archivos(*anteriores)
        else:
            with transaction.atomic():
                monitoreo.foto = monitoreo.foto_miniatura = ''
                monitoreo.save(update_fields=['foto', 'foto_miniatura'])
                borrar_archivos(*anteriores)
        return Response(
            {'foto': datos_foto(request, monitoreo.foto, monitoreo.foto_miniatura)}
        )

    @staticmethod
    def _error_foto(mensaje):
        return Response({'error': mensaje}, status=status.HTTP_400_BAD_REQUEST)


class AccesoAnormalidades(AccesoMonitoreo):
    """Permite el acceso a quien tiene el menú Anormalidades en alguno de sus roles."""

    message = 'Tu rol no tiene acceso a las anormalidades.'
    RUTA = RUTA_ANORMALIDADES


RUTA_PUNTO = 'id_monitoreo__id_parametro_punto_muestreo__id_punto_muestreo'


class AnormalidadFilter(FilterSet):
    planta = NumberFilter(field_name=f'{RUTA_PUNTO}__id_etapa__id_planta')
    proyecto = NumberFilter(field_name=f'{RUTA_PUNTO}__id_etapa__id_planta__proyecto')
    desde = DateFilter(field_name='id_monitoreo__fecha_programada', lookup_expr='gte')
    hasta = DateFilter(field_name='id_monitoreo__fecha_programada', lookup_expr='lte')

    class Meta:
        model = Anormalidad
        fields = ['estado']


class AnormalidadViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Seguimiento de las mediciones fuera de límite.

    Se crean solas al registrar la medición. Aquí solo se atienden: cada paso queda
    como acción correctiva con su autor y no se puede editar ni borrar.
    """

    queryset = (
        Anormalidad.objects.con_detalle()
        .prefetch_related(
            'id_monitoreo__correcciones__id_usuario__id_persona',
            Prefetch(
                'accioncorrectiva_set',
                AccionCorrectiva.objects.select_related(
                    'id_usuario__id_persona'
                ).order_by('id_accion_correctiva'),
            ),
        )
        .order_by('-id_monitoreo__fecha_programada', '-id_anormmalidad')
    )
    serializer_class = AnormalidadSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = AnormalidadFilter
    search_fields = [
        'id_monitoreo__id_parametro_punto_muestreo__id_parametro__nombre_parametro',
        'id_monitoreo__id_parametro_punto_muestreo__id_parametro__abreviatura',
        f'{RUTA_PUNTO}__nombre_punto_muestreo',
        f'{RUTA_PUNTO}__id_etapa__id_planta__nombre_planta',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated, AccesoAnormalidades]
    pagination_class = CustomPagination

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(
                **{
                    f'{RUTA_PUNTO}__id_etapa__id_planta__in': plantas_visibles(
                        self.request.user
                    )
                }
            )
        )

    @action(detail=False, methods=['get'])
    def resumen(self, request):
        """Cuántas hay en cada estado, con los mismos filtros de la lista."""
        # order_by() vacío: el orden por defecto rompería la agrupación
        filas = (
            self.filter_queryset(self.get_queryset())
            .order_by()
            .values_list('estado')
            .annotate(Count('pk', distinct=True))
        )
        return Response({**dict.fromkeys(Anormalidad.Estado.values, 0), **dict(filas)})

    @action(detail=True, methods=['post'])
    def acciones(self, request, pk=None):
        """Registra una acción correctiva; con cerrar=true la da por resuelta."""
        anormalidad = self.get_object()
        serializer = RegistrarAccionSerializer(
            data=request.data, context={'anormalidad': anormalidad}
        )
        serializer.is_valid(raise_exception=True)
        if not registrar_accion(
            anormalidad, **serializer.validated_data, usuario=request.user
        ):
            return self._error_estado(
                'La anormalidad ya está cerrada. Puede reabrirla.'
            )
        return Response(
            self.get_serializer(self.get_object()).data, status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=['post'])
    def reabrir(self, request, pk=None):
        anormalidad = self.get_object()
        serializer = ReabrirAnormalidadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not reabrir_anormalidad(
            anormalidad, serializer.validated_data['motivo'], request.user
        ):
            return self._error_estado('La anormalidad no está cerrada.')
        return Response(self.get_serializer(self.get_object()).data)

    @staticmethod
    def _error_estado(mensaje):
        return Response({'error': mensaje}, status=status.HTTP_409_CONFLICT)


class NotificacionViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Avisos del usuario que consulta, para la campana de la cabecera."""

    queryset = Notificacion.objects.all()
    serializer_class = NotificacionSerializer
    filter_backends = []
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated, AccesoAnormalidades]
    pagination_class = CustomPagination

    def get_queryset(self):
        asignacion = 'id_anormalidad__id_monitoreo__id_parametro_punto_muestreo'
        return Notificacion.objects.filter(id_usuario=self.request.user).select_related(
            f'{asignacion}__id_parametro__id_unidad_medida',
            f'{asignacion}__id_punto_muestreo__id_etapa__id_planta',
        )

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        response.data['no_leidas'] = self.get_queryset().filter(leida=False).count()
        return response

    @action(detail=False, methods=['post'])
    def leer(self, request):
        """Marca como leído el aviso de id_anormalidad, o todos si no se indica."""
        serializer = LeerNotificacionesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        avisos = self.get_queryset().filter(leida=False, **serializer.validated_data)
        # select_related no se puede combinar con update
        Notificacion.objects.filter(pk__in=avisos.values('pk')).update(leida=True)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AccesoReportes(AccesoMonitoreo):
    """Permite el acceso a quien tiene el menú Reportes en alguno de sus roles."""

    message = 'Tu rol no tiene acceso a los reportes de monitoreo.'
    RUTA = '/api/monitoreo/reportes'


class TendenciaViewSet(viewsets.ViewSet):
    """Gráficos de tendencia: ?planta=1&desde=2026-11-17&hasta=2026-12-16.

    Sin fechas, muestra los últimos 30 días.
    """

    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated, AccesoReportes]

    def list(self, request):
        consulta = self._consulta(request)
        if isinstance(consulta, Response):
            return consulta
        return Response(construir_tendencias(*consulta))

    @action(detail=False, methods=['get'])
    def excel(self, request):
        """El mismo reporte en .xlsx; ?punto=3 lo limita a un punto de muestreo."""
        consulta = self._consulta(request)
        if isinstance(consulta, Response):
            return consulta
        datos = construir_tendencias(*consulta)
        punto = request.query_params.get('punto')
        if punto:
            datos['puntos'] = [
                p for p in datos['puntos'] if str(p['id_punto_muestreo']) == punto
            ]
            if not datos['puntos']:
                return self._error('El punto de muestreo no es de esta planta.')
        respuesta = HttpResponse(
            libro_tendencias(datos),
            content_type=(
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            ),
        )
        respuesta['Content-Disposition'] = (
            f'attachment; filename="tendencias_{datos["desde"]}_{datos["hasta"]}.xlsx"'
        )
        return respuesta

    def _consulta(self, request):
        """(planta, desde, hasta) o la respuesta 400 si algo está mal."""
        parametros = request.query_params
        try:
            id_planta = int(parametros.get('planta', ''))
            hasta = self._fecha(parametros.get('hasta')) or timezone.localdate()
            desde = self._fecha(parametros.get('desde')) or (hasta - timedelta(days=29))
        except ValueError:
            return self._error('Indique una planta y fechas válidas.')
        if desde > hasta:
            return self._error('La fecha inicial no puede ser posterior a la final.')
        if (hasta - desde).days + 1 > DIAS_TENDENCIA_MAXIMO:
            return self._error(
                f'Elija un periodo de hasta {DIAS_TENDENCIA_MAXIMO} días.'
            )
        return (
            get_object_or_404(plantas_visibles(request.user), pk=id_planta),
            desde,
            hasta,
        )

    @staticmethod
    def _fecha(texto):
        """None si no se envió; ValueError si se envió mal escrita."""
        if not texto:
            return None
        fecha = parse_date(texto)
        if fecha is None:
            raise ValueError(texto)
        return fecha

    @staticmethod
    def _error(mensaje):
        return Response({'error': mensaje}, status=status.HTTP_400_BAD_REQUEST)


class AccesoCumplimiento(AccesoMonitoreo):
    """Solo quien tiene el menú Cumplimiento (en los fixtures, el rol Gerencia)."""

    message = 'Tu rol no tiene acceso al cumplimiento consolidado.'
    RUTA = '/api/monitoreo/cumplimiento'


class CumplimientoViewSet(viewsets.ViewSet):
    """Vista consolidada: ?desde=2026-11-17&hasta=2026-12-16 (últimos 30 días si no).

    Abarca todos los proyectos y plantas que ve quien consulta.
    """

    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated, AccesoCumplimiento]

    def list(self, request):
        parametros = request.query_params
        try:
            hasta = TendenciaViewSet._fecha(parametros.get('hasta')) or timezone.localdate()
            desde = TendenciaViewSet._fecha(parametros.get('desde')) or (
                hasta - timedelta(days=29)
            )
        except ValueError:
            return TendenciaViewSet._error('Indique fechas válidas.')
        if desde > hasta:
            return TendenciaViewSet._error(
                'La fecha inicial no puede ser posterior a la final.'
            )
        if (hasta - desde).days + 1 > DIAS_TENDENCIA_MAXIMO:
            return TendenciaViewSet._error(
                f'Elija un periodo de hasta {DIAS_TENDENCIA_MAXIMO} días.'
            )
        plantas = plantas_visibles(request.user)
        datos = construir_cumplimiento(plantas, desde, hasta)
        gestion, anormalidades = construir_gestion_anormalidades(plantas, desde, hasta)
        gestion['anormalidades'] = AnormalidadSerializer(
            anormalidades, many=True, context={'request': request}
        ).data
        datos['gestion_anormalidades'] = gestion
        return Response(datos)


class TipoActividadViewSet(viewsets.ModelViewSet):
    queryset = TipoActividad.objects.all()
    serializer_class = TipoActividadSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_tipo_actividad', 'descripcion']
    ordering_fields = ['id_tipo_actividad', 'nombre_tipo_actividad', 'estado']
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
                        'No se puede eliminar: hay actividades registradas con '
                        'este tipo. Puede desactivarlo.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


class AccesoActividades(AccesoMonitoreo):
    """Permite el acceso a quien tiene el menú Actividades en alguno de sus roles."""

    message = 'Tu rol no tiene acceso a las actividades.'
    RUTA = '/api/monitoreo/actividades'


class ActividadFilter(FilterSet):
    planta = NumberFilter(field_name='id_planta')
    tipo = NumberFilter(field_name='id_tipo_actividad')
    desde = DateFilter(field_name='fecha_actividad', lookup_expr='gte')
    hasta = DateFilter(field_name='fecha_actividad', lookup_expr='lte')

    class Meta:
        model = Actividad
        fields = []


class ActividadViewSet(viewsets.ModelViewSet):
    """Bitácora de actividades con fotos.

    Se crea con multipart: los datos y las fotos en el campo "fotos" (repetido).
    El autor la corrige el mismo día; supervisión y administración, siempre.
    """

    queryset = Actividad.objects.select_related(
        'id_planta__proyecto', 'id_tipo_actividad', 'id_usuario__id_persona'
    ).prefetch_related('fotos')
    serializer_class = ActividadSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = ActividadFilter
    search_fields = ['descripcion', 'id_tipo_actividad__nombre_tipo_actividad']
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated, AccesoActividades]
    pagination_class = CustomPagination

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(id_planta__in=plantas_visibles(self.request.user))
        )

    def get_serializer_context(self):
        contexto = super().get_serializer_context()
        if self.request.user.is_authenticated:
            contexto['corrige_todo'] = puede_corregir_todo(self.request.user)
        contexto['fotos'] = self.request.FILES.getlist('fotos')
        return contexto

    def perform_create(self, serializer):
        serializer.save(id_usuario=self.request.user)

    def perform_update(self, serializer):
        self._exigir_edicion(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._exigir_edicion(instance)
        instance.delete()

    @action(detail=True, methods=['post'], url_path='fotos')
    def agregar_fotos(self, request, pk=None):
        actividad = self.get_object()
        self._exigir_edicion(actividad)
        archivos = request.FILES.getlist('fotos')
        if not archivos:
            return Response(
                {'fotos': ['Adjunte al menos una foto.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        procesadas = preparar_fotos_actividad(
            actividad.id_planta.proyecto, archivos, actividad.fotos.count()
        )
        with transaction.atomic():
            guardar_fotos_actividad(actividad, procesadas)
        return Response(
            self.get_serializer(self.get_object()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['delete'], url_path=r'fotos/(?P<id_foto>\d+)')
    def quitar_foto(self, request, pk=None, id_foto=None):
        actividad = self.get_object()
        self._exigir_edicion(actividad)
        foto = get_object_or_404(actividad.fotos.all(), pk=id_foto)
        if (
            actividad.id_planta.proyecto.fotos_actividades
            and actividad.fotos.count() <= 1
        ):
            return Response(
                {
                    'error': (
                        'La actividad debe conservar al menos una foto. '
                        'Agregue otra antes de quitar esta.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        foto.delete()
        return Response(self.get_serializer(self.get_object()).data)

    def _exigir_edicion(self, actividad):
        corrige_todo = puede_corregir_todo(self.request.user)
        if not puede_editar_actividad(actividad, self.request.user, corrige_todo):
            raise PermissionDenied(
                'Solo puede modificar sus propias actividades el mismo día. '
                'Solicite el cambio a supervisión.'
            )
