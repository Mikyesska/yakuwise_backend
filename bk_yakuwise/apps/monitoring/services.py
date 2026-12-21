"""Reglas del registro de monitoreo en campo."""

from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Max, OuterRef, Q, Subquery
from django.utils import timezone

from apps.security.models import UsuarioRol

from .avisos import avisar
from .fotos import datos_foto
from .models import (
    AccionCorrectiva,
    Anormalidad,
    CorreccionMonitoreo,
    LimiteParametro,
    Monitoreo,
    Notificacion,
    ParametroPuntoMuestreo,
    TipoError,
)
from .textos import decimal_a_texto, nombre_de

# Días hacia atrás en que aún se puede registrar una medición atrasada
DIAS_REGISTRO_ATRASADO = 7
ROLES_CORRECCION = ['ADMINISTRADOR', 'SUPERVISOR']


def error_valor_imposible(parametro, valor):
    """Mensaje si el valor no es físicamente posible; None si lo es."""
    minimo, maximo = parametro.valor_minimo, parametro.valor_maximo
    bajo = minimo is not None and valor < minimo
    alto = maximo is not None and valor > maximo
    if not bajo and not alto:
        return None
    if minimo is not None and maximo is not None:
        rango = f'entre {decimal_a_texto(minimo)} y {decimal_a_texto(maximo)}'
    elif minimo is not None:
        rango = f'mayor o igual a {decimal_a_texto(minimo)}'
    else:
        rango = f'menor o igual a {decimal_a_texto(maximo)}'
    return f'Valor imposible para {parametro.nombre_parametro}: debe ser {rango}.'


def error_fecha(fecha):
    hoy = timezone.localdate()
    if fecha > hoy:
        return 'No se puede registrar en una fecha futura.'
    if fecha < hoy - timedelta(days=DIAS_REGISTRO_ATRASADO):
        return f'Solo se puede registrar hasta {DIAS_REGISTRO_ATRASADO} días atrás.'
    return None


def puede_corregir_todo(usuario):
    return (
        usuario.is_superuser
        or UsuarioRol.objects.filter(
            id_usuario=usuario,
            estado=True,
            id_rol__estado=True,
            id_rol__nombre_rol__in=ROLES_CORRECCION,
        ).exists()
    )


def puede_corregir(monitoreo, usuario, corrige_todo):
    """Supervisión corrige siempre; el operador, lo suyo y el mismo día."""
    return corrige_todo or (
        monitoreo.id_usuario_id == usuario.pk
        and timezone.localdate(monitoreo.fecha_monitoreo) == timezone.localdate()
    )


def puede_editar_actividad(actividad, usuario, corrige_todo):
    """Igual que las mediciones: supervisión siempre; el autor, el mismo día."""
    return corrige_todo or (
        actividad.id_usuario_id == usuario.pk
        and timezone.localdate(actividad.fecha_registro) == timezone.localdate()
    )


def asignaciones_vigentes():
    """Parámetros por punto cuya configuración está activa en toda la cadena."""
    return ParametroPuntoMuestreo.objects.filter(
        id_parametro__estado=True,
        id_frecuencia__estado=True,
        id_horario__estado=True,
        id_punto_muestreo__estado=True,
        id_punto_muestreo__id_etapa__estado=True,
        id_punto_muestreo__id_etapa__id_planta__estado=True,
    )


def limites_de(asignaciones):
    """{(id_parametro, id_punto): LimiteParametro activo}"""
    puntos = {a.id_punto_muestreo_id for a in asignaciones}
    return {
        (limite.id_parametro_id, limite.id_punto_muestreo_id): limite
        for limite in LimiteParametro.objects.filter(
            id_punto_muestreo__in=puntos, estado=True
        ).select_related('id_norma')
    }


