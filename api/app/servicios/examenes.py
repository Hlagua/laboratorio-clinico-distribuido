"""Servicio de exámenes y resultados: catálogo, solicitudes, resultados y PDF."""
import json
import re
import logging
from decimal import Decimal

from flask import Blueprint, Response, jsonify, request

from .. import config, db, factura
from ..errores import ApiError, no_encontrado, prohibido
from ..paginacion import donde, listar, rango_fechas
from ..pdf import pdf_resultados
from ..seguridad import perfil, requiere, rol_actual, usuario_actual
from ..validacion import cuerpo, decimal, entero, letras, lista_enteros, texto

bp = Blueprint("examenes", __name__, url_prefix="/api")
log = logging.getLogger("api")

SQL_SOLICITUDES = """
SELECT s.solicitud_id, s.codigo, s.estado, s.total, s.observaciones, s.created_at, s.cita_id, s.tipo, s.consulta_cita_id,
       s.laboratorio_id, CASE WHEN s.laboratorio_otro IS NOT NULL THEN CONCAT(s.laboratorio_otro, ' (no registrado)') ELSE lb.nombre END AS laboratorio,
       lb.propio AS laboratorio_propio, s.laboratorio_otro,
       lb.direccion AS laboratorio_direccion, lb.latitud, lb.longitud,
       ct.estado AS cita_estado, fc.fecha AS cita_fecha, fc.hora_inicio AS cita_hora,
       (SELECT COUNT(*) FROM {e}.solicitud_detalle sd WHERE sd.solicitud_id = s.solicitud_id
        AND sd.estado = 'RESULTADO_LISTO') AS examenes_listos,
       pa.paciente_id, p.cedula, CONCAT(p.nombres, ' ', p.apellidos) AS paciente,
       s.medico_id, CASE WHEN s.medico_id IS NULL THEN NULL ELSE CONCAT(pm.nombres, ' ', pm.apellidos) END AS medico,
       (SELECT STRING_AGG(t.nombre, ', ') FROM {e}.solicitud_detalle sd
        JOIN {e}.tipo_examen t ON t.tipo_examen_id = sd.tipo_examen_id WHERE sd.solicitud_id = s.solicitud_id) AS examenes_resumen
FROM {e}.solicitud_examen s
JOIN {e}.paciente pa ON pa.paciente_id = s.paciente_id
JOIN {e}.persona p ON p.persona_id = pa.persona_id
LEFT JOIN {e}.medico m ON m.medico_id = s.medico_id
LEFT JOIN {e}.persona pm ON pm.persona_id = m.persona_id
LEFT JOIN {e}.laboratorio lb ON lb.laboratorio_id = s.laboratorio_id
LEFT JOIN {e}.cita ct ON ct.cita_id = s.cita_id
LEFT JOIN {e}.franja_horaria fc ON fc.franja_id = ct.franja_id
"""


# ------------------------------ catálogo ------------------------------
@bp.get("/examenes/catalogo")
def catalogo():
    """Público: exámenes activos con sus parámetros y rangos de referencia."""
    tipos = db.leer("""
        SELECT t.tipo_examen_id, t.codigo, t.nombre, t.descripcion, t.tipo_muestra, t.precio, t.requiere_ayuno,
               t.indicaciones, t.tiempo_entrega_horas, c.nombre AS categoria
        FROM {e}.tipo_examen t JOIN {e}.categoria_examen c ON c.categoria_id = t.categoria_id
        WHERE t.activo = ? ORDER BY c.nombre, t.nombre""", True)
    parametros = db.leer("SELECT parametro_id, tipo_examen_id, nombre, unidad, valor_ref_min, valor_ref_max, "
                         "valor_ref_texto FROM {e}.parametro_examen ORDER BY tipo_examen_id, orden")
    for t in tipos:
        t["parametros"] = [{k: v for k, v in p.items() if k != "tipo_examen_id"}
                           for p in parametros if p["tipo_examen_id"] == t["tipo_examen_id"]]
    return jsonify(tipos)


