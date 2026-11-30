"""Prueba exploratoria por el dominio público: todos los endpoints con todos los roles.

1. Permisos: cada endpoint con cada rol (y sin sesión) responde 401/403 cuando no le toca y no lo bloquea cuando sí.
2. Datos ajenos: un paciente no ve ni toca lo de otro; un médico no entra a la consulta de otro;
   el laboratorio no ve datos clínicos (recetas, notas de consulta).
3. Entradas inválidas: cuerpos vacíos, tipos equivocados, ids inexistentes, textos enormes, emojis,
   fechas mal escritas: siempre 4xx, nunca 500.
4. Casos límite de los flujos: repetir, cancelar dos veces, recetar sin pagar, resultados sin pagar...
Cualquier 500 es un fallo. Al final se listan los fallos encontrados.
"""
import base64
import json
from datetime import date, timedelta

import requests

D = "https://labclinico-uta.duckdns.org"
R, FALLOS, ERRORES_500 = [], [], []


def login(email):
    return requests.post(D + "/api/auth/login", json={"email": email, "password": "Lab2026*"}, timeout=60).json()["token"]


USUARIOS = {
    "PACIENTE": ("sofia.navarrete@correo.test", "PACIENTE"),
    "PACIENTE2": ("pedro.castillo@correo.test", "PACIENTE"),
    "MEDICO": ("jvillacis@labclinico.test", "MEDICO"),
    "MEDICO2": ("msanchez@labclinico.test", "MEDICO"),
    "LABORATORISTA": ("lparedes@labclinico.test", "LABORATORISTA"),
    "ADMIN": ("admin@labclinico.test", "ADMIN"),
}
TOK = {k: login(e) for k, (e, _) in USUARIOS.items()}


def llamar(metodo, ruta, quien=None, rol=None, **kw):
    h = {}
    if quien:
        h["Authorization"] = f"Bearer {TOK[quien]}"
        h["X-Rol-Activo"] = rol or USUARIOS[quien][1]
    try:
        r = requests.request(metodo, D + ruta, headers=h, timeout=60, **kw)
    except requests.RequestException as e:
        ERRORES_500.append(f"{metodo} {ruta} ({quien}): sin respuesta {e}")
        return None
    if r.status_code >= 500:
        ERRORES_500.append(f"{metodo} {ruta} ({quien}): {r.status_code} {r.text[:160]}")
    return r


def ok(cond, msg, extra=""):
    R.append(bool(cond))
    if not cond:
        FALLOS.append(f"{msg}  {extra}")
    print(("OK    " if cond else "FALLA ") + msg + (f"  {extra}" if extra else ""))


def js(r):
    try:
        return r.json()
    except ValueError:
        return {}


def pagar(quien, solicitud_id):
    p = js(llamar("POST", "/api/pagos/transferencia", quien, json={"solicitud_id": solicitud_id}))
    return js(llamar("POST", f"/api/pagos/{p['pago_id']}/confirmar-transferencia", "ADMIN", json={"aprobado": True}))


# ======================================================================
# Datos de prueba: una consulta pagada de Sofía con el Dr. Villacís, exámenes pagados de Sofía con
# resultados, y una solicitud de Pedro (para probar acceso a datos ajenos).
# ======================================================================
hoy = date.today()
medicos = js(llamar("GET", "/api/citas/medicos"))
vill = next(m for m in medicos if "Villac" in m["nombre"])
sanc = next(m for m in medicos if "Villac" not in m["nombre"])
libres = js(llamar("GET", "/api/citas/franjas", params={"medico_id": vill["medico_id"], "dias": 60}))
lejanas = [f for f in libres if f["fecha"] >= (hoy + timedelta(days=3)).isoformat()]
for i, f in enumerate(lejanas):
    consulta = js(llamar("POST", "/api/citas", "PACIENTE", json={"franja_id": f["franja_id"], "tipo": "CONSULTA",
                                                                "motivo": "Revisión exploratoria"}))
    if "cita_id" in consulta:
        lejanas = lejanas[i:]
        break
