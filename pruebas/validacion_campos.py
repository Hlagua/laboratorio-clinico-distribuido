"""Prueba de validación de campos contra la API (la última barrera, aunque se salte la pantalla).

Para cada formulario toma un cuerpo válido y daña UN campo a la vez con:
emojis, letras donde van números, números donde van letras y textos más largos
que el máximo. Todo debe responder 400 o 422 (nunca 2xx, 404 ni 500).

Uso:  python pruebas/validacion_campos.py [https://labclinico-uta.duckdns.org]
"""
import sys
from datetime import date, timedelta

import requests

D = sys.argv[1] if len(sys.argv) > 1 else "https://labclinico-uta.duckdns.org"
EMOJI = "Juan😀"
HOY = date.today()


def login(email):
    return requests.post(D + "/api/auth/login", json={"email": email, "password": "Lab2026*"}, timeout=60).json()["token"]


TOK = {"ADMIN": login("admin@labclinico.test"), "LABORATORISTA": login("lparedes@labclinico.test")}
resultados = []


def probar(metodo, ruta, rol, base, campo, malos, nombre_campo=None):
    for etiqueta, valor in malos:
        cuerpo = {**base, campo: valor}
        if "." in campo:                      # campo dentro del primer parámetro (parametros.0.nombre)
            lista, _, sub = campo.partition(".0.")
            cuerpo = {**base, lista: [{**base[lista][0], sub: valor}]}
        h = {"Authorization": "Bearer " + TOK[rol], "X-Rol-Activo": rol} if rol else {}
        r = requests.request(metodo, D + ruta, json=cuerpo, headers=h, timeout=60)
        ok = r.status_code in (400, 422)     # rechazo por validación (no 404, 401 ni 500)
        resultados.append(ok)
        detalle = ""
        try:
            detalle = r.json().get("error", "")[:70]
        except ValueError:
            pass
        print(f"{'OK ' if ok else 'FALLA'} {r.status_code} {ruta:<22} {nombre_campo or campo:<26} {etiqueta:<22} {detalle}")


# Valores dañados por tipo de campo
TEXTO = lambda n: [("emoji", EMOJI), (f"{n + 1} caracteres", "a" * (n + 1))]
LETRAS = lambda n: TEXTO(n) + [("con números", "Juan123"), ("con símbolos", "Juan@#$")]
DIGITOS = [("emoji", "😀"), ("letras", "17abc12345"), ("demasiado largo", "1" * 14)]
NUMERO = [("letras", "abc"), ("emoji", "😀"), ("negativo", -5), ("enorme", 10 ** 12)]
CORREO = [("emoji", "ana😀@correo.test"), ("sin arroba", "anacorreo.test"), ("151 caracteres", "a" * 140 + "@correo.test")]
CLAVE = [("emoji", "Clave2026😀"), ("73 caracteres", "Aa1" + "x" * 70), ("con espacio", "Clave 2026")]

persona = {"cedula": "1710034065", "nombres": "Ana", "apellidos": "Prueba", "fecha_nacimiento": "1990-05-10",
           "sexo": "F", "telefono": "0991234567", "email": "ana.validacion@correo.test", "direccion": "Ambato"}

print("== Registro de paciente (portal)")
registro = {**persona, "password": "Clave2026"}
for campo, malos in [("cedula", DIGITOS), ("nombres", LETRAS(50)), ("apellidos", LETRAS(50)), ("telefono", DIGITOS),
                     ("direccion", TEXTO(250)), ("email", CORREO), ("password", CLAVE),
                     ("fecha_nacimiento", [("letras", "ayer"), ("emoji", "😀"), ("hace 130 años", "1890-01-01")])]:
    probar("POST", "/api/auth/registro", None, registro, campo, malos)

print("\n== Usuarios (administrador)")
usuario = {**persona, "rol": "MEDICO", "password": "Clave2026", "registro_profesional": "MSP-123",
           "especialidad_o_area": "Medicina interna"}