def _parametros(lista) -> list[dict]:
    """Parámetros de un examen nuevo, validados antes de llegar a la base (antes iban tal cual)."""
    if not isinstance(lista, list) or not lista:
        raise ApiError("Envíe al menos un parámetro.", 422, "CAMPO_REQUERIDO")
    if len(lista) > 30:
        raise ApiError("Un examen puede tener hasta 30 parámetros.", 422, "RANGO_INVALIDO")
    limpios = []
    for p in lista:
        if not isinstance(p, dict):
            raise ApiError("Cada parámetro debe ser un objeto.", 422, "TIPO_INVALIDO")
        minimo, maximo = decimal(p, "valor_ref_min", False), decimal(p, "valor_ref_max", False)
        for v in (minimo, maximo):
            if v is not None and not 0 <= v <= Decimal("1000000"):
                raise ApiError("Los valores de referencia deben estar entre 0 y 1 000 000.", 422, "RANGO_INVALIDO")
        if minimo is not None and maximo is not None and minimo > maximo:
            raise ApiError("El valor mínimo de referencia no puede ser mayor que el máximo.", 422, "RANGO_INVALIDO")
        limpios.append({
            "nombre": texto(p, "nombre", maximo=100), "unidad": texto(p, "unidad", False, 30),
            "valor_ref_min": float(minimo) if minimo is not None else None,
            "valor_ref_max": float(maximo) if maximo is not None else None,
            "valor_ref_texto": texto(p, "valor_ref_texto", False, 100),
        })
    return limpios


@bp.post("/examenes/catalogo")
@requiere("ADMIN")
def crear_tipo_examen():
    """Agrega un examen al catálogo con sus parámetros, en una sola transacción."""
    d = cuerpo()
    parametros = _parametros(d.get("parametros"))
    precio = decimal(d, "precio")
    if not Decimal("0.01") <= precio <= Decimal("10000"):
        raise ApiError("El precio debe estar entre 0,01 y 10 000 USD.", 422, "RANGO_INVALIDO")
    horas = entero(d, "tiempo_entrega_horas", False) or 24
    if horas > 720:
        raise ApiError("El tiempo de entrega no puede pasar de 720 horas (30 días).", 422, "RANGO_INVALIDO")
    tipo_id = db.ejecutar_sp(
        "sp_crear_tipo_examen", "tipo_examen_id",
        categoria=letras(d, "categoria", maximo=80), codigo=texto(d, "codigo", maximo=20).upper(),
        nombre=texto(d, "nombre", maximo=120), descripcion=texto(d, "descripcion", False),
        tipo_muestra=texto(d, "tipo_muestra", maximo=50), precio=precio,
        requiere_ayuno=bool(d.get("requiere_ayuno")), indicaciones=texto(d, "indicaciones", False),
        tiempo_entrega_horas=horas,
        parametros=json.dumps(parametros), usuario_id=usuario_actual()["usuario_id"])
    return jsonify(tipo_examen_id=tipo_id), 201


