import unicodedata

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.mail import send_mail
from django.db import transaction
from rest_framework import serializers

from apps.monitoring.alcance import (
    ROL_ADMINISTRADOR,
    ROL_GERENCIA,
    ROLES_CON_PROYECTOS,
    proyectos_administrados,
    proyectos_visibles,
    trabaja_con_proyectos,
    plantas_administradas,
    plantas_visibles,
    usuarios_gestionables,
)
from apps.monitoring.models import UsuarioPlanta
from apps.project.models import Proyecto, UsuarioProyecto

from ..models import Persona, Rol, Usuario, UsuarioRol
from .serializers_persona import PersonaSerializer

SOLO_SUPERADMIN_ADMINISTRADOR = (
    'Solo el superadministrador puede dar el rol Administrador.'
)
SOLO_SUPERADMIN_PROYECTOS = (
    'Solo el superadministrador asigna proyectos a un administrador.'
)
PROYECTO_AJENO = 'Solo puede asignar los proyectos que administra.'
PROYECTO_REQUERIDO = 'Asigne al menos un proyecto.'
PROYECTOS_SOLO_ADMINISTRADOR = (
    'Solo un usuario con rol Administrador o Gerencia tiene proyectos.'
)
PLANTA_AJENA = 'Solo puede asignar plantas de los proyectos que administra.'
PLANTA_REQUERIDA = 'Asigne al menos una planta.'
USUARIO_AJENO = (
    'Ya existe un usuario con ese documento en otro proyecto. '
    'Pida al superadministrador que le asigne sus plantas.'
)

ERROR_CREDENCIALES_INVALIDAS = "Credenciales inválidas."
MENSAJE_CREDENCIALES_ACCESO = "Tus credenciales de acceso son:"


