"""Laboratorios y resultados de laboratorios externos.

- Pueden existir varios laboratorios; el administrador los crea. Uno es el propio.
- Los exámenes se pueden hacer en otro laboratorio: esa solicitud no se cobra aquí.
- El resultado externo se sube en PDF. El archivo se guarda en MongoDB (la parte
  documental del sistema) y se lee su texto para proponer los valores de cada
  parámetro. El laboratorista revisa esa propuesta y la registra como resultado;
  desde ahí el médico la ve igual que un resultado propio.
"""
import base64
import re
import unicodedata
from datetime import date, datetime, timezone
from io import BytesIO

from bson import ObjectId
from flask import Blueprint, Response, jsonify, request

from .. import config, db
from ..errores import ApiError, no_encontrado, prohibido
from ..seguridad import perfil, requiere, rol_actual, usuario_actual
from ..validacion import correo, cuerpo, entero, telefono, texto

bp = Blueprint("laboratorios", __name__, url_prefix="/api")

MAX_PDF = 5 * 1024 * 1024      # 5 MB por archivo
_mongo = None


def _documentos():
    global _mongo
    if not config.MONGO_URI:
        raise ApiError("El almacenamiento de documentos no está configurado.", 503, "MONGO_NO_CONFIGURADO")
    if _mongo is None:
        from pymongo import MongoClient
        _mongo = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=5000)
    return _mongo[config.MONGO_DB].resultados_externos


# ------------------------------ laboratorios y sucursales ------------------------------
SQL_LABS = ("SELECT laboratorio_id, nombre, direccion, telefono, email, propio, activo, latitud, longitud "
            "FROM {e}.laboratorio")


def _coordenada(d: dict, campo: str, minimo: float, maximo: float):
    v = d.get(campo)
    if v in (None, ""):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ApiError(f"'{campo}' debe ser un número.", 422, "TIPO_INVALIDO")
    if not minimo <= v <= maximo:
        raise ApiError(f"'{campo}' debe estar entre {minimo} y {maximo}.", 422, "TIPO_INVALIDO")
    return round(v, 6)


@bp.get("/laboratorios")
def laboratorios():
    """Público: laboratorios activos. Los propios son las sucursales de la empresa (van primero)."""
    # "Otro laboratorio (no está en la lista)" no se lista: se elige escribiendo el nombre (otro_nombre).
    if request.args.get("todos") == "1":
        return jsonify(db.leer(SQL_LABS + " WHERE es_otro = ? ORDER BY propio DESC, nombre", False))
    return jsonify(db.leer(SQL_LABS + " WHERE activo = ? AND es_otro = ? ORDER BY propio DESC, nombre", True, False))


@bp.post("/laboratorios")
@requiere("ADMIN")
def crear_laboratorio():
    """Crea una sucursal de la empresa (propio = true) o un laboratorio externo."""
    d = cuerpo()
    try:
        db.ejecutar("INSERT INTO dbo.laboratorio (nombre, direccion, telefono, email, propio, latitud, longitud) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    texto(d, "nombre", maximo=150), texto(d, "direccion", False, 250), telefono(d), correo(d, requerido=False),
                    bool(d.get("propio")), _coordenada(d, "latitud", -90, 90), _coordenada(d, "longitud", -180, 180))
    except ApiError as e:
        if e.codigo == "DUPLICADO":
            raise ApiError("Ya existe un laboratorio con ese nombre.", 409, "DUPLICADO")
        raise
    db.ejecutar_sp("sp_auditar", usuario_id=usuario_actual()["usuario_id"], rol_actuante="ADMIN",
                   accion="CREAR_LABORATORIO", entidad="laboratorio", entidad_id=d.get("nombre"))
    return jsonify(db.leer_uno(SQL_LABS + " WHERE nombre = ?", d["nombre"].strip())), 201