# ------------------------------ solicitudes ------------------------------
@bp.post("/solicitudes")
@requiere("PACIENTE", "MEDICO", "LABORATORISTA")
def crear_solicitud():
    """Crea la orden de exámenes.

    - El paciente puede elegir en el mismo paso la sucursal, la fecha y la hora de la toma de muestras
      (?franja_id); o elegir otro laboratorio (laboratorio_id externo: allá se paga y luego sube el PDF).
    - El médico indica en qué consulta la ordenó (consulta_cita_id).
    Los descuentos vigentes de la sucursal se aplican al crearla.
    """
    d = cuerpo()
    rol = rol_actual()
    if rol == "PACIENTE":
        paciente_id = perfil("paciente_id")
    else:
        paciente_id = entero(d, "paciente_id")
    medico_id = perfil("medico_id") if rol == "MEDICO" else None
    franja_id = entero(d, "franja_id", False)
    # Con turno: primero se reserva (puede no haber cupo) y luego se crea la solicitud ya vinculada a él;
    # si la solicitud falla, el turno se libera.
    cita_id, sucursal = (_reservar_toma(paciente_id, franja_id) if franja_id else (entero(d, "cita_id", False), None))
    try:
        solicitud_id = db.ejecutar_sp(
            "sp_crear_solicitud", "solicitud_id", paciente_id=paciente_id,
            examenes=json.dumps(lista_enteros(d, "examenes")), medico_id=medico_id,
            cita_id=cita_id, observaciones=texto(d, "observaciones", False),
            usuario_id=usuario_actual()["usuario_id"])
    except ApiError:
        if franja_id:
            db.ejecutar_sp("sp_cancelar_cita", cita_id=cita_id, usuario_id=usuario_actual()["usuario_id"])
        raise
    if sucursal:
        db.ejecutar_sp("sp_vincular_turno", solicitud_id=solicitud_id, cita_id=cita_id, laboratorio_id=sucursal,
                       usuario_id=usuario_actual()["usuario_id"])
    consulta_cita_id = entero(d, "consulta_cita_id", False) if rol == "MEDICO" else None
    if consulta_cita_id:
        db.ejecutar_sp("sp_marcar_consulta_solicitud", solicitud_id=solicitud_id, consulta_cita_id=consulta_cita_id,
                       medico_id=medico_id)
    # Otro laboratorio (externo) o una sucursal distinta de la matriz.
    laboratorio_id = entero(d, "laboratorio_id", False)
    if rol == "LABORATORISTA" and not laboratorio_id:
        from .citas import sucursal_del_laboratorista
        laboratorio_id = sucursal_del_laboratorista()     # la registra en su sucursal
    if d.get("otro_nombre") and not franja_id:
        from .laboratorios import elegir_laboratorio
        laboratorio_id, otro = elegir_laboratorio(d)
        db.ejecutar_sp("sp_cambiar_laboratorio", solicitud_id=solicitud_id, laboratorio_id=laboratorio_id, otro_nombre=otro,
                       usuario_id=usuario_actual()["usuario_id"])
    elif laboratorio_id and not franja_id:
        db.ejecutar_sp("sp_cambiar_laboratorio", solicitud_id=solicitud_id, laboratorio_id=laboratorio_id,
                       usuario_id=usuario_actual()["usuario_id"])
    db.ejecutar_sp("sp_aplicar_descuentos", solicitud_id=solicitud_id)
    s = obtener_solicitud(solicitud_id)
    if rol == "MEDICO":
        # El paciente se entera por correo de los exámenes que le ordenó su médico y de cómo pagarlos.
        from .notificaciones import encolar
        persona = db.leer_uno("SELECT persona_id FROM {e}.paciente WHERE paciente_id = ?", paciente_id)
        encolar(persona["persona_id"], "EXAMENES_ORDENADOS", f"Exámenes ordenados por su médico - {s['codigo']}",
                f"Dr(a). {s['medico']} le ordenó: {s['examenes_resumen']} (total USD {s['total']:.2f}). En 'Mis exámenes' "
                "del portal elija la sucursal, la fecha y la hora para la toma de muestras y páguelos. Los resultados "
                "le llegarán a usted y a su médico.")
    return jsonify(s), 201


def _reservar_toma(paciente_id: int, franja_id: int) -> tuple[int, int]:
    """Reserva un turno de toma de muestras en una de nuestras sucursales. Devuelve (cita_id, sucursal)."""
    franja = db.leer_uno("SELECT f.medico_id, f.laboratorio_id FROM {e}.franja_horaria f "
                         "JOIN {e}.laboratorio l ON l.laboratorio_id = f.laboratorio_id "
                         "WHERE f.franja_id = ? AND l.propio = ?", franja_id, True, contingencia=False)
    if not franja or franja["medico_id"] is not None:
        raise ApiError("Elija un turno de toma de muestras de una de nuestras sucursales.", 422, "FRANJA_INVALIDA")
    cita_id = db.ejecutar_sp("sp_reservar_cita", "cita_id", paciente_id=paciente_id, franja_id=franja_id,
                             motivo="Toma de muestras", canal="PORTAL", usuario_id=usuario_actual()["usuario_id"],
                             instancia_api=config.INSTANCIA)
    return cita_id, franja["laboratorio_id"]