def sincronizar_anormalidad(monitoreo):
    """Crea la anormalidad de un valor fuera de límite o la retira si se corrigió.

    Devuelve la anormalidad solo si es nueva, para avisar una única vez.
    """
    existentes = Anormalidad.objects.filter(id_monitoreo=monitoreo)
    if not monitoreo.fuera_de_rango:
        # Si ya tiene acciones correctivas se conserva como parte del seguimiento
        existentes.filter(accioncorrectiva__isnull=True).delete()
        return None
    superior = monitoreo.limite_superior
    nombre = (
        'Valor sobre el límite superior'
        if superior is not None and monitoreo.valor_monitoreo > superior
        else 'Valor bajo el límite inferior'
    )
    tipo = TipoError.objects.filter(nombre_tipo_error=nombre).first()
    if tipo is None:
        tipo = TipoError.objects.create(nombre_tipo_error=nombre)
    if existentes.exists():
        # La corrección pudo pasar de un extremo del límite al otro
        existentes.update(id_tipo_error=tipo)
        return None
    return Anormalidad.objects.create(
        id_monitoreo=monitoreo,
        id_tipo_error=tipo,
        fecha_anormalidad=monitoreo.fecha_monitoreo,
    )


def _ultima_medicion_antes_de(fecha):
    """Valor previo del mismo parámetro en el mismo punto: referencia del operador."""
    return Subquery(
        Monitoreo.objects.filter(
            id_parametro_punto_muestreo__id_parametro=OuterRef('id_parametro'),
            id_parametro_punto_muestreo__id_punto_muestreo=OuterRef(
                'id_punto_muestreo'
            ),
        )
        .filter(
            Q(fecha_programada__lt=fecha)
            | Q(
                fecha_programada=fecha,
                id_parametro_punto_muestreo__id_horario__hora__lt=OuterRef(
                    'id_horario__hora'
                ),
            )
        )
        .order_by('-fecha_programada', '-id_parametro_punto_muestreo__id_horario__hora')
        .values('valor_monitoreo')[:1]
    )


def _fila_parametro(
    asignacion, limite, registro, fecha, usuario, corrige_todo, request=None
):
    parametro = asignacion.id_parametro
    frecuencia = asignacion.id_frecuencia
    fila = {
        'id_parametro_punto_muestreo': asignacion.pk,
        'nombre_parametro': parametro.nombre_parametro,
        'abreviatura': parametro.abreviatura,
        'unidad': parametro.id_unidad_medida.abreviatura,
        'nombre_frecuencia': frecuencia.nombre_frecuencia,
        'programado': fecha.isoweekday() in (frecuencia.dias_semana or []),
        'valor_minimo': decimal_a_texto(parametro.valor_minimo),
        'valor_maximo': decimal_a_texto(parametro.valor_maximo),
        'valor_anterior': decimal_a_texto(asignacion.valor_anterior),
        'limite': None,
        'registro': None,
    }
    if registro:
        # Se muestran los límites con los que se evaluó, no los actuales
        fila['registro'] = {
            'id_monitoreo': registro.pk,
            'valor': decimal_a_texto(registro.valor_monitoreo),
            'fuera_de_rango': registro.fuera_de_rango,
            'limite_inferior': decimal_a_texto(registro.limite_inferior),
            'limite_superior': decimal_a_texto(registro.limite_superior),
            'observacion': registro.observacion,
            'usuario': nombre_de(registro.id_usuario),
            'fecha_monitoreo': registro.fecha_monitoreo.isoformat(),
            'corregido': bool(registro.correcciones.all()),
            'puede_corregir': puede_corregir(registro, usuario, corrige_todo),
            'foto': datos_foto(request, registro.foto, registro.foto_miniatura),
        }
    if limite:
        fila['limite'] = {
            'limite_inferior': decimal_a_texto(limite.limite_inferior),
            'limite_superior': decimal_a_texto(limite.limite_superior),
            'fuente': limite.fuente,
            'fuente_display': limite.fuente_display,
        }
    return fila


