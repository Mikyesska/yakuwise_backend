from rest_framework import serializers

from apps.monitoring.models import Planta
from apps.project.models import Proyecto

from ..models import Usuario, UsuarioRol

TELEFONO_INVALIDO = 'El teléfono debe tener entre 7 y 9 dígitos numéricos.'


class PerfilSerializer(serializers.ModelSerializer):
    """Datos de quien inició sesión.

    Solo cambia su teléfono y su correo personal: nombre, documento, roles y
    accesos los administra otra persona.
    """

    nombres = serializers.CharField(source='id_persona.nombres', read_only=True)
    apellido_paterno = serializers.CharField(
        source='id_persona.apellido_paterno', read_only=True
    )
    apellido_materno = serializers.CharField(
        source='id_persona.apellido_materno', read_only=True
    )
    nombre_completo = serializers.CharField(source='get_full_name', read_only=True)
    genero = serializers.CharField(source='id_persona.genero', read_only=True)
    tipo_documento = serializers.CharField(
        source='id_persona.id_tipo_documento.nombre_tipo_documento', read_only=True
    )
    numero_documento = serializers.CharField(
        source='id_persona.numero_documento', read_only=True
    )
    telefono = serializers.CharField(
        source='id_persona.telefono', required=False, allow_blank=True, max_length=15
    )
    correo_personal = serializers.EmailField(
        source='id_persona.correo_personal',
        required=False,
        allow_blank=True,
        max_length=200,
    )
    es_superusuario = serializers.BooleanField(source='is_superuser', read_only=True)
    foto = serializers.SerializerMethodField()
    roles = serializers.SerializerMethodField()
    proyectos = serializers.SerializerMethodField()
    plantas = serializers.SerializerMethodField()

    class Meta:
        model = Usuario
        fields = [
            'id_usuario',
            'nombre_usuario',
            'email_institucional',
            'nombres',
            'apellido_paterno',
            'apellido_materno',
            'nombre_completo',
            'genero',
            'tipo_documento',
            'numero_documento',
            'telefono',
            'correo_personal',
            'foto',
            'es_superusuario',
            'roles',
            'proyectos',
            'plantas',
            'last_login',
            'fecha_creacion',
        ]
        read_only_fields = [
            'id_usuario',
            'nombre_usuario',
            'email_institucional',
            'last_login',
            'fecha_creacion',
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Sin persona (p. ej. el superusuario) DRF omite esos campos: van en null
        return {campo: data.get(campo) for campo in self.Meta.fields}

    def get_foto(self, obj):
        return obj.get_foto_url(self.context.get('request'))

    def get_roles(self, obj):
        return [
            {'id_rol': ur.id_rol.id_rol, 'nombre_rol': ur.id_rol.nombre_rol}
            for ur in UsuarioRol.objects.filter(id_usuario=obj, estado=True)
            .select_related('id_rol')
            .order_by('id_rol__nombre_rol')
        ]

    def get_proyectos(self, obj):
        return [
            {'id_proyecto': p.pk, 'nombre_proyecto': p.nombre_proyecto}
            for p in Proyecto.objects.filter(administradores__id_usuario=obj).order_by(
                'nombre_proyecto'
            )
        ]

    def get_plantas(self, obj):
        plantas = (
            Planta.objects.filter(usuarios_asignados__id_usuario=obj)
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

    def validate_telefono(self, value):
        value = value.strip()
        if value and (not value.isdigit() or not 7 <= len(value) <= 9):
            raise serializers.ValidationError(TELEFONO_INVALIDO)
        return value

    def validate(self, attrs):
        if attrs.get('id_persona') and self.instance.id_persona is None:
            raise serializers.ValidationError(
                'Este usuario no tiene datos personales que editar.'
            )
        return attrs

    def update(self, instance, validated_data):
        persona_data = validated_data.get('id_persona', {})
        persona = instance.id_persona
        if persona_data:
            for attr, value in persona_data.items():
                setattr(persona, attr, value)
            persona.save(update_fields=[*persona_data, 'fecha_modificacion'])
        return instance