def agendar_toma(solicitud_id: int, paciente_id: int, franja_id: int) -> int:
    """Reserva el turno de toma de muestras (sucursal, fecha y hora) para una solicitud que ya existe.

    La solicitud pasa a esa sucursal. Si ya estaba pagada, el turno queda confirmado.
    """
    s = db.leer_uno("SELECT s.estado, s.tipo, s.cita_id, c.estado AS cita_estado FROM {e}.solicitud_examen s "
                    "LEFT JOIN {e}.cita c ON c.cita_id = s.cita_id WHERE s.solicitud_id = ?", solicitud_id, contingencia=False)
    if s["tipo"] != "EXAMENES" or s["estado"] not in ("REGISTRADA", "PAGADA"):
        raise ApiError("Solo se agenda la toma de muestras de exámenes aún no procesados.", 409, "ESTADO_INVALIDO")
    if s["cita_id"] and s["cita_estado"] in ("PENDIENTE_PAGO", "CONFIRMADA"):
        raise ApiError("Esta solicitud ya tiene un turno. Para cambiarlo, reagéndelo desde 'Mis citas'.", 409, "YA_TIENE_TURNO")
    cita_id, sucursal = _reservar_toma(paciente_id, franja_id)
    try:
        if s["estado"] == "REGISTRADA":
            db.ejecutar_sp("sp_cambiar_laboratorio", solicitud_id=solicitud_id, laboratorio_id=sucursal,
                           usuario_id=usuario_actual()["usuario_id"])
        db.ejecutar_sp("sp_vincular_turno", solicitud_id=solicitud_id, cita_id=cita_id, laboratorio_id=sucursal,
                       usuario_id=usuario_actual()["usuario_id"])
    except ApiError:
        db.ejecutar_sp("sp_cancelar_cita", cita_id=cita_id, usuario_id=usuario_actual()["usuario_id"])
        raise
    return cita_id


@bp.put("/solicitudes/<int:solicitud_id>/turno")
@requiere("PACIENTE", "LABORATORISTA", "ADMIN")
def elegir_turno(solicitud_id: int):
    """El paciente elige sucursal, fecha y hora para unos exámenes ya ordenados (por ejemplo, por su médico)."""
    s = obtener_solicitud(solicitud_id)
    _verificar_acceso(s)
    agendar_toma(solicitud_id, s["paciente_id"], entero(cuerpo(), "franja_id"))
    db.ejecutar_sp("sp_aplicar_descuentos", solicitud_id=solicitud_id)
    return jsonify(obtener_solicitud(solicitud_id))


@bp.get("/solicitudes/mias")
@requiere("PACIENTE")
def mis_solicitudes():
    """?tipo=EXAMENES deja fuera los cobros de consulta (esos se ven en 'Mis citas')."""
    tipo = (request.args.get("tipo") or "").upper()
    if tipo in ("EXAMENES", "CONSULTA"):
        return jsonify(db.leer(SQL_SOLICITUDES + " WHERE s.paciente_id = ? AND s.tipo = ? ORDER BY s.solicitud_id DESC",
                               perfil("paciente_id"), tipo))
    return jsonify(db.leer(SQL_SOLICITUDES + " WHERE s.paciente_id = ? ORDER BY s.solicitud_id DESC", perfil("paciente_id")))


@bp.get("/solicitudes")
@requiere("LABORATORISTA", "MEDICO", "ADMIN")
def buscar_solicitudes():
    condiciones, params = [], []
    if request.args.get("estado"):
        condiciones.append("s.estado = ?")
        params.append(request.args["estado"].upper())
    # El cobro de una consulta médica no es trabajo del laboratorio.
    tipo = (request.args.get("tipo") or ("EXAMENES" if rol_actual() == "LABORATORISTA" else "")).upper()
    if tipo in ("EXAMENES", "CONSULTA"):
        condiciones.append("s.tipo = ?")
        params.append(tipo)
    if request.args.get("cedula"):
        condiciones.append("p.cedula = ?")
        params.append(request.args["cedula"])
    if request.args.get("codigo"):
        condiciones.append("s.codigo = ?")
        params.append(request.args["codigo"].upper())
    if rol_actual() == "MEDICO" and request.args.get("propias") == "1":
        condiciones.append("s.medico_id = ?")
        params.append(perfil("medico_id"))
    if request.args.get("paciente"):
        condiciones.append("(UPPER(p.apellidos) LIKE ? OR UPPER(p.nombres) LIKE ?)")
        patron = f"%{request.args['paciente'].strip().upper()}%"
        params += [patron, patron]
    rango_fechas("s.created_at", condiciones, params)
    return listar(SQL_SOLICITUDES + donde(condiciones), params, "ORDER BY s.solicitud_id DESC")


