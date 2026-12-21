import shutil
import tempfile
import zipfile
from datetime import time, timedelta
from io import BytesIO
from unittest.mock import patch

from django.core import mail
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image
from rest_framework.test import APITestCase

from apps.project.models import Cliente, Proyecto, UsuarioProyecto
from apps.security.models import (
    Menus,
    Modulo,
    Rol,
    RolMenus,
    TipoDocumento,
    Usuario,
    UsuarioRol,
)

from .avisos import enviar_correos
from .excel import _nombre_hoja
from .services import registrar_accion, sincronizar_anormalidad
from .models import (
    AccionCorrectiva,
    Actividad,
    Anormalidad,
    Etapa,
    FrecuenciaMonitoreo,
    HorarioMonitoreo,
    LimiteParametro,
    Monitoreo,
    Notificacion,
    Parametro,
    ParametroPuntoMuestreo,
    Planta,
    PuntoMuestreo,
    TipoActividad,
    TipoParametro,
    TipoPlanta,
    UnidadMedida,
    UsuarioPlanta,
)

URL = '/api/monitoreo/monitoreos/'
URL_ANORMALIDADES = '/api/monitoreo/anormalidades/'
URL_AVISOS = '/api/monitoreo/notificaciones/'
URL_TENDENCIAS = '/api/monitoreo/tendencias/'
URL_EXCEL = URL_TENDENCIAS + 'excel/'


class MonitoreoTestCase(APITestCase):
    """Planta con pH (límite 6.5 a 8.5) en dos horarios y un usuario por rol."""

    @classmethod
    def setUpTestData(cls):
        menu = Menus.objects.create(
            nivel=1,
            orden=1,
            ruta='/api/monitoreo/monitoreos',
            nombre_menu='Monitoreos',
            id_modulo=Modulo.objects.create(nombre_modulo='MONITOREO', estado=True),
            estado=True,
        )
        cls.roles = {}
        for nombre in ('OPERADOR', 'SUPERVISOR', 'CLIENTE'):
            cls.roles[nombre] = Rol.objects.create(nombre_rol=nombre, estado=True)
            if nombre != 'CLIENTE':
                RolMenus.objects.create(id_rol=cls.roles[nombre], id_menu=menu)
        RolMenus.objects.create(
            id_rol=cls.roles['SUPERVISOR'],
            id_menu=Menus.objects.create(
                nivel=1,
                orden=1,
                ruta='/api/monitoreo/anormalidades',
                nombre_menu='Anormalidades',
                id_modulo=menu.id_modulo,
                estado=True,
            ),
        )
        cls.operador = cls.crear_usuario('operador', 'OPERADOR')
        cls.otro_operador = cls.crear_usuario('otro', 'OPERADOR')
        cls.supervisor = cls.crear_usuario('supervisor', 'SUPERVISOR')
        cls.cliente = cls.crear_usuario('cliente', 'CLIENTE')

        cls.planta = Planta.objects.create(
            nombre_planta='PTAR',
            abreviatura_planta='P1',
            estado=True,
            proyecto=Proyecto.objects.create(
                nombre_proyecto='P',
                estado=True,
                id_cliente=Cliente.objects.create(nombre_cliente='C', estado=True),
            ),
            tipo_planta=TipoPlanta.objects.create(
                nombre_tipo_planta='Doméstica', estado=True
            ),
        )
        punto = PuntoMuestreo.objects.create(
            nombre_punto_muestreo='Afluente',
            id_etapa=Etapa.objects.create(nombre_etapa='Ingreso', id_planta=cls.planta),
        )
        ph = Parametro.objects.create(
            nombre_parametro='pH',
            valor_minimo=0,
            valor_maximo=14,
            id_unidad_medida=UnidadMedida.objects.create(
                nombre_unidad_medida='pH', abreviatura='pH', estado=True
            ),
            id_tipo_parametro=TipoParametro.objects.create(
                nombre_tipo_parametro='Físico', estado=True
            ),
        )
        LimiteParametro.objects.create(
            id_parametro=ph,
            id_punto_muestreo=punto,
            limite_inferior='6.50',
            limite_superior='8.50',
        )
        frecuencia = FrecuenciaMonitoreo.objects.create(
            nombre_frecuencia='Diaria', abreviatura='D', estado=True
        )
        cls.manana, cls.tarde = (
            ParametroPuntoMuestreo.objects.create(
                id_parametro=ph,
                id_punto_muestreo=punto,
                id_frecuencia=frecuencia,
                id_horario=HorarioMonitoreo.objects.create(
                    nombre_horario=nombre, hora=time(hora), estado=True
                ),
            )
            for nombre, hora in (('Mañana', 8), ('Tarde', 14))
        )
        # Cada quien ve solo sus plantas
        for usuario in (cls.operador, cls.otro_operador, cls.supervisor, cls.cliente):
            UsuarioPlanta.objects.create(id_usuario=usuario, id_planta=cls.planta)

    @classmethod
    def crear_usuario(cls, nombre, rol):
        usuario = Usuario.objects.create_user(nombre, f'{nombre}@x.pe', 'clave')
        UsuarioRol.objects.create(
            id_usuario=usuario, id_rol=cls.roles[rol], estado=True
        )
        return usuario

    def setUp(self):
        self.hoy = timezone.localdate()
        self.client.force_authenticate(self.operador)

    def registrar(self, *mediciones, fecha=None):
        """mediciones: pares (asignación, valor)."""
        return self.client.post(
            f'{URL}registrar/',
            {
                'fecha': (fecha or self.hoy).isoformat(),
                'registros': [
                    {'id_parametro_punto_muestreo': a.pk, 'valor': valor}
                    for a, valor in mediciones
                ],
            },
            format='json',
        )

    def corregir(self, valor, motivo='Error de digitación'):
        return self.client.post(
            f'{URL}{Monitoreo.objects.get().pk}/corregir/',
            {'valor': valor, 'motivo': motivo},
            format='json',
        )

    def jornada(self):
        return self.client.get(f'{URL}jornada/?planta={self.planta.pk}')


