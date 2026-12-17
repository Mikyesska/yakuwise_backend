"""Exportación de los gráficos de tendencia a Excel.

Arma el libro con los datos de construir_tendencias: una hoja de resumen y una
hoja por parámetro con su tabla y un gráfico nativo de Excel (editable).
"""

import math
import re
from datetime import date, datetime, time
from decimal import Decimal
from io import BytesIO

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.chart.marker import DataPoint, Marker
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import to_excel
from openpyxl.worksheet.hyperlink import Hyperlink

# Mismos colores que el gráfico en pantalla
AZUL = '257DE0'
ROJO = 'DC3C3D'
GRIS_LIMITE = '666666'
GRIS_EJE = 'C2C2C2'
GRIS_GRILLA = 'E7E7E7'
BLANCO = 'FFFFFF'

# 1 px en las unidades de Excel (EMU)
PX = 9525

FILA_ENCABEZADO = 7
FORMATO_FECHA = 'dd/mm/yyyy'
FORMATO_FECHA_HORA = 'dd/mm/yyyy hh:mm'

TITULO = Font(bold=True, size=14)
NEGRITA = Font(bold=True)
SUAVE = Font(color='595959')
TEXTO_FUERA = Font(color='B42318', bold=True)
RELLENO_ENCABEZADO = PatternFill('solid', fgColor='EEF4FB')
RELLENO_FUERA = PatternFill('solid', fgColor='FDECEC')
BORDE_ENCABEZADO = Border(bottom=Side(style='thin', color='9FB7D4'))
ENLACE = Font(color='1F5FAD', underline='single')


def texto_rango(inferior, superior):
    """'6.5 – 8.5', '≤ 8.5', '≥ 6.5' o '' (igual que en pantalla)."""
    if inferior is not None and superior is not None:
        return f'{inferior} – {superior}'
    if superior is not None:
        return f'≤ {superior}'
    if inferior is not None:
        return f'≥ {inferior}'
    return ''


def _numero(texto):
    return None if texto is None else Decimal(texto)


def _fecha(texto):
    return date.fromisoformat(texto)


def _momento(medicion):
    hora = time.fromisoformat(medicion['hora'])
    return datetime.combine(_fecha(medicion['fecha']), hora)


def _formato_numero(textos):
    """Tantos decimales como el dato que más tiene: 7.25 y 7.3 → '0.00'."""
    decimales = max(
        (len(t.split('.')[1]) for t in textos if t is not None and '.' in t),
        default=0,
    )
    return '0' if decimales == 0 else '0.' + '0' * decimales


def _nombre_hoja(nombre, usados):
    """Excel admite 31 caracteres y no admite []:*?/\\ en el nombre de una hoja."""
    base = re.sub(r'[\[\]:*?/\\]', '-', nombre).strip("' ") or 'Parámetro'
    candidato = base[:31]
    numero = 2
    while candidato.lower() in usados:
        sufijo = f' ({numero})'
        candidato = base[: 31 - len(sufijo)] + sufijo
        numero += 1
    usados.add(candidato.lower())
    return candidato


def _anchos(hoja, anchos):
    for columna, ancho in enumerate(anchos, start=1):
        hoja.column_dimensions[get_column_letter(columna)].width = ancho


def _para_imprimir(hoja, fila_titulos):
    """Horizontal, todo el ancho en una página y los títulos en cada página."""
    hoja.page_setup.orientation = 'landscape'
    hoja.page_setup.paperSize = hoja.PAPERSIZE_A4
    hoja.page_setup.fitToWidth = 1
    hoja.page_setup.fitToHeight = 0
    hoja.sheet_properties.pageSetUpPr.fitToPage = True
    hoja.print_title_rows = f'{fila_titulos}:{fila_titulos}'


def _encabezado_tabla(hoja, fila, titulos):
    for columna, titulo in enumerate(titulos, start=1):
        celda = hoja.cell(row=fila, column=columna, value=titulo)
        celda.font = NEGRITA
        celda.fill = RELLENO_ENCABEZADO
        celda.border = BORDE_ENCABEZADO
        celda.alignment = Alignment(vertical='center', wrap_text=True)


