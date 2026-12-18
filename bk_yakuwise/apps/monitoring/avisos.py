"""Avisos de anormalidades: dentro del sistema y por correo."""

import logging
from threading import Thread

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string

from apps.security.models import Usuario

from .models import Anormalidad, Notificacion
from .textos import decimal_a_texto, nombre_de, texto_limite

logger = logging.getLogger(__name__)

RUTA_ANORMALIDADES = '/api/monitoreo/anormalidades'

PASOS = [
    'Confirme la lectura con quien la registró. Si fue un error al digitar, '
    'corríjala en Monitoreos y la anormalidad se retira sola.',
    'Si el valor es real, atienda la causa en la planta.',
    'Registre en Yakuwise la acción correctiva y cierre la anormalidad '
    'cuando esté resuelta.',
]
PIE = (
    'Recibe este correo porque su rol atiende las anormalidades de monitoreo. '
    'Es un mensaje automático: no lo responda.'
)


def responsables(planta=None):
    """Usuarios activos con el menú Anormalidades en alguno de sus roles.

    Con planta, solo los que la ven: el superadmin, los administradores de su
    proyecto y quienes la tienen asignada.
    """
    usuarios = (
        Usuario.objects.filter(
            estado=True,
            usuariorol__estado=True,
            usuariorol__id_rol__estado=True,
            usuariorol__id_rol__rolmenus__id_menu__ruta=RUTA_ANORMALIDADES,
            usuariorol__id_rol__rolmenus__id_menu__estado=True,
        )
        .select_related('id_persona')
        .distinct()
    )
    if planta is not None:
        usuarios = usuarios.filter(
            Q(is_superuser=True)
            | Q(plantas_asignadas__id_planta=planta)
            | Q(proyectos_asignados__id_proyecto=planta.proyecto_id)
        )
    return usuarios


def avisar(anormalidades):
    """Avisa a los responsables. Devuelve a cuántas personas se avisó.

    Debe llamarse dentro de la transacción que crea las anormalidades: el aviso
    del sistema se guarda con ellas y el correo sale solo si todo se confirmó.
    """
    if not anormalidades:
        return 0
    anormalidades = list(
        Anormalidad.objects.filter(pk__in=[a.pk for a in anormalidades])
        .con_detalle()
        .order_by('pk')
    )
    # Cada quien recibe solo las de sus plantas
    por_planta = {}
    for anormalidad in anormalidades:
        planta = _planta(anormalidad)
        por_planta.setdefault(planta.pk, (planta, []))[1].append(anormalidad)
    usuarios = {}
    suyas = {}
    for planta, de_la_planta in por_planta.values():
        for usuario in responsables(planta):
            usuarios[usuario.pk] = usuario
            suyas.setdefault(usuario.pk, []).extend(de_la_planta)
    Notificacion.objects.bulk_create(
        Notificacion(id_usuario=usuarios[pk], id_anormalidad=anormalidad)
        for pk, lista in suyas.items()
        for anormalidad in lista
    )
    correos = {}
    for pk, lista in suyas.items():
        for correo in _construir_correos(
            sorted(lista, key=lambda a: a.pk), [usuarios[pk]]
        ):
            correos.setdefault(correo.to[0].lower(), correo)
    if correos:
        pendientes = list(correos.values())
        transaction.on_commit(lambda: _en_segundo_plano(pendientes))
    return len(usuarios)


def _planta(anormalidad):
    asignacion = anormalidad.id_monitoreo.id_parametro_punto_muestreo
    return asignacion.id_punto_muestreo.id_etapa.id_planta


def _medicion(anormalidad):
    monitoreo = anormalidad.id_monitoreo
    asignacion = monitoreo.id_parametro_punto_muestreo
    punto = asignacion.id_punto_muestreo
    horario = asignacion.id_horario
    unidad = asignacion.id_parametro.id_unidad_medida.abreviatura
    enlace = f'{settings.FRONTEND_URL.rstrip("/")}{RUTA_ANORMALIDADES}'
    return {
        'parametro': asignacion.id_parametro.nombre_parametro,
        'valor': f'{decimal_a_texto(monitoreo.valor_monitoreo)} {unidad}',
        'tipo': anormalidad.id_tipo_error.nombre_tipo_error,
        'limite': texto_limite(monitoreo.limite_inferior, monitoreo.limite_superior),
        'planta': punto.id_etapa.id_planta.nombre_planta,
        'etapa': punto.id_etapa.nombre_etapa,
        'punto': punto.nombre_punto_muestreo,
        'fecha': monitoreo.fecha_programada.strftime('%d/%m/%Y'),
        'horario': f'{horario.nombre_horario} {horario.hora:%H:%M}',
        'usuario': nombre_de(monitoreo.id_usuario),
        'observacion': monitoreo.observacion,
        'enlace': f'{enlace}?id={anormalidad.pk}',
    }


def _construir_correos(anormalidades, usuarios):
    """Un correo por persona, con todas las mediciones del mismo envío."""
    mediciones = [_medicion(a) for a in anormalidades]
    plantas = {m['planta'] for m in mediciones}
    lugar = plantas.pop() if len(plantas) == 1 else f'{len(plantas)} plantas'
    if len(mediciones) == 1:
        titulo = f'{mediciones[0]["parametro"]} fuera del límite en {lugar}'
        introduccion = 'Se registró una medición fuera del límite permitido.'
    else:
        titulo = f'{len(mediciones)} mediciones fuera del límite en {lugar}'
        introduccion = (
            f'Se registraron {len(mediciones)} mediciones fuera del límite permitido.'
        )
    contexto = {
        'titulo': titulo,
        'introduccion': introduccion,
        'mediciones': mediciones,
        'pasos': PASOS,
        'pie': PIE,
    }

    correos = {}
    for usuario in usuarios:
        destino = usuario.email_institucional.strip()
        if not destino or destino.lower() in correos:
            continue
        datos = {**contexto, 'nombre': usuario.get_short_name().title()}
        correo = EmailMultiAlternatives(
            # Un salto de línea en el asunto haría fallar el envío
            subject=' '.join(f'Alerta Yakuwise: {titulo}'.split()),
            body=render_to_string('monitoring/aviso_anormalidad.txt', datos),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[destino],
        )
        correo.attach_alternative(
            render_to_string('monitoring/aviso_anormalidad.html', datos), 'text/html'
        )
        correos[destino.lower()] = correo
    return list(correos.values())


def _en_segundo_plano(correos):
    """El operador no espera al servidor de correo para terminar de guardar."""
    Thread(target=enviar_correos, args=(correos,), daemon=True).start()


def enviar_correos(correos):
    """Si uno falla, los demás salen igual y el aviso del sistema ya está guardado."""
    for correo in correos:
        try:
            correo.send()
        except Exception:
            logger.exception('No se pudo enviar el aviso de anormalidad por correo.')