class RegistroMonitoreoTests(MonitoreoTestCase):
    # ---------- Registro
    def test_registra_con_autor_y_limites_vigentes(self):
        self.assertEqual(self.registrar((self.manana, '7.25')).status_code, 201)
        monitoreo = Monitoreo.objects.get()
        self.assertEqual(str(monitoreo.valor_monitoreo), '7.2500')
        self.assertEqual(monitoreo.id_usuario, self.operador)
        self.assertEqual(str(monitoreo.limite_superior), '8.50')
        self.assertFalse(monitoreo.fuera_de_rango)
        self.assertFalse(Anormalidad.objects.exists())

    def test_los_bordes_del_limite_estan_dentro(self):
        self.registrar((self.manana, '6.5'), (self.tarde, '8.5'))
        self.assertEqual(Monitoreo.objects.filter(fuera_de_rango=False).count(), 2)

    def test_fuera_de_limite_se_guarda_y_genera_anormalidad(self):
        respuesta = self.registrar((self.manana, '9.1'))
        self.assertEqual(
            respuesta.data, {'registrados': 1, 'fuera_de_rango': 1, 'avisados': 1}
        )
        self.assertEqual(
            Anormalidad.objects.get().id_tipo_error.nombre_tipo_error,
            'Valor sobre el límite superior',
        )

    def test_valor_imposible_no_guarda_nada(self):
        respuesta = self.registrar((self.manana, '7'), (self.tarde, '72'))
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(list(respuesta.data['detalles']), [self.tarde.pk])
        self.assertFalse(Monitoreo.objects.exists())

    def test_reenvio_identico_no_duplica(self):
        self.registrar((self.manana, '7'))
        respuesta = self.registrar((self.manana, '7.0'), (self.tarde, '7.1'))
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(Monitoreo.objects.count(), 2)

    def test_no_pisa_lo_registrado_por_otro(self):
        self.registrar((self.manana, '7'))
        self.client.force_authenticate(self.otro_operador)
        self.assertEqual(self.registrar((self.manana, '7')).status_code, 400)
        self.assertEqual(Monitoreo.objects.get().id_usuario, self.operador)

    def test_fechas_permitidas(self):
        for dias, esperado in ((1, 400), (-7, 201), (-8, 400)):
            fecha = self.hoy + timedelta(days=dias)
            respuesta = self.registrar((self.manana, '7'), fecha=fecha)
            self.assertEqual(respuesta.status_code, esperado, dias)

    def test_parametro_inactivo_no_se_registra(self):
        Parametro.objects.update(estado=False)
        self.assertEqual(self.registrar((self.manana, '7')).status_code, 400)

    # ---------- Acceso
    def test_acceso_segun_menu_del_rol(self):
        self.client.force_authenticate(self.cliente)
        self.assertEqual(self.registrar((self.manana, '7')).status_code, 403)
        self.assertEqual(self.jornada().status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_no_se_edita_ni_borra_directamente(self):
        self.registrar((self.manana, '7'))
        url = f'{URL}{Monitoreo.objects.get().pk}/'
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertEqual(self.client.put(url, {}).status_code, 405)

    # ---------- Correcciones
    def test_corregir_deja_rastro_y_retira_la_anormalidad(self):
        self.registrar((self.manana, '9.1'))
        respuesta = self.corregir('7.1')
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.data['valor'], '7.1')
        self.assertEqual(respuesta.data['correcciones'][0]['valor_anterior'], '9.1')
        self.assertFalse(Anormalidad.objects.exists())

    def test_corregir_usa_los_limites_del_registro(self):
        self.registrar((self.manana, '7'))
        LimiteParametro.objects.update(limite_superior='10')
        self.corregir('9')
        self.assertTrue(Monitoreo.objects.get().fuera_de_rango)
        self.assertTrue(Anormalidad.objects.exists())

    def test_corregir_conserva_anormalidad_con_acciones(self):
        self.registrar((self.manana, '9.1'))
        AccionCorrectiva.objects.create(
            id_anormalidad=Anormalidad.objects.get(),
            fecha_accion_correctiva=timezone.now(),
        )
        self.corregir('7.1')
        self.assertEqual(Anormalidad.objects.count(), 1)

    def test_quien_puede_corregir(self):
        self.registrar((self.manana, '7'))
        self.client.force_authenticate(self.otro_operador)
        self.assertEqual(self.corregir('7.1').status_code, 403)
        # Al día siguiente el operador ya no puede; supervisión sí
        Monitoreo.objects.update(fecha_monitoreo=timezone.now() - timedelta(days=1))
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.corregir('7.1').status_code, 403)
        self.client.force_authenticate(self.supervisor)
        self.assertEqual(self.corregir('7.1').status_code, 200)

    def test_corregir_valida_valor_y_motivo(self):
        self.registrar((self.manana, '7'))
        self.assertEqual(self.corregir('15').status_code, 400)
        self.assertEqual(self.corregir('7').status_code, 400)
        self.assertEqual(self.corregir('7.1', motivo=' ').status_code, 400)

    # ---------- Jornada e historial
    def test_jornada_agrupa_y_muestra_el_valor_anterior(self):
        self.registrar((self.manana, '7.3'))
        horarios = self.jornada().data['horarios']
        self.assertEqual([h['hora'] for h in horarios], ['08:00', '14:00'])
        manana, tarde = (h['puntos'][0]['parametros'][0] for h in horarios)
        self.assertEqual(manana['registro']['valor'], '7.3')
        self.assertTrue(manana['registro']['puede_corregir'])
        self.assertIsNone(manana['valor_anterior'])
        self.assertIsNone(tarde['registro'])
        self.assertEqual(tarde['valor_anterior'], '7.3')

    def test_jornada_segun_dias_de_la_frecuencia(self):
        hoy = self.hoy.isoweekday()
        for dias, esperado in (([hoy], True), ([hoy % 7 + 1], False), ([], False)):
            FrecuenciaMonitoreo.objects.update(dias_semana=dias)
            horario = self.jornada().data['horarios'][0]
            parametro = horario['puntos'][0]['parametros'][0]
            self.assertEqual(parametro['programado'], esperado, dias)

    def test_jornada_conserva_lo_medido_si_se_desactiva(self):
        self.registrar((self.manana, '7'))
        Parametro.objects.update(estado=False)
        self.assertEqual(len(self.jornada().data['horarios']), 1)

    def test_jornada_con_consulta_invalida(self):
        for query in ('', '?planta=x', f'?planta={self.planta.pk}&fecha=2026-02-31'):
            respuesta = self.client.get(f'{URL}jornada/{query}')
            self.assertEqual(respuesta.status_code, 400, query)

    def test_historial_filtra(self):
        self.registrar((self.manana, '7'), (self.tarde, '9'))
        ayer = (self.hoy - timedelta(days=1)).isoformat()
        for query, total in (
            (f'?planta={self.planta.pk}', 2),
            ('?planta=999999', 0),
            ('?fuera_de_rango=true', 1),
            (f'?hasta={ayer}', 0),
            (f'?desde={self.hoy.isoformat()}&search=afluente', 2),
        ):
            self.assertEqual(self.client.get(URL + query).data['count'], total, query)


