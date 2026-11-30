"""Servicio de notificaciones: bandeja de salida (tabla notificacion) + Mailjet.

Las operaciones de negocio solo ENCOLAN el correo. Un hilo lo envía con
Mailjet y registra el resultado. Puede correr en varias instancias a la
vez: cada una toma filas distintas gracias a UPDLOCK + READPAST.
"""
import base64
import html
import logging
import re
import threading
import time

import requests
from flask import Blueprint, current_app, jsonify, request

from .. import config, db
from ..errores import ApiError
from ..paginacion import donde, listar as listar_paginado, rango_fechas
from ..seguridad import requiere, usuario_actual
from ..validacion import cuerpo, texto

bp = Blueprint("notificaciones", __name__, url_prefix="/api/notificaciones")
log = logging.getLogger("api")
MAX_INTENTOS = 5


def encolar(persona_id: int, tipo: str, asunto: str, mensaje: str):
    """Agrega un correo a la bandeja de salida (no bloquea la operación si falla)."""
    try:
        db.ejecutar("""
            INSERT INTO dbo.notificacion (persona_id, tipo, destinatario, asunto, cuerpo)
            SELECT persona_id, ?, email, ?, ? FROM dbo.persona WHERE persona_id = ? AND email IS NOT NULL
        """, tipo, asunto, mensaje, persona_id)
    except ApiError as e:
        log.warning('{"evento":"notificacion_no_encolada","tipo":"%s","error":"%s"}', tipo, e.mensaje)


_CODIGO_SOLICITUD = re.compile(r"SOL-\d{4}-\d{6}")


def adjuntos_para(tipo: str, asunto: str) -> list[dict]:
    """Documentos que acompañan al correo, generados al momento del envío.

    PAGO_APROBADO lleva la factura (PDF y XML); RESULTADO_LISTO, el informe de
    resultados en PDF. El código de la solicitud viene en el asunto, que lo
    arman los procedimientos almacenados con un formato fijo.
    """
    if tipo not in ("PAGO_APROBADO", "RESULTADO_LISTO", "RESULTADO_MEDICO", "RECETA"):
        return []
    codigo = _CODIGO_SOLICITUD.search(asunto)
    if not codigo:
        return []
    from .. import factura
    from ..pdf import pdf_factura, pdf_resultados
    from .examenes import obtener_solicitud

    if tipo == "RECETA":
        from .recetas import SQL_RECETAS, _con_items
        from ..pdf import pdf_receta
        r = db.leer_uno(SQL_RECETAS + " WHERE s.codigo = ? ORDER BY r.updated_at DESC OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY",
                        codigo.group())
        return [_adjunto("application/pdf", f"receta-{codigo.group()}.pdf", pdf_receta(_con_items([r])[0]))] if r else []
    s = obtener_solicitud(0, codigo.group())
    if tipo in ("RESULTADO_LISTO", "RESULTADO_MEDICO"):
        return [_adjunto("application/pdf", f"resultados-{s['codigo']}.pdf", pdf_resultados(s))]
    f = factura.datos(s["solicitud_id"])
    return [_adjunto("application/pdf", f"factura-{f['numero']}.pdf", pdf_factura(f)),
            _adjunto("application/xml", f"factura-{f['numero']}.xml", factura.xml(f))]


def _adjunto(tipo: str, nombre: str, contenido: bytes) -> dict:
    return {"ContentType": tipo, "Filename": nombre, "Base64Content": base64.b64encode(contenido).decode()}