for campo, malos in [("nombres", LETRAS(50)), ("cedula", DIGITOS), ("registro_profesional", TEXTO(30)),
                     ("especialidad_o_area", LETRAS(100)), ("password", CLAVE)]:
    probar("POST", "/api/usuarios", "ADMIN", usuario, campo, malos)

print("\n== Paciente de ventanilla (laboratorista)")
for campo, malos in [("nombres", LETRAS(50)), ("apellidos", LETRAS(50)), ("telefono", DIGITOS), ("direccion", TEXTO(250))]:
    probar("POST", "/api/pacientes", "LABORATORISTA", persona, campo, malos)

print("\n== Catálogo de exámenes (administrador)")
examen = {"categoria": "Química sanguínea", "codigo": "VAL-01", "nombre": "Examen de prueba", "tipo_muestra": "Sangre",
          "precio": 5, "parametros": [{"nombre": "Valor", "unidad": "mg/dL", "valor_ref_min": 1, "valor_ref_max": 10}]}
for campo, malos in [("categoria", LETRAS(80)), ("codigo", TEXTO(20)), ("nombre", TEXTO(120)), ("tipo_muestra", TEXTO(50)),
                     ("precio", NUMERO), ("parametros.0.nombre", TEXTO(100)), ("parametros.0.unidad", TEXTO(30)),
                     ("parametros.0.valor_ref_min", NUMERO)]:
    probar("POST", "/api/examenes/catalogo", "ADMIN", examen, campo, malos)

print("\n== Sucursales y laboratorios (administrador)")
lab = {"nombre": "Sucursal de prueba", "direccion": "Av. Cevallos", "telefono": "032123456", "propio": True,
       "latitud": -1.24, "longitud": -78.62}
for campo, malos in [("nombre", TEXTO(150)), ("direccion", TEXTO(250)), ("telefono", DIGITOS),
                     ("latitud", [("letras", "abc"), ("fuera de rango", 95)]), ("longitud", [("letras", "abc"), ("fuera de rango", 200)])]:
    probar("POST", "/api/laboratorios", "ADMIN", lab, campo, malos)

print("\n== Descuentos (administrador)")
desc = {"nombre": "Descuento de prueba", "porcentaje": 10, "desde": str(HOY), "hasta": str(HOY + timedelta(days=5))}
for campo, malos in [("nombre", TEXTO(120)), ("porcentaje", NUMERO + [("95 %", 95)]),
                     ("desde", [("letras", "mañana"), ("emoji", "😀")])]:
    probar("POST", "/api/descuentos", "ADMIN", desc, campo, malos)

print("\n== Medicamentos (administrador)")
med = {"nombre": "Medicamento de prueba", "presentacion": "Tableta 500 mg", "dosis": "1 tableta", "frecuencia": "cada 8 horas",
       "duracion_dias": 5, "indicaciones": "Tomar con agua"}
for campo, malos in [("nombre", TEXTO(120)), ("presentacion", TEXTO(120)), ("dosis", TEXTO(60)), ("frecuencia", TEXTO(60)),
                     ("indicaciones", TEXTO(1000)), ("duracion_dias", [("letras", "cinco"), ("negativo", -3), ("999 días", 999)])]:
    probar("POST", "/api/medicamentos", "ADMIN", med, campo, malos)

print("\n== Turnos de toma de muestras (administrador)")
fr = {"desde": str(HOY + timedelta(days=60)), "hasta": str(HOY + timedelta(days=60)), "hora_inicio": "07:00", "hora_fin": "08:00",
      "intervalo_minutos": 30, "capacidad": 3}
for campo, malos in [("intervalo_minutos", [("letras", "media"), ("1 minuto", 1), ("500 minutos", 500)]),
                     ("capacidad", [("letras", "tres"), ("999 pacientes", 999)]),
                     ("hora_inicio", [("letras", "siete"), ("emoji", "😀"), ("25:00", "25:00")])]:
    probar("POST", "/api/citas/franjas", "ADMIN", fr, campo, malos)

total, bien = len(resultados), sum(resultados)
print(f"\nResultado: {bien}/{total} entradas inválidas rechazadas")
sys.exit(0 if bien == total else 1)