@bp.put("/laboratorios/<int:laboratorio_id>")
@requiere("ADMIN")
def editar_laboratorio(laboratorio_id: int):
    """Dirección, teléfono y ubicación (para el mapa de 'Cómo llegar')."""
    d = cuerpo()
    if not db.ejecutar("UPDATE dbo.laboratorio SET direccion = ?, telefono = ?, latitud = ?, longitud = ?, "
                       "updated_at = SYSUTCDATETIME() WHERE laboratorio_id = ?",
                       texto(d, "direccion", False, 250), telefono(d), _coordenada(d, "latitud", -90, 90),
                       _coordenada(d, "longitud", -180, 180), laboratorio_id):
        raise no_encontrado("El laboratorio")
    return jsonify(db.leer_uno(SQL_LABS + " WHERE laboratorio_id = ?", laboratorio_id))


@bp.patch("/laboratorios/<int:laboratorio_id>")
@requiere("ADMIN")
def activar_laboratorio(laboratorio_id: int):
    activo = cuerpo().get("activo")
    if not isinstance(activo, bool):
        raise ApiError("Envíe 'activo': true | false.", 422, "TIPO_INVALIDO")
    # Siempre debe quedar al menos una sucursal activa.
    if not db.ejecutar("UPDATE dbo.laboratorio SET activo = ?, updated_at = SYSUTCDATETIME() "
                       "WHERE laboratorio_id = ? AND (? = 1 OR propio = 0 OR "
                       "(SELECT COUNT(*) FROM dbo.laboratorio WHERE propio = 1 AND activo = 1) > 1)",
                       activo, laboratorio_id, activo):
        raise ApiError("El laboratorio no existe o es la única sucursal activa.", 409, "OPERACION_INVALIDA")
    return jsonify(laboratorio_id=laboratorio_id, activo=activo)


# ------------------------------ descuentos ------------------------------
SQL_DESCUENTOS = """
SELECT d.descuento_id, d.nombre, d.porcentaje, d.laboratorio_id, l.nombre AS sucursal, d.tipo_examen_id,
       t.nombre AS examen, d.desde, d.hasta, d.activo
FROM {e}.descuento d
LEFT JOIN {e}.laboratorio l ON l.laboratorio_id = d.laboratorio_id
LEFT JOIN {e}.tipo_examen t ON t.tipo_examen_id = d.tipo_examen_id
"""


@bp.get("/descuentos")
def descuentos():
    """Público: descuentos vigentes (para mostrarlos en el portal). ?todos=1 incluye los vencidos e inactivos."""
    if request.args.get("todos") == "1":
        return jsonify(db.leer(SQL_DESCUENTOS + " ORDER BY d.activo DESC, d.desde DESC"))
    return jsonify(db.leer(SQL_DESCUENTOS + " WHERE d.activo = ? AND ? BETWEEN d.desde AND d.hasta "
                           "ORDER BY d.porcentaje DESC", True, date.today()))


@bp.post("/descuentos")
@requiere("ADMIN")
def crear_descuento():
    """{nombre, porcentaje (1-90), desde, hasta, laboratorio_id? (sin él: todas), tipo_examen_id? (sin él: todos)}"""
    d = cuerpo()
    try:
        porcentaje = float(d.get("porcentaje"))
    except (TypeError, ValueError):
        raise ApiError("'porcentaje' debe ser un número.", 422, "TIPO_INVALIDO")
    if not 1 <= porcentaje <= 90:
        raise ApiError("El descuento debe estar entre 1 % y 90 %.", 422, "TIPO_INVALIDO")
    try:
        desde, hasta = date.fromisoformat(d["desde"]), date.fromisoformat(d["hasta"])
    except (KeyError, ValueError, TypeError):
        raise ApiError("Envíe 'desde' y 'hasta' (AAAA-MM-DD).", 422, "TIPO_INVALIDO")
    if hasta < desde:
        raise ApiError("La fecha final no puede ser anterior a la inicial.", 422, "RANGO_INVALIDO")
    laboratorio_id = entero(d, "laboratorio_id", False)
    if laboratorio_id and not db.leer_uno("SELECT 1 AS x FROM {e}.laboratorio WHERE laboratorio_id = ? AND propio = ?",
                                          laboratorio_id, True, contingencia=False):
        raise ApiError("Los descuentos son para las sucursales de la empresa.", 422, "SUCURSAL_INVALIDA")
    nuevo = db.ejecutar_sp("sp_crear_descuento", "descuento_id", nombre=texto(d, "nombre", maximo=120),
                           porcentaje=round(porcentaje, 2), laboratorio_id=laboratorio_id,
                           tipo_examen_id=entero(d, "tipo_examen_id", False), desde=desde, hasta=hasta,
                           usuario_id=usuario_actual()["usuario_id"])
    return jsonify(db.leer_uno(SQL_DESCUENTOS + " WHERE d.descuento_id = ?", nuevo)), 201


