"""Recetas: el médico receta al revisar los resultados, con ayuda de la base de conocimientos.

La base de conocimientos (tablas medicamento y diagnostico_medicamento) solo
SUGIERE:
- los medicamentos habituales para los diagnósticos sugeridos por las reglas
  que el médico no descartó;
- la dosis, la frecuencia, la duración y las indicaciones de cada medicamento
  al escribir su nombre;
- las demás indicaciones (protocolo y recomendación de cada diagnóstico).
El médico puede cambiar o borrar todo. Lo que se guarda es su receta; de cada
medicamento se registra si modificó lo sugerido.
"""
import json
import re
from datetime import date, timedelta

from flask import Blueprint, Response, jsonify, request

from .. import db
from ..errores import ApiError, no_encontrado, prohibido
from ..pdf import pdf_receta
from ..seguridad import perfil, requiere, rol_actual, usuario_actual
from ..validacion import cuerpo, texto

bp = Blueprint("recetas", __name__, url_prefix="/api")

SQL_MEDICAMENTOS = """
SELECT m.medicamento_id, m.nombre, m.presentacion, m.via, m.dosis, m.frecuencia, m.duracion_dias,
       m.indicaciones, m.advertencias,
       (SELECT STRING_AGG(d.codigo_cie10, ', ') FROM {e}.diagnostico_medicamento x
        JOIN {e}.diagnostico d ON d.diagnostico_id = x.diagnostico_id WHERE x.medicamento_id = m.medicamento_id) AS diagnosticos
FROM {e}.medicamento m
"""

SQL_RECETAS = """
SELECT r.receta_id, r.solicitud_id, s.codigo AS solicitud_codigo, r.paciente_id, r.medico_id,
       CONCAT(pm.nombres, ' ', pm.apellidos) AS medico, me.especialidad, me.registro_profesional,
       CONCAT(pp.nombres, ' ', pp.apellidos) AS paciente, pp.cedula, pp.fecha_nacimiento,
       r.diagnostico, r.indicaciones_generales, r.created_at, r.updated_at
FROM {e}.receta r
JOIN {e}.solicitud_examen s ON s.solicitud_id = r.solicitud_id
JOIN {e}.medico me ON me.medico_id = r.medico_id JOIN {e}.persona pm ON pm.persona_id = me.persona_id
JOIN {e}.paciente pa ON pa.paciente_id = r.paciente_id JOIN {e}.persona pp ON pp.persona_id = pa.persona_id
"""

_CAMPOS_ITEM = ("medicamento_id", "nombre", "presentacion", "via", "dosis", "frecuencia", "duracion_dias",
                "cantidad", "indicaciones")


# ------------------------------ base de conocimientos ------------------------------
@bp.get("/medicamentos")
@requiere("MEDICO", "ADMIN")
def medicamentos():
    """Vademécum de la base de conocimientos (?q= busca por nombre o presentación)."""
    q = (request.args.get("q") or "").strip().lower()
    if q:
        return jsonify(db.leer(SQL_MEDICAMENTOS + " WHERE m.activo = ? AND (LOWER(m.nombre) LIKE ? OR LOWER(m.presentacion) LIKE ?) "
                               "ORDER BY m.nombre", True, f"%{q}%", f"%{q}%"))
    return jsonify(db.leer(SQL_MEDICAMENTOS + " WHERE m.activo = ? ORDER BY m.nombre", True))