def enviar_mailjet(destinatario: str, asunto: str, mensaje: str, adjuntos: list[dict] | None = None) -> str:
    """Envía un correo con la API v3.1 de Mailjet y devuelve su MessageID."""
    if not (config.MAILJET_API_KEY and config.MAILJET_API_SECRET and config.MAIL_REMITENTE):
        raise RuntimeError("Mailjet no está configurado")
    if adjuntos:
        nombres = ", ".join(a["Filename"] for a in adjuntos)
        mensaje = f"{mensaje} Adjuntamos: {nombres}."
    cuerpo_html = (
        "<div style='font-family:Arial,sans-serif;max-width:560px'>"
        "<h2 style='color:#0b6e4f'>Laboratorio Clínico</h2>"
        f"<p>{html.escape(mensaje)}</p>"
        "<p style='color:#777;font-size:12px'>Mensaje automático, no responda a este correo.</p></div>"
    )
    r = requests.post(
        "https://api.mailjet.com/v3.1/send",
        auth=(config.MAILJET_API_KEY, config.MAILJET_API_SECRET),
        json={"Messages": [{
            "From": {"Email": config.MAIL_REMITENTE, "Name": config.MAIL_REMITENTE_NOMBRE},
            "To": [{"Email": destinatario}],
            "Subject": asunto, "TextPart": mensaje, "HTMLPart": cuerpo_html,
            **({"Attachments": adjuntos} if adjuntos else {}),
        }]},
        timeout=20,
    )
    datos = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    mensajes = datos.get("Messages") or [{}]
    if r.status_code != 200 or mensajes[0].get("Status") != "success":
        raise RuntimeError(f"Mailjet HTTP {r.status_code}: {str(datos)[:200]}")
    return str(mensajes[0]["To"][0]["MessageID"])


def _generar_adjuntos(app, tipo: str, asunto: str) -> list[dict]:
    """Si los documentos no se pueden generar, el correo sale igual, sin adjuntos."""
    try:
        with app.app_context():
            return adjuntos_para(tipo, asunto)
    except Exception as e:
        log.warning('{"evento":"adjuntos_no_generados","tipo":"%s","error":"%s"}', tipo, str(e).replace('"', "'")[:200])
        return []


def procesar_pendientes(app, limite: int = 10) -> dict:
    """Envía hasta `limite` correos pendientes. Seguro con varias instancias."""
    enviados = fallidos = 0
    cn = db.nueva_conexion_azure()
    try:
        cn.autocommit = False
        cur = cn.cursor()
        filas = cur.execute("""
            SELECT TOP (?) notificacion_id, tipo, destinatario, asunto, cuerpo, intentos
            FROM dbo.notificacion WITH (UPDLOCK, READPAST, ROWLOCK)
            WHERE estado = 'PENDIENTE' AND intentos < ?
            ORDER BY notificacion_id
        """, limite, MAX_INTENTOS).fetchall()
        for n_id, tipo, destino, asunto, mensaje, intentos in filas:
            try:
                msg_id = enviar_mailjet(destino, asunto, mensaje, _generar_adjuntos(app, tipo, asunto))
                cur.execute("UPDATE dbo.notificacion SET estado = 'ENVIADA', intentos = intentos + 1, proveedor_msg_id = ?, "
                            "enviada_at = SYSUTCDATETIME(), ultimo_error = NULL, updated_at = SYSUTCDATETIME() "
                            "WHERE notificacion_id = ?", msg_id, n_id)
                enviados += 1
            except Exception as e:
                cur.execute("UPDATE dbo.notificacion SET intentos = intentos + 1, ultimo_error = ?, "
                            "estado = CASE WHEN intentos + 1 >= ? THEN 'FALLIDA' ELSE 'PENDIENTE' END, "
                            "updated_at = SYSUTCDATETIME() WHERE notificacion_id = ?", str(e)[:500], MAX_INTENTOS, n_id)
                fallidos += 1
        cn.commit()
    finally:
        cn.close()
    if enviados or fallidos:
        log.info('{"evento":"notificaciones_procesadas","instancia":"%s","enviadas":%d,"fallidas":%d}',
                 config.INSTANCIA, enviados, fallidos)
    return {"enviadas": enviados, "fallidas": fallidos}


def iniciar_notificador(app):
    def bucle():
        while True:
            try:
                if db.azure_disponible():
                    procesar_pendientes(app)
            except Exception as e:
                log.warning('{"evento":"notificador_error","error":"%s"}', str(e).replace('"', "'")[:200])
            time.sleep(config.NOTIFICADOR_INTERVALO)

    threading.Thread(target=bucle, name="notificador", daemon=True).start()


