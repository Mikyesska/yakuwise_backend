import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.contrib import admin
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from rest_framework.test import APITestCase

from apps.monitoring.models import Planta, TipoPlanta, UsuarioPlanta
from apps.project.models import Cliente, Proyecto

from .models import (
    Menus,
    Modulo,
    Persona,
    Rol,
    TipoDocumento,
    Usuario,
    UsuarioRol,
)

URL_PERFIL = '/security/perfil/'
URL_FOTO = URL_PERFIL + 'foto/'


class PerfilBase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        persona = Persona.objects.create(
            id_tipo_documento=TipoDocumento.objects.create(
                nombre_tipo_documento='DNI', estado=True
            ),
            numero_documento='12345678',
            nombres='Ana',
            apellido_paterno='Quispe',
            apellido_materno='Rojas',
            genero='F',
            telefono='987654321',
            correo_personal='ana@correo.pe',
            estado=True,
        )
        cls.usuario = Usuario.objects.create_user('aquispe', 'ana@x.pe', 'clave')
        cls.usuario.id_persona = persona
        cls.usuario.save()
        UsuarioRol.objects.create(
            id_usuario=cls.usuario,
            id_rol=Rol.objects.create(nombre_rol='OPERADOR', estado=True),
            estado=True,
        )
        cls.planta = Planta.objects.create(
            nombre_planta='PTAR Norte',
            abreviatura_planta='PN',
            estado=True,
            proyecto=Proyecto.objects.create(
                nombre_proyecto='Proyecto A',
                estado=True,
                id_cliente=Cliente.objects.create(nombre_cliente='C', estado=True),
            ),
            tipo_planta=TipoPlanta.objects.create(
                nombre_tipo_planta='Doméstica', estado=True
            ),
        )
        UsuarioPlanta.objects.create(id_usuario=cls.usuario, id_planta=cls.planta)

    def setUp(self):
        self.client.force_authenticate(self.usuario)


class PerfilTests(PerfilBase):
    def test_requiere_sesion(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL_PERFIL).status_code, 401)

    def test_muestra_datos_roles_y_plantas(self):
        data = self.client.get(URL_PERFIL).json()['data']
        self.assertEqual(data['nombre_completo'], 'Ana Quispe Rojas')
        self.assertEqual(data['tipo_documento'], 'DNI')
        self.assertEqual(data['numero_documento'], '12345678')
        self.assertEqual([r['nombre_rol'] for r in data['roles']], ['OPERADOR'])
        self.assertEqual(
            data['plantas'],
            [
                {
                    'id_planta': self.planta.pk,
                    'nombre_planta': 'PTAR Norte',
                    'nombre_proyecto': 'Proyecto A',
                }
            ],
        )

    def test_edita_solo_contacto(self):
        respuesta = self.client.patch(
            URL_PERFIL,
            {
                'telefono': '912345678',
                'correo_personal': 'nuevo@correo.pe',
                'nombres': 'Otra',
                'numero_documento': '00000000',
                'email_institucional': 'otro@x.pe',
            },
            format='json',
        )
        self.assertEqual(respuesta.status_code, 200)
        self.usuario.refresh_from_db()
        persona = self.usuario.id_persona
        persona.refresh_from_db()
        self.assertEqual(persona.telefono, '912345678')
        self.assertEqual(persona.correo_personal, 'nuevo@correo.pe')
        self.assertEqual(persona.nombres, 'Ana')
        self.assertEqual(persona.numero_documento, '12345678')
        self.assertEqual(self.usuario.email_institucional, 'ana@x.pe')

    def test_valida_telefono_y_correo(self):
        respuesta = self.client.patch(
            URL_PERFIL,
            {'telefono': '12ab', 'correo_personal': 'no-es-correo'},
            format='json',
        )
        self.assertEqual(respuesta.status_code, 400)
        detalles = respuesta.json()['detalles']
        self.assertIn('telefono', detalles)
        self.assertIn('correo_personal', detalles)

    def test_usuario_sin_persona(self):
        sin_persona = Usuario.objects.create_user('admin2', 'a@x.pe', 'clave')
        self.client.force_authenticate(sin_persona)
        data = self.client.get(URL_PERFIL).json()['data']
        self.assertEqual(data['nombre_completo'], 'admin2')
        self.assertIsNone(data['numero_documento'])
        self.assertEqual(
            self.client.patch(
                URL_PERFIL, {'telefono': '987654321'}, format='json'
            ).status_code,
            400,
        )