@bp.post("/medicamentos")
@requiere("ADMIN")
def guardar_medicamento():
    d = cuerpo()
    diagnosticos = d.get("diagnosticos") or []
    if not isinstance(diagnosticos, list) or not all(isinstance(x, int) for x in diagnosticos):
        raise ApiError("'diagnosticos' debe ser una lista de ids.", 422, "TIPO_INVALIDO")
    duracion = d.get("duracion_dias")
    if duracion is not None and (isinstance(duracion, bool) or not isinstance(duracion, int) or not 1 <= duracion <= 180):
        raise ApiError("'duracion_dias' debe ser un entero entre 1 y 180.", 422, "TIPO_INVALIDO")
    medicamento_id = db.ejecutar_sp(
        "sp_guardar_medicamento", "medicamento_id", nombre=texto(d, "nombre", maximo=120),
        presentacion=texto(d, "presentacion", maximo=120), via=texto(d, "via", False, 30) or "Oral",
        dosis=texto(d, "dosis", maximo=60), frecuencia=texto(d, "frecuencia", maximo=60), duracion_dias=duracion,
        indicaciones=texto(d, "indicaciones", maximo=1000), advertencias=texto(d, "advertencias", False, 500),
        diagnosticos=json.dumps(diagnosticos), usuario_id=usuario_actual()["usuario_id"])
    return jsonify(db.leer_uno(SQL_MEDICAMENTOS + " WHERE m.medicamento_id = ?", medicamento_id)), 201


def sugerencia_receta(solicitud_id: int) -> dict:
    """Lo que propone la base de conocimientos para la receta de una solicitud.

    Parte de los diagnósticos sugeridos por las reglas que el médico no descartó.
    """
    diagnosticos = db.leer("""
        SELECT DISTINCT d.diagnostico_id, d.codigo_cie10, d.nombre, pr.indicaciones AS protocolo, r.recomendacion
        FROM {e}.sugerencia_diagnostica sg
        JOIN {e}.diagnostico d ON d.diagnostico_id = sg.diagnostico_id
        JOIN {e}.regla_diagnostica r ON r.regla_id = sg.regla_id
        LEFT JOIN {e}.protocolo pr ON pr.diagnostico_id = d.diagnostico_id
        WHERE sg.solicitud_id = ? AND sg.estado <> 'DESCARTADA'
        ORDER BY d.codigo_cie10""", solicitud_id)
    ids = sorted({d["diagnostico_id"] for d in diagnosticos})
    meds = []
    if ids:
        marcas = ", ".join("?" for _ in ids)
        filas = db.leer(SQL_MEDICAMENTOS.replace("FROM {e}.medicamento m", "FROM {e}.medicamento m "
                        "JOIN {e}.diagnostico_medicamento dm ON dm.medicamento_id = m.medicamento_id "
                        "JOIN {e}.diagnostico dx ON dx.diagnostico_id = dm.diagnostico_id")
                        .replace("SELECT m.medicamento_id", "SELECT dx.codigo_cie10 AS para_cie10, dx.nombre AS para_diagnostico, "
                                 "dm.nota, m.medicamento_id")
                        + f" WHERE m.activo = ? AND dm.diagnostico_id IN ({marcas}) ORDER BY dx.codigo_cie10, m.nombre",
                        True, *ids)
        vistos = set()
        for f in filas:
            if f["medicamento_id"] not in vistos:   # un medicamento sugerido por dos diagnósticos aparece una vez
                vistos.add(f["medicamento_id"])
                meds.append(f)
    # Las "demás cosas que debe seguir": protocolo y recomendación de cada diagnóstico, sin repetir.
    lineas, vistas = [], set()
    for d in diagnosticos:
        for t in (d["protocolo"], d["recomendacion"]):
            if t and t not in vistas:
                vistas.add(t)
                lineas.append(f"• {t}")
    return {
        "diagnosticos": [{k: d[k] for k in ("diagnostico_id", "codigo_cie10", "nombre")} for d in diagnosticos],
        "diagnostico": "; ".join(f"{d['codigo_cie10']} {d['nombre']}" for d in
                                 {d["diagnostico_id"]: d for d in diagnosticos}.values()),
        "medicamentos": meds,
        "indicaciones_generales": "\n".join(lineas),
    }