pagar("PACIENTE", consulta["solicitud_id"])
catalogo = js(llamar("GET", "/api/examenes/catalogo"))
glucosa = next(t for t in catalogo if "Glucosa" in t["nombre"])
sucursales = [l for l in js(llamar("GET", "/api/laboratorios")) if l["propio"]]
matriz = sucursales[0]
turnos = js(llamar("GET", "/api/citas/franjas", params={"laboratorio_id": matriz["laboratorio_id"], "dias": 20}))
# Un turno donde la paciente aún no tenga cita (las corridas anteriores dejan las suyas).
for turno in (t for t in turnos if t["fecha"] >= (hoy + timedelta(days=2)).isoformat()):
    sol = js(llamar("POST", "/api/solicitudes", "PACIENTE", json={"examenes": [glucosa["tipo_examen_id"]], "franja_id": turno["franja_id"]}))
    if "solicitud_id" in sol:
        break
pago_sol = pagar("PACIENTE", sol["solicitud_id"])
sol_pedro = js(llamar("POST", "/api/solicitudes", "PACIENTE2", json={"examenes": [glucosa["tipo_examen_id"]]}))
detalle = js(llamar("GET", f"/api/solicitudes/{sol['solicitud_id']}", "LABORATORISTA"))["examenes"][0]
print(f"Datos: consulta {consulta['cita_id']} ({consulta['solicitud_codigo']}), exámenes {sol['codigo']}, Pedro {sol_pedro['codigo']}\n")

CITA, SOLC, SOL, SOLP = consulta["cita_id"], consulta["solicitud_id"], sol["solicitud_id"], sol_pedro["solicitud_id"]
PAGO = pago_sol["pago_id"]

