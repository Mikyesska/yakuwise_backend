"""Formato de valores que se muestran a las personas."""


def decimal_a_texto(valor):
    """7.2000 → '7.2'. None se mantiene."""
    return None if valor is None else format(valor.normalize(), 'f')


def nombre_de(usuario):
    return usuario.get_full_name().strip() if usuario else ''


def texto_limite(inferior, superior):
    if inferior is not None and superior is not None:
        return f'límite {decimal_a_texto(inferior)} – {decimal_a_texto(superior)}'
    if superior is not None:
        return f'límite máximo {decimal_a_texto(superior)}'
    if inferior is not None:
        return f'límite mínimo {decimal_a_texto(inferior)}'
    return 'sin límite'
