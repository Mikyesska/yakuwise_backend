"""Qué proyectos y plantas puede ver o administrar cada usuario.

- El superadmin ve y administra todo.
- Un administrador administra los proyectos que le asignó el superadmin.
- Gerencia ve, sin administrar, los proyectos que le asignó el superadmin
  (todas sus plantas, también las que se agreguen después).
- Supervisores, operadores y clientes ven las plantas que se les asignaron.

Lo que cada uno puede hacer en esas plantas lo siguen decidiendo los menús de su
rol: aquí solo se decide sobre qué datos.
"""

from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from apps.project.models import Proyecto
from apps.security.models import Usuario, UsuarioRol

from .models import Planta

ROL_ADMINISTRADOR = 'ADMINISTRADOR'
ROL_GERENCIA = 'GERENCIA'
# Roles a los que se asignan proyectos completos (y solo el superadmin los da)
ROLES_CON_PROYECTOS = (ROL_ADMINISTRADOR, ROL_GERENCIA)

SIN_ACCESO_PLANTA = 'No tiene acceso a esta planta.'
SIN_ACCESO_PROYECTO = 'No administra este proyecto.'


def es_administrador(usuario):
    """Tiene activo el rol que administra proyectos (el superadmin no lo necesita)."""
    return UsuarioRol.objects.filter(
        id_usuario=usuario,
        estado=True,
        id_rol__estado=True,
        id_rol__nombre_rol=ROL_ADMINISTRADOR,
    ).exists()


def trabaja_con_proyectos(usuario):
    """Tiene activo un rol al que se asignan proyectos completos."""
    return UsuarioRol.objects.filter(
        id_usuario=usuario,
        estado=True,
        id_rol__estado=True,
        id_rol__nombre_rol__in=ROLES_CON_PROYECTOS,
    ).exists()


def proyectos_administrados(usuario):
    if usuario.is_superuser:
        return Proyecto.objects.all()
    # Un proyecto asignado a gerencia se ve, pero no se administra
    if not es_administrador(usuario):
        return Proyecto.objects.none()
    return Proyecto.objects.filter(administradores__id_usuario=usuario)


def proyectos_visibles(usuario):
    """Los que administra y los de sus plantas (para filtros y listas)."""
    if usuario.is_superuser:
        return Proyecto.objects.all()
    return Proyecto.objects.filter(
        Q(administradores__id_usuario=usuario)
        | Q(planta__usuarios_asignados__id_usuario=usuario)
    ).distinct()


def plantas_administradas(usuario):
    """Las de sus proyectos: puede cambiar su configuración."""
    if usuario.is_superuser:
        return Planta.objects.all()
    if not es_administrador(usuario):
        return Planta.objects.none()
    return Planta.objects.filter(proyecto__administradores__id_usuario=usuario)


def plantas_visibles(usuario):
    """Las de sus proyectos y las que tiene asignadas."""
    if usuario.is_superuser:
        return Planta.objects.all()
    return Planta.objects.filter(
        Q(proyecto__administradores__id_usuario=usuario)
        | Q(usuarios_asignados__id_usuario=usuario)
    ).distinct()


def usuarios_gestionables(usuario):
    """Usuarios que puede ver y editar en la pantalla Usuarios.

    El superadmin, a todos (menos otros superadmins). Un administrador, a quienes
    trabajan en plantas de sus proyectos y a la gerencia de sus proyectos, sin
    incluir a otros administradores.
    """
    usuarios = Usuario.objects.exclude(is_superuser=True)
    if usuario.is_superuser:
        return usuarios
    administradores = UsuarioRol.objects.filter(
        estado=True, id_rol__nombre_rol=ROL_ADMINISTRADOR
    ).values('id_usuario')
    return (
        usuarios.filter(
            Q(plantas_asignadas__id_planta__in=plantas_administradas(usuario))
            | Q(proyectos_asignados__id_proyecto__in=proyectos_administrados(usuario))
        )
        .exclude(pk__in=administradores)
        .distinct()
    )


def exigir_planta_administrada(usuario, planta):
    if not plantas_administradas(usuario).filter(pk=planta.pk).exists():
        raise PermissionDenied(SIN_ACCESO_PLANTA)


def exigir_proyecto_administrado(usuario, proyecto):
    if not proyectos_administrados(usuario).filter(pk=proyecto.pk).exists():
        raise PermissionDenied(SIN_ACCESO_PROYECTO)


class AlcancePlantaMixin:
    """Limita un ViewSet a las plantas del usuario.

    Leer: plantas visibles. Crear, editar o borrar: solo en plantas que administra.
    ruta_planta: camino del modelo a su planta (p. ej. id_etapa__id_planta).
    """

    ruta_planta = None
    METODOS_LECTURA = ('GET', 'HEAD', 'OPTIONS')

    def get_queryset(self):
        usuario = self.request.user
        queryset = super().get_queryset()
        if usuario.is_superuser:
            return queryset
        if self.request.method in self.METODOS_LECTURA:
            plantas = plantas_visibles(usuario)
        else:
            plantas = plantas_administradas(usuario)
        return queryset.filter(**{f'{self.ruta_planta}__in': plantas})

    def planta_de(self, datos):
        """Planta de lo que se va a crear o guardar (datos validados)."""
        raise NotImplementedError

    def perform_create(self, serializer):
        exigir_planta_administrada(
            self.request.user, self.planta_de(serializer.validated_data)
        )
        super().perform_create(serializer)

    def perform_update(self, serializer):
        datos = {
            **self._datos_actuales(serializer.instance),
            **serializer.validated_data,
        }
        exigir_planta_administrada(self.request.user, self.planta_de(datos))
        super().perform_update(serializer)

    @staticmethod
    def _datos_actuales(instancia):
        """Campos del registro, para validar una edición parcial."""
        return {
            campo.name: getattr(instancia, campo.name)
            for campo in instancia._meta.concrete_fields
        }