# ======================================================================
# 1. Permisos: (método, ruta, roles permitidos, cuerpo). Las escrituras solo se prueban con roles NO permitidos.
# ======================================================================
print("== 1. Permisos por rol")
ROLES = ["PACIENTE", "MEDICO", "LABORATORISTA", "ADMIN"]
LECTURAS = [
    ("GET", "/api/auth/me", ROLES),
    ("GET", f"/api/citas/{CITA}", ["MEDICO", "LABORATORISTA", "ADMIN"]),
    ("GET", f"/api/citas/{CITA}/nota", ["MEDICO"]),
    ("GET", "/api/citas/mias", ["PACIENTE"]),
    ("GET", f"/api/citas/{CITA}/cancelacion", ["PACIENTE", "ADMIN"]),
    ("GET", "/api/citas/agenda", ["LABORATORISTA", "MEDICO", "ADMIN"]),
    ("GET", "/api/citas/horario", ["MEDICO", "ADMIN"]),
    ("GET", "/api/conocimiento/sugerencias", ["MEDICO", "LABORATORISTA", "ADMIN"]),
    ("GET", "/api/conocimiento/reglas", ["MEDICO", "ADMIN"]),
    ("GET", "/api/conocimiento/diagnosticos", ["MEDICO", "ADMIN", "LABORATORISTA"]),
    ("GET", "/api/solicitudes/mias", ["PACIENTE"]),
    ("GET", "/api/solicitudes", ["LABORATORISTA", "MEDICO", "ADMIN"]),
    ("GET", f"/api/solicitudes/{SOL}", ROLES),
    ("GET", f"/api/solicitudes/{SOL}/pdf", ROLES),
    ("GET", f"/api/solicitudes/{SOL}/resultado-externo", ROLES),
    ("GET", "/api/notificaciones", ["ADMIN"]),
    ("GET", "/api/notificaciones/mias", ROLES),
    ("GET", f"/api/pagos/factura/{SOL}", ["PACIENTE", "LABORATORISTA", "ADMIN"]),
    ("GET", "/api/pagos/mios", ["PACIENTE"]),
    ("GET", "/api/pagos", ["ADMIN"]),
    ("GET", f"/api/pagos/{PAGO}", ["PACIENTE", "ADMIN"]),
    ("GET", "/api/medicamentos", ["MEDICO", "ADMIN"]),
    ("GET", f"/api/recetas/solicitud/{SOLC}", ["MEDICO", "PACIENTE"]),
    ("GET", "/api/tratamientos/mios", ["PACIENTE"]),
    ("GET", f"/api/tratamientos?paciente_id={consulta['paciente_id']}", ["MEDICO"]),
    ("GET", "/api/usuarios", ["ADMIN"]),
    ("GET", "/api/pacientes", ["LABORATORISTA", "MEDICO", "ADMIN"]),
    ("GET", "/api/reportes/ingresos", ["ADMIN"]),
    ("GET", "/api/reportes/examenes", ["ADMIN", "MEDICO"]),
    ("GET", "/api/auditoria", ["ADMIN"]),
    ("GET", "/api/auditoria/acciones", ["ADMIN"]),
]
ESCRITURAS = [
    ("POST", "/api/citas", ["PACIENTE"]),
    ("POST", "/api/citas/control", ["MEDICO"]),
    ("PUT", f"/api/citas/{CITA}/nota", ["MEDICO"]),
    ("POST", f"/api/citas/{CITA}/atender", ["MEDICO", "LABORATORISTA", "ADMIN"]),
    ("DELETE", f"/api/citas/{CITA}", ["PACIENTE", "ADMIN"]),
    ("POST", "/api/citas/franjas", ["ADMIN"]),
    ("POST", "/api/citas/horario", ["MEDICO", "ADMIN"]),
    ("POST", "/api/citas/horario/quitar", ["MEDICO", "ADMIN"]),
    ("DELETE", "/api/citas/franjas/999999", ["MEDICO", "ADMIN"]),
    ("POST", f"/api/citas/{CITA}/reprogramar", ["PACIENTE", "ADMIN"]),
    ("POST", "/api/conocimiento/sugerencias/999999/responder", ["MEDICO"]),
    ("POST", "/api/conocimiento/reglas", ["ADMIN"]),
    ("PATCH", "/api/conocimiento/reglas/999999", ["ADMIN"]),
    ("POST", "/api/examenes/catalogo", ["ADMIN"]),
    ("POST", "/api/solicitudes", ["PACIENTE", "MEDICO", "LABORATORISTA"]),
    ("PUT", f"/api/solicitudes/{SOL}/turno", ["PACIENTE", "LABORATORISTA", "ADMIN"]),
    ("POST", "/api/resultados", ["LABORATORISTA"]),
    ("POST", "/api/solicitudes/detalle/999999/muestra", ["LABORATORISTA"]),
    ("POST", "/api/laboratorios", ["ADMIN"]),
    ("PUT", "/api/laboratorios/999999", ["ADMIN"]),
    ("PATCH", "/api/laboratorios/999999", ["ADMIN"]),
    ("POST", "/api/descuentos", ["ADMIN"]),
    ("PATCH", "/api/descuentos/999999", ["ADMIN"]),
    ("POST", "/api/notificaciones/procesar", ["ADMIN"]),
    ("POST", "/api/notificaciones/prueba", ["ADMIN"]),
    ("POST", "/api/pagos/checkout", ["PACIENTE"]),
    ("POST", "/api/pagos/ventanilla", ["LABORATORISTA", "ADMIN"]),
    ("POST", "/api/pagos/transferencia", ["PACIENTE"]),
    ("POST", "/api/pagos/999999/confirmar-transferencia", ["ADMIN"]),
    ("POST", f"/api/pagos/{PAGO}/reembolso", ["ADMIN"]),
    ("POST", "/api/medicamentos", ["ADMIN"]),
    ("PUT", f"/api/recetas/solicitud/{SOLC}", ["MEDICO"]),
    ("POST", "/api/tratamientos", ["MEDICO"]),
    ("PATCH", "/api/tratamientos/999999", ["MEDICO"]),
    ("POST", "/api/observaciones", ["MEDICO"]),
    ("POST", "/api/usuarios", ["ADMIN"]),
    ("POST", "/api/usuarios/999999/roles", ["ADMIN"]),
    ("PUT", "/api/usuarios/999999/sucursal", ["ADMIN"]),
    ("PATCH", "/api/usuarios/999999", ["ADMIN"]),
    ("POST", "/api/usuarios/999999/clave", ["ADMIN"]),
    ("POST", "/api/pacientes", ["LABORATORISTA", "MEDICO", "ADMIN"]),
]
QUIEN = {"PACIENTE": "PACIENTE", "MEDICO": "MEDICO2", "LABORATORISTA": "LABORATORISTA", "ADMIN": "ADMIN"}
malos = []
for metodo, ruta, permitidos in LECTURAS + ESCRITURAS:
    escritura = (metodo, ruta, permitidos) in ESCRITURAS
    r = llamar(metodo, ruta, json={} if metodo != "GET" else None)
    if r is not None and r.status_code != 401:
        malos.append(f"{metodo} {ruta} sin sesión -> {r.status_code}")
    for rol in ROLES:
        if escritura and rol in permitidos:
            continue
        # Médico: el de lecturas sobre la consulta es el dueño (Villacís); el resto, el otro médico.
        quien = "MEDICO" if (rol == "MEDICO" and not escritura) else QUIEN[rol]
        r = llamar(metodo, ruta, quien, json={} if metodo != "GET" else None)
        if r is None:
            continue
        negado = r.status_code in (401, 403)
        if (rol in permitidos) == negado:
            malos.append(f"{metodo} {ruta} como {rol} -> {r.status_code} {r.text[:90]}")