def _periodo(datos):
    desde = _fecha(datos['desde']).strftime('%d/%m/%Y')
    hasta = _fecha(datos['hasta']).strftime('%d/%m/%Y')
    return f'Del {desde} al {hasta}'


def _linea(color, ancho_px, punteada=False):
    linea = LineProperties(solidFill=color, w=round(ancho_px * PX))
    if punteada:
        linea.prstDash = 'dash'
    return linea


def _escala(mediciones):
    """Mínimo y máximo del eje: los datos y límites con aire, en números redondos.

    Excel empezaría en 0 y aplastaría la variación (pH 7 a 8 sería una raya).
    """
    numeros = [
        Decimal(m[clave])
        for m in mediciones
        for clave in ('valor', 'limite_inferior', 'limite_superior')
        if m[clave] is not None
    ]
    bajo, alto = min(numeros), max(numeros)
    rango = float(alto - bajo) or abs(float(alto)) or 1
    paso = 10 ** math.floor(math.log10(rango))
    if rango / paso < 3:
        paso /= 2
    minimo = math.floor((float(bajo) - rango * 0.1) / paso) * paso
    maximo = math.ceil((float(alto) + rango * 0.1) / paso) * paso
    if bajo >= 0:
        minimo = max(minimo, 0)
    return round(minimo, 10), round(maximo, 10)


def _serie_limite(hoja, columna, primera, ultima, titulo):
    serie = Series(
        Reference(hoja, min_col=columna, min_row=primera, max_row=ultima),
        Reference(hoja, min_col=1, min_row=primera, max_row=ultima),
        title=titulo,
    )
    serie.marker = Marker(symbol='none')
    serie.graphicalProperties = GraphicalProperties(ln=_linea(GRIS_LIMITE, 1.5, True))
    serie.smooth = False
    return serie


def _grafico(hoja, serie_datos, primera, ultima, datos):
    mediciones = serie_datos['mediciones']
    grafico = ScatterChart()
    grafico.title = None
    grafico.style = 2
    grafico.height = 9
    grafico.width = 20
    grafico.legend.position = 'b'
    # Se grafica aunque alguien oculte filas al filtrar la tabla
    grafico.visible_cells_only = False

    valores = Series(
        Reference(hoja, min_col=3, min_row=primera, max_row=ultima),
        Reference(hoja, min_col=1, min_row=primera, max_row=ultima),
        title='Medición',
    )
    valores.smooth = False
    valores.graphicalProperties = GraphicalProperties(ln=_linea(AZUL, 2))
    # Muchos puntos: solo se marcan los que quedaron fuera de límite
    todos = len(mediciones) <= 60
    valores.marker = Marker(symbol='circle' if todos else 'none', size=5)
    valores.marker.graphicalProperties = GraphicalProperties(
        solidFill=AZUL, ln=_linea(BLANCO, 1)
    )
    for indice, medicion in enumerate(mediciones):
        if medicion['fuera_de_rango']:
            marca = Marker(symbol='circle', size=7)
            marca.graphicalProperties = GraphicalProperties(
                solidFill=ROJO, ln=_linea(BLANCO, 1)
            )
            # El tramo hacia el punto conserva la línea de la serie
            linea = GraphicalProperties(ln=_linea(AZUL, 2))
            valores.dPt.append(DataPoint(idx=indice, marker=marca, spPr=linea))
    grafico.series.append(valores)

    if any(m['limite_superior'] is not None for m in mediciones):
        grafico.series.append(_serie_limite(hoja, 5, primera, ultima, 'Límite máx.'))
    if any(m['limite_inferior'] is not None for m in mediciones):
        grafico.series.append(_serie_limite(hoja, 4, primera, ultima, 'Límite mín.'))

    eje_x = grafico.x_axis
    eje_x.number_format = 'dd/mm'
    eje_x.majorTickMark = 'out'
    eje_x.scaling.min = to_excel(_fecha(datos['desde']))
    eje_x.scaling.max = to_excel(_fecha(datos['hasta'])) + 1
    eje_x.majorGridlines = None
    # Las fechas van abajo aunque haya valores negativos
    eje_x.crosses = 'min'
    eje_x.tickLblPos = 'low'
    eje_x.graphicalProperties = GraphicalProperties(ln=_linea(GRIS_EJE, 1))
    eje_x.delete = False

    eje_y = grafico.y_axis
    eje_y.title = serie_datos['unidad']
    eje_y.number_format = 'General'
    eje_y.scaling.min, eje_y.scaling.max = _escala(mediciones)
    eje_y.majorGridlines.spPr = GraphicalProperties(ln=_linea(GRIS_GRILLA, 1))
    eje_y.graphicalProperties = GraphicalProperties(ln=_linea(GRIS_EJE, 1))
    eje_y.delete = False

    grafico.layout = Layout(manualLayout=ManualLayout(x=0.02, y=0.04, h=0.78, w=0.96))
    hoja.add_chart(grafico, 'H2')