@override_settings(FRONTEND_URL='https://yakuwise.test/')
class AnormalidadTests(MonitoreoTestCase):
    def registrar_y_avisar(self, *mediciones):
        """Registra con la transacción confirmada y los correos enviados al momento."""
        with patch('apps.monitoring.avisos._en_segundo_plano', enviar_correos):
            with self.captureOnCommitCallbacks(execute=True):
                return self.registrar(*mediciones)

    def crear_anormalidad(self):
        self.registrar((self.manana, '9.4'))
        self.client.force_authenticate(self.supervisor)
        return Anormalidad.objects.get()

    def accion(self, anormalidad, **datos):
        return self.client.post(
            f'{URL_ANORMALIDADES}{anormalidad.pk}/acciones/',
            {'descripcion': 'Se dosificó ácido', **datos},
            format='json',
        )

    # ---------- Avisos
    def test_avisa_solo_a_los_responsables(self):
        inactivo = self.crear_usuario('inactivo', 'SUPERVISOR')
        inactivo.estado = False
        inactivo.save()
        respuesta = self.registrar_y_avisar((self.manana, '9.4'))
        self.assertEqual(respuesta.data['avisados'], 1)
        self.assertEqual(Notificacion.objects.get().id_usuario, self.supervisor)
        self.assertEqual([m.to for m in mail.outbox], [['supervisor@x.pe']])

    def test_contenido_del_correo(self):
        self.registrar_y_avisar((self.manana, '9.4'))
        correo = mail.outbox[0]
        self.assertEqual(correo.subject, 'Alerta Yakuwise: pH fuera del límite en PTAR')
        enlace = (
            'https://yakuwise.test/api/monitoreo/anormalidades'
            f'?id={Anormalidad.objects.get().pk}'
        )
        for cuerpo in (correo.body, correo.alternatives[0].content):
            for texto in ('9.4 pH', 'límite 6.5 – 8.5', 'Afluente', enlace):
                self.assertIn(texto, cuerpo)

    def test_un_solo_correo_por_envio(self):
        self.registrar_y_avisar((self.manana, '9.4'), (self.tarde, '5'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('2 mediciones fuera del límite', mail.outbox[0].subject)
        self.assertEqual(Notificacion.objects.count(), 2)

    def test_dentro_del_limite_o_reenvio_no_avisa(self):
        self.registrar_y_avisar((self.manana, '7'))
        self.assertEqual(len(mail.outbox), 0)
        self.registrar_y_avisar((self.tarde, '9'))
        self.registrar_y_avisar((self.tarde, '9'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(Notificacion.objects.count(), 1)

    def test_si_falla_el_correo_igual_se_guarda_y_avisa(self):
        UsuarioPlanta.objects.create(
            id_usuario=self.crear_usuario('supervisor2', 'SUPERVISOR'),
            id_planta=self.planta,
        )
        with (
            patch(
                'apps.monitoring.avisos.EmailMultiAlternatives.send',
                side_effect=OSError,
            ) as enviar,
            self.assertLogs('apps.monitoring.avisos', 'ERROR'),
        ):
            respuesta = self.registrar_y_avisar((self.manana, '9.4'))
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(enviar.call_count, 2)
        self.assertEqual(Notificacion.objects.count(), 2)

    def test_corregir_retira_el_aviso(self):
        self.registrar((self.manana, '9.4'))
        self.corregir('7.4')
        self.assertFalse(Notificacion.objects.exists())

    def test_corregir_hacia_fuera_del_limite_avisa(self):
        self.registrar((self.manana, '7.4'))
        self.corregir('9.4')
        self.assertEqual(Notificacion.objects.count(), 1)

    def test_corregir_al_otro_extremo_actualiza_el_tipo(self):
        self.registrar((self.manana, '9.4'))
        self.corregir('5.4')
        self.assertIn('bajo', str(Anormalidad.objects.get().id_tipo_error).lower())
        self.assertEqual(Notificacion.objects.count(), 1)

    def test_campana_lee_solo_lo_propio(self):
        otro = self.crear_usuario('supervisor2', 'SUPERVISOR')
        UsuarioPlanta.objects.create(id_usuario=otro, id_planta=self.planta)
        anormalidad = self.crear_anormalidad()
        datos = self.client.get(URL_AVISOS).data
        self.assertEqual((datos['count'], datos['no_leidas']), (1, 1))
        self.assertEqual(datos['results'][0]['titulo'], 'pH fuera del límite')
        self.client.post(
            f'{URL_AVISOS}leer/', {'id_anormalidad': anormalidad.pk}, format='json'
        )
        self.assertEqual(self.client.get(URL_AVISOS).data['no_leidas'], 0)
        self.assertFalse(Notificacion.objects.get(id_usuario=otro).leida)

    # ---------- Atención
    def test_flujo_de_atencion(self):
        anormalidad = self.crear_anormalidad()
        self.assertEqual(anormalidad.estado, 'PENDIENTE')
        respuesta = self.accion(anormalidad)
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(respuesta.data['estado'], 'EN_ATENCION')
        self.assertIsNone(respuesta.data['fecha_cierre'])
        self.assertEqual(respuesta.data['acciones'][0]['usuario'], 'supervisor')

        respuesta = self.accion(anormalidad, cerrar=True)
        self.assertEqual(respuesta.data['estado'], 'CERRADA')
        self.assertIsNotNone(respuesta.data['fecha_cierre'])
        self.assertFalse(Notificacion.objects.filter(leida=False).exists())
        # Cerrada no admite más acciones hasta reabrirla
        self.assertEqual(self.accion(anormalidad).status_code, 409)

        url = f'{URL_ANORMALIDADES}{anormalidad.pk}/reabrir/'
        self.assertEqual(self.client.post(url, {}, format='json').status_code, 400)
        respuesta = self.client.post(url, {'motivo': 'Volvió a subir'}, format='json')
        self.assertEqual(respuesta.data['estado'], 'EN_ATENCION')
        self.assertIsNone(respuesta.data['fecha_cierre'])
        self.assertEqual(len(respuesta.data['acciones']), 3)

    def test_valida_la_accion(self):
        anormalidad = self.crear_anormalidad()
        ahora = timezone.now()
        for datos in (
            {'descripcion': '  '},
            {'fecha': (ahora + timedelta(days=1)).isoformat()},
            {'fecha': (ahora - timedelta(days=2)).isoformat()},
        ):
            self.assertEqual(self.accion(anormalidad, **datos).status_code, 400)
        self.assertFalse(AccionCorrectiva.objects.exists())

    def test_acceso_segun_menu(self):
        anormalidad = self.crear_anormalidad()
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.client.get(URL_ANORMALIDADES).status_code, 403)
        self.assertEqual(self.client.get(URL_AVISOS).status_code, 403)
        self.assertEqual(self.accion(anormalidad).status_code, 403)

    def test_no_se_edita_ni_borra(self):
        url = f'{URL_ANORMALIDADES}{self.crear_anormalidad().pk}/'
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertEqual(self.client.patch(url, {}).status_code, 405)

    def test_lista_filtra_y_resume(self):
        self.registrar((self.tarde, '5'))
        self.client.force_authenticate(self.operador)
        self.registrar((self.manana, '9.4'))
        self.client.force_authenticate(self.supervisor)
        self.accion(Anormalidad.objects.first(), cerrar=True)
        proyecto = self.planta.proyecto_id
        for filtro, total in (
            ('', 2),
            ('?estado=CERRADA', 1),
            (f'?proyecto={proyecto}', 2),
            (f'?proyecto={proyecto + 1}', 0),
            (f'?planta={self.planta.pk}&desde={self.hoy}', 2),
            (f'?hasta={self.hoy - timedelta(days=1)}', 0),
            ('?search=afluente', 2),
        ):
            with self.subTest(filtro):
                datos = self.client.get(f'{URL_ANORMALIDADES}{filtro}').data
                self.assertEqual(datos['count'], total)
        self.assertEqual(
            self.client.get(f'{URL_ANORMALIDADES}resumen/').data,
            {'PENDIENTE': 1, 'EN_ATENCION': 0, 'CERRADA': 1},
        )


class TendenciaTests(MonitoreoTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        RolMenus.objects.create(
            id_rol=cls.roles['SUPERVISOR'],
            id_menu=Menus.objects.create(
                nivel=1,
                orden=3,
                ruta='/api/monitoreo/reportes',
                nombre_menu='Reportes',
                id_modulo=Modulo.objects.get(),
                estado=True,
            ),
        )

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(self.supervisor)

    def medir(self, asignacion, valor, dias_atras=0, **limites):
        monitoreo = Monitoreo(
            id_parametro_punto_muestreo=asignacion,
            valor_monitoreo=valor,
            fecha_programada=self.hoy - timedelta(days=dias_atras),
            limite_inferior=limites.get('inferior', '6.50'),
            limite_superior=limites.get('superior', '8.50'),
            id_usuario=self.operador,
        )
        monitoreo.evaluar_rango()
        monitoreo.save()
        return monitoreo

    def tendencias(self, **filtros):
        filtros.setdefault('planta', self.planta.pk)
        return self.client.get(URL_TENDENCIAS, filtros)

    def serie(self, respuesta):
        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        (punto,) = respuesta.data['puntos']
        (serie,) = punto['parametros']
        return serie

    def test_une_los_horarios_en_una_serie_ordenada(self):
        self.medir(self.tarde, '9.1')
        self.medir(self.manana, '7.2')
        self.medir(self.tarde, '7.4', dias_atras=1)
        serie = self.serie(self.tendencias())
        self.assertEqual(
            [(m['fecha'], m['hora'], m['valor']) for m in serie['mediciones']],
            [
                ((self.hoy - timedelta(days=1)).isoformat(), '14:00', '7.4'),
                (self.hoy.isoformat(), '08:00', '7.2'),
                (self.hoy.isoformat(), '14:00', '9.1'),
            ],
        )
        self.assertEqual(
            serie['resumen'],
            {
                'cantidad': 3,
                'fuera_de_rango': 1,
                'minimo': '7.2',
                'maximo': '9.1',
                'promedio': '7.9',
                'ultimo': '9.1',
                'ultimo_fuera_de_rango': True,
            },
        )
        self.assertEqual(serie['limite']['limite_superior'], '8.5')
        self.assertEqual(serie['unidad'], 'pH')

    def test_por_defecto_muestra_los_ultimos_30_dias(self):
        self.medir(self.manana, '7', dias_atras=29)
        self.medir(self.manana, '7', dias_atras=30)
        respuesta = self.tendencias()
        self.assertEqual(len(self.serie(respuesta)['mediciones']), 1)
        self.assertEqual(
            respuesta.data['desde'], (self.hoy - timedelta(days=29)).isoformat()
        )

    def test_filtra_por_fechas(self):
        self.medir(self.manana, '7', dias_atras=10)
        self.medir(self.manana, '8', dias_atras=2)
        dia = (self.hoy - timedelta(days=10)).isoformat()
        serie = self.serie(self.tendencias(desde=dia, hasta=dia))
        self.assertEqual([m['valor'] for m in serie['mediciones']], ['7'])

    def test_conserva_el_limite_con_que_se_evaluo_cada_medicion(self):
        self.medir(self.manana, '8', dias_atras=1, superior='7.50')
        self.medir(self.manana, '8')
        primera, segunda = self.serie(self.tendencias())['mediciones']
        self.assertEqual(
            (primera['limite_superior'], primera['fuera_de_rango']), ('7.5', True)
        )
        self.assertEqual(
            (segunda['limite_superior'], segunda['fuera_de_rango']), ('8.5', False)
        )

    def test_parametro_sin_mediciones_aparece_vacio(self):
        serie = self.serie(self.tendencias())
        self.assertEqual((serie['mediciones'], serie['resumen']), ([], None))

    def test_rechaza_fechas_invalidas(self):
        hoy = self.hoy.isoformat()
        casos = [
            {'planta': 'x'},
            {'desde': 'ayer'},
            {'desde': hoy, 'hasta': (self.hoy - timedelta(days=1)).isoformat()},
            {'desde': (self.hoy - timedelta(days=366)).isoformat(), 'hasta': hoy},
        ]
        for filtros in casos:
            with self.subTest(filtros=filtros):
                self.assertEqual(self.tendencias(**filtros).status_code, 400)

    def test_un_anio_completo_esta_permitido(self):
        desde = (self.hoy - timedelta(days=365)).isoformat()
        self.assertEqual(self.tendencias(desde=desde).status_code, 200)

    def test_solo_con_el_menu_reportes(self):
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.tendencias().status_code, 403)

    def excel(self, **filtros):
        filtros.setdefault('planta', self.planta.pk)
        return self.client.get(URL_EXCEL, filtros)

    def test_excel_con_resumen_tabla_y_grafico(self):
        self.medir(self.manana, '7.25', dias_atras=1)
        self.medir(self.tarde, '9.1')
        respuesta = self.excel()
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('attachment', respuesta['Content-Disposition'])
        archivo = BytesIO(respuesta.content)
        libro = load_workbook(archivo)
        self.assertEqual(libro.sheetnames, ['Resumen', 'pH'])
        resumen = libro['Resumen']
        self.assertEqual(
            [c.value for c in resumen[7]][:9],
            [
                'Ingreso',
                'Afluente',
                'pH',
                'pH',
                '6.5 – 8.5',
                'Técnico-operativo de la planta',
                2,
                1,
                9.1,
            ],
        )
        self.assertEqual(resumen['C7'].hyperlink.location, "'pH'!A1")
        hoja = libro['pH']
        filas = [[c.value for c in fila] for fila in hoja.iter_rows(min_row=8)]
        self.assertEqual(
            [fila[1:] for fila in filas],
            [
                ['Mañana', 7.25, 6.5, 8.5, 'Dentro'],
                ['Tarde', 9.1, 6.5, 8.5, 'Fuera de límite'],
            ],
        )
        self.assertEqual(hoja['C8'].number_format, '0.00')
        with zipfile.ZipFile(archivo) as zipeado:
            grafico = zipeado.read('xl/charts/chart1.xml').decode()
        # Medición, límite máximo y mínimo; la medición fuera de límite va marcada
        self.assertEqual(grafico.count('<ser>'), 3)
        self.assertIn('<dPt><idx val="1" />', grafico)

    def test_excel_de_un_punto(self):
        self.medir(self.manana, '7')
        punto = self.manana.id_punto_muestreo_id
        self.assertEqual(self.excel(punto=punto).status_code, 200)
        self.assertEqual(self.excel(punto=punto + 999).status_code, 400)

    def test_excel_sin_mediciones_solo_tiene_resumen(self):
        libro = load_workbook(BytesIO(self.excel().content))
        self.assertEqual(libro.sheetnames, ['Resumen'])
        self.assertEqual(libro['Resumen']['I7'].value, 'Sin mediciones')

    def test_excel_valida_igual_que_el_grafico(self):
        self.assertEqual(self.excel(desde='ayer').status_code, 400)
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.excel().status_code, 403)

    def test_nombre_de_hoja_valido_y_sin_repetir(self):
        usados = {'resumen'}
        self.assertEqual(_nombre_hoja('DBO/DQO [mg]', usados), 'DBO-DQO -mg-')
        self.assertEqual(_nombre_hoja('Resumen', usados), 'Resumen (2)')
        largo = _nombre_hoja('S' * 40, usados)
        self.assertEqual((len(largo), len(_nombre_hoja('S' * 40, usados))), (31, 31))


URL_PLANTAS = '/api/monitoreo/plantas/'
URL_PROYECTOS = '/api/proyectos/'
URL_USUARIOS = '/security/usuarios/'


class CumplimientoTests(MonitoreoTestCase):
    """Vista consolidada de Reportes (HU13): mismo acceso que las tendencias."""

    URL = '/api/monitoreo/cumplimiento/'
    medir = TendenciaTests.medir

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        RolMenus.objects.create(
            id_rol=cls.roles['SUPERVISOR'],
            id_menu=Menus.objects.create(
                nivel=1,
                orden=3,
                ruta='/api/monitoreo/reportes',
                nombre_menu='Reportes',
                id_modulo=Modulo.objects.get(),
                estado=True,
            ),
        )

    def setUp(self):
        super().setUp()
        # El supervisor ve Reportes, pero el cumplimiento es de Gerencia
        gerencia = Rol.objects.create(nombre_rol='GERENCIA', estado=True)
        RolMenus.objects.create(
            id_rol=gerencia,
            id_menu=Menus.objects.create(
                nivel=1,
                orden=4,
                ruta='/api/monitoreo/cumplimiento',
                nombre_menu='Cumplimiento',
                id_modulo=Modulo.objects.get(),
                estado=True,
            ),
        )
        self.gerente = Usuario.objects.create_user('gerente', 'g@x.pe', 'clave')
        UsuarioRol.objects.create(id_usuario=self.gerente, id_rol=gerencia, estado=True)
        UsuarioPlanta.objects.create(id_usuario=self.gerente, id_planta=self.planta)
        self.client.force_authenticate(self.gerente)

    def cumplimiento(self, **filtros):
        respuesta = self.client.get(self.URL, filtros)
        return respuesta

    def test_consolida_por_proyecto_y_planta(self):
        self.medir(self.manana, '7.0', dias_atras=1)
        self.medir(self.tarde, '7.2', dias_atras=1)
        fuera = self.medir(self.manana, '9.3')
        sincronizar_anormalidad(fuera)
        # Sin límite al registrarse: se cuenta, pero no se evalúa
        self.medir(self.tarde, '7.1', inferior=None, superior=None)

        respuesta = self.cumplimiento()
        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        self.assertEqual(
            respuesta.data['resumen'],
            {
                'proyectos': 1,
                'plantas': 1,
                'mediciones': 4,
                'evaluadas': 3,
                'fuera_de_limite': 1,
                'cumplimiento': 66.7,
                'anormalidades_abiertas': 1,
            },
        )
        (proyecto,) = respuesta.data['proyectos']
        self.assertEqual(proyecto['nombre_cliente'], 'C')
        self.assertEqual(proyecto['cumplimiento'], 66.7)
        self.assertEqual(
            proyecto['parametros_criticos'],
            [{'id_parametro': self.manana.id_parametro_id, 'nombre_parametro': 'pH',
              'fuera_de_limite': 1}],
        )
        (planta,) = proyecto['plantas']
        self.assertEqual(planta['ultima_medicion'], self.hoy.isoformat())
        self.assertEqual(planta['nombre_tipo_planta'], 'Doméstica')

    def test_sin_mediciones_no_hay_porcentaje(self):
        datos = self.cumplimiento().data
        self.assertIsNone(datos['resumen']['cumplimiento'])
        (proyecto,) = datos['proyectos']
        self.assertEqual(proyecto['plantas'][0]['ultima_medicion'], None)

    def test_respeta_el_periodo_pero_cuenta_las_anormalidades_abiertas_de_hoy(self):
        antigua = self.medir(self.manana, '9.3', dias_atras=40)
        sincronizar_anormalidad(antigua)
        resumen = self.cumplimiento().data['resumen']
        self.assertEqual((resumen['mediciones'], resumen['anormalidades_abiertas']), (0, 1))

    def test_solo_las_plantas_que_ve_el_usuario(self):
        ajena = Planta.objects.create(
            nombre_planta='Ajena',
            abreviatura_planta='A',
            estado=True,
            proyecto=Proyecto.objects.create(
                nombre_proyecto='Otro', estado=True, id_cliente=Cliente.objects.get()
            ),
            tipo_planta=TipoPlanta.objects.get(),
        )
        datos = self.cumplimiento().data
        self.assertEqual(
            [p['nombre_proyecto'] for p in datos['proyectos']], ['P']
        )
        self.assertNotIn(ajena.pk, [
            pl['id_planta'] for p in datos['proyectos'] for pl in p['plantas']
        ])

    def test_gestion_de_anormalidades_del_periodo(self):
        atendida = sincronizar_anormalidad(self.medir(self.manana, '9.3', dias_atras=1))
        olvidada = sincronizar_anormalidad(self.medir(self.tarde, '9.1', dias_atras=1))
        detectada = timezone.now() - timedelta(hours=10)
        Anormalidad.objects.filter(pk__in=[atendida.pk, olvidada.pk]).update(
            fecha_anormalidad=detectada
        )
        atendida.refresh_from_db()
        registrar_accion(
            atendida, 'Se ajustó la dosificación', detectada + timedelta(hours=2),
            cerrar=True, usuario=self.supervisor,
        )
        Anormalidad.objects.filter(pk=atendida.pk).update(
            fecha_cierre=detectada + timedelta(hours=4)
        )

        gestion = self.cumplimiento().data['gestion_anormalidades']
        esperado = {
            'detectadas': 2,
            'pendientes': 1,
            'en_atencion': 0,
            'cerradas': 1,
            'porcentaje_cerradas': 50.0,
            'sin_acciones': 1,
            'horas_primera_accion': 2.0,
            'horas_cierre': 4.0,
        }
        self.assertEqual(gestion['resumen'], esperado)
        (planta,) = gestion['plantas']
        self.assertEqual(planta['id_planta'], self.planta.pk)
        self.assertEqual(planta['detectadas'], 2)
        listadas = {a['id_anormalidad']: a for a in gestion['anormalidades']}
        self.assertEqual(set(listadas), {atendida.pk, olvidada.pk})
        (accion,) = listadas[atendida.pk]['acciones']
        self.assertEqual(accion['descripcion'], 'Se ajustó la dosificación')
        self.assertEqual(listadas[olvidada.pk]['acciones'], [])

    def test_gestion_solo_cuenta_las_detectadas_en_el_periodo(self):
        sincronizar_anormalidad(self.medir(self.manana, '9.3', dias_atras=40))
        Anormalidad.objects.update(fecha_anormalidad=timezone.now() - timedelta(days=40))
        gestion = self.cumplimiento().data['gestion_anormalidades']
        self.assertEqual(gestion['resumen']['detectadas'], 0)
        self.assertEqual(gestion['anormalidades'], [])

    def test_valida_fechas_y_acceso(self):
        self.assertEqual(self.cumplimiento(desde='ayer').status_code, 400)
        desde = (self.hoy - timedelta(days=366)).isoformat()
        self.assertEqual(self.cumplimiento(desde=desde).status_code, 400)
        for usuario in (self.operador, self.supervisor):
            self.client.force_authenticate(usuario)
            self.assertEqual(self.cumplimiento().status_code, 403)


class AlcanceTests(MonitoreoTestCase):
    """Cada usuario ve y gestiona solo sus proyectos y plantas."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.roles['ADMINISTRADOR'] = Rol.objects.create(
            nombre_rol='ADMINISTRADOR', estado=True
        )
        RolMenus.objects.create(
            id_rol=cls.roles['SUPERVISOR'],
            id_menu=Menus.objects.create(
                nivel=1,
                orden=3,
                ruta='/api/monitoreo/reportes',
                nombre_menu='Reportes',
                id_modulo=Modulo.objects.get(),
                estado=True,
            ),
        )
        for menu in Menus.objects.all():
            RolMenus.objects.create(id_rol=cls.roles['ADMINISTRADOR'], id_menu=menu)
        cls.proyecto = cls.planta.proyecto
        cls.otro_proyecto = Proyecto.objects.create(
            nombre_proyecto='P2', estado=True, id_cliente=cls.proyecto.id_cliente
        )
        cls.otra_planta = Planta.objects.create(
            nombre_planta='PTAP',
            abreviatura_planta='P2',
            estado=True,
            proyecto=cls.otro_proyecto,
            tipo_planta=cls.planta.tipo_planta,
        )
        cls.otra_etapa = Etapa.objects.create(
            nombre_etapa='Captación', id_planta=cls.otra_planta
        )
        cls.otra_asignacion = ParametroPuntoMuestreo.objects.create(
            id_parametro=cls.manana.id_parametro,
            id_punto_muestreo=PuntoMuestreo.objects.create(
                nombre_punto_muestreo='Toma', id_etapa=cls.otra_etapa
            ),
            id_frecuencia=cls.manana.id_frecuencia,
            id_horario=cls.manana.id_horario,
        )
        cls.admin = cls.crear_usuario('admin', 'ADMINISTRADOR')
        UsuarioProyecto.objects.create(id_usuario=cls.admin, id_proyecto=cls.proyecto)
        cls.otro_admin = cls.crear_usuario('admin2', 'ADMINISTRADOR')
        UsuarioProyecto.objects.create(
            id_usuario=cls.otro_admin, id_proyecto=cls.otro_proyecto
        )
        cls.otro_supervisor = cls.crear_usuario('supervisorb', 'SUPERVISOR')
        UsuarioPlanta.objects.create(
            id_usuario=cls.otro_supervisor, id_planta=cls.otra_planta
        )
        cls.superadmin = Usuario.objects.create_superuser('root', 'root@x.pe', 'clave')
        cls.dni = TipoDocumento.objects.create(
            id_tipo_documento=1, nombre_tipo_documento='DNI', estado=True
        )

    def nuevo_usuario(self, rol, documento='12345678', **acceso):
        return self.client.post(
            URL_USUARIOS,
            {
                'email_institucional': f'{documento}@x.pe',
                'estado': True,
                'persona': {
                    'id_tipo_documento': self.dni.pk,
                    'numero_documento': documento,
                    'nombres': 'Ana',
                    'apellido_paterno': 'Díaz',
                    'genero': 'F',
                    'estado': True,
                },
                'id_roles': [self.roles[rol].pk],
                **acceso,
            },
            format='json',
        )

    def ids(self, url, campo):
        return {fila[campo] for fila in self.client.get(url).data['results']}

    def test_operador_solo_ve_y_registra_en_su_planta(self):
        otra = self.otra_planta.pk
        self.assertEqual(
            self.client.get(f'{URL}jornada/', {'planta': otra}).status_code, 404
        )
        respuesta = self.registrar((self.otra_asignacion, '7'))
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(self.registrar((self.manana, '7')).status_code, 201)
        self.assertEqual(self.ids(URL_PLANTAS, 'id_planta'), {self.planta.pk})

    def test_otra_planta_no_aparece_en_historial_ni_reportes(self):
        self.client.force_authenticate(self.otro_supervisor)
        self.registrar((self.otra_asignacion, '7'))
        self.client.force_authenticate(self.supervisor)
        self.assertEqual(self.client.get(URL).data['count'], 0)
        respuesta = self.client.get(URL_TENDENCIAS, {'planta': self.otra_planta.pk})
        self.assertEqual(respuesta.status_code, 404)

    def test_aviso_solo_a_quien_ve_la_planta(self):
        with patch('apps.monitoring.avisos._en_segundo_plano', enviar_correos):
            with self.captureOnCommitCallbacks(execute=True):
                self.registrar((self.manana, '9.4'))
        avisados = set(Notificacion.objects.values_list('id_usuario', flat=True))
        self.assertEqual(avisados, {self.supervisor.pk, self.admin.pk})
        self.assertEqual(
            sorted(c.to[0] for c in mail.outbox), ['admin@x.pe', 'supervisor@x.pe']
        )

    def test_administrador_gestiona_solo_sus_proyectos(self):
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.ids(URL_PLANTAS, 'id_planta'), {self.planta.pk})
        self.assertEqual(self.ids(URL_PROYECTOS, 'id_proyecto'), {self.proyecto.pk})
        nueva = {
            'nombre_planta': 'Nueva',
            'abreviatura_planta': 'N',
            'estado': True,
            'tipo_planta': self.planta.tipo_planta_id,
        }
        respuesta = self.client.post(
            URL_PLANTAS, {**nueva, 'proyecto': self.otro_proyecto.pk}, format='json'
        )
        self.assertEqual(respuesta.status_code, 403)
        respuesta = self.client.post(
            URL_PLANTAS, {**nueva, 'proyecto': self.proyecto.pk}, format='json'
        )
        self.assertEqual(respuesta.status_code, 201)
        respuesta = self.client.patch(
            f'/api/monitoreo/etapas/{self.otra_etapa.pk}/',
            {'nombre_etapa': 'X'},
            format='json',
        )
        self.assertEqual(respuesta.status_code, 404)
        respuesta = self.client.patch(
            f'{URL_PROYECTOS}{self.proyecto.pk}/',
            {'nombre_proyecto': 'P1 renombrado'},
            format='json',
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            self.client.delete(f'{URL_PROYECTOS}{self.proyecto.pk}/').status_code, 403
        )
        respuesta = self.client.post(
            URL_PROYECTOS,
            {
                'nombre_proyecto': 'P3',
                'estado': True,
                'id_cliente': self.proyecto.id_cliente_id,
            },
            format='json',
        )
        self.assertEqual(respuesta.status_code, 403)

    def test_superadmin_ve_todo(self):
        self.client.force_authenticate(self.superadmin)
        self.assertEqual(
            self.ids(URL_PLANTAS, 'id_planta'), {self.planta.pk, self.otra_planta.pk}
        )
        self.assertEqual(
            self.client.get(
                f'{URL}jornada/', {'planta': self.otra_planta.pk}
            ).status_code,
            200,
        )

    def test_administrador_ve_solo_la_gente_de_sus_plantas(self):
        self.client.force_authenticate(self.admin)
        self.assertEqual(
            self.ids(URL_USUARIOS, 'nombre_usuario'),
            {'operador', 'otro', 'supervisor', 'cliente'},
        )

    def test_administrador_crea_usuarios_solo_en_sus_plantas(self):
        self.client.force_authenticate(self.admin)
        casos = [
            ('OPERADOR', {}, 'id_plantas'),
            ('OPERADOR', {'id_plantas': [self.otra_planta.pk]}, 'id_plantas'),
            ('ADMINISTRADOR', {'id_plantas': [self.planta.pk]}, 'id_roles'),
            (
                'OPERADOR',
                {'id_plantas': [self.planta.pk], 'id_proyectos': [self.proyecto.pk]},
                'id_proyectos',
            ),
        ]
        for rol, acceso, campo in casos:
            with self.subTest(rol=rol, acceso=acceso):
                respuesta = self.nuevo_usuario(rol, **acceso)
                self.assertEqual(respuesta.status_code, 400)
                self.assertIn(campo, respuesta.data['detalles'])
        respuesta = self.nuevo_usuario('OPERADOR', id_plantas=[self.planta.pk])
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(
            [p['id_planta'] for p in respuesta.data['data']['plantas']],
            [self.planta.pk],
        )

    def test_administrador_no_toma_un_usuario_ajeno_por_su_documento(self):
        self.client.force_authenticate(self.superadmin)
        self.nuevo_usuario('OPERADOR', '87654321', id_plantas=[self.otra_planta.pk])
        self.client.force_authenticate(self.admin)
        respuesta = self.nuevo_usuario(
            'OPERADOR', '87654321', id_plantas=[self.planta.pk]
        )
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('persona', respuesta.data['detalles'])
        ajeno = Usuario.objects.get(email_institucional='87654321@x.pe')
        self.assertEqual(
            list(ajeno.plantas_asignadas.values_list('id_planta', flat=True)),
            [self.otra_planta.pk],
        )

    def test_administrador_conserva_las_plantas_de_otros_proyectos(self):
        UsuarioPlanta.objects.create(
            id_usuario=self.operador, id_planta=self.otra_planta
        )
        self.client.force_authenticate(self.admin)
        respuesta = self.client.patch(
            f'{URL_USUARIOS}{self.operador.pk}/', {'id_plantas': []}, format='json'
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            list(self.operador.plantas_asignadas.values_list('id_planta', flat=True)),
            [self.otra_planta.pk],
        )

    def test_superadmin_asigna_proyectos_solo_a_administradores(self):
        self.client.force_authenticate(self.superadmin)
        respuesta = self.nuevo_usuario(
            'OPERADOR', id_proyectos=[self.proyecto.pk], id_plantas=[self.planta.pk]
        )
        self.assertEqual(respuesta.status_code, 400)
        respuesta = self.nuevo_usuario(
            'ADMINISTRADOR', id_proyectos=[self.otro_proyecto.pk]
        )
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(
            [p['id_proyecto'] for p in respuesta.data['data']['proyectos']],
            [self.otro_proyecto.pk],
        )

    def rol_gerencia(self):
        rol = Rol.objects.create(nombre_rol='GERENCIA', estado=True)
        RolMenus.objects.create(
            id_rol=rol, id_menu=Menus.objects.get(ruta='/api/monitoreo/reportes')
        )
        RolMenus.objects.create(
            id_rol=rol,
            id_menu=Menus.objects.create(
                nivel=1,
                orden=4,
                ruta='/api/monitoreo/cumplimiento',
                nombre_menu='Cumplimiento',
                id_modulo=Modulo.objects.get(),
                estado=True,
            ),
        )
        self.roles = {**self.roles, 'GERENCIA': rol}
        return rol

    def test_gerencia_ve_sus_proyectos_sin_administrarlos(self):
        gerente = Usuario.objects.create_user('gerente', 'g@x.pe', 'clave')
        UsuarioRol.objects.create(id_usuario=gerente, id_rol=self.rol_gerencia(), estado=True)
        UsuarioProyecto.objects.create(id_usuario=gerente, id_proyecto=self.proyecto)
        # Una planta nueva del proyecto se ve sin asignarla
        nueva = Planta.objects.create(
            nombre_planta='PTAR Sur',
            abreviatura_planta='PS',
            estado=True,
            proyecto=self.proyecto,
            tipo_planta=self.planta.tipo_planta,
        )
        self.client.force_authenticate(gerente)

        self.assertEqual(self.ids(URL_PLANTAS, 'id_planta'), {self.planta.pk, nueva.pk})
        self.assertEqual(self.ids(URL_PROYECTOS, 'id_proyecto'), {self.proyecto.pk})
        datos = self.client.get('/api/monitoreo/cumplimiento/').data
        self.assertEqual([p['id_proyecto'] for p in datos['proyectos']], [self.proyecto.pk])
        # Solo consulta: no cambia plantas ni proyectos ni gestiona usuarios
        self.assertIn(
            self.client.patch(
                f'{URL_PLANTAS}{self.planta.pk}/', {'nombre_planta': 'X'}, format='json'
            ).status_code,
            (403, 404),
        )
        self.assertIn(
            self.client.patch(
                f'{URL_PROYECTOS}{self.proyecto.pk}/',
                {'nombre_proyecto': 'X'},
                format='json',
            ).status_code,
            (403, 404),
        )
        self.assertEqual(self.client.get(URL_USUARIOS).data['count'], 0)

    def test_administrador_crea_gerencia_con_sus_proyectos(self):
        self.rol_gerencia()
        self.client.force_authenticate(self.admin)
        # Proyectos ajenos, sin proyectos o el rol Administrador: no
        casos = [
            ('GERENCIA', {'id_proyectos': [self.otro_proyecto.pk]}, 'id_proyectos'),
            ('GERENCIA', {}, 'id_proyectos'),
            ('ADMINISTRADOR', {'id_plantas': [self.planta.pk]}, 'id_roles'),
        ]
        for rol, acceso, campo in casos:
            with self.subTest(rol=rol, acceso=acceso):
                respuesta = self.nuevo_usuario(rol, **acceso)
                self.assertEqual(respuesta.status_code, 400)
                self.assertIn(campo, respuesta.data['detalles'])

        respuesta = self.nuevo_usuario('GERENCIA', id_proyectos=[self.proyecto.pk])
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        gerente = respuesta.data['data']['id_usuario']
        self.assertEqual(
            [p['id_proyecto'] for p in respuesta.data['data']['proyectos']],
            [self.proyecto.pk],
        )
        # Lo sigue viendo y gestionando en Usuarios; el otro administrador, no
        self.assertIn(gerente, self.ids(URL_USUARIOS, 'id_usuario'))
        self.client.force_authenticate(self.otro_admin)
        self.assertNotIn(gerente, self.ids(URL_USUARIOS, 'id_usuario'))

    def test_superadmin_da_gerencia_con_cualquier_proyecto(self):
        self.rol_gerencia()
        self.client.force_authenticate(self.superadmin)
        respuesta = self.nuevo_usuario(
            'GERENCIA', id_proyectos=[self.proyecto.pk, self.otro_proyecto.pk]
        )
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(len(respuesta.data['data']['proyectos']), 2)

    def test_seguridad_exige_sesion(self):
        self.client.force_authenticate(None)
        for url in (URL_USUARIOS, '/security/roles/', '/security/rol-menus/'):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 401)


URL_ACTIVIDADES = '/api/monitoreo/actividades/'


def foto_de_prueba(nombre='foto.jpg', lado=(3000, 2000), con_gps=True):
    """JPEG grande y con metadatos, como los de un celular."""
    imagen = Image.new('RGB', lado, (40, 120, 200))
    exif = Image.Exif()
    if con_gps:
        exif[0x8825] = {1: 'S', 2: (12.0, 3.0, 0.0)}  # GPSInfo
    salida = BytesIO()
    imagen.save(salida, 'JPEG', exif=exif)
    return SimpleUploadedFile(nombre, salida.getvalue(), content_type='image/jpeg')


class ActividadTests(MonitoreoTestCase):
    """Bitácora de actividades con fotos y foto opcional en las mediciones."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        menu = Menus.objects.create(
            nivel=1,
            orden=11,
            ruta='/api/monitoreo/actividades',
            nombre_menu='Actividades',
            id_modulo=Modulo.objects.get(),
            estado=True,
        )
        for rol in ('OPERADOR', 'SUPERVISOR'):
            RolMenus.objects.create(id_rol=cls.roles[rol], id_menu=menu)
        cls.tipo = TipoActividad.objects.create(nombre_tipo_actividad='Purga de lodos')
        cls.proyecto = cls.planta.proyecto
        cls.proyecto.fotos_actividades = True
        cls.proyecto.save()
        cls.otra_planta = Planta.objects.create(
            nombre_planta='Ajena',
            abreviatura_planta='AJ',
            estado=True,
            proyecto=Proyecto.objects.create(
                nombre_proyecto='P2',
                estado=True,
                id_cliente=cls.proyecto.id_cliente,
                fotos_actividades=True,
            ),
            tipo_planta=cls.planta.tipo_planta,
        )

    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        ajuste = override_settings(MEDIA_ROOT=self.media)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

    def crear(self, fotos=1, planta=None, **datos):
        return self.client.post(
            URL_ACTIVIDADES,
            {
                'id_planta': (planta or self.planta).pk,
                'id_tipo_actividad': self.tipo.pk,
                'descripcion': 'Purga del sedimentador',
                'fecha_actividad': self.hoy.isoformat(),
                'fotos': [foto_de_prueba(f'f{i}.jpg') for i in range(fotos)],
                **datos,
            },
            format='multipart',
        )

    # ---------- Registro y fotos
    def test_registra_con_fotos_reducidas_y_sin_ubicacion(self):
        respuesta = self.crear(fotos=2)
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(len(respuesta.data['fotos']), 2)
        actividad = Actividad.objects.get()
        self.assertEqual(actividad.id_usuario, self.operador)
        foto = actividad.fotos.first()
        with default_storage.open(foto.archivo.name) as archivo:
            imagen = Image.open(archivo)
            self.assertEqual(max(imagen.size), 1600)
            self.assertNotIn(0x8825, imagen.getexif())
        with default_storage.open(foto.miniatura.name) as archivo:
            self.assertEqual(max(Image.open(archivo).size), 320)

    def test_fotos_obligatorias_y_con_tope(self):
        self.assertIn('fotos', self.crear(fotos=0).data)
        self.assertIn('fotos', self.crear(fotos=6).data)
        self.assertFalse(Actividad.objects.exists())

    def test_proyecto_sin_fotos(self):
        self.proyecto.fotos_actividades = False
        self.proyecto.save()
        self.assertEqual(self.crear(fotos=1).status_code, 400)
        respuesta = self.crear(fotos=0)
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertFalse(respuesta.data['fotos_requeridas'])

    def test_rechaza_archivos_que_no_son_imagen(self):
        respuesta = self.client.post(
            URL_ACTIVIDADES,
            {
                'id_planta': self.planta.pk,
                'id_tipo_actividad': self.tipo.pk,
                'descripcion': 'x',
                'fotos': [SimpleUploadedFile('virus.jpg', b'no soy una foto')],
            },
            format='multipart',
        )
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('no es una imagen', respuesta.data['fotos'][0])

    def test_solo_en_sus_plantas(self):
        self.assertIn('id_planta', self.crear(planta=self.otra_planta).data)
        Actividad.objects.create(
            id_planta=self.otra_planta, id_tipo_actividad=self.tipo, descripcion='x'
        )
        self.assertEqual(self.client.get(URL_ACTIVIDADES).data['count'], 0)

    def test_rol_sin_menu(self):
        self.client.force_authenticate(self.cliente)
        self.assertEqual(self.client.get(URL_ACTIVIDADES).status_code, 403)

    # ---------- Enlaces firmados
    def test_enlace_firmado_vence_y_no_se_altera(self):
        url = self.crear().data['fotos'][0]['url']
        self.client.force_authenticate(None)
        respuesta = self.client.get(url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['Content-Type'], 'image/jpeg')
        self.assertEqual(self.client.get(url[:-3] + 'xx/').status_code, 404)
        despues = timezone.now().timestamp() + 5 * 60 * 60
        with patch('django.core.signing.time.time', return_value=despues):
            self.assertEqual(self.client.get(url).status_code, 404)

    # ---------- Edición
    def test_autor_edita_el_mismo_dia_y_supervision_siempre(self):
        id_actividad = self.crear().data['id_actividad']
        url = f'{URL_ACTIVIDADES}{id_actividad}/'
        cambio = {'descripcion': 'Purga completa'}
        self.assertEqual(self.client.patch(url, cambio, format='json').status_code, 200)
        self.client.force_authenticate(self.otro_operador)
        self.assertEqual(self.client.patch(url, cambio, format='json').status_code, 403)
        self.assertFalse(self.client.get(url).data['puede_editar'])

        Actividad.objects.update(fecha_registro=timezone.now() - timedelta(days=1))
        self.client.force_authenticate(self.operador)
        self.assertEqual(self.client.patch(url, cambio, format='json').status_code, 403)
        self.client.force_authenticate(self.supervisor)
        self.assertEqual(self.client.patch(url, cambio, format='json').status_code, 200)

    def test_agregar_y_quitar_fotos(self):
        actividad = self.crear().data
        url = f"{URL_ACTIVIDADES}{actividad['id_actividad']}/fotos/"
        unica = actividad['fotos'][0]['id_foto_actividad']
        self.assertEqual(self.client.delete(f'{url}{unica}/').status_code, 400)

        respuesta = self.client.post(
            url, {'fotos': [foto_de_prueba()]}, format='multipart'
        )
        self.assertEqual(respuesta.status_code, 201, respuesta.data)
        self.assertEqual(len(respuesta.data['fotos']), 2)
        archivo = Actividad.objects.get().fotos.get(pk=unica).archivo.name
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f'{url}{unica}/').status_code, 200)
        self.assertFalse(default_storage.exists(archivo))

    def test_borrar_actividad_borra_sus_archivos(self):
        actividad = self.crear(fotos=2).data
        nombres = [
            n
            for f in Actividad.objects.get().fotos.all()
            for n in (f.archivo.name, f.miniatura.name)
        ]
        with self.captureOnCommitCallbacks(execute=True):
            self.client.delete(f"{URL_ACTIVIDADES}{actividad['id_actividad']}/")
        self.assertFalse(any(default_storage.exists(n) for n in nombres))

    # ---------- Foto de la medición
    def subir_foto_medicion(self):
        monitoreo = Monitoreo.objects.get()
        return self.client.post(
            f'{URL}{monitoreo.pk}/foto/', {'foto': foto_de_prueba()}, format='multipart'
        )

    def test_foto_de_medicion_segun_proyecto(self):
        self.registrar((self.manana, '7.2'))
        self.assertEqual(self.subir_foto_medicion().status_code, 400)
        self.assertFalse(self.jornada().data['fotos_mediciones'])

        self.proyecto.fotos_mediciones = True
        self.proyecto.save()
        respuesta = self.subir_foto_medicion()
        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        fila = self.jornada().data['horarios'][0]['puntos'][0]['parametros'][0]
        self.assertTrue(fila['registro']['foto']['miniatura'])
        self.assertTrue(self.client.get(URL).data['results'][0]['foto'])

        self.client.force_authenticate(self.otro_operador)
        self.assertEqual(self.subir_foto_medicion().status_code, 403)
        self.client.force_authenticate(self.operador)
        url = f'{URL}{Monitoreo.objects.get().pk}/foto/'
        self.assertIsNone(self.client.delete(url).data['foto'])

    # ---------- Interruptores del proyecto
    def test_solo_el_superadmin_activa_las_fotos(self):
        admin = Usuario.objects.create_user('adm', 'adm@x.pe', 'clave')
        UsuarioRol.objects.create(
            id_usuario=admin,
            id_rol=Rol.objects.create(nombre_rol='ADMINISTRADOR', estado=True),
            estado=True,
        )
        UsuarioProyecto.objects.create(id_usuario=admin, id_proyecto=self.proyecto)
        url = f'{URL_PROYECTOS}{self.proyecto.pk}/'
        self.client.force_authenticate(admin)
        respuesta = self.client.patch(url, {'fotos_mediciones': True}, format='json')
        self.assertIn('fotos_mediciones', respuesta.data)
        self.assertEqual(
            self.client.patch(
                url, {'nombre_proyecto': 'P1'}, format='json'
            ).status_code,
            200,
        )
        self.client.force_authenticate(
            Usuario.objects.create_superuser('raiz', 'r@x.pe', 'clave')
        )
        respuesta = self.client.patch(url, {'fotos_mediciones': True}, format='json')
        self.assertTrue(respuesta.data['fotos_mediciones'])