@bp.patch("/descuentos/<int:descuento_id>")
@requiere("ADMIN")
def activar_descuento(descuento_id: int):
    activo = cuerpo().get("activo")
    if not isinstance(activo, bool):
        raise ApiError("Envíe 'activo': true | false.", 422, "TIPO_INVALIDO")
    if not db.ejecutar("UPDATE dbo.descuento SET activo = ?, updated_at = SYSUTCDATETIME() WHERE descuento_id = ?",
                       activo, descuento_id):
        raise no_encontrado("El descuento")
    return jsonify(descuento_id=descuento_id, activo=activo)


# ------------------------------ solicitud en otro laboratorio ------------------------------
def _solicitud(solicitud_id: int) -> dict:
    s = db.leer_uno("""
        SELECT s.solicitud_id, s.codigo, s.estado, s.tipo, s.paciente_id, s.laboratorio_id,
               CASE WHEN s.laboratorio_otro IS NOT NULL THEN CONCAT(s.laboratorio_otro, ' (no registrado)') ELSE l.nombre END AS laboratorio, l.propio
        FROM {e}.solicitud_examen s LEFT JOIN {e}.laboratorio l ON l.laboratorio_id = s.laboratorio_id
        WHERE s.solicitud_id = ?""", solicitud_id)
    if not s:
        raise no_encontrado("La solicitud")
    if rol_actual() == "PACIENTE" and s["paciente_id"] != perfil("paciente_id"):
        raise prohibido("Solo puede gestionar sus propias solicitudes.")
    s["propio"] = s["propio"] is None or bool(s["propio"])     # sin laboratorio = el propio
    return s


@bp.put("/solicitudes/<int:solicitud_id>/laboratorio")
@requiere("PACIENTE", "MEDICO", "LABORATORISTA", "ADMIN")
def cambiar_laboratorio(solicitud_id: int):
    """{laboratorio_id} de la lista, o {otro_nombre: "Laboratorio San Rafael, Riobamba"} si no está en ella."""
    _solicitud(solicitud_id)
    d = cuerpo()
    laboratorio_id, otro = elegir_laboratorio(d)
    db.ejecutar_sp("sp_cambiar_laboratorio", solicitud_id=solicitud_id, laboratorio_id=laboratorio_id, otro_nombre=otro,
                   usuario_id=usuario_actual()["usuario_id"])
    db.ejecutar_sp("sp_aplicar_descuentos", solicitud_id=solicitud_id)
    return jsonify(_solicitud(solicitud_id))


def elegir_laboratorio(d: dict) -> tuple[int, str | None]:
    """laboratorio_id de la lista o, con otro_nombre, el laboratorio genérico "Otro" y ese nombre."""
    otro = texto(d, "otro_nombre", False, 200)
    if otro:
        if len(otro) < 3:
            raise ApiError("Escriba el nombre del laboratorio (y la ciudad).", 422, "CAMPO_REQUERIDO")
        if not re.fullmatch(r"[A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ .,()&/-]+", otro):
            raise ApiError("El nombre del laboratorio solo puede tener letras, números y . , - ( ) & /", 422, "TIPO_INVALIDO")
        generico = db.leer_uno("SELECT laboratorio_id FROM {e}.laboratorio WHERE es_otro = ?", True, contingencia=False)
        if not generico:
            raise ApiError("La opción de otro laboratorio no está configurada.", 503, "NO_CONFIGURADO")
        return generico["laboratorio_id"], otro
    return entero(d, "laboratorio_id"), None