def foto_de_prueba(ancho=900, alto=600):
    salida = BytesIO()
    Image.new('RGB', (ancho, alto), 'teal').save(salida, 'JPEG')
    return SimpleUploadedFile('yo.jpg', salida.getvalue(), content_type='image/jpeg')


class FotoPerfilTests(PerfilBase):
    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        ajuste = override_settings(MEDIA_ROOT=media)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)

    def subir(self, foto=None):
        return self.client.post(
            URL_FOTO, {'foto': foto or foto_de_prueba()}, format='multipart'
        )

    def test_sube_foto_cuadrada_y_la_entrega_firmada(self):
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.subir()
        self.assertEqual(respuesta.status_code, 200)
        url = respuesta.json()['data']['foto']
        self.assertIn('/api/monitoreo/fotos/', url)
        self.usuario.refresh_from_db()
        with default_storage.open(self.usuario.foto.name) as archivo:
            self.assertEqual(Image.open(archivo).size, (400, 400))
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertIsNotNone(self.client.get(URL_PERFIL).json()['data']['foto'])

    def test_reemplazar_y_quitar_borra_el_archivo(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.subir()
        self.usuario.refresh_from_db()
        primera = self.usuario.foto.name
        with self.captureOnCommitCallbacks(execute=True):
            self.subir()
        self.assertFalse(default_storage.exists(primera))
        self.usuario.refresh_from_db()
        segunda = self.usuario.foto.name
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.delete(URL_FOTO)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIsNone(respuesta.json()['data']['foto'])
        self.assertFalse(default_storage.exists(segunda))

    def test_rechaza_archivo_que_no_es_imagen(self):
        respuesta = self.subir(SimpleUploadedFile('virus.jpg', b'no soy una foto'))
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('foto', respuesta.json()['detalles'])
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.foto.name, '')


class BloqueoLoginTests(APITestCase):
    """HU5: el tercer fallo bloquea; dos fallos se olvidan a los 5 minutos."""

    URL_LOGIN = '/security/login/'

    @classmethod
    def setUpTestData(cls):
        persona = Persona.objects.create(
            id_tipo_documento=TipoDocumento.objects.create(
                nombre_tipo_documento='DNI', estado=True
            ),
            numero_documento='87654321',
            nombres='Luis',
            apellido_paterno='Mamani',
            apellido_materno='Soto',
            genero='M',
            telefono='912345678',
            correo_personal='luis@correo.pe',
            estado=True,
        )
        cls.usuario = Usuario.objects.create_user('lmamani', 'luis@x.pe', 'clave-buena')
        cls.usuario.id_persona = persona
        cls.usuario.estado = True
        cls.usuario.save()

    def ingresar(self, password):
        return self.client.post(
            self.URL_LOGIN, {'nombre_usuario': 'lmamani', 'password': password}, format='json'
        )

    def test_tercer_fallo_bloquea_hasta_restablecer(self):
        for _ in range(3):
            self.assertEqual(self.ingresar('mala').status_code, 400)
        self.usuario.refresh_from_db()
        self.assertIsNotNone(self.usuario.bloqueado_hasta)

        # Ni la contraseña correcta ni el paso del tiempo lo desbloquean
        Usuario.objects.filter(pk=self.usuario.pk).update(
            ultimo_intento_fallido=timezone.now() - timedelta(hours=2),
            bloqueado_hasta=timezone.now() - timedelta(hours=2),
        )
        respuesta = self.ingresar('clave-buena')
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('bloqueada', str(respuesta.data))

        # Restablecer la contraseña lo desbloquea
        self.client.force_authenticate(
            Usuario.objects.create_superuser('root', 'root@x.pe', 'clave-root')
        )
        self.client.post(
            '/security/reset-password/', {'id_usuario': self.usuario.pk}, format='json'
        )
        self.usuario.refresh_from_db()
        self.assertIsNone(self.usuario.bloqueado_hasta)
        self.assertEqual(self.usuario.intentos_fallidos, 0)

    def test_dos_fallos_se_reinician_tras_cinco_minutos(self):
        self.ingresar('mala')
        self.ingresar('mala')
        Usuario.objects.filter(pk=self.usuario.pk).update(
            ultimo_intento_fallido=timezone.now() - timedelta(minutes=6)
        )
        # Tras 5 minutos el contador vuelve a 0: este fallo es el primero, no bloquea
        respuesta = self.ingresar('mala')
        self.assertIn('dos intentos', str(respuesta.data))
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.intentos_fallidos, 1)
        self.assertIsNone(self.usuario.bloqueado_hasta)

    def test_dos_fallos_seguidos_de_otro_antes_de_cinco_minutos_bloquean(self):
        self.ingresar('mala')
        self.ingresar('mala')
        Usuario.objects.filter(pk=self.usuario.pk).update(
            ultimo_intento_fallido=timezone.now() - timedelta(minutes=4)
        )
        self.ingresar('mala')
        self.usuario.refresh_from_db()
        self.assertIsNotNone(self.usuario.bloqueado_hasta)