def _hoja_parametro(libro, nombre_hoja, datos, punto, serie_datos):
    hoja = libro.create_sheet(nombre_hoja)
    limite = serie_datos['limite']
    resumen = serie_datos['resumen']
    titulo = f"{serie_datos['nombre_parametro']} ({serie_datos['unidad']})"
    hoja['A1'] = titulo
    hoja['A1'].font = TITULO
    hoja['A2'] = (
        f"{datos['nombre_planta']} · {punto['nombre_etapa']} · "
        f"{punto['nombre_punto_muestreo']}"
    )
    hoja['A3'] = _periodo(datos)
    if limite:
        rango = texto_rango(limite['limite_inferior'], limite['limite_superior'])
        hoja['A4'] = f"Límite vigente: {rango} · {limite['fuente_display']}"
    else:
        hoja['A4'] = 'Sin límite permitido definido'
    hoja['A5'] = (
        f"Fuera de límite: {resumen['fuera_de_rango']} de {resumen['cantidad']} · "
        f"Mínimo {resumen['minimo']} · Máximo {resumen['maximo']} · "
        f"Promedio {resumen['promedio']}"
    )
    if resumen['fuera_de_rango']:
        hoja['A6'] = 'En el gráfico, los puntos rojos son mediciones fuera de límite.'
        hoja['A6'].font = TEXTO_FUERA
    for celda in ('A2', 'A3', 'A4', 'A5'):
        hoja[celda].font = SUAVE

    _encabezado_tabla(
        hoja,
        FILA_ENCABEZADO,
        ['Fecha y hora', 'Horario', 'Valor', 'Límite mín.', 'Límite máx.', 'Estado'],
    )
    mediciones = serie_datos['mediciones']
    formato = _formato_numero(
        [m['valor'] for m in mediciones]
        + [m['limite_inferior'] for m in mediciones]
        + [m['limite_superior'] for m in mediciones]
    )
    for fila, medicion in enumerate(mediciones, start=FILA_ENCABEZADO + 1):
        celdas = [
            hoja.cell(row=fila, column=1, value=_momento(medicion)),
            hoja.cell(row=fila, column=2, value=medicion['nombre_horario']),
            hoja.cell(row=fila, column=3, value=_numero(medicion['valor'])),
            hoja.cell(row=fila, column=4, value=_numero(medicion['limite_inferior'])),
            hoja.cell(row=fila, column=5, value=_numero(medicion['limite_superior'])),
            hoja.cell(
                row=fila,
                column=6,
                value='Fuera de límite' if medicion['fuera_de_rango'] else 'Dentro',
            ),
        ]
        celdas[0].number_format = FORMATO_FECHA_HORA
        for celda in celdas[2:5]:
            celda.number_format = formato
        if medicion['fuera_de_rango']:
            for celda in celdas:
                celda.fill = RELLENO_FUERA
            celdas[2].font = TEXTO_FUERA
            celdas[5].font = TEXTO_FUERA

    ultima = FILA_ENCABEZADO + len(mediciones)
    hoja.auto_filter.ref = f'A{FILA_ENCABEZADO}:F{ultima}'
    hoja.freeze_panes = f'A{FILA_ENCABEZADO + 1}'
    _anchos(hoja, [17, 16, 11, 11, 11, 15])
    _grafico(hoja, serie_datos, FILA_ENCABEZADO + 1, ultima, datos)
    _para_imprimir(hoja, FILA_ENCABEZADO)
    return hoja