def _normalizar(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def _base(p: dict) -> dict:
    """Solo lo necesario para registrar el valor (MongoDB no guarda los Decimal de la base)."""
    return {"detalle_id": p["detalle_id"], "parametro_id": p["parametro_id"], "parametro": p["parametro"]}


_NUMERO = r"(-?\d+(?:[.,]\d+)*)"

# Otros nombres con que los laboratorios escriben cada parámetro (sin tildes y en minúsculas).
ALIAS = {
    "hemoglobina": ["hemoglobina", "hgb", "hb"],
    "hematocrito": ["hematocrito", "hct", "hto"],
    "leucocitos": ["leucocitos", "globulos blancos", "wbc"],
    "plaquetas": ["plaquetas", "plt"],
    "glucosa": ["glucosa", "glicemia", "glucemia", "glu"],
    "colesterol total": ["colesterol total", "colesterol", "chol"],
    "hdl": ["colesterol hdl", "hdl"],
    "ldl": ["colesterol ldl", "ldl"],
    "trigliceridos": ["trigliceridos", "tg"],
    "creatinina": ["creatinina", "crea"],
    "urea": ["urea"],
    "tsh": ["tsh", "tirotropina"],
    "pcr": ["proteina c reactiva", "pcr"],
    "proteinas": ["proteinas"],
    "densidad": ["densidad", "gravedad especifica"],
}
# Palabras que, junto al nombre, indican OTRO parámetro: "Hemoglobina corpuscular media",
# "Concentración de hemoglobina", "Colesterol HDL"...
_OTRO_DESPUES = {"corpuscular", "media", "glicosilada", "glicada", "hdl", "ldl", "vldl", "no", "c"}
_OTRO_ANTES = {"concentracion", "corpuscular", "distribucion", "volumen", "ancho", "media"}
# Conversión a la unidad del catálogo cuando el laboratorio usa otra.
_MMOL_A_MGDL = {"glucosa": 18.016, "colesterol total": 38.67, "hdl": 38.67, "ldl": 38.67, "trigliceridos": 88.57,
                "urea": 6.006}


def _limpiar(segmento: str) -> str:
    """Quita lo que no es el resultado: fechas, paréntesis, rangos de referencia, unidades con números."""
    s = re.sub(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4}", " ", segmento)
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[<>≤≥]\s*=?\s*" + _NUMERO, " ", s)
    s = re.sub(_NUMERO + r"\s*(?:-|–|a|hasta)\s*" + _NUMERO, " ", s)
    s = re.sub(r"x?\s*10\s*\^?\s*\d+\s*/\s*[a-zµ]+", " ", s)       # x10^3/uL
    s = re.sub(r"mm3|mm\^3|m2", " mmc ", s)
    return s


def _a_numero(texto: str, unidad_texto: str, p: dict, clave: str) -> float | None:
    unidad = unidad_texto.strip()
    # Miles con punto, como se escriben en Ecuador: "7.500 /mm3", "245.000".
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", texto) and (unidad.startswith("/") or "mmc" in unidad):
        valor = float(texto.replace(".", ""))
    else:
        valor = float(texto.replace(",", "."))
    esperada = _normalizar(p.get("unidad") or "")
    if "mmc" in unidad[:8] or unidad.startswith("/ul") or unidad.startswith("cel"):
        # Recuento por mm3 (= por uL) y el catálogo lo pide en miles (x10^3/uL).
        return round(valor / 1000, 2) if "10^3" in esperada and valor >= 1000 else valor
    if unidad.startswith("mmol") and "mg" in esperada:
        factor = _MMOL_A_MGDL.get(clave)
        return round(valor * factor, 1) if factor else None
    if unidad.startswith("umol") and "mg" in esperada and clave == "creatinina":
        return round(valor / 88.42, 2)
    return valor


def _coincidencias(linea: str, nombres: list[str]):
    for n in sorted(nombres, key=len, reverse=True):
        for m in re.finditer(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", linea):
            despues = linea[m.end():].split()
            antes = linea[:m.start()].split()
            if despues and despues[0].strip(":.") in _OTRO_DESPUES and n not in ("colesterol hdl", "colesterol ldl"):
                continue
            if any(w.strip(":.") in _OTRO_ANTES for w in antes[-3:]):
                continue
            yield m


def leer_valores(texto_pdf: str, parametros: list[dict]) -> list[dict]:
    """Función pura: propone el valor de cada parámetro a partir del texto del PDF.

    Busca el nombre (o un alias: HGB, GLU, TG...) y toma el resultado en esa misma línea o, si el informe
    es una tabla (cada celda en su línea), en las líneas siguientes hasta el próximo parámetro. Descarta
    los rangos de referencia, las fechas y lo que está entre paréntesis; no confunde "Hemoglobina
    corpuscular media" con "Hemoglobina"; convierte mmol/L a mg/dL y los recuentos por mm3 a miles.
    Los parámetros de texto (Color, Proteínas) toman la palabra que sigue. El laboratorista revisa
    la propuesta antes de registrarla.
    """
    lineas = [re.sub(r"[ \t]+", " ", l).strip() for l in _normalizar(texto_pdf).splitlines()]
    lineas = [l for l in lineas if l]
    todos = {a for p in parametros for a in ALIAS.get(_normalizar(p["parametro"]), [_normalizar(p["parametro"])])}
    propuesta = []
    for p in parametros:
        clave = _normalizar(p["parametro"])
        nombres = ALIAS.get(clave, [clave])
        cualitativo = bool(p["valor_ref_texto"]) and p["valor_ref_min"] is None
        hallado = None
        for i, linea in enumerate(lineas):
            for m in _coincidencias(linea, nombres):
                # Lo que sigue al nombre en la línea y, en tablas, las líneas siguientes hasta otro parámetro.
                partes = [linea[m.end():]]
                for sig in lineas[i + 1:i + 5]:
                    if any(re.search(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])", sig) for a in todos):
                        break
                    partes.append(sig)
                for parte in partes:
                    if cualitativo:
                        palabra = re.search(r"(no reactivo|[a-z]{3,})", parte.strip(" :"))
                        if palabra and palabra.group(1) not in ("resultado", "valor", "unidad", "referencia"):
                            hallado = {**_base(p), "texto": palabra.group(1).capitalize()}
                            break
                        continue
                    limpio = _limpiar(parte)
                    numero = re.search(_NUMERO, limpio)
                    if numero:
                        valor = _a_numero(numero.group(1), limpio[numero.end():numero.end() + 15], p, clave)
                        if valor is not None:
                            hallado = {**_base(p), "valor": valor}
                        break
                if hallado or not cualitativo:
                    break
            if hallado:
                break
        if hallado:
            propuesta.append(hallado)
    return propuesta


def _parametros(solicitud_id: int) -> list[dict]:
    return db.leer("""
        SELECT d.detalle_id, t.nombre AS examen, pm.parametro_id, pm.nombre AS parametro, pm.unidad,
               pm.valor_ref_min, pm.valor_ref_max, pm.valor_ref_texto
        FROM {e}.solicitud_detalle d
        JOIN {e}.tipo_examen t ON t.tipo_examen_id = d.tipo_examen_id
        JOIN {e}.parametro_examen pm ON pm.tipo_examen_id = t.tipo_examen_id
        WHERE d.solicitud_id = ? AND d.estado NOT IN ('RESULTADO_LISTO', 'ANULADO') ORDER BY d.detalle_id, pm.orden""",
                   solicitud_id)


@bp.post("/solicitudes/<int:solicitud_id>/resultado-externo")
@requiere("PACIENTE", "MEDICO", "LABORATORISTA", "ADMIN")
def subir_resultado_externo(solicitud_id: int):
    """{nombre, contenido_base64}: guarda el PDF en MongoDB y devuelve los valores que se pudieron leer."""
    s = _solicitud(solicitud_id)
    if s["propio"]:
        raise ApiError("Esta solicitud se procesa en nuestro laboratorio; elija antes el laboratorio externo.",
                       409, "LABORATORIO_PROPIO")
    d = cuerpo()
    nombre = texto(d, "nombre", maximo=150)
    try:
        contenido = base64.b64decode(d.get("contenido_base64") or "", validate=True)
    except (ValueError, TypeError):
        raise ApiError("El archivo no llegó bien (base64 inválido).", 422, "ARCHIVO_INVALIDO")
    if not contenido.startswith(b"%PDF"):
        raise ApiError("El archivo debe ser un PDF.", 422, "ARCHIVO_INVALIDO")
    if len(contenido) > MAX_PDF:
        raise ApiError("El PDF no puede pasar de 5 MB.", 422, "ARCHIVO_GRANDE")
    try:
        from pypdf import PdfReader
        texto_pdf = "\n".join((pg.extract_text() or "") for pg in PdfReader(BytesIO(contenido)).pages)
    except Exception:
        texto_pdf = ""          # PDF escaneado o protegido: se guarda igual, sin valores leídos
    valores = leer_valores(texto_pdf, _parametros(solicitud_id))
    from bson.binary import Binary
    r = _documentos().insert_one({
        "solicitud_id": solicitud_id, "codigo": s["codigo"], "laboratorio": s["laboratorio"], "nombre_archivo": nombre,
        "contenido": Binary(contenido), "tamano": len(contenido), "subido_por": usuario_actual()["usuario_id"],
        "rol": rol_actual(), "fecha": datetime.now(timezone.utc), "valores_leidos": valores,
        "texto_leido": bool(texto_pdf.strip()),
    })
    db.ejecutar_sp("sp_auditar", usuario_id=usuario_actual()["usuario_id"], rol_actuante=rol_actual(),
                   accion="SUBIR_RESULTADO_EXTERNO", entidad="solicitud_examen", entidad_id=str(solicitud_id))
    # El laboratorio se entera de que hay un resultado externo por transcribir (aviso en su campana y correo).
    if rol_actual() == "PACIENTE":
        from .notificaciones import encolar
        for l in db.leer("SELECT l.persona_id FROM {e}.laboratorista l JOIN {e}.usuario u ON u.persona_id = l.persona_id "
                         "WHERE l.activo = ? AND u.activo = ?", True, True, contingencia=False):
            encolar(l["persona_id"], "RESULTADO_EXTERNO", f"Resultado externo por revisar - {s['codigo']}",
                    f"El paciente subió el PDF de {s['laboratorio']} para la solicitud {s['codigo']} "
                    f"({len(valores)} valores leídos). Revíselo y regístrelo en el sistema.")
    return jsonify(documento_id=str(r.inserted_id), valores=valores, texto_leido=bool(texto_pdf.strip())), 201


@bp.get("/solicitudes/<int:solicitud_id>/resultado-externo")
@requiere("PACIENTE", "MEDICO", "LABORATORISTA", "ADMIN")
def listar_resultados_externos(solicitud_id: int):
    _solicitud(solicitud_id)
    docs = _documentos().find({"solicitud_id": solicitud_id}, {"contenido": 0}).sort("fecha", -1)
    return jsonify([{**{k: v for k, v in d.items() if k != "_id"}, "documento_id": str(d["_id"]),
                     "fecha": d["fecha"].isoformat()} for d in docs])


@bp.get("/solicitudes/<int:solicitud_id>/resultado-externo/<documento_id>")
@requiere("PACIENTE", "MEDICO", "LABORATORISTA", "ADMIN")
def descargar_resultado_externo(solicitud_id: int, documento_id: str):
    _solicitud(solicitud_id)
    try:
        doc = _documentos().find_one({"_id": ObjectId(documento_id), "solicitud_id": solicitud_id})
    except Exception:
        doc = None
    if not doc:
        raise no_encontrado("El documento")
    return Response(bytes(doc["contenido"]), mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{doc["nombre_archivo"]}"'})
