"""El paciente se hace los exámenes en otro laboratorio y sube el PDF de un laboratorio que NO está en el sistema.

Se prueban: si puede elegir un laboratorio que no está en la lista, y si el sistema lee bien los valores de
PDF con formatos reales distintos (rango antes del valor, miles con punto, nombres parecidos, abreviaturas,
cualitativos, PDF escaneado). Todo por el dominio público.
"""
import base64
from io import BytesIO

import requests
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

D = "https://labclinico-uta.duckdns.org"
R, FALLOS = [], []


def pedir(metodo, ruta, token, rol, **kw):
    return requests.request(metodo, D + ruta, headers={"Authorization": f"Bearer {token}", "X-Rol-Activo": rol}, timeout=60, **kw)


def ok(cond, msg, extra=""):
    R.append(bool(cond))
    if not cond:
        FALLOS.append(f"{msg}  {extra}")
    print(("OK    " if cond else "FALLA ") + msg + (f"  {extra}" if extra else ""))


def login(email):
    return requests.post(D + "/api/auth/login", json={"email": email, "password": "Lab2026*"}, timeout=60).json()["token"]


def pdf(lineas, imagen=False):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    if imagen:   # "escaneado": solo un rectángulo, sin texto
        c.rect(50, 500, 400, 200, fill=1)
    y = 800
    for linea in lineas:
        c.drawString(50, y, linea)
        y -= 18
    c.save()
    return base64.b64encode(buf.getvalue()).decode()


pac, lab, med = login("sofia.navarrete@correo.test"), login("lparedes@labclinico.test"), login("jvillacis@labclinico.test")
catalogo = requests.get(D + "/api/examenes/catalogo", timeout=60).json()
ex = {t["codigo"]: t for t in catalogo}
labs = requests.get(D + "/api/laboratorios", timeout=60).json()
externos = [l for l in labs if not l["propio"]]

# --- 1. Un laboratorio que no está en la lista ---
print("== 1. Laboratorio que no está en el sistema")
nombres = [l["nombre"] for l in externos]
print("   Externos que ve el paciente:", ", ".join(nombres))
ok(not any("Prueba" in n for n in nombres), "1a. la lista del paciente no muestra laboratorios de prueba", ", ".join(n for n in nombres if "Prueba" in n))
r = pedir("POST", "/api/laboratorios", pac, "PACIENTE", json={"nombre": "Laboratorio San Rafael"})
ok(r.status_code == 403, "1b. el paciente no puede registrar un laboratorio nuevo (solo el administrador)", str(r.status_code))
s = pedir("POST", "/api/solicitudes", pac, "PACIENTE", json={"examenes": [ex[c]["tipo_examen_id"] for c in ("HEM-BH", "QS-GLU", "QS-LIP", "UR-EMO")]}).json()
r = pedir("PUT", f"/api/solicitudes/{s['solicitud_id']}/laboratorio", pac, "PACIENTE", json={"laboratorio_id": 999999})
ok(r.status_code == 404, "1c. un laboratorio inexistente se rechaza", str(r.status_code))
r = pedir("POST", f"/api/solicitudes/{s['solicitud_id']}/resultado-externo", pac, "PACIENTE", json={"nombre": "x.pdf", "contenido_base64": pdf(["x"])})
ok(r.status_code == 409, "1d. sin elegir un laboratorio externo no se puede subir PDF", str(r.status_code))
ok(not any("otro" in n.lower() for n in nombres), "1e. el laboratorio genérico 'Otro' no aparece en la lista")
r = pedir("PUT", f"/api/solicitudes/{s['solicitud_id']}/laboratorio", pac, "PACIENTE", json={"otro_nombre": "  "})
ok(r.status_code == 422, "1f. 'otro laboratorio' sin nombre: 422", str(r.status_code))
r = pedir("PUT", f"/api/solicitudes/{s['solicitud_id']}/laboratorio", pac, "PACIENTE",
          json={"otro_nombre": "Laboratorio San Rafael, Riobamba"})
ok(r.status_code == 200 and r.json().get("propio") is False, "1g. el paciente elige 'otro laboratorio' y escribe su nombre",
   r.json().get("laboratorio", r.text[:80]))
d = pedir("GET", f"/api/solicitudes/{s['solicitud_id']}", lab, "LABORATORISTA").json()
ok(d.get("laboratorio") == "Laboratorio San Rafael, Riobamba (no registrado)" and d.get("laboratorio_propio") is False,
   "1h. el laboratorio y el médico ven el nombre que escribió el paciente", d.get("laboratorio"))
s2 = pedir("POST", "/api/solicitudes", pac, "PACIENTE", json={"examenes": [ex["QS-GLU"]["tipo_examen_id"]],
                                                              "otro_nombre": "Laboratorio Andino, Quito"}).json()
ok(s2.get("laboratorio") == "Laboratorio Andino, Quito (no registrado)", "1i. también al crear la solicitud", s2.get("laboratorio"))
SID = s["solicitud_id"]


def subir(nombre, lineas, **kw):
    r = pedir("POST", f"/api/solicitudes/{SID}/resultado-externo", pac, "PACIENTE",
              json={"nombre": nombre, "contenido_base64": pdf(lineas, **kw)})
    v = r.json()
    leidos = {x["parametro"]: x.get("valor", x.get("texto")) for x in v.get("valores", [])}
    return r.status_code, leidos, v


def comparar(etiqueta, leidos, esperado):
    malos = {k: (leidos.get(k), e) for k, e in esperado.items() if leidos.get(k) != e}
    ok(not malos, etiqueta, "  ".join(f"{k}: leyó {l!r}, era {e!r}" for k, (l, e) in malos.items()))