ok(not malos, f"1a. matriz de permisos ({len(LECTURAS) + len(ESCRITURAS)} endpoints x 5)", "\n      " + "\n      ".join(malos))
r = llamar("GET", "/api/auth/me", "MEDICO", rol="ADMIN")
ok(r.status_code == 403, "1b. un rol que el usuario no tiene en X-Rol-Activo: 403", str(r.status_code))
r = requests.get(D + "/api/auth/me", headers={"Authorization": "Bearer abc.def.ghi"}, timeout=60)
ok(r.status_code == 401, "1c. token falso: 401", str(r.status_code))

# ======================================================================
# 2. Datos ajenos
# ======================================================================
print("\n== 2. Datos de otros pacientes y de otros médicos")
ajenos = [
    ("GET", f"/api/solicitudes/{SOL}", "PACIENTE2", None),
    ("GET", f"/api/solicitudes/{SOL}/pdf", "PACIENTE2", None),
    ("GET", f"/api/pagos/factura/{SOL}", "PACIENTE2", None),
    ("GET", f"/api/pagos/{PAGO}", "PACIENTE2", None),
    ("GET", f"/api/citas/{CITA}/cancelacion", "PACIENTE2", None),
    ("DELETE", f"/api/citas/{CITA}", "PACIENTE2", None),
    ("POST", f"/api/citas/{CITA}/reprogramar", "PACIENTE2", {"franja_id": lejanas[1]["franja_id"]}),
    ("PUT", f"/api/solicitudes/{SOL}/turno", "PACIENTE2", {"franja_id": turno["franja_id"]}),
    ("PUT", f"/api/solicitudes/{SOL}/laboratorio", "PACIENTE2", {"laboratorio_id": matriz["laboratorio_id"]}),
    ("GET", f"/api/solicitudes/{SOL}/resultado-externo", "PACIENTE2", None),
    ("POST", f"/api/solicitudes/{SOL}/resultado-externo", "PACIENTE2", {"nombre": "x.pdf", "contenido_base64": "JVBERi0="}),
    ("POST", "/api/pagos/checkout", "PACIENTE2", {"solicitud_id": SOLC}),
    ("POST", "/api/pagos/transferencia", "PACIENTE2", {"solicitud_id": SOLC}),
    ("GET", f"/api/recetas/solicitud/{SOLC}", "PACIENTE2", None),
    ("GET", f"/api/citas/{CITA}", "MEDICO2", None),
    ("GET", f"/api/citas/{CITA}/nota", "MEDICO2", None),
    ("PUT", f"/api/citas/{CITA}/nota", "MEDICO2", {"motivo": "intruso"}),
    ("POST", f"/api/citas/{CITA}/atender", "MEDICO2", {}),
    ("POST", "/api/citas/horario/quitar", "MEDICO2", {"fechas": [lejanas[0]["fecha"]]}),
]
for metodo, ruta, quien, cuerpo in ajenos:
    r = llamar(metodo, ruta, quien, json=cuerpo)
    ok(r is not None and r.status_code in (403, 404) or (ruta.endswith("/quitar") and js(r).get("quitados") == 0),
       f"2. {quien} no puede {metodo} {ruta}", f"-> {r.status_code if r is not None else '-'} {r.text[:80] if r is not None else ''}")