def construir_jornada(planta, fecha, usuario, request=None):
    """Hoja de registro del día: horarios → puntos → parámetros con su medición."""
    registros = {
        m.id_parametro_punto_muestreo_id: m
        for m in Monitoreo.objects.filter(
            fecha_programada=fecha,
            id_parametro_punto_muestreo__id_punto_muestreo__id_etapa__id_planta=planta,
        )
        .select_related('id_usuario__id_persona')
        .prefetch_related('correcciones')
    }
    # Lo ya medido se muestra aunque luego se haya desactivado su configuración
    asignaciones = list(
        ParametroPuntoMuestreo.objects.filter(
            Q(pk__in=asignaciones_vigentes().values('pk')) | Q(pk__in=list(registros)),
            id_punto_muestreo__id_etapa__id_planta=planta,
        )
        .select_related(
            'id_parametro__id_unidad_medida',
            'id_frecuencia',
            'id_horario',
            'id_punto_muestreo__id_etapa',
        )
        .annotate(valor_anterior=_ultima_medicion_antes_de(fecha))
        .order_by(
            'id_horario__hora',
            'id_horario_id',
            'id_punto_muestreo__id_etapa__orden',
            'id_punto_muestreo__id_etapa_id',
            'id_punto_muestreo__orden',
            'id_punto_muestreo_id',
            'id_parametro__nombre_parametro',
        )
    )
    limites = limites_de(asignaciones)
    corrige_todo = puede_corregir_todo(usuario)

    horarios = {}
    for asignacion in asignaciones:
        horario = asignacion.id_horario
        punto = asignacion.id_punto_muestreo
        grupo = horarios.setdefault(
            horario.pk,
            {
                'id_horario': horario.pk,
                'nombre_horario': horario.nombre_horario,
                'hora': horario.hora.strftime('%H:%M'),
                'puntos': {},
            },
        )
        grupo['puntos'].setdefault(
            punto.pk,
            {
                'id_punto_muestreo': punto.pk,
                'nombre_punto_muestreo': punto.nombre_punto_muestreo,
                'nombre_etapa': punto.id_etapa.nombre_etapa,
                'parametros': [],
            },
        )['parametros'].append(
            _fila_parametro(
                asignacion,
                limites.get((asignacion.id_parametro_id, punto.pk)),
                registros.get(asignacion.pk),
                fecha,
                usuario,
                corrige_todo,
                request,
            )
        )

    return {
        'id_planta': planta.pk,
        'nombre_planta': planta.nombre_planta,
        'fecha': fecha.isoformat(),
        'hoy': timezone.localdate().isoformat(),
        'se_puede_registrar': error_fecha(fecha) is None,
        'dias_registro_atrasado': DIAS_REGISTRO_ATRASADO,
        'fotos_mediciones': planta.proyecto.fotos_mediciones,
        'horarios': [
            {**grupo, 'puntos': list(grupo['puntos'].values())}
            for grupo in horarios.values()
        ],
    }


def _error_ya_registrado(previo, valor, usuario):
    """None si es un reenvío idéntico del mismo usuario."""
    if previo.id_usuario_id == usuario.pk and previo.valor_monitoreo == valor:
        return None
    autor = nombre_de(previo.id_usuario) or 'otro usuario'
    return (
        f'Ya fue registrado por {autor} con valor '
        f'{decimal_a_texto(previo.valor_monitoreo)}.'
    )


def registrar_mediciones(fecha, registros, usuario):
    """Guarda todas las mediciones o ninguna.

    Devuelve (creados, errores, avisados): errores = {id_asignacion: [mensaje]} y
    avisados = personas a las que se avisó de los valores fuera de límite.
    Reenviar lo mismo es inofensivo: si la respuesta se perdió por mala señal,
    el operador puede volver a guardar sin duplicar ni recibir un error.
    """
    ids = [r['id_parametro_punto_muestreo'] for r in registros]
    errores = {}
    nuevos = []
    with transaction.atomic():
        # El bloqueo ordena los envíos simultáneos sobre las mismas asignaciones
        asignaciones = {
            a.pk: a
            for a in asignaciones_vigentes()
            .filter(pk__in=ids)
            .select_related('id_parametro')
            .order_by('pk')
            .select_for_update(of=('self',))
        }
        previos = {
            m.id_parametro_punto_muestreo_id: m
            for m in Monitoreo.objects.filter(
                id_parametro_punto_muestreo__in=ids, fecha_programada=fecha
            ).select_related('id_usuario__id_persona')
        }
        limites = limites_de(asignaciones.values())

        for registro in registros:
            pk, valor = registro['id_parametro_punto_muestreo'], registro['valor']
            asignacion = asignaciones.get(pk)
            if pk in previos:
                error = _error_ya_registrado(previos[pk], valor, usuario)
                if error:
                    errores[pk] = [error]
                continue
            if asignacion is None:
                errores[pk] = ['Este parámetro ya no está activo en el punto.']
                continue
            error = error_valor_imposible(asignacion.id_parametro, valor)
            if error:
                errores[pk] = [error]
                continue

            limite = limites.get(
                (asignacion.id_parametro_id, asignacion.id_punto_muestreo_id)
            )
            monitoreo = Monitoreo(
                id_parametro_punto_muestreo=asignacion,
                fecha_programada=fecha,
                valor_monitoreo=valor,
                observacion=registro['observacion'],
                limite_inferior=limite.limite_inferior if limite else None,
                limite_superior=limite.limite_superior if limite else None,
                id_usuario=usuario,
            )
            monitoreo.evaluar_rango()
            nuevos.append(monitoreo)

        if errores:
            return [], errores, 0
        anormalidades = []
        for monitoreo in nuevos:
            monitoreo.save()
            anormalidad = sincronizar_anormalidad(monitoreo)
            if anormalidad:
                anormalidades.append(anormalidad)
        avisados = avisar(anormalidades)
    return nuevos, {}, avisados


