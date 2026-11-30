"""Servicio de autenticación: registro de pacientes, login, consulta por cédula (BD + SRI) y perfil."""
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from flask import Blueprint, jsonify, request

from .. import config, db
from ..errores import ApiError
from ..seguridad import (_usuario_del_token, emitir_token, hash_password, requiere, usuario_actual, validar_password,
                         verificar_password)
from ..validacion import cedula, correo, cuerpo, fecha, nacimiento, nombre, telefono, texto

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

SQL_USUARIO = """
SELECT u.usuario_id, u.persona_id, u.email, u.password_hash, u.activo, u.intentos_fallidos, u.bloqueado_hasta,
       CONCAT(p.nombres, ' ', p.apellidos) AS nombre,
       pa.paciente_id, m.medico_id, l.laboratorista_id
FROM {e}.usuario u
JOIN {e}.persona p ON p.persona_id = u.persona_id
LEFT JOIN {e}.paciente pa ON pa.persona_id = u.persona_id
LEFT JOIN {e}.medico m ON m.persona_id = u.persona_id
LEFT JOIN {e}.laboratorista l ON l.persona_id = u.persona_id
WHERE u.email = ?
"""

SQL_ROLES = """
SELECT r.codigo FROM {e}.usuario_rol ur JOIN {e}.rol r ON r.rol_id = ur.rol_id
WHERE ur.usuario_id = ? ORDER BY r.rol_id
"""

SQL_PERMISOS = """
SELECT DISTINCT pe.codigo FROM {e}.usuario_rol ur
JOIN {e}.rol_permiso rp ON rp.rol_id = ur.rol_id
JOIN {e}.permiso pe ON pe.permiso_id = rp.permiso_id
WHERE ur.usuario_id = ? ORDER BY pe.codigo
"""


def _perfil(usuario_id: int, email: str | None = None) -> dict:
    u = db.leer_uno(SQL_USUARIO.replace("u.email = ?", "u.usuario_id = ?"), usuario_id) if email is None \
        else db.leer_uno(SQL_USUARIO, email)
    u["roles"] = [r["codigo"] for r in db.leer(SQL_ROLES, u["usuario_id"])]
    return u


@bp.post("/registro")
def registro():
    """Alta de paciente desde el portal (si la cédula ya existe, solo agrega el rol)."""
    d = cuerpo()
    password = texto(d, "password", maximo=72)
    validar_password(password)
    email = correo(d)
    paciente_id = db.ejecutar_sp(
        "sp_registrar_paciente", "paciente_id",
        cedula=cedula(texto(d, "cedula", maximo=10)), nombres=nombre(d, "nombres"),
        apellidos=nombre(d, "apellidos"), fecha_nacimiento=nacimiento(d),
        sexo=texto(d, "sexo", maximo=1).upper(), telefono=telefono(d), email=email,
        direccion=texto(d, "direccion", False, 250), password_hash=hash_password(password),
        tipo_sangre=texto(d, "tipo_sangre", False, 3), alergias=texto(d, "alergias", False, 500),
    )
    return jsonify(paciente_id=paciente_id, mensaje="Registro exitoso. Ya puede iniciar sesión."), 201


@bp.post("/login")
def login():
    d = cuerpo()
    email = texto(d, "email", maximo=150).lower()
    password = texto(d, "password", maximo=72)
    u = db.leer_uno(SQL_USUARIO, email)            # funciona también en contingencia
    en_azure = db.azure_disponible()
    ahora = datetime.now(timezone.utc).replace(tzinfo=None)

    if not u or not u["activo"]:
        raise ApiError("Correo o contraseña incorrectos.", 401, "CREDENCIALES")
    if u["bloqueado_hasta"] and u["bloqueado_hasta"] > ahora:
        raise ApiError("Cuenta bloqueada temporalmente por intentos fallidos.", 423, "CUENTA_BLOQUEADA")

    if not verificar_password(password, u["password_hash"]):
        if en_azure:
            intentos = u["intentos_fallidos"] + 1
            bloqueo = ahora + timedelta(minutes=config.MINUTOS_BLOQUEO) if intentos >= config.INTENTOS_LOGIN_MAX else None
            db.ejecutar("UPDATE dbo.usuario SET intentos_fallidos = ?, bloqueado_hasta = ?, updated_at = SYSUTCDATETIME() "
                        "WHERE usuario_id = ?", 0 if bloqueo else intentos, bloqueo, u["usuario_id"])
        raise ApiError("Correo o contraseña incorrectos.", 401, "CREDENCIALES")

    u["roles"] = [r["codigo"] for r in db.leer(SQL_ROLES, u["usuario_id"])]
    if not u["roles"]:
        raise ApiError("El usuario no tiene roles asignados.", 403, "SIN_ROLES")

    # En contingencia no se escribe (Supabase es solo lectura).
    if en_azure and db.azure_disponible():
        db.ejecutar("UPDATE dbo.usuario SET ultimo_login = SYSUTCDATETIME(), intentos_fallidos = 0, bloqueado_hasta = NULL "
                    "WHERE usuario_id = ?", u["usuario_id"])
        db.ejecutar_sp("sp_auditar", usuario_id=u["usuario_id"], accion="LOGIN", entidad="usuario",
                       entidad_id=str(u["usuario_id"]), ip_origen=request.headers.get("X-Real-IP", request.remote_addr),
                       instancia_api=config.INSTANCIA)

    return jsonify(token=emitir_token(u), expira_en_horas=config.JWT_HORAS, usuario=_publico(u))


