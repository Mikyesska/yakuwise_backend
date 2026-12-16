from django.contrib import admin

from .models import (
    AccionCorrectiva,
    Anormalidad,
    CorreccionMonitoreo,
    Etapa,
    FrecuenciaMonitoreo,
    HorarioMonitoreo,
    Monitoreo,
    Norma,
    Notificacion,
    Parametro,
    ParametroPuntoMuestreo,
    Planta,
    PuntoMuestreo,
    TipoError,
    TipoParametro,
    TipoPlanta,
    UnidadMedida,
)

# Register your models here.
admin.site.register(Anormalidad)
admin.site.register(AccionCorrectiva)
admin.site.register(CorreccionMonitoreo)
admin.site.register(Etapa)
admin.site.register(FrecuenciaMonitoreo)
admin.site.register(HorarioMonitoreo)
admin.site.register(Monitoreo)
admin.site.register(Norma)
admin.site.register(Notificacion)
admin.site.register(ParametroPuntoMuestreo)
admin.site.register(PuntoMuestreo)
admin.site.register(Parametro)
admin.site.register(TipoError)
admin.site.register(TipoParametro)
admin.site.register(TipoPlanta)
admin.site.register(Planta)
admin.site.register(UnidadMedida)