def corregir_medicion(monitoreo, valor, motivo, usuario):
    """Cambia el valor dejando rastro del anterior, el motivo y el autor."""
    with transaction.atomic():
        monitoreo = Monitoreo.objects.select_for_update().get(pk=monitoreo.pk)
        CorreccionMonitoreo.objects.create(
            id_monitoreo=monitoreo,
            valor_anterior=monitoreo.valor_monitoreo,
            valor_nuevo=valor,
            motivo=motivo,
            id_usuario=usuario,
        )
        monitoreo.valor_monitoreo = valor
        monitoreo.evaluar_rango()
        monitoreo.save(update_fields=['valor_monitoreo', 'fuera_de_rango'])
        anormalidad = sincronizar_anormalidad(monitoreo)
        if anormalidad:
            avisar([anormalidad])


def registrar_accion(anormalidad, descripcion, fecha, cerrar, usuario):
    """Agrega una acción correctiva; con cerrar=True la da por resuelta.

    Devuelve False si la anormalidad ya estaba cerrada.
    """
    with transaction.atomic():
        anormalidad = Anormalidad.objects.select_for_update().get(pk=anormalidad.pk)
        if anormalidad.estado == Anormalidad.Estado.CERRADA:
            return False
        AccionCorrectiva.objects.create(
            id_anormalidad=anormalidad,
            descripcion=descripcion,
            fecha_accion_correctiva=fecha,
            id_usuario=usuario,
        )
        anormalidad.estado = (
            Anormalidad.Estado.CERRADA if cerrar else Anormalidad.Estado.EN_ATENCION
        )
        anormalidad.fecha_cierre = timezone.now() if cerrar else None
        anormalidad.save()
        if cerrar:
            # Ya no hay nada que atender: el aviso deja de estar pendiente para todos
            Notificacion.objects.filter(id_anormalidad=anormalidad).update(leida=True)
    return True


def reabrir_anormalidad(anormalidad, motivo, usuario):
    """Vuelve a atención dejando el motivo en el seguimiento."""
    with transaction.atomic():
        anormalidad = Anormalidad.objects.select_for_update().get(pk=anormalidad.pk)
        if anormalidad.estado != Anormalidad.Estado.CERRADA:
            return False
        AccionCorrectiva.objects.create(
            id_anormalidad=anormalidad,
            descripcion=f'Reabierta: {motivo}',
            fecha_accion_correctiva=timezone.now(),
            id_usuario=usuario,
        )
        anormalidad.estado = Anormalidad.Estado.EN_ATENCION
        anormalidad.fecha_cierre = None
        anormalidad.save()
    return True


# Rango máximo de un gráfico de tendencia: más días no se leen en pantalla
DIAS_TENDENCIA_MAXIMO = 366


def _promedio(valores):
    """Con los decimales de los datos (al menos uno): 121.26, no 121.2589."""
    decimales = max(-min(v.normalize().as_tuple().exponent for v in valores), 1)
    return round(sum(valores) / len(valores), min(decimales, 4)).normalize()


def _resumen_serie(mediciones):
    if not mediciones:
        return None
    valores = [m.valor_monitoreo for m in mediciones]
    ultima = mediciones[-1]
    return {
        'cantidad': len(valores),
        'fuera_de_rango': sum(m.fuera_de_rango for m in mediciones),
        'minimo': decimal_a_texto(min(valores)),
        'maximo': decimal_a_texto(max(valores)),
        'promedio': decimal_a_texto(_promedio(valores)),
        'ultimo': decimal_a_texto(ultima.valor_monitoreo),
        'ultimo_fuera_de_rango': ultima.fuera_de_rango,
    }


def _horario(medicion):
    return medicion.id_parametro_punto_muestreo.id_horario


def _medicion_de_serie(medicion):
    return {
        'id_monitoreo': medicion.pk,
        'fecha': medicion.fecha_programada.isoformat(),
        'hora': _horario(medicion).hora.strftime('%H:%M'),
        'nombre_horario': _horario(medicion).nombre_horario,
        'valor': decimal_a_texto(medicion.valor_monitoreo),
        'limite_inferior': decimal_a_texto(medicion.limite_inferior),
        'limite_superior': decimal_a_texto(medicion.limite_superior),
        'fuera_de_rango': medicion.fuera_de_rango,
    }


def construir_tendencias(planta, desde, hasta):
    """Series de cada parámetro por punto de muestreo entre dos fechas.

    Cada medición conserva los límites con que se evaluó: si el límite cambió en
    el periodo, el gráfico lo muestra tal como estaba en cada fecha.
    """
    mediciones = list(
        Monitoreo.objects.filter(
            fecha_programada__range=(desde, hasta),
            id_parametro_punto_muestreo__id_punto_muestreo__id_etapa__id_planta=planta,
        )
        .select_related('id_parametro_punto_muestreo__id_horario')
        .order_by('fecha_programada', 'id_parametro_punto_muestreo__id_horario__hora')
    )
    # Lo medido se muestra aunque luego se haya desactivado su configuración
    asignaciones = list(
        ParametroPuntoMuestreo.objects.filter(
            Q(pk__in=asignaciones_vigentes().values('pk'))
            | Q(pk__in={m.id_parametro_punto_muestreo_id for m in mediciones}),
            id_punto_muestreo__id_etapa__id_planta=planta,
        )
        .select_related('id_parametro__id_unidad_medida', 'id_punto_muestreo__id_etapa')
        .order_by(
            'id_punto_muestreo__id_etapa__orden',
            'id_punto_muestreo__id_etapa_id',
            'id_punto_muestreo__orden',
            'id_punto_muestreo_id',
            'id_parametro__nombre_parametro',
        )
    )
    limites = limites_de(asignaciones)
    series_por_asignacion = {}
    for medicion in mediciones:
        series_por_asignacion.setdefault(
            medicion.id_parametro_punto_muestreo_id, []
        ).append(medicion)

    puntos = {}
    for asignacion in asignaciones:
        punto = asignacion.id_punto_muestreo
        parametro = asignacion.id_parametro
        grupo = puntos.setdefault(
            punto.pk,
            {
                'id_punto_muestreo': punto.pk,
                'nombre_punto_muestreo': punto.nombre_punto_muestreo,
                'nombre_etapa': punto.id_etapa.nombre_etapa,
                'parametros': {},
            },
        )
        # Un parámetro se mide en varios horarios: todos van en la misma serie
        serie = grupo['parametros'].setdefault(
            parametro.pk,
            {
                'id_parametro': parametro.pk,
                'nombre_parametro': parametro.nombre_parametro,
                'unidad': parametro.id_unidad_medida.abreviatura,
                'limite': None,
                'mediciones': [],
            },
        )
        limite = limites.get((parametro.pk, punto.pk))
        if limite:
            serie['limite'] = {
                'limite_inferior': decimal_a_texto(limite.limite_inferior),
                'limite_superior': decimal_a_texto(limite.limite_superior),
                'fuente_display': limite.fuente_display,
            }
        serie['mediciones'].extend(series_por_asignacion.get(asignacion.pk, []))

    resultado = []
    for grupo in puntos.values():
        parametros = []
        for serie in grupo['parametros'].values():
            ordenadas = sorted(
                serie['mediciones'],
                key=lambda m: (m.fecha_programada, _horario(m).hora),
            )
            parametros.append(
                {
                    **serie,
                    'resumen': _resumen_serie(ordenadas),
                    'mediciones': [_medicion_de_serie(m) for m in ordenadas],
                }
            )
        resultado.append({**grupo, 'parametros': parametros})

    return {
        'id_planta': planta.pk,
        'nombre_planta': planta.nombre_planta,
        'desde': desde.isoformat(),
        'hasta': hasta.isoformat(),
        'puntos': resultado,
    }


# Parámetros con más mediciones fuera de límite que se listan por proyecto
PARAMETROS_CRITICOS = 5


def _porcentaje_cumplimiento(evaluadas, fuera):
    """% de mediciones con límite que quedaron dentro; None si no hay ninguna."""
    if not evaluadas:
        return None
    return round((evaluadas - fuera) * 100 / evaluadas, 1)


