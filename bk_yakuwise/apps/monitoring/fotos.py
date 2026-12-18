"""Fotos de actividades, mediciones y perfiles de usuario.

Cada foto se guarda reducida (lado mayor de 1600 px) y con una miniatura para
las listas. Al volver a guardarla como JPEG se pierden los metadatos de la
cámara, entre ellos la ubicación GPS.

Las fotos no tienen una dirección pública: se ven con un enlace firmado que
vence a las pocas horas y que solo entrega la API a quien puede ver la planta.
"""

from io import BytesIO

from django.core import signing
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse, Http404
from django.urls import reverse
from django.views.decorators.http import require_safe
from PIL import Image, ImageOps, UnidentifiedImageError

FOTOS_MAXIMAS_ACTIVIDAD = 5
PESO_MAXIMO_MB = 10
LADO_FOTO = 1600
LADO_MINIATURA = 320
LADO_PERFIL = 400
CALIDAD_JPEG = 82
# Evita imágenes gigantes que agotan la memoria al abrirlas
PIXELES_MAXIMOS = 50_000_000
FORMATOS = {'JPEG', 'MPO', 'PNG', 'WEBP'}
VIGENCIA_ENLACE = 4 * 60 * 60
_SAL = 'apps.monitoring.fotos'


class FotoInvalida(ValueError):
    pass


def procesar_foto(archivo):
    """Devuelve (foto, miniatura) como JPEG listos para guardar."""
    imagen = _abrir(archivo)
    return _jpeg(imagen, LADO_FOTO), _jpeg(imagen, LADO_MINIATURA)


def procesar_foto_perfil(archivo):
    """Foto de perfil: recortada al centro en un cuadrado, como JPEG."""
    imagen = ImageOps.fit(_abrir(archivo), (LADO_PERFIL, LADO_PERFIL))
    return _jpeg(imagen, LADO_PERFIL)


def _abrir(archivo):
    """Valida la imagen y la devuelve derecha y en RGB."""
    if archivo.size > PESO_MAXIMO_MB * 1024 * 1024:
        raise FotoInvalida(f'Cada foto puede pesar hasta {PESO_MAXIMO_MB} MB.')
    try:
        with Image.open(archivo) as original:
            if original.format not in FORMATOS:
                raise FotoInvalida('Solo se aceptan fotos JPG, PNG o WEBP.')
            if original.width * original.height > PIXELES_MAXIMOS:
                raise FotoInvalida('La foto tiene una resolución demasiado grande.')
            return _a_rgb(ImageOps.exif_transpose(original))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise FotoInvalida('El archivo no es una imagen válida.') from None


def _a_rgb(imagen):
    if imagen.mode in ('RGBA', 'LA', 'P'):
        imagen = imagen.convert('RGBA')
        fondo = Image.new('RGB', imagen.size, 'white')
        fondo.paste(imagen, mask=imagen.getchannel('A'))
        return fondo
    return imagen.convert('RGB')


def _jpeg(imagen, lado):
    copia = imagen.copy()
    copia.thumbnail((lado, lado))
    salida = BytesIO()
    copia.save(salida, 'JPEG', quality=CALIDAD_JPEG, optimize=True)
    return ContentFile(salida.getvalue(), name='foto.jpg')


def borrar_archivos(*nombres):
    """Borra los archivos cuando la transacción se confirma (no antes)."""
    nombres = [n for n in nombres if n]
    if nombres:
        transaction.on_commit(lambda: [default_storage.delete(n) for n in nombres])


def url_foto(request, nombre):
    if not nombre:
        return None
    ruta = reverse('foto-firmada', args=[signing.dumps(nombre, salt=_SAL)])
    return request.build_absolute_uri(ruta) if request else ruta


def datos_foto(request, archivo, miniatura):
    if not archivo:
        return None
    return {
        'url': url_foto(request, archivo.name),
        'miniatura': url_foto(request, miniatura.name or archivo.name),
    }


@require_safe
def ver_foto(request, token):
    """Entrega la foto de un enlace firmado y vigente; si no, 404."""
    try:
        nombre = signing.loads(token, salt=_SAL, max_age=VIGENCIA_ENLACE)
    except signing.BadSignature:
        raise Http404 from None
    if not default_storage.exists(nombre):
        raise Http404
    respuesta = FileResponse(
        default_storage.open(nombre, 'rb'), content_type='image/jpeg'
    )
    respuesta['Cache-Control'] = 'private, max-age=3600'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta
