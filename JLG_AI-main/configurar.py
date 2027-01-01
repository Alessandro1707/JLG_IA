"""Primera configuración del asistente en una PC nueva: nombre, clave de Gemini y arranque con Windows.

Salida: 0 = listo, 10 = listo y quiere que se abra al iniciar Windows, 1 = cancelado.
"""
import json
import os
import re
import secrets
import sys
import webbrowser
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(BASE, "api.env")
AI_STUDIO = "https://aistudio.google.com/apikey"


def leer_env():
    try:
        with open(ENV, encoding="utf-8-sig") as f:
            return dict(l.rstrip("\r\n").split("=", 1) for l in f if "=" in l and not l.startswith("#"))
    except OSError:
        return {}


def nombre_guardado():
    """Al actualizar a mano no hay que volver a escribirlo."""
    import sqlite3
    try:
        con = sqlite3.connect("file:" + os.path.join(BASE, "asistente.db").replace("\\", "/") + "?mode=ro", uri=True)
        try:
            fila = con.execute("SELECT nombre FROM usuarios WHERE es_admin ORDER BY id LIMIT 1").fetchone()
        finally:
            con.close()
        return fila[0] if fila else ""
    except sqlite3.Error:
        return ""


def comprobar_clave(clave):
    """None si sirve; si no, el motivo."""
    if not re.fullmatch(r"[\w.-]{20,200}", clave):
        return "Eso no parece una clave de Gemini. Cópiala entera, sin espacios."
    try:
        with urlopen(Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                             headers={"x-goog-api-key": clave}), timeout=20):
            return None
    except HTTPError as e:
        return "Google dice que esa clave no es válida." if e.code in (400, 401, 403) else f"Google respondió {e.code}. Prueba en un momento."
    except OSError:
        return "No pude comprobar la clave. Revisa tu conexión a internet."


def guardar(nombre, clave):
    datos = leer_env()
    datos.update(GEMINI_API_KEY=clave, SECRET_KEY=datos.get("SECRET_KEY") or secrets.token_hex(32))
    # Solo esta PC: nadie más puede crear cuentas aquí
    datos.setdefault("ALLOW_REGISTRATION", "0")
    datos.setdefault("ENABLE_WEB_SEARCH", "1")
    with open(ENV, "w", encoding="utf-8") as f:
        f.writelines(f"{k}={v}\n" for k, v in datos.items())
    os.chdir(BASE)
    sys.path.insert(0, BASE)
    import app
    with app.app.app_context():
        u = app.Usuario.query.filter_by(es_admin=True).first()
        if u:
            u.nombre = nombre
        else:
            u = app.Usuario(nombre=nombre, email="yo@esta-pc.local", es_admin=True)
            u.set_password(secrets.token_urlsafe(24))
            app.db.session.add(u)
        app.db.session.commit()


def ventana():
    import tkinter as tk
    from tkinter import ttk
    v = tk.Tk()
    v.title("Configurar JLG IA")
    v.resizable(False, False)
    m = ttk.Frame(v, padding=22)
    m.grid()
    previo, salida = leer_env(), {"codigo": 1}
    nombre, clave = tk.StringVar(value=nombre_guardado()), tk.StringVar(value=previo.get("GEMINI_API_KEY", ""))
    inicio, acepto, aviso = tk.BooleanVar(value=True), tk.BooleanVar(), tk.StringVar()

    def texto(t, fila, **k):
        ttk.Label(m, text=t, wraplength=430, justify="left", **k).grid(row=fila, column=0, columnspan=2, sticky="w", pady=(0, 6))

    texto("Tu asistente de voz, casi listo", 0, font=("Segoe UI", 15, "bold"))
    texto("¿Cómo te llamas?", 1)
    primero = ttk.Entry(m, textvariable=nombre, width=54)
    primero.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 14))
    texto("Tu clave gratuita de Gemini. Pulsa el botón, entra con tu cuenta de Google, elige «Crear clave de API» y pégala aquí. "
          "No la compartas con nadie.", 3)
    ttk.Button(m, text="Conseguir mi clave", command=lambda: webbrowser.open(AI_STUDIO)).grid(row=4, column=0, sticky="w", pady=(0, 6))
    ttk.Entry(m, textvariable=clave, width=54, show="•").grid(row=5, column=0, columnspan=2, sticky="w", pady=(0, 14))
    ttk.Checkbutton(m, text="Abrir JLG IA al iniciar Windows", variable=inicio).grid(row=6, column=0, columnspan=2, sticky="w")
    ttk.Checkbutton(m, text="Tengo 18 años o más y entiendo lo siguiente:", variable=acepto).grid(row=7, column=0, columnspan=2, sticky="w", pady=(4, 2))
    texto("• El micrófono queda atento a «Oye JLG». Esa frase se reconoce en tu PC; lo que digas después,\n  o justo tras una respuesta, puede enviarse a Google.\n"
          "• Puede abrir programas y archivos. Borrar, enviar, cerrar y apagar siempre te lo pregunta antes.\n"
          "• Los archivos y ventanas que le pidas mirar se envían a Google para entenderlos.", 8, foreground="#555")
    ttk.Label(m, textvariable=aviso, foreground="#b3261e", wraplength=430).grid(row=9, column=0, columnspan=2, sticky="w", pady=6)

    def aceptar():
        n = re.sub(r"\s+", " ", nombre.get()).strip()[:80]
        if not n:
            return aviso.set("Escribe tu nombre.")
        if not acepto.get():
            return aviso.set("Marca la casilla para continuar.")
        aviso.set("Comprobando la clave…")
        v.update()
        error = comprobar_clave(clave.get().strip())
        if error:
            return aviso.set(error)
        aviso.set("Guardando…")
        v.update()
        try:
            guardar(n, clave.get().strip())
        except Exception as e:
            return aviso.set(f"No se pudo guardar: {str(e)[:150]}")
        salida["codigo"] = 10 if inicio.get() else 0
        v.destroy()

    boton = ttk.Button(m, text="Terminar", command=aceptar)
    boton.grid(row=10, column=0, sticky="w")
    ttk.Button(m, text="Cancelar", command=v.destroy).grid(row=10, column=1, sticky="e")
    v.bind("<Return>", lambda e: aceptar())
    primero.focus_set()
    v.mainloop()
    return salida["codigo"]


if __name__ == "__main__":
    sys.exit(ventana())