def _indicadores(conteo):
    evaluadas = conteo.get('evaluadas', 0)
    fuera = conteo.get('fuera', 0)
    return {
        'mediciones': conteo.get('mediciones', 0),
        'evaluadas': evaluadas,
        'fuera_de_limite': fuera,
        'cumplimiento': _porcentaje_cumplimiento(evaluadas, fuera),
        'anormalidades_abiertas': conteo.get('abiertas', 0),
    }


def _sumar(destino, origen):
    for clave in ('mediciones', 'evaluadas', 'fuera', 'abiertas'):
        destino[clave] = destino.get(clave, 0) + origen.get(clave, 0)


def construir_cumplimiento(plantas, desde, hasta):
    """Cumplimiento de límites permisibles por proyecto y planta en un periodo.

    Una medición cuenta como evaluada si tenía límite al registrarse; cumple si
    quedó dentro. Las anormalidades abiertas son las de hoy, sin importar la
    fecha en que se generaron, porque es lo que queda por atender.
    """
    plantas = list(
        plantas.filter(estado=True)
        .select_related('tipo_planta', 'proyecto__id_cliente')
        .order_by('proyecto__nombre_proyecto', 'nombre_planta')
    )
    ruta_planta = 'id_parametro_punto_muestreo__id_punto_muestreo__id_etapa__id_planta'
    con_limite = Q(limite_inferior__isnull=False) | Q(limite_superior__isnull=False)
    mediciones = Monitoreo.objects.filter(
        fecha_programada__range=(desde, hasta), **{f'{ruta_planta}__in': plantas}
    )

    conteos = {}
    for fila in mediciones.values(ruta_planta).annotate(
        mediciones=Count('pk'),
        evaluadas=Count('pk', filter=con_limite),
        fuera=Count('pk', filter=Q(fuera_de_rango=True)),
        ultima=Max('fecha_programada'),
    ):
        conteos[fila[ruta_planta]] = fila
    for fila in (
        Anormalidad.objects.exclude(estado=Anormalidad.Estado.CERRADA)
        .filter(**{f'id_monitoreo__{ruta_planta}__in': plantas})
        .values(f'id_monitoreo__{ruta_planta}')
        .annotate(abiertas=Count('pk'))
    ):
        conteos.setdefault(fila[f'id_monitoreo__{ruta_planta}'], {})['abiertas'] = fila[
            'abiertas'
        ]

    criticos = {}
    for fila in (
        mediciones.filter(fuera_de_rango=True)
        .values(
            'id_parametro_punto_muestreo__id_parametro',
            'id_parametro_punto_muestreo__id_parametro__nombre_parametro',
            f'{ruta_planta}__proyecto',
        )
        .annotate(fuera=Count('pk'))
        .order_by('-fuera', 'id_parametro_punto_muestreo__id_parametro__nombre_parametro')
    ):
        lista = criticos.setdefault(fila[f'{ruta_planta}__proyecto'], [])
        if len(lista) < PARAMETROS_CRITICOS:
            lista.append(
                {
                    'id_parametro': fila['id_parametro_punto_muestreo__id_parametro'],
                    'nombre_parametro': fila[
                        'id_parametro_punto_muestreo__id_parametro__nombre_parametro'
                    ],
                    'fuera_de_limite': fila['fuera'],
                }
            )

    proyectos = {}
    total = {}
    for planta in plantas:
        conteo = conteos.get(planta.pk, {})
        proyecto = planta.proyecto
        grupo = proyectos.setdefault(
            proyecto.pk,
            {
                'id_proyecto': proyecto.pk,
                'nombre_proyecto': proyecto.nombre_proyecto,
                'nombre_cliente': proyecto.id_cliente.nombre_cliente,
                'conteo': {},
                'plantas': [],
                'parametros_criticos': criticos.get(proyecto.pk, []),
            },
        )
        _sumar(grupo['conteo'], conteo)
        _sumar(total, conteo)
        ultima = conteo.get('ultima')
        grupo['plantas'].append(
            {
                'id_planta': planta.pk,
                'nombre_planta': planta.nombre_planta,
                'nombre_tipo_planta': planta.tipo_planta.nombre_tipo_planta,
                'ultima_medicion': ultima.isoformat() if ultima else None,
                **_indicadores(conteo),
            }
        )

    return {
        'desde': desde.isoformat(),
        'hasta': hasta.isoformat(),
        'resumen': {
            'proyectos': len(proyectos),
            'plantas': len(plantas),
            **_indicadores(total),
        },
        'proyectos': [
            {**{k: v for k, v in g.items() if k != 'conteo'}, **_indicadores(g['conteo'])}
            for g in proyectos.values()
        ],
    }


