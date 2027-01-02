"""La parte de la laptop que la une con el celular. Pregunta a la web si hay órdenes; no abre ningún puerto.

Aquí se decide qué se puede hacer desde lejos, y es poco a propósito: si alguien entrara en la cuenta de la web, no
podría borrar, cerrar, enviar, escribir, apagar ni ver nada de la PC. Cada orden se anuncia en voz alta.
"""
import json
import os
import re
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import actualizar

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enlace_asistente.json")  # lleva la clave: no se comparte
CADA_S, CADA_RAPIDO_S = 12, 3
# Ni leer la pantalla, ni archivos, ni escribir, ni nada de lo que pide un «sí»
REMOTAS = {"abrir_programa", "web", "volumen", "brillo", "ventana", "bloquear", "rutina_usar", "rutina_listar",
           "rutina_explicar", "aviso_listar", "estado_tarea"}
NO_REMOTA = "🔒 Eso solo lo hago si me lo pides en persona, en la laptop."


def _leer():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f).get("clave") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def hacer(cerebro, texto):
    """Ejecuta una orden llegada del celular, si es de las permitidas. Devuelve la respuesta."""
    pc, uid = cerebro.pc, cerebro.uid
    if pc.hay_pendiente(uid) or pc.en_dialogo(uid):  # un «sí» a distancia no puede contestar a lo que pregunta la laptop
        return "La laptop está esperando una respuesta en persona. Prueba en un minuto."
    respuesta, aviso = cerebro.s.detectar_recordatorio(texto)
    if aviso:
        cerebro.recordar(aviso)
        return respuesta + " Sonará en la laptop."
    acciones = pc.interpretar(uid, texto, cerebro.s.pedir_acciones_json)
    if not acciones:
        return "No entendí qué hacer en la laptop. Puedo abrir programas y páginas, poner música, cambiar volumen y brillo, bloquearla, avisarte y hacer tus rutinas."
    if acciones[0]["accion"] == "sin_respuesta":
        return pc.ejecutar(uid, acciones)
    if any(a["accion"] not in REMOTAS for a in acciones):
        return NO_REMOTA
    if acciones[0]["accion"] == "rutina_usar":
        r, en_persona = pc.rutinas.usar(uid, acciones[0])
        return r + (f"\n\n🔒 Sin hacer, porque lo pido en persona: {', '.join(d for d, _ in en_persona)}." if en_persona else "")
    return pc.ejecutar(uid, acciones)


class Enlace:
    def __init__(self, al_llegar, al_perder=lambda: None):
        self.al_llegar, self.al_perder, self.clave = al_llegar, al_perder, _leer()
        self.rapido_hasta, self.despertar = 0.0, threading.Event()
        threading.Thread(target=self._vigilar, daemon=True).start()

    def _pedir(self, ruta, datos, espera=30):
        cabeceras = {"Content-Type": "application/json", "User-Agent": "JLG-IA-asistente"}
        if self.clave:
            cabeceras["Authorization"] = f"Bearer {self.clave}"
        with urlopen(Request(actualizar.WEB + ruta, data=json.dumps(datos).encode("utf-8"), method="POST", headers=cabeceras), timeout=espera) as r:
            return json.loads(r.read(50_000) or b"{}")

    def vincular(self, codigo):
        """None si quedó conectada; si no, por qué."""
        try:
            clave = self._pedir("/equipo/vincular", {"codigo": codigo[:20]}, 90).get("clave")
        except HTTPError as e:
            try:
                return json.loads(e.read(2000)).get("error") or "La web no aceptó el código."
            except ValueError:
                return "La web no aceptó el código."
        except (OSError, ValueError):
            return "No pude conectar con la web. Revisa tu internet."
        if not clave:
            return "La web no aceptó el código."
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump({"clave": clave}, f)
        self.clave = clave
        self.despertar.set()
        return None

    def desvincular(self):
        """Aquí se corta siempre, aunque la web no conteste."""
        try:
            self._pedir("/equipo/desvincular", {}, 20)
        except (OSError, ValueError):
            pass
        self._olvidar()

    def _olvidar(self):
        self.clave = ""
        if os.path.exists(CONFIG):
            os.remove(CONFIG)

    def enviar(self, texto):
        if not self.clave:
            return "📱 Todavía no conectaste tu celular. Haz clic derecho en la esfera y elige Conectar con mi celular."
        try:
            self._pedir("/equipo/enviar", {"texto": texto[:4000]}, 90)
            return "📱 Enviado. Míralo en tu celular, en Mi laptop."
        except (OSError, ValueError):
            return "⚠️ No pude mandarlo a tu celular. Prueba en un momento."

    def responder(self, oid, texto):
        try:
            self._pedir("/equipo/responder", {"id": oid, "respuesta": texto[:1000]})
        except (OSError, ValueError) as e:
            print(f"Celular: {str(e)[:100]}")

    def _vigilar(self):
        fallos = 0
        while True:
            self.despertar.clear()
            if not self.clave:
                self.despertar.wait(3600)
                continue
            try:
                orden = self._pedir("/equipo/consultar", {}, 75).get("orden")
                fallos = 0
                if isinstance(orden, dict) and orden.get("texto"):
                    self.rapido_hasta = time.time() + 120
                    self.al_llegar(str(orden.get("id")), str(orden["texto"])[:300])
            except HTTPError as e:
                if e.code == 401:  # la desconectaron desde la web
                    self._olvidar()
                    self.al_perder()
                    continue
                fallos += 1
            except (OSError, ValueError):
                fallos += 1
            self.despertar.wait(min(300, 15 * 2 ** min(fallos, 5)) if fallos else CADA_RAPIDO_S if time.time() < self.rapido_hasta else CADA_S)


# ---------------------------------------------------------------- de la laptop al celular
_MI_CEL = r"(?:mi\s+|el\s+)?(?:celular|cel|telefono|tel[eé]fono|m[oó]vil)"
_MANDAR = r"(?:m[aá]nda|env[ií]a|p[aá]sa|mandar|enviar|pasar)(?:me|lo|la|melo|mela)?"


def reconocer(texto):
    """Qué quiere mandar a su celular: ("copiado" | "respuesta" | "texto", contenido), o None."""
    t = re.sub(r"^\W*(?:oye\W+)?(?:jlg\W+)?(?:por favor\W+)?|[\s.!]+$", "", texto.strip(), flags=re.I)
    m = re.fullmatch(rf"{_MANDAR}\s+a(?:l)?\s+{_MI_CEL}(?:\s*[:,]?\s+(?:(?:que|esto|el texto|la nota)\s*:?\s+)?(.+))?", t, re.I | re.S)
    if m:
        que = (m.group(1) or "").strip()
        m2 = re.fullmatch(r"(?:lo que copi[eé]|lo copiado|eso|esto|(?:la|tu|esa)\s+(?:[uú]ltima\s+)?respuesta|lo que (?:me\s+)?(?:dijiste|contestaste))", que, re.I)
        que = que if m2 is None else ""
        return ("texto", que) if que else ("respuesta", "") if m2 and re.search("respuesta|dijiste|contestaste", m2[0], re.I) else ("copiado", "")
    m = re.fullmatch(rf"{_MANDAR}\s+(.{{2,300}}?)\s+a(?:l)?\s+{_MI_CEL}", t, re.I | re.S)
    if not m:
        return None
    que = m.group(1).strip()
    if re.fullmatch(r"(?:la|tu|esa)\s+(?:[uú]ltima\s+)?respuesta|lo que (?:me\s+)?(?:dijiste|contestaste)", que, re.I):
        return "respuesta", ""
    if re.fullmatch(r"esto|eso|lo que copi[eé]|lo que (?:tengo )?copiado|lo copiado|el enlace|el link|este (?:enlace|link|texto)|el portapapeles", que, re.I):
        return "copiado", ""
    if re.search(r"\b(archivo|documento|foto|imagen|video|captura|mensaje|whatsapp)\b", que, re.I):
        return "no", ""
    return "texto", que