def _hoja_resumen(hoja, datos, filas):
    hoja.title = 'Resumen'
    hoja['A1'] = f"Reporte de tendencias · {datos['nombre_planta']}"
    hoja['A1'].font = TITULO
    hoja['A2'] = _periodo(datos)
    hoja['A3'] = f"Generado el {timezone.localtime().strftime('%d/%m/%Y %H:%M')}"
    hoja['A4'] = (
        'Cada parámetro con mediciones tiene su hoja con la tabla y el gráfico: '
        'haga clic en su nombre.'
    )
    for celda in ('A2', 'A3', 'A4'):
        hoja[celda].font = SUAVE

    titulos = [
        'Etapa',
        'Punto de muestreo',
        'Parámetro',
        'Unidad',
        'Límite vigente',
        'Fuente del límite',
        'Mediciones',
        'Fuera de límite',
        'Último',
        'Mínimo',
        'Máximo',
        'Promedio',
    ]
    fila_titulos = 6
    _encabezado_tabla(hoja, fila_titulos, titulos)
    for fila, (punto, serie_datos, nombre_hoja) in enumerate(
        filas, start=fila_titulos + 1
    ):
        limite = serie_datos['limite'] or {}
        resumen = serie_datos['resumen'] or {}
        valores = [
            punto['nombre_etapa'],
            punto['nombre_punto_muestreo'],
            serie_datos['nombre_parametro'],
            serie_datos['unidad'],
            texto_rango(limite.get('limite_inferior'), limite.get('limite_superior'))
            or 'Sin límite',
            limite.get('fuente_display', ''),
            resumen.get('cantidad', 0),
            resumen.get('fuera_de_rango', 0),
            _numero(resumen.get('ultimo')) if resumen else 'Sin mediciones',
            _numero(resumen.get('minimo')),
            _numero(resumen.get('maximo')),
            _numero(resumen.get('promedio')),
        ]
        for columna, valor in enumerate(valores, start=1):
            hoja.cell(row=fila, column=columna, value=valor)
        if nombre_hoja:
            celda = hoja.cell(row=fila, column=3)
            celda.hyperlink = Hyperlink(
                ref=celda.coordinate, location=f"'{nombre_hoja}'!A1"
            )
            celda.font = ENLACE
        if resumen.get('fuera_de_rango'):
            hoja.cell(row=fila, column=8).font = TEXTO_FUERA
        if resumen.get('ultimo_fuera_de_rango'):
            hoja.cell(row=fila, column=9).font = TEXTO_FUERA

    ultima = fila_titulos + max(len(filas), 1)
    hoja.auto_filter.ref = f'A{fila_titulos}:L{ultima}'
    hoja.freeze_panes = f'A{fila_titulos + 1}'
    _anchos(hoja, [18, 22, 22, 9, 15, 30, 12, 14, 10, 10, 10, 10])
    _para_imprimir(hoja, fila_titulos)
    if not filas:
        hoja.cell(row=fila_titulos + 1, column=1, value='Sin parámetros asignados.')


def libro_tendencias(datos):
    """Bytes del .xlsx con el resumen y una hoja por parámetro medido."""
    libro = Workbook()
    resumen = libro.active
    varios_puntos = len(datos['puntos']) > 1
    usados = {'resumen'}
    filas = []
    for punto in datos['puntos']:
        for serie_datos in punto['parametros']:
            nombre_hoja = None
            if serie_datos['mediciones']:
                nombre = serie_datos['nombre_parametro']
                if varios_puntos:
                    nombre = f"{nombre} - {punto['nombre_punto_muestreo']}"
                nombre_hoja = _nombre_hoja(nombre, usados)
                _hoja_parametro(libro, nombre_hoja, datos, punto, serie_datos)
            filas.append((punto, serie_datos, nombre_hoja))
    _hoja_resumen(resumen, datos, filas)

    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()