# ------------------------------ recetas ------------------------------
def _con_items(recetas: list[dict]) -> list[dict]:
    if recetas:
        marcas = ", ".join("?" for _ in recetas)
        items = db.leer(f"SELECT * FROM {{e}}.receta_item WHERE receta_id IN ({marcas}) ORDER BY receta_id, orden",
                        *[r["receta_id"] for r in recetas])
        for r in recetas:
            r["items"] = [i for i in items if i["receta_id"] == r["receta_id"]]
    return recetas


def _solicitud(solicitud_id: int) -> dict:
    s = db.leer_uno("SELECT solicitud_id, paciente_id, estado, codigo FROM {e}.solicitud_examen WHERE solicitud_id = ?", solicitud_id)
    if not s:
        raise no_encontrado("La solicitud")
    if rol_actual() == "PACIENTE" and s["paciente_id"] != perfil("paciente_id"):
        raise prohibido("Solo puede ver sus propias recetas.")
    return s


@bp.get("/recetas/solicitud/<int:solicitud_id>")
@requiere("MEDICO", "PACIENTE")     # la receta es dato clínico: solo médico y paciente
def recetas_de_solicitud(solicitud_id: int):
    """Recetas de la solicitud. Al médico le llega además su receta y la sugerencia de la base de conocimientos."""
    _solicitud(solicitud_id)
    recetas = _con_items(db.leer(SQL_RECETAS + " WHERE r.solicitud_id = ? ORDER BY r.receta_id", solicitud_id))
    datos = {"recetas": recetas}
    if rol_actual() == "MEDICO":
        datos["propia"] = next((r for r in recetas if r["medico_id"] == perfil("medico_id")), None)
        datos["sugerencia"] = sugerencia_receta(solicitud_id)
    return jsonify(datos)


@bp.put("/recetas/solicitud/<int:solicitud_id>")
@requiere("MEDICO")
def guardar_receta(solicitud_id: int):
    d = cuerpo()
    items = d.get("items")
    if not isinstance(items, list) or not items or len(items) > 20:
        raise ApiError("Envíe 'items' con 1 a 20 medicamentos.", 422, "CAMPO_REQUERIDO")
    limpios = []
    for i in items:
        if not isinstance(i, dict):
            raise ApiError("Cada medicamento debe ser un objeto.", 422, "TIPO_INVALIDO")
        x = {k: i.get(k) for k in _CAMPOS_ITEM}
        if not isinstance(x["nombre"], str) or not x["nombre"].strip():
            raise ApiError("Cada medicamento necesita su nombre.", 422, "CAMPO_REQUERIDO")
        for k in ("medicamento_id", "duracion_dias"):
            if x[k] is not None and (not isinstance(x[k], int) or x[k] <= 0):
                raise ApiError(f"'{k}' debe ser un entero positivo.", 422, "TIPO_INVALIDO")
        for k, maximo in (("nombre", 120), ("presentacion", 120), ("via", 30), ("dosis", 60), ("frecuencia", 60),
                          ("cantidad", 40), ("indicaciones", 1000)):
            if x[k] is not None:
                if not isinstance(x[k], str) or len(x[k].strip()) > maximo:
                    raise ApiError(f"'{k}' no es válido (máximo {maximo} caracteres).", 422, "TIPO_INVALIDO")
                x[k] = x[k].strip() or None
        x["modificado"] = bool(i.get("modificado"))
        limpios.append(x)
    diagnostico = texto(d, "diagnostico", False, 500)
    if not diagnostico:
        raise ApiError("Escriba el diagnóstico de la receta.", 422, "CAMPO_REQUERIDO")
    generales = texto(d, "indicaciones_generales", False, 2000)
    _validar_dosis(limpios)
    if d.get("confirmar_alergia") is not True:
        _revisar_alergias(solicitud_id, limpios)
    receta_id = db.ejecutar_sp(
        "sp_guardar_receta", "receta_id", solicitud_id=solicitud_id, medico_id=perfil("medico_id"),
        diagnostico=diagnostico, indicaciones_generales=generales,
        items=json.dumps(limpios, ensure_ascii=False), usuario_id=usuario_actual()["usuario_id"])
    receta = _con_items(db.leer(SQL_RECETAS + " WHERE r.receta_id = ?", receta_id))[0]
    _registrar_tratamiento(receta, diagnostico, generales)
    _avisar_paciente(receta)
    return jsonify(receta)