# El laboratorio no ve datos clínicos.
r = llamar("GET", f"/api/recetas/solicitud/{SOLC}", "LABORATORISTA")
ok(r.status_code == 403, "2b. el laboratorio no ve recetas", str(r.status_code))
r = llamar("GET", f"/api/citas/{CITA}/nota", "LABORATORISTA")
ok(r.status_code == 403, "2c. el laboratorio no ve la nota de la consulta", str(r.status_code))
r = llamar("GET", f"/api/tratamientos?paciente_id={consulta['paciente_id']}", "LABORATORISTA")
ok(r.status_code == 403, "2d. el laboratorio no ve tratamientos", str(r.status_code))
lista = js(llamar("GET", "/api/solicitudes/mias", "PACIENTE2"))
ok(all(s["paciente_id"] != consulta["paciente_id"] for s in lista), "2e. 'mis solicitudes' no trae las de otro paciente")
ag = js(llamar("GET", "/api/citas/agenda", "MEDICO2", params={"fecha": consulta["fecha"]}))
ok(all(c["medico_id"] == sanc["medico_id"] for c in ag), "2f. la agenda del médico solo trae sus consultas")

# ======================================================================
# 3. Entradas inválidas: nunca 500
# ======================================================================
print("\n== 3. Entradas inválidas")
basura = [None, [], "texto", {"x": 1}, {"franja_id": "abc"}, {"franja_id": -1}, {"franja_id": 10 ** 20},
          {"examenes": "no-lista"}, {"examenes": [None]}, {"examenes": [10 ** 12]}, {"solicitud_id": 1.5},
          {"motivo": "\U0001F600" * 5}, {"motivo": "a" * 5000}, {"desde": "2026-13-45", "hasta": "ayer"},
          {"porcentaje": "mucho"}, {"fechas": ["no-fecha"]}, {"bloques": "x", "fechas": [hoy.isoformat()]}]
objetivos = [("POST", "/api/citas", "PACIENTE"), ("POST", "/api/solicitudes", "PACIENTE"),
             ("POST", "/api/pagos/checkout", "PACIENTE"), ("POST", "/api/citas/horario", "MEDICO"),
             ("POST", "/api/citas/horario/quitar", "MEDICO"), ("POST", "/api/descuentos", "ADMIN"),
             ("POST", "/api/laboratorios", "ADMIN"), ("POST", "/api/usuarios", "ADMIN"),
             ("POST", "/api/resultados", "LABORATORISTA"), ("PUT", f"/api/recetas/solicitud/{SOLC}", "MEDICO"),
             ("PUT", f"/api/citas/{CITA}/nota", "MEDICO"), ("POST", "/api/citas/franjas", "ADMIN"),
             ("POST", f"/api/citas/{CITA}/reprogramar", "PACIENTE"), ("PUT", f"/api/solicitudes/{SOL}/turno", "PACIENTE"),
             ("POST", "/api/observaciones", "MEDICO"), ("POST", "/api/tratamientos", "MEDICO"),
             ("POST", "/api/conocimiento/reglas", "ADMIN"), ("POST", "/api/medicamentos", "ADMIN"),
             ("POST", "/api/auth/registro", None), ("POST", "/api/auth/login", None), ("POST", "/api/pacientes", "LABORATORISTA"),
             ("POST", "/api/pagos/ventanilla", "LABORATORISTA"), ("POST", "/api/citas/control", "MEDICO"),
             ("POST", f"/api/solicitudes/{SOL}/resultado-externo", "PACIENTE")]
antes = len(ERRORES_500)
for metodo, ruta, quien in objetivos:
    for b in basura:
        llamar(metodo, ruta, quien, json=b)
    # Cuerpo que no es JSON.
    h = {"Content-Type": "application/json"}
    if quien:
        h.update({"Authorization": f"Bearer {TOK[quien]}", "X-Rol-Activo": USUARIOS[quien][1]})
    r = requests.request(metodo, D + ruta, headers=h, data="{no es json", timeout=60)
    if r.status_code >= 500:
        ERRORES_500.append(f"{metodo} {ruta}: JSON mal formado -> {r.status_code}")
parametros = [("/api/citas/franjas", {"desde": "xx"}), ("/api/citas/franjas", {"dias": "-5"}), ("/api/citas/franjas", {"medico_id": "abc"}),
              ("/api/citas/dias-libres", {"laboratorio_id": "x"}), ("/api/citas/agenda", {"fecha": "31-02-2026"}),
              ("/api/solicitudes", {"desde": "nada"}), ("/api/pagos", {"desde": "2026-99-99"}), ("/api/auditoria", {"pagina": "-1"}),
              ("/api/usuarios", {"pagina": "abc"}), ("/api/reportes/ingresos", {"desde": "x", "hasta": "y"}),
              ("/api/solicitudes", {"cedula": "' OR 1=1 --"}), ("/api/pacientes", {"cedula": "'; DROP TABLE x;--"})]
quien_param = {"/api/citas/agenda": "MEDICO", "/api/solicitudes": "LABORATORISTA", "/api/pagos": "ADMIN", "/api/auditoria": "ADMIN",
               "/api/usuarios": "ADMIN", "/api/reportes/ingresos": "ADMIN", "/api/pacientes": "LABORATORISTA"}
for ruta, p in parametros:
    llamar("GET", ruta, quien_param.get(ruta), params=p)
for ruta, quien in [("/api/solicitudes/0", "ADMIN"), ("/api/solicitudes/99999999999", "ADMIN"), ("/api/citas/99999999999", "ADMIN"),
                    ("/api/pagos/99999999999", "ADMIN"), ("/api/solicitudes/99999999/pdf", "ADMIN"), ("/api/pagos/factura/99999999", "ADMIN"),
                    (f"/api/solicitudes/{SOL}/resultado-externo/noesunid", "PACIENTE"),
                    (f"/api/solicitudes/{SOL}/resultado-externo/0123456789abcdef01234567", "PACIENTE"),
                    ("/api/conocimiento/guias/no-existe", "MEDICO"), ("/api/recetas/99999999/pdf", "MEDICO")]:
    llamar("GET", ruta, quien)
r = requests.post(D + "/soap", data="<no-xml", headers={"Content-Type": "text/xml"}, timeout=60)
if r.status_code >= 500 and "Fault" not in r.text:
    ERRORES_500.append(f"POST /soap XML mal formado -> {r.status_code}")
r = requests.post(D + "/api/pagos/webhook", data="{}", headers={"Stripe-Signature": "t=1,v1=x"}, timeout=60)
ok(r.status_code == 400, "3a. webhook de Stripe con firma falsa: 400", str(r.status_code))
nuevos = ERRORES_500[antes:]
ok(not nuevos, f"3b. {len(objetivos) * (len(basura) + 1) + len(parametros) + 12} entradas inválidas sin ningún error 500",
   "\n      " + "\n      ".join(nuevos[:15]))

# ======================================================================
# 4. Casos límite de los flujos
# ======================================================================
print("\n== 4. Casos límite")
r = llamar("POST", "/api/citas", "PACIENTE", json={"franja_id": lejanas[0]["franja_id"], "tipo": "CONSULTA"})
ok(r.status_code in (409, 422), "4a. no se reserva dos veces el mismo turno", str(r.status_code))
r = llamar("POST", f"/api/citas/{CITA}/reprogramar", "PACIENTE", json={"franja_id": consulta["franja_id"]})
ok(r.status_code in (409, 422), "4b. reagendar al mismo horario: rechazado", str(r.status_code))
r = llamar("POST", f"/api/citas/{CITA}/reprogramar", "PACIENTE", json={"franja_id": turno["franja_id"]})
ok(r.status_code in (409, 422), "4c. una consulta no se pasa a un turno de laboratorio", str(r.status_code))
r = llamar("POST", "/api/pagos/checkout", "PACIENTE", json={"solicitud_id": SOL})
ok(r.status_code == 409, "4d. no se paga dos veces lo ya pagado", str(r.status_code))
r = llamar("PUT", f"/api/solicitudes/{SOL}/turno", "PACIENTE", json={"franja_id": turno["franja_id"]})
ok(r.status_code == 409, "4e. una solicitud con turno no toma otro", str(r.status_code))
r = llamar("PUT", f"/api/solicitudes/{SOL}/laboratorio", "PACIENTE", json={"laboratorio_id": 2})
ok(r.status_code == 409, "4f. pagada, ya no se cambia de laboratorio", str(r.status_code))
r = llamar("POST", "/api/resultados", "LABORATORISTA", json={"detalle_id": js(llamar("GET", f"/api/solicitudes/{SOLP}", "LABORATORISTA"))["examenes"][0]["detalle_id"],
                                                             "valores": [{"parametro_id": glucosa["parametros"][0]["parametro_id"], "valor": 90}]})