class UsuarioSerializer(serializers.ModelSerializer):
    persona = PersonaSerializer(source='id_persona')
    id_roles = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True,
        required=False,
        allow_empty=False,
    )
    roles = serializers.SerializerMethodField()
    id_proyectos = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False
    )
    id_plantas = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False
    )
    proyectos = serializers.SerializerMethodField()
    plantas = serializers.SerializerMethodField()

    class Meta:
        model = Usuario
        fields = [
            'id_usuario',
            'nombre_usuario',
            'email_institucional',
            'estado',
            'persona',
            'id_roles',
            'roles',
            'id_proyectos',
            'proyectos',
            'id_plantas',
            'plantas',
            'bloqueado_hasta',
            'fecha_creacion',
            'fecha_modificacion',
        ]
        read_only_fields = [
            'id_usuario',
            'nombre_usuario',
            'fecha_creacion',
            'fecha_modificacion',
        ]

    def get_roles(self, obj):
        """Devuelve la lista de roles del usuario."""
        usuario_roles = UsuarioRol.objects.filter(id_usuario=obj, estado=True)
        roles = []
        for usuario_rol in usuario_roles:
            roles.append(
                {
                    'id_rol': usuario_rol.id_rol.id_rol,
                    'nombre_rol': usuario_rol.id_rol.nombre_rol,
                }
            )
        return roles

    @property
    def _actor(self):
        """Quien crea o edita al usuario."""
        return self.context['request'].user

    def get_proyectos(self, obj):
        # Solo los que puede ver quien consulta, como las plantas
        return [
            {'id_proyecto': p.pk, 'nombre_proyecto': p.nombre_proyecto}
            for p in proyectos_visibles(self._actor)
            .filter(administradores__id_usuario=obj)
            .order_by('nombre_proyecto')
        ]

    def get_plantas(self, obj):
        # Solo las que puede ver quien consulta
        plantas = (
            plantas_visibles(self._actor)
            .filter(usuarios_asignados__id_usuario=obj)
            .select_related('proyecto')
            .order_by('nombre_planta')
        )
        return [
            {
                'id_planta': p.pk,
                'nombre_planta': p.nombre_planta,
                'nombre_proyecto': p.proyecto.nombre_proyecto,
            }
            for p in plantas
        ]

    def validate(self, attrs):
        actor = self._actor
        id_roles = attrs.get('id_roles')
        if id_roles is None and self.instance is not None:
            id_roles = list(
                UsuarioRol.objects.filter(
                    id_usuario=self.instance, estado=True
                ).values_list('id_rol', flat=True)
            )
        nombres_roles = set(
            Rol.objects.filter(pk__in=id_roles or []).values_list('nombre_rol', flat=True)
        )
        # Administrador y Gerencia trabajan con proyectos completos
        tendra_proyectos = bool(nombres_roles & set(ROLES_CON_PROYECTOS))
        sera_administrador = ROL_ADMINISTRADOR in nombres_roles
        sera_gerencia = ROL_GERENCIA in nombres_roles
        errores = {}

        if not actor.is_superuser:
            # El administrador da Gerencia con sus proyectos; Administrador, solo el superadmin
            if 'id_roles' in attrs and sera_administrador:
                errores['id_roles'] = [SOLO_SUPERADMIN_ADMINISTRADOR]
            id_proyectos = attrs.get('id_proyectos')
            if id_proyectos:
                if not sera_gerencia:
                    errores['id_proyectos'] = [PROYECTOS_SOLO_ADMINISTRADOR]
                elif proyectos_administrados(actor).filter(
                    pk__in=id_proyectos
                ).count() != len(set(id_proyectos)):
                    errores['id_proyectos'] = [PROYECTO_AJENO]
            if self.instance is None:
                if sera_gerencia and not id_proyectos:
                    errores['id_proyectos'] = [PROYECTO_REQUERIDO]
                elif not sera_gerencia and not attrs.get('id_plantas'):
                    errores['id_plantas'] = [PLANTA_REQUERIDA]
        elif attrs.get('id_proyectos') and not tendra_proyectos:
            errores['id_proyectos'] = [PROYECTOS_SOLO_ADMINISTRADOR]

        id_plantas = attrs.get('id_plantas')
        if id_plantas:
            propias = plantas_administradas(actor).filter(pk__in=id_plantas).count()
            if propias != len(set(id_plantas)):
                errores['id_plantas'] = [PLANTA_AJENA]
        id_proyectos = attrs.get('id_proyectos')
        if id_proyectos and Proyecto.objects.filter(pk__in=id_proyectos).count() != len(
            set(id_proyectos)
        ):
            errores['id_proyectos'] = ['Alguno de los proyectos no existe.']

        if errores:
            raise serializers.ValidationError(errores)
        return attrs

    def _assign_acceso(self, usuario, id_proyectos, id_plantas):
        """Guarda proyectos y plantas.

        Un administrador solo cambia los proyectos y plantas que administra: lo
        que el usuario tenga en otros proyectos se conserva.
        """
        actor = self._actor
        if id_proyectos is not None:
            UsuarioProyecto.objects.filter(
                id_usuario=usuario, id_proyecto__in=proyectos_administrados(actor)
            ).exclude(id_proyecto__in=id_proyectos).delete()
            for id_proyecto in id_proyectos:
                UsuarioProyecto.objects.get_or_create(
                    id_usuario=usuario, id_proyecto_id=id_proyecto
                )
        if not trabaja_con_proyectos(usuario):
            # Sin Administrador ni Gerencia, los proyectos ya no le darían acceso
            UsuarioProyecto.objects.filter(id_usuario=usuario).delete()
        if id_plantas is not None:
            UsuarioPlanta.objects.filter(
                id_usuario=usuario, id_planta__in=plantas_administradas(actor)
            ).exclude(id_planta__in=id_plantas).delete()
            for id_planta in id_plantas:
                UsuarioPlanta.objects.get_or_create(
                    id_usuario=usuario, id_planta_id=id_planta
                )

    def remove_accents(self, text):
        """Elimina tildes y acentos de un texto."""
        normalized = unicodedata.normalize('NFKD', text)
        return ''.join(c for c in normalized if not unicodedata.combining(c))

    def generate_username(self, nombres, apellido_paterno):
        """Genera username: primera letra del nombre + apellido paterno (sin tildes)."""
        if not nombres or not apellido_paterno:
            raise serializers.ValidationError(
                "Se requieren nombres y apellido paterno para generar el username."
            )

        # Eliminar tildes
        nombres_sin_tildes = self.remove_accents(nombres.strip().lower())
        apellido_sin_tildes = self.remove_accents(apellido_paterno.strip().lower())

        primera_letra = nombres_sin_tildes[0]
        apellido = apellido_sin_tildes
        username = f"{primera_letra}{apellido}"

        # Si el username ya existe, usar nombre_completo.apellido_paterno
        if Usuario.objects.filter(nombre_usuario=username).exists():
            nombre_completo = nombres_sin_tildes.replace(' ', '.')
            username = f"{nombre_completo}.{apellido}"

        return username

    def generate_password(self, numero_documento):
        """Genera contraseña: prefijo + número de documento."""
        return f"{settings.PASSWORD_PREFIX}{numero_documento}"

    def send_credentials_email(self, usuario, password):
        """Envía email con las credenciales del usuario."""
        try:
            frontend_url = settings.FRONTEND_URL
            login_url = f"{frontend_url}/login"

            subject = "Bienvenido a Yakuwise - Tus credenciales de acceso"
            message = f"""
            Hola {usuario.id_persona.nombres},

            Tu cuenta ha sido creada exitosamente en el sistema Yakuwise.

            {MENSAJE_CREDENCIALES_ACCESO}
            - Usuario: {usuario.nombre_usuario}
            - Contraseña: {password}

            Puedes acceder al sistema en: {login_url}

            Por seguridad, te recomendamos cambiar tu contraseña
            después del primer inicio de sesión.

            Saludos,
            El equipo de Yakuwise
            """

            from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@yakuwise.com')
            recipient_list = [
                usuario.id_persona.correo_personal,
                usuario.email_institucional,
            ]

            send_mail(
                subject,
                message,
                from_email,
                recipient_list,
                fail_silently=False,
            )
        except Exception as e:
            # No fallar la creación del usuario si el email no se envía
            print(f"Error al enviar email de credenciales: {str(e)}")

    def _get_or_create_persona(self, persona_data):
        """Obtiene o crea una persona basada en tipo y número de documento."""
        persona = Persona.objects.filter(
            id_tipo_documento=persona_data.get('id_tipo_documento'),
            numero_documento=persona_data.get('numero_documento'),
        ).first()

        if not persona:
            persona = Persona.objects.create(**persona_data)
        else:
            self._update_persona(persona, persona_data)

        return persona

    def _update_persona(self, persona, persona_data):
        """Actualiza los datos de una persona existente."""
        for attr, value in persona_data.items():
            setattr(persona, attr, value)
        persona.save()

    def _assign_roles(self, usuario, id_roles):
        """Asigna roles a un usuario."""
        if not id_roles:
            return

        UsuarioRol.objects.filter(id_usuario=usuario).delete()
        for rol_id in id_roles:
            try:
                rol = Rol.objects.get(id_rol=rol_id)
                UsuarioRol.objects.create(id_usuario=usuario, id_rol=rol, estado=True)
            except Rol.DoesNotExist:
                raise serializers.ValidationError(f"El rol con id {rol_id} no existe.")

    @transaction.atomic
    def create(self, validated_data):
        persona_data = validated_data.pop('id_persona')
        id_roles = validated_data.pop('id_roles', None)
        id_proyectos = validated_data.pop('id_proyectos', None)
        id_plantas = validated_data.pop('id_plantas', None)

        # Un administrador no puede tomar, con el mismo documento, a un usuario ajeno
        usuario_existente = Usuario.objects.filter(
            id_persona__id_tipo_documento=persona_data.get('id_tipo_documento'),
            id_persona__numero_documento=persona_data.get('numero_documento'),
        ).first()
        if usuario_existente and not (
            usuarios_gestionables(self._actor).filter(pk=usuario_existente.pk).exists()
        ):
            raise serializers.ValidationError({'persona': [USUARIO_AJENO]})

        # Obtener o crear persona
        persona = self._get_or_create_persona(persona_data)

        # Verificar si ya existe un usuario para esta persona
        usuario_existente = Usuario.objects.filter(id_persona=persona).first()
        if usuario_existente:
            self._assign_roles(usuario_existente, id_roles)
            self._assign_acceso(usuario_existente, id_proyectos, id_plantas)
            return usuario_existente

        # Generar username
        username = self.generate_username(
            persona_data.get('nombres'), persona_data.get('apellido_paterno')
        )

        # Generar contraseña y encriptar
        password = self.generate_password(persona_data.get('numero_documento'))
        hashed_password = make_password(password)

        # Crear Usuario
        usuario = Usuario.objects.create(
            nombre_usuario=username,
            password=hashed_password,
            id_persona=persona,
            **validated_data,
        )

        # Asignar roles, proyectos y plantas
        self._assign_roles(usuario, id_roles)
        self._assign_acceso(usuario, id_proyectos, id_plantas)

        # Enviar email con las credenciales
        self.send_credentials_email(usuario, password)

        return usuario

    @transaction.atomic
    def update(self, instance, validated_data):
        persona_data = validated_data.pop('id_persona', None)
        id_roles = validated_data.pop('id_roles', None)
        id_proyectos = validated_data.pop('id_proyectos', None)
        id_plantas = validated_data.pop('id_plantas', None)

        # Actualizar campos del usuario
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        # Actualizar persona si se proporcionan datos
        if persona_data and instance.id_persona:
            self._update_persona(instance.id_persona, persona_data)

        # Actualizar roles si se proporcionan
        if id_roles is not None:
            self._assign_roles(instance, id_roles)
        self._assign_acceso(instance, id_proyectos, id_plantas)

        return instance
