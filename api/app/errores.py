"""Errores de la API y traducción de los errores de negocio de SQL Server."""
import re

import pyodbc


class ApiError(Exception):
    def __init__(self, mensaje: str, estado: int = 400, codigo: str = "SOLICITUD_INVALIDA"):
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.estado = estado
        self.codigo = codigo


class ModoContingencia(ApiError):
    def __init__(self):
        super().__init__("Sistema en modo contingencia: la base principal no está disponible, solo se permiten consultas.",
                         503, "MODO_CONTINGENCIA")


def no_encontrado(que: str = "El recurso") -> ApiError:
    return ApiError(f"{que} no existe.", 404, "NO_ENCONTRADO")


def prohibido(mensaje: str = "No tiene permiso para esta operación.") -> ApiError:
    return ApiError(mensaje, 403, "PROHIBIDO")


# Códigos THROW de los procedimientos almacenados -> estado HTTP.
_HTTP_POR_CODIGO = {
    50001: 409, 50002: 404, 50003: 404, 50010: 404, 50011: 409, 50012: 409, 50013: 404, 50014: 409,
    50022: 404, 50023: 403, 50030: 404, 50031: 409, 50032: 404, 50040: 404, 50041: 409, 50042: 422,
    50051: 404, 50052: 409, 50053: 409, 50055: 403, 50060: 403, 50061: 403, 50062: 403,
    # base de conocimientos (07_base_conocimiento.sql)
    50080: 422, 50081: 404, 50082: 404, 50083: 409, 50084: 422, 50085: 403, 50086: 403, 50087: 422, 50088: 422,
    # recetas (08_recetas.sql)
    50090: 422, 50091: 422, 50092: 422, 50093: 404, 50094: 409, 50095: 403, 50096: 422,
    # consultas y ventanilla (09_consultas.sql)
    50100: 422, 50101: 503, 50102: 422, 50103: 403, 50104: 403, 50105: 403, 50106: 409,
    # laboratorios y reprogramación (12_laboratorios.sql)
    50110: 404, 50111: 422, 50112: 409, 50113: 409, 50114: 404, 50115: 409, 50116: 422, 50117: 422, 50118: 409,
    # revisión del 20-11 (13_revision_2011.sql)
    50120: 403, 50121: 409, 50122: 422, 50123: 422, 50124: 404, 50125: 403, 50126: 422, 50127: 409,
    # laboratorio no registrado (14_otro_laboratorio.sql)
    50128: 422,
}
_PATRON_CODIGO = re.compile(r"\((5\d{4})\)")
_PATRON_MENSAJE = re.compile(r"\[SQL Server\](.*?)\s*\(\d+\)\s*\(SQL", re.S)


def desde_sql(e: pyodbc.Error) -> ApiError | None:
    """Convierte un error de negocio (THROW 50xxx) o de integridad en ApiError."""
    texto = str(e)
    m = _PATRON_CODIGO.search(texto)
    if m and 50000 <= int(m.group(1)) < 50200:
        codigo = int(m.group(1))
        mensaje = _PATRON_MENSAJE.search(texto)
        return ApiError(mensaje.group(1).strip() if mensaje else "Operación rechazada.",
                        _HTTP_POR_CODIGO.get(codigo, 400), f"NEGOCIO_{codigo}")
    # Datos que SQL Server no puede convertir (número fuera de rango, fecha inválida, texto muy largo):
    # es un error del pedido, no del servidor.
    if isinstance(e, pyodbc.DataError) or any(f"({n})" in texto for n in (220, 241, 242, 248, 8115, 8152, 2628)):
        return ApiError("Algún dato no tiene un valor válido (fuera de rango o con formato incorrecto).", 422, "DATO_INVALIDO")
    if isinstance(e, pyodbc.IntegrityError):
        if "2627" in texto or "2601" in texto:
            return ApiError("Ya existe un registro con esos datos.", 409, "DUPLICADO")
        if "547" in texto:
            return ApiError("Los datos no cumplen una restricción de integridad.", 422, "INTEGRIDAD")
    return None