# --- 2. Formatos de PDF de un laboratorio que no está en el sistema ---
print("\n== 2. PDF del 'Laboratorio San Rafael' (no registrado), con formatos distintos")
encabezado = ["LABORATORIO CLINICO SAN RAFAEL - Riobamba", "Paciente: Sofia Navarrete   CI 1712345678   Fecha: 2026-11-28", ""]
st, leidos, _ = subir("san-rafael-1.pdf", encabezado + [
    "Examen               Resultado   Unidad       Referencia",
    "Hemoglobina          13.8        g/dL         12.0 - 17.5",
    "Hematocrito          41.2        %            36 - 52",
    "Leucocitos           7.2         x10^3/uL     4.5 - 11.0",
    "Plaquetas            245         x10^3/uL     150 - 450",
    "Glucosa              126         mg/dL        70 - 100",
    "Colesterol total     215         mg/dL        < 200",
    "HDL                  48          mg/dL        40 - 60",
    "LDL                  140         mg/dL        < 130",
    "Trigliceridos        180         mg/dL        < 150",
    "Color                Amarillo",
    "pH                   6.0",
    "Densidad             1.020",
    "Proteinas            Negativo",
])
comparar("2a. tabla ordenada (nombre, valor, unidad, referencia)", leidos, {
    "Hemoglobina": 13.8, "Hematocrito": 41.2, "Leucocitos": 7.2, "Plaquetas": 245.0, "Glucosa": 126.0, "Colesterol total": 215.0,
    "HDL": 48.0, "LDL": 140.0, "Triglicéridos": 180.0, "Color": "Amarillo", "pH": 6.0, "Densidad": 1.02, "Proteínas": "Negativo"})

st, leidos, _ = subir("san-rafael-2.pdf", encabezado + [
    "Analito          Valores de referencia     Resultado",
    "Glucosa          70 - 100 mg/dL            126",
    "Hemoglobina      12.0 - 17.5 g/dL          13.8",
])
comparar("2b. referencia ANTES del resultado", leidos, {"Glucosa": 126.0, "Hemoglobina": 13.8})

st, leidos, _ = subir("san-rafael-3.pdf", encabezado + [
    "Leucocitos       7.500 /mm3        (4.500 - 11.000)",
    "Plaquetas        245.000 /mm3      (150.000 - 450.000)",
])
comparar("2c. miles con punto, como se escriben en Ecuador (7.500 /mm3 = 7,5 x10^3/uL)", leidos, {"Leucocitos": 7.5, "Plaquetas": 245.0})

st, leidos, _ = subir("san-rafael-4.pdf", encabezado + [
    "Hemoglobina corpuscular media (HCM)    29.5 pg",
    "Concentracion de hemoglobina (CHCM)    33.1 g/dL",
    "Hemoglobina                            13.8 g/dL",
    "Colesterol HDL                         48 mg/dL",
    "Colesterol LDL                         140 mg/dL",
    "Colesterol total                       215 mg/dL",
])
comparar("2d. nombres parecidos antes del verdadero (HCM antes de Hemoglobina)", leidos,
         {"Hemoglobina": 13.8, "HDL": 48.0, "LDL": 140.0, "Colesterol total": 215.0})

st, leidos, _ = subir("san-rafael-5.pdf", encabezado + ["HGB 13.8 g/dL", "HCT 41 %", "WBC 7.2", "PLT 245", "GLU 126 mg/dL", "TG 180"])
comparar("2e. abreviaturas en inglés (HGB, HCT, WBC, PLT, GLU, TG)", leidos,
         {"Hemoglobina": 13.8, "Hematocrito": 41.0, "Leucocitos": 7.2, "Plaquetas": 245.0, "Glucosa": 126.0, "Triglicéridos": 180.0})

st, leidos, _ = subir("san-rafael-6.pdf", encabezado + ["Glucosa: 7.0 mmol/L"])
ok(leidos.get("Glucosa") != 7.0, "2f. glucosa en otra unidad (mmol/L) no se toma como si fuera mg/dL", f"leyó {leidos.get('Glucosa')!r}")

st, leidos, v = subir("san-rafael-escaneado.pdf", [], imagen=True)
ok(st == 201 and not v.get("texto_leido") and not leidos, "2g. PDF escaneado (sin texto): se guarda y no inventa valores",
   f"{st} texto_leido={v.get('texto_leido')}")

r = pedir("POST", f"/api/solicitudes/{SID}/resultado-externo", pac, "PACIENTE",
          json={"nombre": "foto.png", "contenido_base64": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 100).decode()})
ok(r.status_code == 422, "2h. una imagen en vez de PDF: 422", str(r.status_code))
grande = base64.b64encode(b"%PDF-1.4\n" + b"0" * (6 * 1024 * 1024)).decode()
r = pedir("POST", f"/api/solicitudes/{SID}/resultado-externo", pac, "PACIENTE", json={"nombre": "grande.pdf", "contenido_base64": grande})
ok(r.status_code in (413, 422), "2i. PDF de más de 5 MB: rechazado", str(r.status_code))

# --- 3. Después de subirlo ---
print("\n== 3. Laboratorio y médico")
docs = pedir("GET", f"/api/solicitudes/{SID}/resultado-externo", lab, "LABORATORISTA").json()
ok(len(docs) >= 7, "3a. el laboratorio ve todos los PDF subidos", f"{len(docs)} documentos")
uno = pedir("GET", f"/api/solicitudes/{SID}/resultado-externo/{docs[0]['documento_id']}", med, "MEDICO")
ok(uno.status_code == 200 and uno.content[:4] == b"%PDF", "3b. el médico abre el PDF original")
print(f"\n{sum(R)}/{len(R)} correctas")
if FALLOS:
    print("\nFALLOS:\n  " + "\n  ".join(FALLOS))
