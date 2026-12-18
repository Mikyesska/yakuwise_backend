# apps/project/views.py
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from apps.monitoring.alcance import proyectos_administrados, proyectos_visibles
from apps.security.views import CustomPagination

from .models import Cliente, Contacto, Proyecto
from .serializers import ClienteSerializer, ContactoSerializer, ProyectoSerializer


class ContactoViewSet(viewsets.ModelViewSet):
    queryset = Contacto.objects.select_related('id_cliente').all()
    serializer_class = ContactoSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado', 'id_cliente']
    search_fields = [
        'nombres',
        'apellido_paterno',
        'apellido_materno',
        'area',
        'email_contacto',
        'telefono_contacto',
    ]
    ordering_fields = [
        'id_contacto',
        'nombres',
        'apellido_paterno',
        'estado',
        'fecha_creacion',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class ClienteViewSet(viewsets.ModelViewSet):
    queryset = Cliente.objects.all()
    serializer_class = ClienteSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = [
        'nombre_cliente',
        'ruc_cliente',
        'email',
        'telefono',
        'direccion',
    ]
    ordering_fields = [
        'id_cliente',
        'nombre_cliente',
        'ruc_cliente',
        'estado',
        'email',
        'telefono',
        'fecha_creacion',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination


class ProyectoViewSet(viewsets.ModelViewSet):
    queryset = Proyecto.objects.select_related('id_cliente').all()
    serializer_class = ProyectoSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado', 'id_cliente']
    search_fields = ['nombre_proyecto', 'id_cliente__nombre_cliente']
    ordering_fields = [
        'id_proyecto',
        'nombre_proyecto',
        'estado',
        'fecha_creacion',
        'id_cliente__nombre_cliente',
    ]
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def get_queryset(self):
        usuario = self.request.user
        if self.request.method in ('GET', 'HEAD', 'OPTIONS'):
            return super().get_queryset().filter(pk__in=proyectos_visibles(usuario))
        return super().get_queryset().filter(pk__in=proyectos_administrados(usuario))

    def perform_create(self, serializer):
        self._solo_superadmin('crear')
        serializer.save()

    def perform_destroy(self, instance):
        self._solo_superadmin('eliminar')
        instance.delete()

    def _solo_superadmin(self, accion):
        # Un proyecto nuevo no tendría administrador: lo crea quien los asigna
        if not self.request.user.is_superuser:
            raise PermissionDenied(
                f'Solo el superadministrador puede {accion} proyectos.'
            )