ok(r.status_code in (409, 422), "4g. no se registran resultados de una solicitud sin pagar", str(r.status_code))
r = llamar("POST", "/api/resultados", "LABORATORISTA", json={"detalle_id": detalle["detalle_id"],
                                                             "valores": [{"parametro_id": glucosa["parametros"][0]["parametro_id"], "valor": 95}]})
ok(r.status_code == 201, "4h. resultado de la solicitud pagada", str(r.status_code))
r = llamar("POST", "/api/resultados", "LABORATORISTA", json={"detalle_id": detalle["detalle_id"],
                                                             "valores": [{"parametro_id": glucosa["parametros"][0]["parametro_id"], "valor": 96}]})
ok(r.status_code in (409, 422), "4i. no se registra dos veces el mismo resultado", str(r.status_code))
r = llamar("POST", "/api/resultados", "LABORATORISTA", json={"detalle_id": detalle["detalle_id"], "valores": [{"parametro_id": 999999, "valor": 1}]})
ok(r.status_code in (404, 409, 422), "4j. parámetro que no es del examen: rechazado", str(r.status_code))
s = js(llamar("GET", f"/api/solicitudes/{SOL}", "PACIENTE"))
ok(abs(sum(float(e["precio_unitario"]) for e in s["examenes"]) - float(s["total"])) < 0.01, "4k. el total es la suma de los exámenes",
   f"{s['total']}")
ok(s["estado"] == "COMPLETADA" and s["examenes"][0]["valores"][0]["nivel"] in ("NORMAL", "ALTO", "BAJO"),
   "4l. con todos sus resultados la solicitud queda COMPLETADA", s["estado"])
pdf = llamar("GET", f"/api/solicitudes/{SOL}/pdf", "PACIENTE")
ok(pdf.content[:4] == b"%PDF", "4m. el paciente descarga el PDF de resultados")
fac = llamar("GET", f"/api/pagos/factura/{SOL}", "PACIENTE")
xml = llamar("GET", f"/api/pagos/factura/{SOL}?formato=xml", "PACIENTE")
ok(fac.content[:4] == b"%PDF" and xml.text.lstrip().startswith("<?xml"), "4n. factura en PDF y XML")
# Receta y nota.
r = llamar("PUT", f"/api/recetas/solicitud/{SOLP}", "MEDICO", json={"items": [{"nombre": "Paracetamol"}]})
ok(r.status_code in (409, 422), "4o. no se receta sobre exámenes sin resultados", str(r.status_code))
r = llamar("PUT", f"/api/recetas/solicitud/{SOLC}", "MEDICO", json={"items": []})
ok(r.status_code == 422, "4p. receta sin medicamentos: 422", str(r.status_code))
r = llamar("PUT", f"/api/recetas/solicitud/{SOLC}", "MEDICO", json={"diagnostico": "J06.9 Infección respiratoria aguda",
                                                                     "items": [{"nombre": "Ibuprofeno 400 mg", "indicaciones": "cada 8 h"}]})
ok(r.status_code == 200, "4q. receta sobre la consulta pagada", str(r.status_code))
rp = llamar("GET", f"/api/recetas/{js(r).get('receta_id')}/pdf", "PACIENTE")
ok(rp.status_code == 200 and rp.content[:4] == b"%PDF", "4r. el paciente descarga su receta en PDF")
rp2 = llamar("GET", f"/api/recetas/{js(r).get('receta_id')}/pdf", "PACIENTE2")
ok(rp2.status_code == 403, "4s. otro paciente no descarga esa receta", str(rp2.status_code))
r = llamar("PUT", f"/api/citas/{CITA}/nota", "MEDICO", json={})
ok(r.status_code == 422, "4t. nota vacía: 422", str(r.status_code))
# Control: el médico no se agenda a sí mismo como paciente.
yo = js(llamar("GET", "/api/auth/me", "MEDICO"))
r = llamar("POST", "/api/citas/control", "MEDICO", json={"paciente_id": yo.get("paciente_id") or 0, "franja_id": lejanas[2]["franja_id"]})
ok(r.status_code in (403, 404, 422), "4u. el médico no se agenda un control a sí mismo", str(r.status_code))
# Cancelar dos veces y reembolsos.
cot = js(llamar("GET", f"/api/citas/{CITA}/cancelacion", "PACIENTE"))
r = llamar("DELETE", f"/api/citas/{CITA}", "PACIENTE")
ok(r.status_code == 200 and abs(js(r).get("reembolso", 0) - cot.get("reembolso", -1)) < 0.01,
   "4v. cancelar la consulta pagada devuelve lo anunciado", f"{js(r).get('mensaje')}")
