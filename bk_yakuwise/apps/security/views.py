from django.contrib.auth import login, logout
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, status, viewsets
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.monitoring.alcance import usuarios_gestionables
from apps.monitoring.fotos import FotoInvalida, borrar_archivos, procesar_foto_perfil

from .models import Menus, Modulo, Rol, RolMenus, TipoDocumento, Usuario, UsuarioRol
from .serializers import (
    LoginSerializer,
    MenusEstadoSerializer,
    MenusSerializer,
    ModuloEstadoSerializer,
    ModuloSerializer,
    PerfilSerializer,
    ResetPasswordCorreoSerializer,
    ResetPasswordSerializer,
    RolMenusSerializer,
    RolSerializer,
    TipoDocumentoSerializer,
    UpdatePasswordSerializer,
    UsuarioSerializer,
)

ERROR_DATOS_INVALIDOS = "Datos inválidos"
ERROR_INTERNO_SERVIDOR = "Error interno del servidor"
ERROR_PERMISO_DENEGADO = "No tienes permisos para realizar esta acción"


class CustomPagination(PageNumberPagination):
    page_size = 10  # valor por defecto
    page_size_query_param = 'page_size'  # el front puede enviar ?page_size=20
    max_page_size = 100  # límite máximo para evitar abusos


@method_decorator(csrf_exempt, name='dispatch')
class LoginView(APIView):
    permission_classes = [AllowAny]

    def _get_user_roles(self, user):
        """Obtiene los roles del usuario y retorna la información formateada."""
        usuario_roles = UsuarioRol.objects.filter(id_usuario=user, estado=True)
        roles = []
        role_ids = []
        for ur in usuario_roles:
            roles.append(
                {"id_rol": ur.id_rol.id_rol, "nombre_rol": ur.id_rol.nombre_rol}
            )
            role_ids.append(ur.id_rol.id_rol)
        return roles, role_ids

    def _get_menu_roles(self, menu, role_ids):
        """Obtiene los roles que tienen acceso a un menú específico."""
        rol_menus = RolMenus.objects.filter(id_menu=menu, id_rol__in=role_ids)
        return [
            {"id_rol": rm.id_rol.id_rol, "nombre_rol": rm.id_rol.nombre_rol}
            for rm in rol_menus
        ]

    def _build_menu_data(self, menu, roles_menu):
        """Construye la estructura de datos de un menú."""
        return {
            "id_menu": menu.id_menu,
            "nivel": menu.nivel,
            "orden": menu.orden,
            "ruta": menu.ruta,
            "nombre_menu": menu.nombre_menu,
            "id_modulo": menu.id_modulo.id_modulo,
            "id_depende": menu.id_depende.id_menu if menu.id_depende else None,
            "estado": menu.estado,
            "roles": roles_menu,
        }

    def _get_accessible_menus(self, modulo, role_ids):
        """Obtiene los menús accesibles para un módulo específico."""
        menus_modulo = Menus.objects.filter(id_modulo=modulo, estado=True).order_by(
            'nivel', 'orden'
        )

        menus_data = []
        for menu in menus_modulo:
            rol_menus = RolMenus.objects.filter(id_menu=menu, id_rol__in=role_ids)

            if rol_menus.exists():
                roles_menu = self._get_menu_roles(menu, role_ids)
                menu_data = self._build_menu_data(menu, roles_menu)
                menus_data.append(menu_data)

        return menus_data

    def _get_modulos_with_menus(self, role_ids):
        """Obtiene los módulos con sus menús accesibles."""
        modulos = Modulo.objects.filter(estado=True).order_by('id_modulo')
        modulos_con_menus = []

        for modulo in modulos:
            menus_data = self._get_accessible_menus(modulo, role_ids)

            if menus_data:
                modulos_con_menus.append(
                    {
                        "id_modulo": modulo.id_modulo,
                        "nombre_modulo": modulo.nombre_modulo,
                        "estado": modulo.estado,
                        "menus": menus_data,
                    }
                )

        return modulos_con_menus

    def _get_all_roles(self):
        """Obtiene todos los roles existentes en el sistema con estado activo."""
        roles = Rol.objects.filter(estado=True)
        return [{"id_rol": rol.id_rol, "nombre_rol": rol.nombre_rol} for rol in roles]

    def _get_all_modulos_with_all_menus(self):
        """Obtiene todos los módulos con todos sus menús."""
        modulos = Modulo.objects.filter(estado=True).order_by('id_modulo')
        modulos_con_menus = []

        for modulo in modulos:
            menus_modulo = Menus.objects.filter(id_modulo=modulo, estado=True).order_by(
                'nivel', 'orden'
            )

            menus_data = []
            for menu in menus_modulo:
                # Obtener todos los roles asociados a este menú
                rol_menus = RolMenus.objects.filter(id_menu=menu)
                roles_menu = [
                    {"id_rol": rm.id_rol.id_rol, "nombre_rol": rm.id_rol.nombre_rol}
                    for rm in rol_menus
                ]

                menu_data = self._build_menu_data(menu, roles_menu)
                menus_data.append(menu_data)

            modulos_con_menus.append(
                {
                    "id_modulo": modulo.id_modulo,
                    "nombre_modulo": modulo.nombre_modulo,
                    "estado": modulo.estado,
                    "menus": menus_data,
                }
            )

        return modulos_con_menus

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.validated_data['user']
            login(request, user)
            token, _ = Token.objects.get_or_create(user=user)

            # Si el usuario es superusuario, obtener todos los roles, módulos y menús.
            if user.is_superuser:
                roles = self._get_all_roles()
                modulos_con_menus = self._get_all_modulos_with_all_menus()
            else:
                roles, role_ids = self._get_user_roles(user)
                modulos_con_menus = self._get_modulos_with_menus(role_ids)

            return Response(
                {
                    "message": "Login exitoso",
                    "data": {
                        "id_usuario": user.id_usuario,
                        "nombre_usuario": user.nombre_usuario,
                        "email_institucional": user.email_institucional,
                        "nombre_completo": user.get_full_name(),
                        "nombre": user.get_nombre(),
                        "apellido": user.get_apellido(),
                        "genero": user.get_genero(),
                        "last_login": user.last_login,
                        "pass_actualizado": user.pass_actualizado,
                        "token": token.key,
                        "es_superusuario": user.is_superuser,
                        "foto": user.get_foto_url(request),
                        "roles": roles,
                        "modulos": modulos_con_menus,
                    },
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {"error": "Error de autenticación", "detalles": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )


@method_decorator(csrf_exempt, name='dispatch')
class LogoutView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            # Eliminar el token del usuario
            token = Token.objects.get(user=request.user)
            token.delete()

            # Cerrar la sesión
            logout(request)

            return Response(
                {"message": "Logout exitoso"},
                status=status.HTTP_200_OK,
            )
        except Token.DoesNotExist:
            return Response(
                {"error": "Token no encontrado"},
                status=status.HTTP_400_BAD_REQUEST,
            )


@method_decorator(csrf_exempt, name='dispatch')
class MeView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def _get_user_roles(self, user):
        """Obtiene los roles del usuario y retorna la información formateada."""
        usuario_roles = UsuarioRol.objects.filter(id_usuario=user, estado=True)
        roles = []
        role_ids = []
        for ur in usuario_roles:
            roles.append(
                {"id_rol": ur.id_rol.id_rol, "nombre_rol": ur.id_rol.nombre_rol}
            )
            role_ids.append(ur.id_rol.id_rol)
        return roles, role_ids

    def _get_menu_roles(self, menu, role_ids):
        """Obtiene los roles que tienen acceso a un menú específico."""
        rol_menus = RolMenus.objects.filter(id_menu=menu, id_rol__in=role_ids)
        return [
            {"id_rol": rm.id_rol.id_rol, "nombre_rol": rm.id_rol.nombre_rol}
            for rm in rol_menus
        ]

    def _build_menu_data(self, menu, roles_menu):
        """Construye la estructura de datos de un menú."""
        return {
            "id_menu": menu.id_menu,
            "nivel": menu.nivel,
            "orden": menu.orden,
            "ruta": menu.ruta,
            "nombre_menu": menu.nombre_menu,
            "id_modulo": menu.id_modulo.id_modulo,
            "id_depende": menu.id_depende.id_menu if menu.id_depende else None,
            "estado": menu.estado,
            "roles": roles_menu,
        }

    def _get_accessible_menus(self, modulo, role_ids):
        """Obtiene los menús accesibles para un módulo específico."""
        menus_modulo = Menus.objects.filter(id_modulo=modulo, estado=True).order_by(
            'nivel', 'orden'
        )

        menus_data = []
        for menu in menus_modulo:
            rol_menus = RolMenus.objects.filter(id_menu=menu, id_rol__in=role_ids)

            if rol_menus.exists():
                roles_menu = self._get_menu_roles(menu, role_ids)
                menu_data = self._build_menu_data(menu, roles_menu)
                menus_data.append(menu_data)

        return menus_data

    def _get_modulos_with_menus(self, role_ids):
        """Obtiene los módulos con sus menús accesibles."""
        modulos = Modulo.objects.filter(estado=True).order_by('id_modulo')
        modulos_con_menus = []

        for modulo in modulos:
            menus_data = self._get_accessible_menus(modulo, role_ids)

            if menus_data:
                modulos_con_menus.append(
                    {
                        "id_modulo": modulo.id_modulo,
                        "nombre_modulo": modulo.nombre_modulo,
                        "estado": modulo.estado,
                        "menus": menus_data,
                    }
                )

        return modulos_con_menus

    def _get_all_roles(self):
        """Obtiene todos los roles existentes en el sistema con estado activo."""
        roles = Rol.objects.filter(estado=True)
        return [{"id_rol": rol.id_rol, "nombre_rol": rol.nombre_rol} for rol in roles]

    def _get_all_modulos_with_all_menus(self):
        """Obtiene todos los módulos con todos sus menús."""
        modulos = Modulo.objects.filter(estado=True).order_by('id_modulo')
        modulos_con_menus = []

        for modulo in modulos:
            menus_modulo = Menus.objects.filter(id_modulo=modulo, estado=True).order_by(
                'nivel', 'orden'
            )

            menus_data = []
            for menu in menus_modulo:
                # Obtener todos los roles asociados a este menú
                rol_menus = RolMenus.objects.filter(id_menu=menu)
                roles_menu = [
                    {"id_rol": rm.id_rol.id_rol, "nombre_rol": rm.id_rol.nombre_rol}
                    for rm in rol_menus
                ]

                menu_data = self._build_menu_data(menu, roles_menu)
                menus_data.append(menu_data)

            modulos_con_menus.append(
                {
                    "id_modulo": modulo.id_modulo,
                    "nombre_modulo": modulo.nombre_modulo,
                    "estado": modulo.estado,
                    "menus": menus_data,
                }
            )

        return modulos_con_menus

    def get(self, request):
        try:
            user = request.user
            token, _ = Token.objects.get_or_create(user=user)

            # Si el usuario es superusuario, obtener todos los roles, módulos y menús.
            if user.is_superuser:
                roles = self._get_all_roles()
                modulos_con_menus = self._get_all_modulos_with_all_menus()
            else:
                roles, role_ids = self._get_user_roles(user)
                modulos_con_menus = self._get_modulos_with_menus(role_ids)

            return Response(
                {
                    "message": "Información de usuario obtenida exitosamente",
                    "data": {
                        "id_usuario": user.id_usuario,
                        "nombre_usuario": user.nombre_usuario,
                        "email_institucional": user.email_institucional,
                        "nombre_completo": user.get_full_name(),
                        "nombre": user.get_nombre(),
                        "apellido": user.get_apellido(),
                        "genero": user.get_genero(),
                        "last_login": user.last_login,
                        "pass_actualizado": user.pass_actualizado,
                        "token": token.key,
                        "es_superusuario": user.is_superuser,
                        "foto": user.get_foto_url(request),
                        "roles": roles,
                        "modulos": modulos_con_menus,
                    },
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            return Response(
                {
                    "error": "Error al obtener información del usuario",
                    "detalles": str(e),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


@method_decorator(csrf_exempt, name='dispatch')
class PerfilView(APIView):
    """Perfil de quien inició sesión: lo consulta y edita sus datos de contacto."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        perfil = PerfilSerializer(request.user, context={'request': request})
        return Response({"data": perfil.data})

    def patch(self, request):
        serializer = PerfilSerializer(
            request.user,
            data=request.data,
            partial=True,
            context={'request': request},
        )
        if not serializer.is_valid():
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer.save()
        return Response(
            {"message": "Perfil actualizado correctamente", "data": serializer.data}
        )


@method_decorator(csrf_exempt, name='dispatch')
class PerfilFotoView(APIView):
    """Sube (o reemplaza) la foto de perfil de quien inició sesión, o la quita."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def _respuesta(self, request, mensaje):
        perfil = PerfilSerializer(request.user, context={'request': request})
        return Response({"message": mensaje, "data": perfil.data})

    def post(self, request):
        archivo = request.FILES.get('foto')
        if archivo is None:
            return self._error('Adjunte una foto.')
        try:
            foto = procesar_foto_perfil(archivo)
        except FotoInvalida as error:
            return self._error(str(error))
        usuario = request.user
        anterior = usuario.foto.name
        with transaction.atomic():
            usuario.foto.save(foto.name, foto, save=False)
            usuario.save(update_fields=['foto', 'fecha_modificacion'])
            borrar_archivos(anterior)
        return self._respuesta(request, "Foto de perfil actualizada")

    def delete(self, request):
        usuario = request.user
        anterior = usuario.foto.name
        with transaction.atomic():
            usuario.foto = ''
            usuario.save(update_fields=['foto', 'fecha_modificacion'])
            borrar_archivos(anterior)
        return self._respuesta(request, "Foto de perfil eliminada")

    def _error(self, mensaje):
        return Response(
            {"error": mensaje, "detalles": {"foto": [mensaje]}},
            status=status.HTTP_400_BAD_REQUEST,
        )


@method_decorator(csrf_exempt, name='dispatch')
class UpdatePasswordView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = UpdatePasswordSerializer(
            data=request.data, context={'request': request}
        )
        if serializer.is_valid():
            usuario = serializer.save()
            return Response(
                {
                    "message": "Contraseña actualizada exitosamente",
                    "data": {
                        "id_usuario": usuario.id_usuario,
                        "nombre_usuario": usuario.nombre_usuario,
                        "email_institucional": usuario.email_institucional,
                        "pass_actualizado": usuario.pass_actualizado,
                    },
                },
                status=status.HTTP_200_OK,
            )
        return Response(
            {"error": "Error al actualizar contraseña.", "detalles": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )


class ResetPasswordView(APIView):
    """Botón Restablecer de la pantalla Usuarios.

    Exige sesión y solo alcanza a los usuarios que quien lo pide puede
    gestionar: sin esto cualquiera podía cambiar la contraseña de otro (y
    desbloquear su cuenta) conociendo su id.
    """

    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def permission_denied(self, request, message=None, code=None):
        super().permission_denied(request, message=ERROR_PERMISO_DENEGADO, code=code)

    def post(self, request):
        try:
            id_usuario = int(request.data.get('id_usuario'))
        except (TypeError, ValueError):
            id_usuario = None
        if not usuarios_gestionables(request.user).filter(pk=id_usuario).exists():
            return Response(
                {"error": ERROR_PERMISO_DENEGADO}, status=status.HTTP_403_FORBIDDEN
            )
        serializer = ResetPasswordSerializer(data=request.data)
        if serializer.is_valid():
            usuario = serializer.save()
            return Response(
                {
                    "message": "Contraseña reestablecida exitosamente.",
                    "data": {
                        "id_usuario": usuario.id_usuario,
                        "nombre_usuario": usuario.nombre_usuario,
                        "email_institucional": usuario.email_institucional,
                    },
                },
                status=status.HTTP_200_OK,
            )
        return Response(
            {
                "error": "Error al reestablecer contraseña.",
                "detalles": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )


class ResetPasswordCorreoView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ResetPasswordCorreoSerializer(data=request.data)
        if serializer.is_valid():
            usuario = serializer.save()
            return Response(
                {
                    "message": "Contraseña reestablecida exitosamente.",
                    "data": {
                        "id_usuario": usuario.id_usuario,
                        "nombre_usuario": usuario.nombre_usuario,
                        "email_institucional": usuario.email_institucional,
                    },
                },
                status=status.HTTP_200_OK,
            )
        return Response(
            {
                "error": "Error al recuperar contraseña.",
                "detalles": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )


class UsuarioViewSet(viewsets.ModelViewSet):
    queryset = Usuario.objects.select_related('id_persona').exclude(is_superuser=True)
    serializer_class = UsuarioSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = [
        'nombre_usuario',
        'email_institucional',
        'id_persona__nombres',
        'id_persona__apellido_paterno',
        'id_persona__apellido_materno',
        'id_persona__numero_documento',
    ]
    ordering_fields = ['id_usuario', 'nombre_usuario', 'fecha_creacion']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def get_queryset(self):
        # Cada administrador ve solo a la gente de sus proyectos
        return (
            super()
            .get_queryset()
            .filter(pk__in=usuarios_gestionables(self.request.user).values('pk'))
        )

    def create(self, request, *args, **kwargs):
        try:
            response = super().create(request, *args, **kwargs)
            return Response(
                {"message": "Usuario creado exitosamente", "data": response.data},
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def permission_denied(self, request, message=None, code=None):
        # Debe lanzar el error: devolver una respuesta no detiene la petición
        super().permission_denied(request, message=ERROR_PERMISO_DENEGADO, code=code)

    def update(self, request, *args, **kwargs):
        try:
            response = super().update(request, *args, **kwargs)
            return Response(
                {"message": "Usuario actualizado correctamente", "data": response.data},
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class TipoDocumentoViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = TipoDocumento.objects.filter(estado=True)
    serializer_class = TipoDocumentoSerializer
    permission_classes = [AllowAny]
    pagination_class = None

    def list(self, request, *args, **kwargs):
        try:
            queryset = self.filter_queryset(self.get_queryset())
            serializer = self.get_serializer(queryset, many=True)
            return Response(
                {
                    "message": "Tipos de documento obtenidos exitosamente",
                    "data": serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class RolViewSet(viewsets.ModelViewSet):
    queryset = Rol.objects.all()
    serializer_class = RolSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_rol', 'estado']
    ordering_fields = ['id_rol', 'nombre_rol', 'estado']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination  # aquí aplicas el paginador

    # --- 201 Created ---
    def create(self, request, *args, **kwargs):
        try:
            response = super().create(request, *args, **kwargs)
            return Response(
                {"message": "Rol creado exitosamente", "data": response.data},
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            # --- 400 Bad Request ---
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            # --- 500 Internal Server Error ---
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    # --- 403 Forbidden ---
    def permission_denied(self, request, message=None, code=None):
        # Debe lanzar el error: devolver una respuesta no detiene la petición
        super().permission_denied(request, message=ERROR_PERMISO_DENEGADO, code=code)

    def update(self, request, *args, **kwargs):
        try:
            response = super().update(request, *args, **kwargs)
            return Response(
                {"message": "Rol actualizado correctamente", "data": response.data},
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ModuloViewSet(viewsets.ModelViewSet):
    queryset = Modulo.objects.order_by('id_modulo')
    serializer_class = ModuloSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['estado']
    search_fields = ['nombre_modulo', 'estado']
    ordering_fields = ['id_modulo', 'nombre_modulo', 'estado']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def create(self, request, *args, **kwargs):
        try:
            response = super().create(request, *args, **kwargs)
            return Response(
                {"message": "Módulo creado exitosamente", "data": response.data},
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def update(self, request, *args, **kwargs):
        try:
            response = super().update(request, *args, **kwargs)
            return Response(
                {"message": "Módulo actualizado correctamente", "data": response.data},
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=['patch'])
    def cambiar_estado(self, request, pk=None):
        try:
            modulo = self.get_object()
            serializer = ModuloEstadoSerializer(modulo, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(
                    {
                        "message": "Estado del módulo actualizado correctamente",
                        "data": serializer.data,
                    },
                    status=status.HTTP_200_OK,
                )
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def permission_denied(self, request, message=None, code=None):
        # Debe lanzar el error: devolver una respuesta no detiene la petición
        super().permission_denied(request, message=ERROR_PERMISO_DENEGADO, code=code)


class MenusViewSet(viewsets.ModelViewSet):
    queryset = Menus.objects.select_related('id_modulo').all()
    serializer_class = MenusSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['id_modulo', 'estado']
    search_fields = ['ruta', 'id_modulo__nombre_modulo', 'estado', 'nombre_menu']
    ordering_fields = ['id_menu', 'nivel', 'orden', 'ruta']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def create(self, request, *args, **kwargs):
        try:
            response = super().create(request, *args, **kwargs)
            return Response(
                {"message": "Menú creado exitosamente", "data": response.data},
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def update(self, request, *args, **kwargs):
        try:
            response = super().update(request, *args, **kwargs)
            return Response(
                {"message": "Menú actualizado correctamente", "data": response.data},
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=['patch'])
    def cambiar_estado(self, request, pk=None):
        try:
            menu = self.get_object()
            serializer = MenusEstadoSerializer(menu, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(
                    {
                        "message": "Estado del menú actualizado correctamente",
                        "data": serializer.data,
                    },
                    status=status.HTTP_200_OK,
                )
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def permission_denied(self, request, message=None, code=None):
        # Debe lanzar el error: devolver una respuesta no detiene la petición
        super().permission_denied(request, message=ERROR_PERMISO_DENEGADO, code=code)


class RolMenusViewSet(viewsets.ModelViewSet):
    queryset = RolMenus.objects.select_related('id_rol', 'id_menu').all()
    serializer_class = RolMenusSerializer
    filter_backends = [
        DjangoFilterBackend,
        filters.SearchFilter,
        filters.OrderingFilter,
    ]
    filterset_fields = ['id_menu', 'id_rol', 'id_rol__estado']
    search_fields = ['id_rol__nombre_rol', 'id_menu__ruta']
    ordering_fields = ['id_rol_menus', 'id_rol', 'id_menu']
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination

    def create(self, request, *args, **kwargs):
        try:
            response = super().create(request, *args, **kwargs)
            return Response(
                {
                    "message": "Relación rol-menú creada exitosamente",
                    "data": response.data,
                },
                status=status.HTTP_201_CREATED,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def update(self, request, *args, **kwargs):
        try:
            response = super().update(request, *args, **kwargs)
            return Response(
                {
                    "message": "Relación rol-menú actualizada correctamente",
                    "data": response.data,
                },
                status=status.HTTP_200_OK,
            )
        except ValidationError as e:
            return Response(
                {"error": ERROR_DATOS_INVALIDOS, "detalles": e.detail},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            self.perform_destroy(instance)
            return Response(
                {"message": "Relación rol-menú eliminada correctamente"},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            return Response(
                {"error": ERROR_INTERNO_SERVIDOR, "detalles": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def permission_denied(self, request, message=None, code=None):
        # Debe lanzar el error: devolver una respuesta no detiene la petición
        super().permission_denied(request, message=ERROR_PERMISO_DENEGADO, code=code)