@bp.get("/me")
@requiere()
def me():
    u = _perfil(usuario_actual()["usuario_id"])
    datos = _publico(u)
    datos["permisos"] = [p["codigo"] for p in db.leer(SQL_PERMISOS, u["usuario_id"])]
    return jsonify(datos)


def _publico(u: dict) -> dict:
    return {k: u[k] for k in ("usuario_id", "persona_id", "nombre", "email", "roles",
                              "paciente_id", "medico_id", "laboratorista_id")}


def _separar_nombre_sri(razon_social: str) -> tuple[str, str]:
    """El SRI devuelve 'APELLIDO1 APELLIDO2 NOMBRE1 NOMBRE2'. Separa apellidos y nombres en formato título."""
    limpio = re.sub(r"[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ' ]", " ", razon_social or "")
    partes = [w.capitalize() for w in limpio.split() if w]
    if len(partes) >= 4:
        return " ".join(partes[:2])[:50], " ".join(partes[2:])[:50]
    if len(partes) == 3:
        return " ".join(partes[:2])[:50], partes[2][:50]
    if len(partes) == 2:
        return partes[0][:50], partes[1][:50]
    return (" ".join(partes)[:50], "")


def _inferir_sexo(nombres: str) -> str | None:
    """Infiere M/F a partir del primer nombre cuando proviene del SRI (el usuario siempre puede cambiarlo)."""
    p = (nombres or "").strip().split()
    if not p:
        return None
    n = p[0].lower()
    femeninos = {"maria", "maría", "rosa", "ana", "sofia", "sofía", "carmen", "laura", "elena", "lucia", "lucía",
                 "patricia", "gabriela", "andrea", "valeria", "camila", "daniela", "fernanda", "paola", "veronica",
                 "verónica", "silvia", "monica", "mónica", "diana", "carolina", "natalia", "claudia", "alejandra"}
    masculinos = {"henry", "daniel", "pedro", "juan", "carlos", "luis", "jose", "josé", "jorge", "miguel", "andres",
                  "andrés", "diego", "fernando", "roberto", "ricardo", "alejandro", "david", "francisco", "javier",
                  "manuel", "marco", "marcos", "pablo", "rafael", "santiago", "sebastian", "sebastián", "victor", "víctor"}
    if n in femeninos:
        return "F"
    if n in masculinos:
        return "M"
    if n.endswith("a") and not n.endswith("ca"):
        return "F"
    if n.endswith("o"):
        return "M"
    return None


# ------------------------------ autocompletar por cédula (base propia o SRI) ------------------------------
_PERSONAL = {"LABORATORISTA", "MEDICO", "ADMIN"}
_SRI = "https://srienlinea.sri.gob.ec/sri-catastro-sujeto-servicio-internet/rest"
_CACHE_SRI: dict[str, tuple[float, dict]] = {}       # ruc -> (hora, respuesta): 1 h, evita repetir consultas al SRI
_CONSULTAS: dict[str, list[float]] = {}               # ip -> horas de sus consultas (límite sin sesión de personal)
MAX_CONSULTAS_MINUTO = 15


def _rol_personal() -> str | None:
    """Rol del personal si la petición trae un token válido de laboratorista, médico o administrador."""
    if not request.headers.get("Authorization", "").startswith("Bearer "):
        return None
    try:
        u = _usuario_del_token()
    except ApiError:
        return None
    rol = request.headers.get("X-Rol-Activo")
    roles = set(u.get("roles") or [])
    if rol:
        return rol if rol in roles and rol in _PERSONAL else None
    return next((r for r in ("ADMIN", "MEDICO", "LABORATORISTA") if r in roles), None)


def _identificacion_valida(ident: str) -> bool:
    """Cédula (10) con dígito verificador o RUC (13): persona natural (cédula + 001), sociedad (9) o pública (6)."""
    if not ident.isdigit() or len(ident) not in (10, 13) or not 1 <= int(ident[:2]) <= 24:
        return False
    if len(ident) == 13 and ident[2] in "69":
        return ident[10:] != "000"
    try:
        cedula(ident[:10])
    except ApiError:
        return False
    return len(ident) == 10 or ident[10:] == "001"