class RestablecerPasswordTests(PerfilBase):
    """El botón Restablecer exige sesión y alcance sobre el usuario."""

    URL = '/security/reset-password/'

    def setUp(self):
        self.otro = Usuario.objects.create_user('otro', 'otro@x.pe', 'clave-otro')

    def restablecer(self, usuario):
        return self.client.post(self.URL, {'id_usuario': usuario.pk}, format='json')

    def test_sin_sesion_no_restablece(self):
        respuesta = self.restablecer(self.otro)
        self.assertIn(respuesta.status_code, (401, 403))
        self.otro.refresh_from_db()
        self.assertTrue(self.otro.check_password('clave-otro'))

    def test_operador_no_restablece_a_otro(self):
        self.client.force_authenticate(self.usuario)
        self.assertEqual(self.restablecer(self.otro).status_code, 403)
        self.otro.refresh_from_db()
        self.assertTrue(self.otro.check_password('clave-otro'))

    def test_superadmin_restablece(self):
        self.client.force_authenticate(
            Usuario.objects.create_superuser('root', 'root@x.pe', 'clave-root')
        )
        self.assertEqual(self.restablecer(self.usuario).status_code, 200)
        self.usuario.refresh_from_db()
        self.assertFalse(self.usuario.check_password('clave'))


class OrdenModulosTests(APITestCase):
    def test_editar_un_modulo_no_cambia_el_orden_del_menu(self):
        for nombre in ('SEGURIDAD', 'MONITOREO', 'SEGUIMIENTO'):
            modulo = Modulo.objects.create(nombre_modulo=nombre, estado=True)
            Menus.objects.create(
                nivel=1,
                orden=1,
                ruta=f'/{nombre}',
                nombre_menu=nombre,
                id_modulo=modulo,
                estado=True,
            )
        # PostgreSQL devuelve al final la fila editada si no se pide un orden
        Modulo.objects.filter(nombre_modulo='MONITOREO').update(
            nombre_modulo='MONITOREO DE PARÁMETROS'
        )
        usuario = Usuario.objects.create_superuser('admin', 'admin@x.pe', 'clave')
        self.client.force_authenticate(usuario)

        modulos = self.client.get('/security/me/').json()['data']['modulos']

        self.assertEqual(
            [m['nombre_modulo'] for m in modulos],
            ['SEGURIDAD', 'MONITOREO DE PARÁMETROS', 'SEGUIMIENTO'],
        )


class PanelAdminTests(APITestCase):
    fixtures = [
        'fixtures/rol.json',
        'fixtures/tipo_documento.json',
        'fixtures/modulo.json',
        'fixtures/menus.json',
        'fixtures/rolemenus.json',
    ]

    def entrar(self, **datos):
        usuario = Usuario.objects.create_superuser('admin', 'a@x.pe', 'clave', **datos)
        UsuarioRol.objects.create(
            id_usuario=usuario, id_rol=Rol.objects.first(), estado=True
        )
        self.client.force_login(usuario)

    def test_superusuario_abre_todas_las_pantallas(self):
        self.entrar()
        self.assertEqual(self.client.get('/admin/').status_code, 200)
        for modelo in admin.site._registry:
            base = f'admin:{modelo._meta.app_label}_{modelo._meta.model_name}'
            with self.subTest(modelo=modelo.__name__):
                for vista in ('changelist', 'add'):
                    respuesta = self.client.get(reverse(f'{base}_{vista}'))
                    self.assertEqual(respuesta.status_code, 200)
                objeto = modelo._default_manager.first()
                if objeto:
                    respuesta = self.client.get(
                        reverse(f'{base}_change', args=[objeto.pk])
                    )
                    self.assertEqual(respuesta.status_code, 200)

    def test_superusuario_inactivo_no_ve_modelos(self):
        self.entrar(estado=False)
        respuesta = self.client.get(reverse('admin:security_rol_changelist'))
        self.assertEqual(respuesta.status_code, 403)
