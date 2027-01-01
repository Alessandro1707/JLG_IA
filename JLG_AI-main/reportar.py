"""Reportar un problema del asistente: prepara un texto sin datos personales y lo envía a la web.

No se envía nada solo: la persona ve el texto exacto y pulsa «Enviar». El registro puede tener cosas privadas (un
mensaje dictado, el nombre de un archivo), así que solo salen las líneas técnicas de una lista, ya limpias.
"""
import json
import os
import platform
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import actualizar

MAXIMO = 6000
# Lo que no encaja aquí no sale de la PC. De cada línea se queda solo lo que capturan los paréntesis
_LINEAS = [re.compile(p) for p in (
    r"(\d\d/\d\d [\d:]{8} (?:abierto|primer sonido del saludo|listo para escuchar|interrumpido con «\w+»))$",
    r"(Voz neuronal no disponible|Transcripción local por fallo de red|Micrófono|Actualizaciones|No pude arrancar): (.*)",
    r"(Chat \d{3}):",
    r"((?:Error al responder|Error al atender|Actualización): \w+): (.*)",
    r"⚠️ (gemini-[\w.-]+): (.*)",
    r"⚠️ (control_pc \w+|Rutina, \w+|Tarea autónoma|Paso de la tarea|No se pudo interpretar la orden): (.*)",
)]


def limpiar(t):
    """Quita rutas, correos, enlaces, claves, números largos y lo que vaya entre comillas."""
    t = re.sub(r"[«\"“'‘].*?[»\"”'’]", "«…»", t)
    t = re.sub(r"https?://\S+", "(enlace)", t)
    t = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "(correo)", t)
    t = re.sub(r"(?:[A-Za-z]:|\\)\\.*", "(ruta)", t)
    t = re.sub(r"\b(?=\w*\d)[\w-]{16,}|\bAIza\S+", "(clave)", t)
    return re.sub(r"\d(?:[ .-]?\d){5,}", "(número)", t)


def lineas_tecnicas(registro, maximo=15):
    salida = []
    for linea in registro.splitlines():
        for patron in _LINEAS:
            m = patron.match(linea.strip())
            if m:
                partes = [m.group(1)] + [limpiar(x)[:120] for x in m.groups()[1:] if x]
                salida.append(": ".join(partes))
                break
    return salida[-maximo:]


def preparar(descripcion, registro="", oido="", dicho=""):
    """El texto exacto que se enviará. «oido» y «dicho» solo llegan si la persona marca la casilla."""
    partes = [f"Qué pasó: {descripcion.strip() or '(sin explicar)'}",
              f"Versión {actualizar.instalada()} · Windows {platform.release()} ({platform.version()})"]
    if oido or dicho:
        partes.append(f"Lo último que oyó: {oido or '(nada)'}\nLo último que contestó: {dicho[:600] or '(nada)'}")
    tecnicas = lineas_tecnicas(registro)
    if tecnicas:
        partes.append("Registro técnico:\n" + "\n".join(tecnicas))
    return "\n\n".join(partes)[:MAXIMO]


def leer_registro(base):
    try:
        with open(os.path.join(base, "asistente.log"), encoding="utf-8", errors="replace") as f:
            return f.read()[-20_000:]
    except OSError:
        return ""


def enviar(texto):
    """None si llegó; si no, por qué, para decírselo a la persona."""
    datos = json.dumps({"version": actualizar.instalada(), "contenido": texto}).encode("utf-8")
    try:
        # El servidor gratuito puede tardar casi un minuto en despertar
        with urlopen(Request(actualizar.WEB + "/asistente/reportar", data=datos, method="POST", headers={
                "Content-Type": "application/json", "User-Agent": "JLG-IA-asistente"}), timeout=90) as r:
            r.read(1000)
        return None
    except HTTPError as e:
        return "Ya se enviaron muchos reportes. Prueba más tarde." if e.code == 429 else "La web no aceptó el reporte. Prueba más tarde."
    except OSError:
        return "No se pudo conectar. Revisa tu internet y vuelve a pulsar Enviar."


def ventana(raiz, base, oido="", dicho=""):
    """Abre el formulario. Devuelve la ventana, para no abrir dos."""
    import threading
    import tkinter as tk
    from tkinter import ttk

    v = tk.Toplevel(raiz)
    v.title("Reportar un problema · JLG IA")
    v.attributes("-topmost", True)
    m = ttk.Frame(v, padding=16)
    m.pack(fill="both", expand=True)
    ttk.Label(m, text="¿Qué pasó? Di qué pediste y qué hizo mal.").pack(anchor="w")
    escrito = tk.Text(m, height=4, width=64, wrap="word", font=("Segoe UI", 10))
    escrito.pack(fill="x", pady=(4, 8))
    ultimo = tk.BooleanVar(value=False)
    casilla = ttk.Checkbutton(m, text="Incluir lo último que le dije y lo que contestó", variable=ultimo)
    if oido or dicho:
        casilla.pack(anchor="w")
    ttk.Label(m, text="Esto es exactamente lo que se enviará a quien hace JLG IA:").pack(anchor="w", pady=(8, 0))
    vista = tk.Text(m, height=12, width=64, wrap="word", font=("Segoe UI", 9), background="#f3f3f5", state="disabled")
    vista.pack(fill="both", expand=True, pady=4)
    ttk.Label(m, text="No lleva tu nombre, contactos ni clave; de lo que hablas, solo lo que marques arriba. No escribas contraseñas.", foreground="#555", wraplength=460).pack(anchor="w")
    estado = tk.StringVar()
    ttk.Label(m, textvariable=estado, foreground="#b3261e", wraplength=460).pack(anchor="w", pady=(4, 0))
    registro, actual = leer_registro(base), {"texto": "", "resultado": "nada"}

    def componer(*_):
        actual["texto"] = preparar(escrito.get("1.0", "end"), registro, *((oido, dicho) if ultimo.get() else ()))
        vista.configure(state="normal")
        vista.delete("1.0", "end")
        vista.insert("1.0", actual["texto"])
        vista.configure(state="disabled")

    def pulsar():
        componer()
        if not escrito.get("1.0", "end").strip():
            estado.set("Escribe primero qué pasó, aunque sea una frase.")
            return
        boton.configure(state="disabled")
        escrito.configure(state="disabled")
        casilla.configure(state="disabled")
        estado.set("Enviando… puede tardar un minuto.")
        actual["resultado"] = "espera"
        texto = actual["texto"]
        threading.Thread(target=lambda: actual.update(resultado=enviar(texto)), daemon=True).start()
        mirar()

    def mirar():  # tkinter solo se toca desde su hilo
        if actual["resultado"] == "espera":
            v.after(200, mirar)
        elif actual["resultado"] is None:
            estado.set("¡Enviado! Gracias por ayudar a mejorar JLG.")
            v.after(2500, v.destroy)
        else:
            estado.set(actual["resultado"])
            for c in (boton, escrito, casilla):
                c.configure(state="normal")

    botones = ttk.Frame(m)
    botones.pack(anchor="e", pady=(8, 0))
    ttk.Button(botones, text="Cancelar", command=v.destroy).pack(side="left", padx=6)
    boton = ttk.Button(botones, text="Enviar", command=pulsar)
    boton.pack(side="left")
    escrito.bind("<KeyRelease>", lambda e: (estado.set(""), componer()))
    ultimo.trace_add("write", componer)
    componer()
    v.after(100, lambda: (v.lift(), escrito.focus_force()))
    v.partes = {"escrito": escrito, "vista": vista, "ultimo": ultimo, "boton": boton, "estado": estado, "componer": componer}
    return v