def nivel(v: dict) -> str:
    """ALTO / BAJO según el rango numérico; ANORMAL si es texto fuera de rango; si no, NORMAL."""
    n, minimo, maximo = v["valor_numerico"], v["valor_ref_min"], v["valor_ref_max"]
    if n is not None and maximo is not None and n > maximo:
        return "ALTO"
    if n is not None and minimo is not None and n < minimo:
        return "BAJO"
    return "ANORMAL" if v["fuera_rango"] else "NORMAL"


def obtener_solicitud(solicitud_id: int, codigo: str | None = None) -> dict:
    """Solicitud completa: cabecera, exámenes, resultados, valores y observaciones."""
    s = db.leer_uno(SQL_SOLICITUDES + (" WHERE s.codigo = ?" if codigo else " WHERE s.solicitud_id = ?"),
                    codigo or solicitud_id)
    if not s:
        raise no_encontrado("La solicitud")
    detalles = db.leer("""
        SELECT d.detalle_id, d.estado, d.precio_unitario, d.precio_lista, t.tipo_examen_id, t.codigo, t.nombre AS examen,
               r.resultado_id, r.fecha_resultado, r.observaciones AS observaciones_laboratorio,
               CONCAT(pl.nombres, ' ', pl.apellidos) AS laboratorista
        FROM {e}.solicitud_detalle d
        JOIN {e}.tipo_examen t ON t.tipo_examen_id = d.tipo_examen_id
        LEFT JOIN {e}.resultado r ON r.detalle_id = d.detalle_id
        LEFT JOIN {e}.laboratorista l ON l.laboratorista_id = r.laboratorista_id
        LEFT JOIN {e}.persona pl ON pl.persona_id = l.persona_id
        WHERE d.solicitud_id = ? ORDER BY d.detalle_id""", s["solicitud_id"])
    valores = db.leer("""
        SELECT rv.resultado_id, pm.parametro_id, pm.nombre AS parametro, rv.valor_numerico, rv.valor_texto, rv.unidad,
               rv.valor_ref_min, rv.valor_ref_max, rv.valor_ref_texto, rv.fuera_rango
        FROM {e}.resultado_valor rv
        JOIN {e}.parametro_examen pm ON pm.parametro_id = rv.parametro_id
        JOIN {e}.resultado r ON r.resultado_id = rv.resultado_id
        JOIN {e}.solicitud_detalle d ON d.detalle_id = r.detalle_id
        WHERE d.solicitud_id = ? ORDER BY pm.orden""", s["solicitud_id"])
    observaciones = db.leer("""
        SELECT o.observacion_id, o.resultado_id, o.texto, o.created_at, CONCAT(pm.nombres, ' ', pm.apellidos) AS medico
        FROM {e}.observacion_medica o
        JOIN {e}.medico m ON m.medico_id = o.medico_id
        JOIN {e}.persona pm ON pm.persona_id = m.persona_id
        JOIN {e}.resultado r ON r.resultado_id = o.resultado_id
        JOIN {e}.solicitud_detalle d ON d.detalle_id = r.detalle_id
        WHERE d.solicitud_id = ? ORDER BY o.created_at""", s["solicitud_id"])
    for x in valores:
        x["nivel"] = nivel(x)
    for d in detalles:
        d["valores"] = [{k: v for k, v in x.items() if k != "resultado_id"}
                        for x in valores if d["resultado_id"] and x["resultado_id"] == d["resultado_id"]]
        d["observaciones_medicas"] = [o for o in observaciones if d["resultado_id"] and o["resultado_id"] == d["resultado_id"]]
    s["examenes"] = detalles
    # Cobrada en ventanilla (con datos de factura): el laboratorio puede entregar la factura impresa.
    s["cobro_ventanilla"] = bool(db.leer_uno(
        "SELECT pago_id FROM {e}.pago WHERE solicitud_id = ? AND factura_identificacion IS NOT NULL "
        "AND estado IN ('APROBADO', 'REEMBOLSO_PARCIAL', 'REEMBOLSADO')", s["solicitud_id"]))
    # Resumen del cobro: los precios incluyen IVA; se muestra separado al final.
    s.update(factura.desglose([d["precio_unitario"] for d in detalles if d["estado"] != "ANULADO"]))
    return s