def _limite_superado() -> bool:
    ip = request.headers.get("X-Real-IP", request.remote_addr or "?")
    ahora = time.time()
    recientes = [t for t in _CONSULTAS.get(ip, []) if ahora - t < 60]
    recientes.append(ahora)
    _CONSULTAS[ip] = recientes
    if len(_CONSULTAS) > 5000:                       # no crecer sin límite
        _CONSULTAS.clear()
    return len(recientes) > MAX_CONSULTAS_MINUTO


def _consultar_sri(ident: str) -> dict | None:
    """Catastro público del SRI (contribuyente y su establecimiento matriz). Si el SRI no responde, None."""
    ruc = ident if len(ident) == 13 else f"{ident}001"
    guardado = _CACHE_SRI.get(ruc)
    if guardado and time.time() - guardado[0] < 3600:
        return guardado[1]
    cab = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    try:
        r = requests.get(f"{_SRI}/ConsolidadoContribuyente/obtenerPorNumerosRuc", params={"ruc": ruc}, headers=cab, timeout=3.5)
        if r.status_code != 200 or not r.text.strip():
            return None
        datos = r.json()
    except (requests.RequestException, ValueError):
        return None
    item = datos[0] if isinstance(datos, list) and datos else (datos if isinstance(datos, dict) else {})
    razon = " ".join(str(item.get("razonSocial") or "").split())
    if not razon:
        resultado = {"encontrado": False}
    else:
        natural = int(ruc[2]) < 6
        apellidos, nombres = _separar_nombre_sri(razon) if natural else ("", "")
        direccion = None
        try:
            e = requests.get(f"{_SRI}/Establecimiento/consultarPorNumeroRuc", params={"numeroRuc": ruc}, headers=cab, timeout=2.5)
            ests = e.json() if e.status_code == 200 and e.text.strip() else []
            if isinstance(ests, list) and ests:
                mat = next((x for x in ests if x.get("matriz") == "SI" and x.get("direccionCompleta")), ests[0])
                bruta = str(mat.get("direccionCompleta") or "").strip()
                if bruta:
                    direccion = " / ".join(" ".join(w.capitalize() for w in parte.split()) for parte in bruta.split("/"))[:250]
        except (requests.RequestException, ValueError):
            pass
        resultado = {
            "encontrado": True, "fuente": "sri", "ruc": ruc, "nombres": nombres, "apellidos": apellidos,
            "nombre_completo": f"{nombres} {apellidos}".strip() if natural else razon,
            "direccion": direccion,
            # Solo una sugerencia a partir del primer nombre: el formulario la deja para que el usuario la confirme.
            "sexo": _inferir_sexo(nombres) if natural else None,
            "actividad": item.get("actividadEconomicaPrincipal"), "estado_ruc": item.get("estadoContribuyenteRuc"),
        }
    if len(_CACHE_SRI) > 2000:
        _CACHE_SRI.clear()
    _CACHE_SRI[ruc] = (time.time(), resultado)
    return resultado


@bp.get("/cedula/<identificacion>")
def consultar_cedula(identificacion: str):
    """Autocompletado por cédula (10 dígitos) o RUC (13 dígitos).

    - Personal (laboratorista, médico o administrador con sesión): primero la base propia (o Supabase en
      contingencia); si la persona no está, el catastro público del SRI.
    - Sin sesión o como paciente: SOLO el SRI, que es información pública. Los datos de la base (fecha de
      nacimiento, teléfono, correo, dirección) nunca se entregan a quien no es del personal, y hay un límite
      de consultas por minuto para que no se use para recorrer cédulas.
    """
    ident = (identificacion or "").strip()
    if not (ident.isdigit() and len(ident) in (10, 13)):
        return jsonify(encontrado=False, motivo="IDENTIFICACION_INVALIDA")
    personal = _rol_personal()
    if not personal and _limite_superado():
        raise ApiError("Demasiadas consultas seguidas. Espere un minuto e intente de nuevo.", 429, "DEMASIADAS_CONSULTAS")
    ci = ident[:10]
    if personal:
        p = db.leer_uno("SELECT nombres, apellidos, fecha_nacimiento, sexo, telefono, direccion, email "
                        "FROM {e}.persona WHERE cedula = ?", ci)
        if p:
            return jsonify(encontrado=True, fuente="laboratorio", cedula=ci, nombres=p["nombres"], apellidos=p["apellidos"],
                           nombre_completo=f"{p['nombres']} {p['apellidos']}".strip(), fecha_nacimiento=p["fecha_nacimiento"],
                           sexo=p["sexo"], telefono=p["telefono"], direccion=p["direccion"], email=p["email"])
    # Al SRI solo va una identificación válida (dígito verificador incluido).
    if not _identificacion_valida(ident):
        return jsonify(encontrado=False, cedula=ci, motivo="IDENTIFICACION_INVALIDA")
    sri = _consultar_sri(ident)
    if sri is None:
        return jsonify(encontrado=False, cedula=ci, motivo="SRI_NO_DISPONIBLE")
    return jsonify(**sri, cedula=ci)