# Grupos de medicamentos para cruzar con las alergias del paciente (sin tildes, en minúsculas).
GRUPOS_ALERGIA = {
    "penicilina": ["penicilina", "amoxicilina", "ampicilina", "dicloxacilina", "oxacilina", "piperacilina", "bencilpenicilina"],
    "cefalosporina": ["cefalexina", "cefuroxima", "ceftriaxona", "cefadroxilo", "cefazolina", "cefixima"],
    "sulfa": ["sulfametoxazol", "cotrimoxazol", "sulfadiazina"],
    "aine": ["ibuprofeno", "naproxeno", "diclofenaco", "ketorolaco", "meloxicam", "acido acetilsalicilico", "aspirina"],
    "aspirina": ["acido acetilsalicilico", "aspirina"],
    "macrolido": ["azitromicina", "claritromicina", "eritromicina"],
    "quinolona": ["ciprofloxacina", "levofloxacina", "moxifloxacina"],
    "paracetamol": ["paracetamol", "acetaminofen"],
    "metamizol": ["metamizol", "dipirona"],
}


def _sin_tildes(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn")


def _revisar_alergias(solicitud_id: int, items: list[dict]):
    """Cruza cada medicamento con las alergias del paciente (por nombre y por grupo, p. ej. penicilina ->
    amoxicilina). Si coincide, pide confirmación expresa del médico (confirmar_alergia: true)."""
    fila = db.leer_uno("SELECT pa.alergias FROM {e}.solicitud_examen s JOIN {e}.paciente pa ON pa.paciente_id = s.paciente_id "
                       "WHERE s.solicitud_id = ?", solicitud_id)
    alergias = _sin_tildes((fila or {}).get("alergias") or "")
    if not alergias.strip() or alergias.strip() in ("ninguna", "no", "ninguno", "niega"):
        return
    prohibidos: dict[str, str] = {}
    for grupo, miembros in GRUPOS_ALERGIA.items():
        if grupo in alergias or any(m in alergias for m in miembros):
            for m in miembros:
                prohibidos[m] = grupo
    for palabra in re.findall(r"[a-z]{5,}", alergias):       # alergias escritas con el nombre del medicamento
        prohibidos.setdefault(palabra, palabra)
    for i in items:
        nombre = _sin_tildes(f"{i['nombre']} {i.get('presentacion') or ''}")
        for m, grupo in prohibidos.items():
            if m in nombre:
                raise ApiError(f"ALERTA DE ALERGIA: el paciente tiene registrado «{fila['alergias']}» y {i['nombre']} "
                               f"pertenece al grupo «{grupo}». Confirme si de todas formas desea recetarlo.", 409, "ALERGIA")


def _validar_dosis(items: list[dict]):
    """Sin cantidades negativas ni duraciones imposibles, y cada medicamento con su forma de tomarlo."""
    for n, i in enumerate(items, 1):
        if not (i.get("indicaciones") or i.get("dosis")):
            raise ApiError(f"Escriba cómo tomar el medicamento {n} ({i['nombre']}).", 422, "CAMPO_REQUERIDO")
        texto_dosis = " ".join(str(i.get(k) or "") for k in ("dosis", "frecuencia", "cantidad", "indicaciones"))
        if re.search(r"(^|[\s(:])-\s*\d", texto_dosis):
            raise ApiError(f"El medicamento {n} ({i['nombre']}) tiene una cantidad negativa.", 422, "DOSIS_INVALIDA")
        for dias in re.findall(r"(\d+)\s*d[ií]as?", _sin_tildes(texto_dosis)):
            if not 1 <= int(dias) <= 180:
                raise ApiError(f"La duración del medicamento {n} ({i['nombre']}) debe ser de 1 a 180 días.", 422, "DOSIS_INVALIDA")
        if i.get("duracion_dias") and i["duracion_dias"] > 180:
            raise ApiError(f"La duración del medicamento {n} ({i['nombre']}) debe ser de 1 a 180 días.", 422, "DOSIS_INVALIDA")


def _indicaciones_texto(receta: dict, generales: str | None) -> str:
    """Resumen de la receta para el tratamiento: cada medicamento con cómo tomarlo, y lo demás."""
    lineas = []
    for i in receta["items"]:
        como = " ".join(x for x in (i["dosis"], i["frecuencia"],
                                    f"por {i['duracion_dias']} días" if i["duracion_dias"] else "") if x)
        detalle = ". ".join(x for x in (como, i["indicaciones"]) if x)
        lineas.append(f"{i['orden']}. {i['nombre']}" + (f": {detalle}" if detalle else ""))
    if generales:
        lineas.append(f"Además: {generales}")
    return "\n".join(lineas)[:2000]


def _registrar_tratamiento(receta: dict, diagnostico: str | None, generales: str | None):
    """La receta queda también como tratamiento del paciente (lo ven él y su médico en 'Tratamientos').

    Uno por solicitud y médico: si ya existe se actualiza con la receta nueva.
    """
    indicaciones = _indicaciones_texto(receta, generales)
    dx = (diagnostico or "Tratamiento según receta")[:1000]
    previo = db.leer_uno("SELECT tratamiento_id FROM {e}.tratamiento WHERE solicitud_id = ? AND medico_id = ? "
                         "ORDER BY tratamiento_id DESC OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY",
                         receta["solicitud_id"], receta["medico_id"], contingencia=False)
    if previo:
        db.ejecutar("UPDATE dbo.tratamiento SET diagnostico = ?, indicaciones = ?, updated_at = SYSUTCDATETIME() "
                    "WHERE tratamiento_id = ?", dx, indicaciones, previo["tratamiento_id"])
        return
    duraciones = [i["duracion_dias"] for i in receta["items"] if i["duracion_dias"]]
    hoy = date.today()
    db.ejecutar_sp("sp_registrar_tratamiento", "tratamiento_id", paciente_id=receta["paciente_id"],
                   medico_id=receta["medico_id"], diagnostico=dx, indicaciones=indicaciones, fecha_inicio=hoy,
                   fecha_fin=hoy + timedelta(days=max(duraciones)) if duraciones else None,
                   solicitud_id=receta["solicitud_id"], usuario_id=usuario_actual()["usuario_id"])


def _avisar_paciente(receta: dict):
    """Correo al paciente con la receta en PDF (el notificador la adjunta al enviar)."""
    from .notificaciones import encolar
    persona = db.leer_uno("SELECT persona_id FROM {e}.paciente WHERE paciente_id = ?", receta["paciente_id"])
    encolar(persona["persona_id"], "RECETA", f"Receta médica - {receta['solicitud_codigo']}",
            f"Dr(a). {receta['medico']} le emitió una receta ({receta['solicitud_codigo']}). La encuentra en el portal, "
            "en 'Tratamientos', con las indicaciones de cada medicamento.")


@bp.get("/recetas/<int:receta_id>/pdf")
@requiere("MEDICO", "PACIENTE")     # la receta es dato clínico: solo médico y paciente
def receta_pdf(receta_id: int):
    r = db.leer_uno(SQL_RECETAS + " WHERE r.receta_id = ?", receta_id)
    if not r:
        raise no_encontrado("La receta")
    if rol_actual() == "PACIENTE" and r["paciente_id"] != perfil("paciente_id"):
        raise prohibido("Solo puede ver sus propias recetas.")
    r = _con_items([r])[0]
    return Response(pdf_receta(r), mimetype="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="receta-{r["solicitud_codigo"]}.pdf"'})
