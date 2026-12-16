from datetime import time, timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.project.models import Cliente, Proyecto
from apps.security.models import Menus, Modulo, Rol, RolMenus, Usuario, UsuarioRol

from .models import (
    AccionCorrectiva,
    Anormalidad,
    Etapa,
    FrecuenciaMonitoreo,
    HorarioMonitoreo,
    LimiteParametro,
    Monitoreo,
    Parametro,
    ParametroPuntoMuestreo,
    Planta,
    PuntoMuestreo,
    TipoParametro,
    TipoPlanta,
    UnidadMedida,
)

URL = '/api/monitoreo/monitoreos/'


class RegistroMonitoreoTests(APITestCase):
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
        self.assertEqual(respuesta.data, {'registrados': 1, 'fuera_de_rango': 1})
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