# Cuántas anormalidades del periodo se listan con su detalle (las más recientes)
ANORMALIDADES_LISTADAS = 100


def _horas(inicio, fin):
    return (fin - inicio).total_seconds() / 3600


def _promedio(valores):
    return round(sum(valores) / len(valores), 1) if valores else None


def _indicadores_gestion(conteo):
    detectadas = conteo.get('detectadas', 0)
    cerradas = conteo.get('cerradas', 0)
    return {
        'detectadas': detectadas,
        'pendientes': conteo.get('pendientes', 0),
        'en_atencion': conteo.get('en_atencion', 0),
        'cerradas': cerradas,
        'porcentaje_cerradas': round(cerradas * 100 / detectadas, 1) if detectadas else None,
        'sin_acciones': conteo.get('sin_acciones', 0),
        'horas_primera_accion': _promedio(conteo.get('respuestas', [])),
        'horas_cierre': _promedio(conteo.get('cierres', [])),
    }


def construir_gestion_anormalidades(plantas, desde, hasta):
    """Cómo se gestionaron las anormalidades detectadas en el periodo (vista de Gerencia).

    Cuenta por estado actual, cuántas siguen sin ninguna acción, y los tiempos
    promedio hasta la primera acción y hasta el cierre. Devuelve los indicadores
    totales y por planta, y las anormalidades más recientes para listarlas.
    """
    ruta_planta = (
        'id_monitoreo__id_parametro_punto_muestreo__id_punto_muestreo__id_etapa__id_planta'
    )
    anormalidades = list(
        Anormalidad.objects.con_detalle()
        .filter(
            fecha_anormalidad__date__range=(desde, hasta),
            **{f'{ruta_planta}__in': plantas.filter(estado=True)},
        )
        .prefetch_related('accioncorrectiva_set__id_usuario__id_persona')
        .order_by('-fecha_anormalidad')
    )

    total = {}
    por_planta = {}
    estados = {
        Anormalidad.Estado.PENDIENTE: 'pendientes',
        Anormalidad.Estado.EN_ATENCION: 'en_atencion',
        Anormalidad.Estado.CERRADA: 'cerradas',
    }
    for anormalidad in anormalidades:
        planta = anormalidad.id_monitoreo.id_parametro_punto_muestreo.id_punto_muestreo.id_etapa.id_planta
        grupo = por_planta.setdefault(planta.pk, {'planta': planta})
        acciones = anormalidad.accioncorrectiva_set.all()
        for conteo in (total, grupo):
            conteo['detectadas'] = conteo.get('detectadas', 0) + 1
            clave = estados[anormalidad.estado]
            conteo[clave] = conteo.get(clave, 0) + 1
            if acciones:
                primera = min(a.fecha_accion_correctiva for a in acciones)
                conteo.setdefault('respuestas', []).append(
                    max(0, _horas(anormalidad.fecha_anormalidad, primera))
                )
            else:
                conteo['sin_acciones'] = conteo.get('sin_acciones', 0) + 1
            if anormalidad.estado == Anormalidad.Estado.CERRADA and anormalidad.fecha_cierre:
                conteo.setdefault('cierres', []).append(
                    max(0, _horas(anormalidad.fecha_anormalidad, anormalidad.fecha_cierre))
                )

    plantas_gestion = sorted(
        (
            {
                'id_planta': g['planta'].pk,
                'nombre_planta': g['planta'].nombre_planta,
                'nombre_proyecto': g['planta'].proyecto.nombre_proyecto,
                **_indicadores_gestion(g),
            }
            for g in por_planta.values()
        ),
        key=lambda p: (p['nombre_proyecto'], p['nombre_planta']),
    )
    return {
        'resumen': _indicadores_gestion(total),
        'plantas': plantas_gestion,
        'total_listadas': min(len(anormalidades), ANORMALIDADES_LISTADAS),
    }, anormalidades[:ANORMALIDADES_LISTADAS]