def _verificar_acceso(solicitud: dict):
    """El paciente solo ve lo suyo; el personal ve todo."""
    if rol_actual() == "PACIENTE" and solicitud["paciente_id"] != perfil("paciente_id"):
        raise prohibido("Solo puede consultar sus propias solicitudes.")


@bp.get("/solicitudes/<int:solicitud_id>")
@requiere("PACIENTE", "LABORATORISTA", "MEDICO", "ADMIN")
def ver_solicitud(solicitud_id: int):
    s = obtener_solicitud(solicitud_id)
    _verificar_acceso(s)
    return jsonify(s)


@bp.get("/solicitudes/<int:solicitud_id>/pdf")
@requiere("PACIENTE", "LABORATORISTA", "MEDICO", "ADMIN")
def pdf_solicitud(solicitud_id: int):
    s = obtener_solicitud(solicitud_id)
    _verificar_acceso(s)
    if not any(d["resultado_id"] for d in s["examenes"]):
        raise ApiError("La solicitud aún no tiene resultados.", 409, "SIN_RESULTADOS")
    return Response(pdf_resultados(s), mimetype="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="resultados-{s["codigo"]}.pdf"'})


# ------------------------------ resultados ------------------------------
@bp.post("/resultados")
@requiere("LABORATORISTA")
def registrar_resultado():
    d = cuerpo()
    valores = d.get("valores")
    if not isinstance(valores, list) or not valores:
        raise ApiError("Envíe 'valores': [{parametro_id, valor | texto}].", 422, "CAMPO_REQUERIDO")
    for v in valores:
        if not isinstance(v, dict) or not isinstance(v.get("parametro_id"), int) or (v.get("valor") is None and not v.get("texto")):
            raise ApiError("Cada valor requiere parametro_id y 'valor' numérico o 'texto'.", 422, "TIPO_INVALIDO")
    detalle_id = entero(d, "detalle_id")
    _validar_valores(detalle_id, valores)
    resultado_id = db.ejecutar_sp(
        "sp_registrar_resultado", "resultado_id", detalle_id=detalle_id,
        laboratorista_id=perfil("laboratorista_id"), valores=json.dumps(valores),
        observaciones=texto(d, "observaciones", False, 1000), usuario_id=usuario_actual()["usuario_id"],
        instancia_api=config.INSTANCIA)
    # La base de conocimientos revisa la solicitud con el nuevo resultado. Es
    # complementaria: si falla, el resultado ya quedó guardado igual.
    sugerencias = None
    try:
        from .conocimiento import evaluar_y_registrar
        solicitud = db.leer_uno("SELECT solicitud_id FROM {e}.solicitud_detalle WHERE detalle_id = ?", detalle_id)
        sugerencias = evaluar_y_registrar(solicitud["solicitud_id"])
    except Exception as e:
        log.warning('{"evento":"base_conocimiento_error","detalle_id":%s,"error":"%s"}', detalle_id, str(e).replace('"', "'")[:200])
    _avisar_medico(detalle_id)
    return jsonify(resultado_id=resultado_id, sugerencias_nuevas=sugerencias), 201


def _validar_valores(detalle_id: int, valores: list[dict]):
    """Cada valor según su parámetro: los numéricos solo con un número posible (no "120abc", no negativos,
    no 999999 de glucosa); los de texto, solo con palabras. Así un error de tipeo no queda como "normal"."""
    params = {p["parametro_id"]: p for p in db.leer("""
        SELECT pm.parametro_id, pm.nombre, pm.valor_ref_min, pm.valor_ref_max, pm.valor_ref_texto
        FROM {e}.solicitud_detalle d JOIN {e}.parametro_examen pm ON pm.tipo_examen_id = d.tipo_examen_id
        WHERE d.detalle_id = ?""", detalle_id)}
    for v in valores:
        p = params.get(v["parametro_id"])
        if not p:
            continue                         # el procedimiento rechaza el parámetro que no es del examen
        cualitativo = p["valor_ref_texto"] is not None and p["valor_ref_min"] is None and p["valor_ref_max"] is None
        if cualitativo:
            t = v.get("texto") if isinstance(v.get("texto"), str) else None
            if not t or not re.fullmatch(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]{2,60}", t.strip()):
                raise ApiError(f"'{p['nombre']}' debe ser un texto (por ejemplo, {p['valor_ref_texto']}).", 422, "VALOR_INVALIDO")
            continue
        valor = v.get("valor")
        if isinstance(valor, bool) or not isinstance(valor, (int, float)) or v.get("texto") is not None:
            raise ApiError(f"'{p['nombre']}' debe ser un número.", 422, "VALOR_INVALIDO")
        tope = max(float(p["valor_ref_max"] or 0) * 50, 100)
        if not (valor == valor) or valor < 0 or valor > tope:          # NaN, negativo o fuera de lo posible
            raise ApiError(f"El valor de '{p['nombre']}' ({valor}) no es posible: debe estar entre 0 y {tope:g}.",
                           422, "VALOR_INVALIDO")


def _avisar_medico(detalle_id: int):
    """Con todos los resultados listos, el médico que ordenó los exámenes recibe el informe por correo."""
    try:
        s = db.leer_uno("""
            SELECT s.codigo, s.estado, pm.persona_id, CONCAT(pp.nombres, ' ', pp.apellidos) AS paciente
            FROM {e}.solicitud_detalle d JOIN {e}.solicitud_examen s ON s.solicitud_id = d.solicitud_id
            JOIN {e}.medico m ON m.medico_id = s.medico_id JOIN {e}.persona pm ON pm.persona_id = m.persona_id
            JOIN {e}.paciente pa ON pa.paciente_id = s.paciente_id JOIN {e}.persona pp ON pp.persona_id = pa.persona_id
            WHERE d.detalle_id = ?""", detalle_id, contingencia=False)
        if s and s["estado"] == "COMPLETADA":
            from .notificaciones import encolar
            encolar(s["persona_id"], "RESULTADO_MEDICO", f"Resultados listos de {s['paciente']} - {s['codigo']}",
                    f"Los exámenes que ordenó para {s['paciente']} ({s['codigo']}) ya tienen resultados. "
                    "Revíselos en el sistema antes de la cita de control.")
    except Exception as e:
        log.warning('{"evento":"aviso_medico_error","detalle_id":%s,"error":"%s"}', detalle_id, str(e).replace('"', "'")[:200])


@bp.post("/solicitudes/detalle/<int:detalle_id>/muestra")
@requiere("LABORATORISTA")
def registrar_muestra(detalle_id: int):
    n = db.ejecutar("""
        UPDATE d SET estado = 'MUESTRA_TOMADA', muestra_tomada_at = SYSUTCDATETIME(), laboratorista_id = ?, updated_at = SYSUTCDATETIME()
        FROM dbo.solicitud_detalle d JOIN dbo.solicitud_examen s ON s.solicitud_id = d.solicitud_id
        WHERE d.detalle_id = ? AND d.estado = 'PENDIENTE' AND s.estado IN ('PAGADA', 'EN_PROCESO')""",
        perfil("laboratorista_id"), detalle_id)
    if not n:
        raise ApiError("El examen no existe, no está pagado o la muestra ya fue registrada.", 409, "ESTADO_INVALIDO")
    # El paciente vino: su turno de toma de muestras queda ATENDIDO.
    cita = db.leer_uno("SELECT c.cita_id FROM {e}.solicitud_detalle d JOIN {e}.solicitud_examen s ON s.solicitud_id = d.solicitud_id "
                       "JOIN {e}.cita c ON c.cita_id = s.cita_id WHERE d.detalle_id = ? AND c.tipo = 'MUESTRA' "
                       "AND c.estado = 'CONFIRMADA'", detalle_id, contingencia=False)
    if cita:
        db.ejecutar_sp("sp_atender_cita", cita_id=cita["cita_id"], usuario_id=usuario_actual()["usuario_id"])
    return jsonify(mensaje="Toma de muestra registrada.", detalle_id=detalle_id)