# ------------------------------ endpoints ------------------------------
@bp.get("")
@requiere("ADMIN")
def listar():
    """Filtros: ?estado, ?q (destinatario o asunto), ?desde, ?hasta; paginado con ?pagina."""
    condiciones, params = [], []
    if request.args.get("estado"):
        condiciones.append("estado = ?")
        params.append(request.args["estado"].upper())
    if request.args.get("q"):
        condiciones.append("(LOWER(destinatario) LIKE ? OR LOWER(asunto) LIKE ?)")
        patron = f"%{request.args['q'].strip().lower()}%"
        params += [patron, patron]
    rango_fechas("created_at", condiciones, params)
    sql = ("SELECT notificacion_id, persona_id, tipo, destinatario, asunto, estado, intentos, ultimo_error, "
           "proveedor_msg_id, created_at, enviada_at FROM {e}.notificacion" + donde(condiciones))
    return listar_paginado(sql, params, "ORDER BY notificacion_id DESC", contingencia=False)


@bp.post("/procesar")
@requiere("ADMIN")
def procesar():
    return jsonify(procesar_pendientes(current_app._get_current_object(), 50))


@bp.post("/prueba")
@requiere("ADMIN")
def prueba():
    """Envía de inmediato un correo de prueba (evidencia de integración con Mailjet)."""
    destino = texto(cuerpo(), "email", maximo=150)
    try:
        msg_id = enviar_mailjet(destino, "Prueba de notificación - Laboratorio Clínico",
                                f"Correo de prueba enviado desde la instancia {config.INSTANCIA}.")
    except Exception as e:
        raise ApiError(f"No se pudo enviar el correo: {e}", 502, "MAILJET_ERROR")
    return jsonify(enviado=True, mailjet_message_id=msg_id, instancia=config.INSTANCIA)


# A qué rol va cada tipo de aviso (lo que no está aquí es para el paciente).
ROL_POR_TIPO = {"RESULTADO_MEDICO": "MEDICO", "RESULTADO_EXTERNO": "LABORATORISTA"}
# Adónde lleva cada aviso al tocarlo: a la solicitud de su código o a la lista de citas.
_A_CITAS = {"CITA_RESERVADA", "CITA_REPROGRAMADA", "CITA_CANCELADA"}


def _con_enlace(avisos: list[dict]) -> list[dict]:
    codigos = sorted({m.group() for a in avisos if (m := _CODIGO_SOLICITUD.search(a["asunto"] or ""))})
    ids = {}
    if codigos:
        marcas = ", ".join("?" for _ in codigos)
        ids = {f["codigo"]: f for f in db.leer(
            f"SELECT solicitud_id, codigo, tipo, cita_id FROM {{e}}.solicitud_examen WHERE codigo IN ({marcas})", *codigos)}
    for a in avisos:
        a["rol"] = ROL_POR_TIPO.get(a["tipo"], "PACIENTE")
        m = _CODIGO_SOLICITUD.search(a["asunto"] or "")
        s = ids.get(m.group()) if m else None
        if a["tipo"] in _A_CITAS:
            a["enlace"] = {"tipo": "citas", "solicitud_id": s["solicitud_id"] if s else None}
        elif s:
            a["enlace"] = {"tipo": "solicitud", "solicitud_id": s["solicitud_id"], "codigo": s["codigo"]}
        else:
            a["enlace"] = None
    return avisos


@bp.get("/mias")
@requiere()
def mis_notificaciones():
    """Centro de notificaciones: los últimos avisos del usuario (los mismos que se le envían por correo).

    Quien tiene varios roles ve solo los avisos del rol con el que entró (X-Rol-Activo). Cada aviso trae
    'enlace': adónde llevar al usuario al tocarlo (la solicitud del aviso o sus citas).
    """
    avisos = _con_enlace(db.leer(
        "SELECT notificacion_id, tipo, asunto, cuerpo, estado, created_at, enviada_at FROM {e}.notificacion "
        "WHERE persona_id = ? ORDER BY notificacion_id DESC OFFSET 0 ROWS FETCH NEXT 80 ROWS ONLY",
        usuario_actual()["persona_id"], contingencia=False))
    rol = request.headers.get("X-Rol-Activo")
    if rol:
        avisos = [a for a in avisos if a["rol"] == rol]
    return jsonify(avisos[:50])