r = llamar("DELETE", f"/api/citas/{CITA}", "PACIENTE")
ok(r.status_code == 409, "4w. cancelar dos veces: 409", str(r.status_code))
r = llamar("PUT", f"/api/recetas/solicitud/{SOLC}", "MEDICO", json={"items": [{"nombre": "X"}]})
ok(r.status_code in (409, 422), "4x. no se receta sobre una consulta cancelada", str(r.status_code))
r = llamar("POST", f"/api/pagos/{PAGO}/reembolso", "ADMIN", json={"monto": 9999, "motivo": "prueba"})
ok(r.status_code == 422, "4y. reembolso mayor a lo pagado: 422", str(r.status_code))
# Administración.
admin = js(llamar("GET", "/api/auth/me", "ADMIN"))
r = llamar("PATCH", f"/api/usuarios/{admin['usuario_id']}", "ADMIN", json={"activo": False})
ok(r.status_code == 409, "4z. el administrador no se desactiva a sí mismo", str(r.status_code))
for l in sucursales[1:]:
    pass
r = llamar("POST", "/api/descuentos", "ADMIN", json={"nombre": "x", "porcentaje": 10, "desde": hoy.isoformat(),
                                                     "hasta": (hoy - timedelta(days=1)).isoformat()})
ok(r.status_code == 422, "4aa. descuento con fechas al revés: 422", str(r.status_code))
r = llamar("POST", "/api/descuentos", "ADMIN", json={"nombre": "x", "porcentaje": 10, "desde": hoy.isoformat(),
                                                     "hasta": hoy.isoformat(), "laboratorio_id": 2})
ok(r.status_code == 422, "4ab. descuento en un laboratorio externo: 422", str(r.status_code))
r = llamar("PUT", "/api/usuarios/1/sucursal", "ADMIN", json={"laboratorio_id": matriz["laboratorio_id"]})
ok(r.status_code == 409, "4ac. asignar sucursal a quien no es laboratorista: 409", str(r.status_code))
r = llamar("POST", "/api/auth/registro", json={"cedula": "1234567890", "nombres": "Ana", "apellidos": "Prueba",
                                                "fecha_nacimiento": "1990-01-01", "sexo": "F", "email": "ana@correo.test", "password": "abc12345"})
ok(r.status_code == 422, "4ad. cédula con dígito verificador inválido: 422", str(r.status_code))
r = llamar("POST", "/api/auth/login", json={"email": "sofia.navarrete@correo.test", "password": "mala"})
ok(r.status_code == 401, "4ae. clave incorrecta: 401", str(r.status_code))
cat = js(llamar("GET", "/api/examenes/catalogo"))
ok(all(t["codigo"] != "CONS-MED" for t in cat), "4af. la consulta no aparece en el catálogo público de exámenes")
dl = js(llamar("GET", "/api/citas/dias-libres", params={"medico_id": vill["medico_id"]}))
ok(all(x["fecha"] <= (hoy + timedelta(days=90)).isoformat() for x in dl), "4ag. el calendario no pasa de 90 días")
w = requests.get(D + "/soap?wsdl", timeout=60)
ok(w.status_code == 200 and "definitions" in w.text, "4ah. el WSDL del servicio SOAP responde")

# Limpieza: libera el turno de Pedro (su solicitud queda sin pagar y vence sola).
print(f"\n{sum(R)}/{len(R)} correctas")
if ERRORES_500:
    print("\nERRORES 500:\n  " + "\n  ".join(ERRORES_500))
if FALLOS:
    print("\nFALLOS:\n  " + "\n  ".join(FALLOS))
