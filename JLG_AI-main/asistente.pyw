"""Asistente de JLG IA en segundo plano (Windows): sin navegador, sin ventana y sin puertos abiertos.

Escucha «Oye JLG» dentro de esta PC (Vosk). Solo lo que se dice después de esa frase, o justo tras una
pregunta suya, se transcribe con Gemini. Las órdenes pasan por el mismo chat que usa la web.
Lo único visible es una esfera: clic para hablar o callarlo, clic derecho para el menú.
"""
import asyncio
import codecs
import ctypes
import hashlib
import io
import json
import math
import os
import queue
import random
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
from collections import deque
from concurrent.futures import Future
from datetime import datetime
from urllib.parse import unquote

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)
sys.path.insert(0, BASE)
if __name__ == "__main__":  # uno solo a la vez, y antes de tocar el registro del que ya está abierto
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateMutexW(None, False, "JLG_IA_asistente")
    if ctypes.get_last_error() == 183:
        sys.exit(0)
if sys.stdout is None or sys.executable.lower().endswith("pythonw.exe"):
    sys.stdout = sys.stderr = open("asistente.log", "w", encoding="utf-8", buffering=1)
    print(f"{datetime.now():%d/%m %H:%M:%S} abierto")
os.environ["ENABLE_LOCAL_APPS"] = "1"

np = sd = vosk = None  # se cargan después de saludar: al encender la PC tardan mucho


def cargar_audio():
    global np, sd, vosk
    import numpy
    import sounddevice
    import vosk as reconocedor
    np, sd, vosk = numpy, sounddevice, reconocedor

MODELO = os.path.join(BASE, "modelos_voz", "vosk-model-small-es-0.42")
RECORDATORIOS = os.path.join(BASE, "recordatorios_asistente.json")
FRASES = os.path.join(BASE, "voz_guardada")  # frases fijas ya habladas: suenan al instante y sin red
VOZ = os.getenv("JLG_VOZ", "es-PE-CamilaNeural")
HZ = 16000
BLOQUE = HZ // 10  # 100 ms
CLAVE = ["oye", "jota", "ele", "ge"]
CORTES = ["para", "espera", "basta", "silencio", "cállate", "detente"]  # la callan mientras habla
AJUSTES = os.path.join(BASE, "ajustes_asistente.json")
MAX_SEGUIDAS = 12  # respuestas encadenadas sin decir «Oye JLG»: una tele encendida no puede seguir para siempre
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def normal(t):
    t = "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9ñ ]+", " ", t).strip()


# ---------------------------------------------------------------- oído
class Oido:
    """Recibe bloques de 100 ms. Llama a al_oir(pcm, palabras, seguida) con lo dicho después de «Oye JLG».

    «seguida» es True si se dijo tras una respuesta o al interrumpirla, sin repetir la frase. diciendo() da el
    texto que JLG está leyendo ("" si aún piensa) o None si está callado: así no se obedece a sí mismo.
    """

    def __init__(self, modelo, al_oir, al_estado=lambda e: None, al_activar=lambda: None, diciendo=lambda: None):
        self.modelo, self.al_oir, self.al_estado, self.al_activar = modelo, al_oir, al_estado, al_activar
        self.diciendo = diciendo
        self.gramatica = json.dumps([" ".join(CLAVE), "[unk]"])
        self.ruido, self.nivel = 150.0, 0.0
        # Crear un reconocedor tarda casi medio segundo: se preparan antes y se reutilizan
        self.rec_clave = vosk.KaldiRecognizer(modelo, HZ, self.gramatica)
        self.rec_clave.SetWords(True)
        self.rec_clave.SetPartialWords(True)
        self.rec_libre = vosk.KaldiRecognizer(modelo, HZ)
        self.rec_libre.SetWords(True)
        self.rec_corte = vosk.KaldiRecognizer(modelo, HZ, json.dumps(CORTES + ["[unk]"], ensure_ascii=False))
        self.rec_corte.SetWords(True)
        self.rec_corte.SetPartialWords(True)
        self.corte = None  # lo oído mientras JLG habla
        self.nivel_eco = self.nivel_habla = 0.0  # a qué volumen llegan su propia voz y la de quien le habla
        self.seguida = False
        self.previo = deque(maxlen=5)
        self.rec = None
        self.orden = None
        self.pausa = 8  # bloques de silencio que dan por terminada la orden (0,8 s)
        self.pedido = None  # segundos de espera si alguien pide escuchar sin la frase
        self.candado = threading.Lock()

    def escuchar(self, espera=6.0, pausa=8, seguida=False):
        self.pausa, self.seguida, self.pedido = pausa, seguida, espera

    @staticmethod
    def _rms(pcm):
        x = np.frombuffer(pcm, np.int16).astype(np.float32)
        return float(np.sqrt(np.mean(x * x))) if len(x) else 0.0

    @classmethod
    def _volumen(cls, pcm):
        """El de las partes habladas, sin contar los silencios."""
        n = BLOQUE * 2
        x = np.array([cls._rms(pcm[i:i + n]) for i in range(0, max(1, len(pcm) - n + 1), n)])
        return float(np.percentile(x[x >= x.max() * 0.2], 80))

    def _hay_voz(self, pcm, hablando=False):
        rms = self._rms(pcm)
        self.nivel = min(1.0, rms / 3000)
        # El ruido de fondo se sigue rápido al bajar y muy despacio al subir; la voz de JLG no cuenta como ruido
        if rms < self.ruido or not hablando:
            self.ruido += (rms - self.ruido) * (0.3 if rms < self.ruido else 0.01)
        return rms > max(140.0, self.ruido * 2.5)

    def _empezar_orden(self, inicial, espera, seguida=False):
        self.rec = self.corte = None
        libre = self.rec_libre
        libre.Reset()
        if inicial:
            libre.AcceptWaveform(bytes(inicial))
        self.orden = {"libre": libre, "pcm": bytearray(inicial), "voz": 0, "silencio": 0, "bloques": 0, "espera": espera,
                      "aviso": seguida, "seguida": seguida}  # al seguir charlando no suena el pitido
        # Si se dijo todo seguido, la orden ya viene aquí (tras el final de «ge»)
        for i in range(BLOQUE * 2, len(inicial) - BLOQUE, BLOQUE * 2):
            if self._rms(inicial[i:i + BLOQUE * 2]) > max(140.0, self.ruido * 2.5):
                self.orden["voz"] += 1
                self.orden["silencio"] = 0
            else:
                self.orden["silencio"] += 1
        self.al_estado("escuchando")

    def bloque(self, pcm):
        with self.candado:
            leyendo = self.diciendo()
            voz = self._hay_voz(pcm, leyendo is not None)
            if self.pedido is not None:
                espera, self.pedido = self.pedido, None
                if self.orden is None:
                    self._empezar_orden(b"", espera, self.seguida)
            if self.orden is not None:
                self._seguir_orden(pcm, voz)
            else:
                self._buscar_clave(pcm, voz)
                if self.orden is None and leyendo is not None:
                    self._buscar_corte(pcm, leyendo)
                else:
                    self.corte = None
            self.previo.append(pcm)

    def _buscar_clave(self, pcm, voz):
        if self.rec is None:
            if not voz:
                return
            self.rec = self.rec_clave
            self.rec.Reset()
            self.oido, self.quieto = bytearray(b"".join(self.previo)), 0
            if self.oido:
                self.rec.AcceptWaveform(bytes(self.oido))
        self.quieto = 0 if voz else self.quieto + 1
        self.oido += pcm
        if self.rec.AcceptWaveform(pcm):
            palabras = json.loads(self.rec.Result()).get("result", [])
        else:
            palabras = json.loads(self.rec.PartialResult()).get("partial_result", [])
        fin = self._fin_clave(palabras)
        if fin is not None:
            self.al_activar()
            self.pausa = 8
            self._empezar_orden(self.oido[int(fin * HZ) * 2:], 6.0)
        elif self.quieto > 12 or len(self.oido) > HZ * 2 * 40:
            self.rec = None

    def _buscar_corte(self, pcm, leyendo):
        """«Para», «espera»… mientras JLG habla. Tiene que oírse más fuerte que su propia voz en los altavoces."""
        c = self.corte
        if c is None or len(c["pcm"]) > HZ * 2 * 30:
            self.rec_corte.Reset()
            c = self.corte = {"pcm": bytearray(), "eco": []}
        c["pcm"] += pcm
        c["eco"].append(self._rms(pcm) if leyendo else None)
        sonando = [x for x in c["eco"][-30:] if x is not None]
        if self.rec_corte.AcceptWaveform(pcm):
            palabras = json.loads(self.rec_corte.Result()).get("result", [])
        else:
            palabras = json.loads(self.rec_corte.PartialResult()).get("partial_result", [])
        propio = normal(leyendo).replace(" ", "")
        for p in palabras:
            if p["word"] not in CORTES or p.get("conf", 0) < 0.75 or p["end"] - p["start"] < 0.15:
                continue
            a, b = int(p["start"] * HZ) * 2, int(p["end"] * HZ) * 2
            antes = [x for x in c["eco"][max(0, a // (BLOQUE * 2) - 30):a // (BLOQUE * 2)] if x is not None]
            eco = max(float(np.percentile(antes, 80)) if len(antes) >= 5 else 0.0, self.nivel_eco) if leyendo else 0.0
            en_texto = normal(p["word"]) in propio
            if en_texto and len(antes) < 10:  # recién empezó y aún no se sabe a qué volumen suena
                continue
            if self._volumen(bytes(c["pcm"][a:b])) < max(140.0, self.ruido * 2.5, eco * (1.7 if en_texto else 1.35)):
                continue
            print(f"{datetime.now():%d/%m %H:%M:%S} interrumpido con «{p['word']}»")
            self.al_activar()
            self.pausa = 10
            # «Espera, mejor dime…»: se conserva lo que siga, desde donde vuelve a oírse por encima del eco
            resto, n = bytes(c["pcm"][b:]), BLOQUE * 2
            i = next((i for i in range(0, len(resto), n) if self._rms(resto[i:i + n]) > max(140.0, self.ruido * 2.5, eco * 1.35)), None)
            self._empezar_orden(resto[i:] if i is not None else b"", 6.0, True)
            return
        if len(sonando) >= 10:
            self.nivel_eco = float(np.percentile(sonando, 80))

    @staticmethod
    def _fin_clave(palabras):
        for i in range(len(palabras) - 3):
            p = palabras[i:i + 4]
            if ([x["word"] for x in p] == CLAVE and p[3]["end"] - p[0]["start"] < 2.2
                    and min(x.get("conf", 1) for x in p) >= 0.6):
                return p[3]["end"]
        return None

    def _seguir_orden(self, pcm, voz):
        o = self.orden
        o["pcm"] += pcm
        if o["libre"].AcceptWaveform(pcm):
            o.setdefault("palabras", []).extend(json.loads(o["libre"].Result()).get("result", []))
        o["bloques"] += 1
        if voz:
            o["voz"] += 1
            o["silencio"] = 0
        else:
            o["silencio"] += 1
        hablo = o["voz"] >= 3
        if not hablo and o["silencio"] == 7 and not o["aviso"]:
            o["aviso"] = True
            self.al_estado("te_escucho")
        if (hablo and o["silencio"] >= self.pausa) or o["bloques"] >= 150 + self.pausa * 5:
            self.orden = None
            volumen = self._volumen(bytes(o["pcm"]))
            if not o["seguida"]:
                self.nivel_habla = volumen
            elif volumen < self.nivel_habla * 0.35:  # una tele o alguien lejos: no va con JLG
                self.al_estado("espera")
                return
            self.al_estado("pensando")
            palabras = o.get("palabras", []) + json.loads(o["libre"].FinalResult()).get("result", [])
            self.al_oir(bytes(o["pcm"]), palabras, o["seguida"])
        elif not hablo and o["bloques"] >= o["espera"] * 10:
            self.orden = None
            self.al_estado("espera")


# ---------------------------------------------------------------- voz
async def sintetizar(texto, voz):
    import edge_tts
    for intento in range(3):
        try:
            partes = [c["data"] async for c in edge_tts.Communicate(texto, voz).stream() if c["type"] == "audio"]
            return b"".join(partes)
        except Exception:
            if intento == 2:
                raise
            await asyncio.sleep(1.5)  # recién encendida, la red puede tardar un poco


def para_leer(texto):
    t = re.sub(r"\n+---\n\*\*Fuentes:.*", "", texto, flags=re.S)
    t = re.sub(r"^(?:🔎|🌐|📊|🎨) \*[^\n]*\*\s*$", "", t, flags=re.M)
    t = re.sub(r"```.*?```", " Te dejé el código en el chat. ", t, flags=re.S)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+|\[\[[^\]]*\]\]", "", t)
    t = re.sub(r"[*#_`>|~]", "", t)
    t = "".join(c for c in t if unicodedata.category(c) not in ("So", "Cs", "Co") and c not in "\ufe0f\u200d")
    t = re.sub(r"\s*\n\s*", "\n", t).strip()
    if len(t) > 700:
        corte = max(t.rfind(". ", 0, 700), t.rfind("\n", 0, 700))
        t = t[:corte + 1 if corte > 200 else 700] + " El resto quedó guardado en el chat."
    return t


def frases(trozos, limite=700):
    """Va soltando frases completas de un texto que llega a trozos; la primera, cuanto antes."""
    resto, dicho, primera = "", 0, True
    for trozo in trozos:
        resto = re.sub(r"```.*?```", " Te dejé el código en el chat. ", resto + trozo, flags=re.S)
        while "\n---" not in resto and resto.count("```") % 2 == 0:
            # No corta tras un número («1. Lima», «S/ 3.50») ni deja frases sueltas muy cortas
            m = re.search(r"^.{12,}?(?:(?<!\d)[.!?…]+[»\"*)]*\s|\n)" + (r"|^.{45,}?[,;:]\s" if primera else ""), resto, re.S)
            if not m:
                break
            frase, resto = resto[:m.end()], resto[m.end():]
            leida = para_leer(frase)
            if not leida:
                continue
            if dicho + len(leida) > limite:
                yield "El resto quedó guardado en el chat."
                return
            dicho, primera = dicho + len(leida), False
            yield leida
    leida = para_leer(resto)
    if leida:
        yield leida if dicho + len(leida) <= limite * 1.4 else "El resto quedó guardado en el chat."


class Voz:
    def __init__(self, sintetizar):
        self.sintetizar, self.parar, self.candado = sintetizar, threading.Event(), threading.Lock()
        self.hablando = self.primera_vez = False
        self.sin_red_hasta = 0.0  # tras un fallo de red se usa un rato la voz de Windows, sin esperar
        self.leyendo = deque(maxlen=2)  # las dos últimas frases: el micrófono va un poco por detrás

    def callar(self):
        self.parar.set()

    def diciendo(self):
        return " ".join(list(self.leyendo)) if self.hablando else None

    def _audio(self, texto, fija=False):
        ruta = os.path.join(FRASES, hashlib.sha1(f"{VOZ}|{texto}".encode()).hexdigest()[:16] + ".mp3")
        if fija and os.path.isfile(ruta):
            with open(ruta, "rb") as f:
                return f.read()
        if time.time() < self.sin_red_hasta:
            raise RuntimeError("sin red hace un momento")
        try:
            mp3 = asyncio.run(asyncio.wait_for(self.sintetizar(texto, VOZ), 15))
        except Exception:
            self.sin_red_hasta = time.time() + 45
            raise
        if not mp3:
            raise RuntimeError("sin audio")
        if fija and (not os.path.isdir(FRASES) or len(os.listdir(FRASES)) < 300):
            os.makedirs(FRASES, exist_ok=True)
            with open(ruta + ".tmp", "wb") as f:
                f.write(mp3)
            os.replace(ruta + ".tmp", ruta)
        return mp3

    def preparar(self, texto, fija=False):
        """Pide la voz en segundo plano. Devuelve un futuro que se pasa a decir()."""
        futuro = Future()
        # Las respuestas cortas a órdenes se repiten mucho: se guardan para que suenen al instante
        fija = fija or (len(texto) <= 45 and not re.search(r"\d", texto))

        def pedir():
            try:
                futuro.set_result(self._audio(para_leer(texto), fija))
            except Exception as e:
                futuro.set_exception(e)
        threading.Thread(target=pedir, daemon=True).start()
        return futuro

    def decir(self, texto, fija=False, preparado=None):
        """Habla y espera a terminar. Devuelve False si lo interrumpieron."""
        texto = para_leer(texto)
        if not texto:
            return True
        with self.candado:
            self.parar.clear()
            self.leyendo.clear()
            self.leyendo.append(texto)
            self.hablando = True
            try:
                try:
                    self._reproducir(preparado.result() if preparado else self._audio(texto, fija))
                except Exception as e:
                    print(f"Voz neuronal no disponible: {str(e)[:100]}")
                    self._voz_windows(texto)
            finally:
                self.hablando = False
            return not self.parar.is_set()

    def decir_partes(self, partes):
        """Habla frase a frase según llegan: (texto, futuro con el audio). Devuelve False si lo interrumpieron."""
        with self.candado:
            self.leyendo.clear()
            self.hablando = True
            try:
                for texto, futuro in partes:
                    if self.parar.is_set():
                        break
                    self.leyendo.append(texto)
                    try:
                        self._reproducir(futuro.result(20), recorte=True)
                    except Exception as e:
                        print(f"Voz neuronal no disponible: {str(e)[:100]}")
                        self._voz_windows(texto)
            finally:
                self.hablando = False
            return not self.parar.is_set()

    def _reproducir(self, mp3, recorte=False):
        mci = ctypes.windll.winmm.mciSendStringW

        def orden(cmd):
            b = ctypes.create_unicode_buffer(128)
            if mci(cmd, b, 128, None):
                raise RuntimeError("no se pudo reproducir el audio")
            return b.value

        ruta = os.path.join(tempfile.gettempdir(), f"jlg_voz_{os.getpid()}_{random.randrange(10**6)}.mp3")
        with open(ruta, "wb") as f:
            f.write(mp3)
        try:
            orden(f'open "{ruta}" type mpegvideo alias jlg')
            try:
                orden("play jlg")
                if not self.primera_vez:
                    self.primera_vez = True
                    print(f"{datetime.now():%d/%m %H:%M:%S} primer sonido del saludo")
                # Cada audio acaba con casi un segundo de silencio: entre frases se recorta
                fin = int(orden("status jlg length")) - 600 if recorte else 10**9
                while (orden("status jlg mode") == "playing" and int(orden("status jlg position")) < fin
                       and not self.parar.wait(0.04)):
                    pass
            finally:
                orden("close jlg")
        finally:
            os.remove(ruta)

    def _voz_windows(self, texto):
        if self.parar.is_set():
            return
        guion = ("[Console]::InputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Speech; "
                 "$v=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                 "$e=$v.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'es*'}|select -First 1; "
                 "if($e){$v.SelectVoice($e.VoiceInfo.Name)}; $v.Speak([Console]::In.ReadToEnd())")
        p = subprocess.Popen(["powershell", "-NoProfile", "-Command", guion], stdin=subprocess.PIPE,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        p.stdin.write(texto.encode("utf-8"))
        p.stdin.close()
        while p.poll() is None:
            if self.parar.wait(0.05):
                p.kill()


# ---------------------------------------------------------------- cerebro
class Cerebro:
    """Usa el chat de la app dentro de este mismo programa: sin servidor ni contraseña."""

    def __init__(self, modelo_vosk=None):
        self.conv = self.uid = None
        self.candado = threading.Lock()
        self.nombre = self._nombre_rapido()
        try:
            with open(RECORDATORIOS, encoding="utf-8") as f:
                self.recordatorios = json.load(f)
        except (OSError, ValueError):
            self.recordatorios = []
        if modelo_vosk:
            self.cargar(modelo_vosk)

    @staticmethod
    def _nombre_rapido():
        """El nombre para saludar, sin cargar la app. Vacío si la base de datos no es la de esta PC."""
        try:
            from dotenv import dotenv_values
            if os.getenv("DATABASE_URL") or dotenv_values("api.env").get("DATABASE_URL"):
                return ""
            con = sqlite3.connect("file:asistente.db?mode=ro", uri=True)
            try:
                fila = con.execute("SELECT nombre FROM usuarios WHERE es_admin ORDER BY id LIMIT 1").fetchone()
            finally:
                con.close()
            return fila[0].split(" ")[0].capitalize() if fila else ""
        except Exception:
            return ""

    def cargar(self, modelo_vosk):
        import app as servidor
        import control_pc
        self.s, self.pc, self.vosk = servidor, control_pc, modelo_vosk
        with servidor.app.app_context():
            u = servidor.Usuario.query.filter_by(es_admin=True).first()
            self.uid = u.id if u else None
            self.nombre = u.nombre.split(" ")[0].capitalize() if u else ""
        self.cliente = servidor.app.test_client()
        with self.cliente.session_transaction() as ses:
            ses["uid"] = self.uid

    def _guardar(self):
        with open(RECORDATORIOS, "w", encoding="utf-8") as f:
            json.dump(self.recordatorios, f, ensure_ascii=False)

    def recordar(self, datos):
        vence = time.time() + float(datos.get("segundos") or 60)
        if datos.get("hora_reloj"):
            h, m = map(int, datos["hora_reloj"].split(":"))
            vence = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
            if vence <= time.time():
                vence += 86400
        with self.candado:
            nuevo = {"texto": datos.get("texto") or "Recordatorio", "vence": vence}
            if datos.get("de"):  # al repetir una rutina, su aviso empieza de nuevo en vez de sonar dos veces
                nuevo["de"] = datos["de"]
                self.recordatorios = [r for r in self.recordatorios if (r.get("de"), r["texto"]) != (nuevo["de"], nuevo["texto"])]
            self.recordatorios.append(nuevo)
            self._guardar()

    def pendientes(self):
        with self.candado:
            return [dict(r) for r in self.recordatorios]

    def quitar(self, avisos):
        with self.candado:
            self.recordatorios = [r for r in self.recordatorios if r not in avisos]
            self._guardar()

    def vencidos(self):
        with self.candado:
            ya = [r for r in self.recordatorios if r["vence"] <= time.time()]
            if ya:
                self.recordatorios = [r for r in self.recordatorios if r not in ya]
                self._guardar()
        return ya

    def saludo(self):
        """(lo que se repite cada día, lo que cambia)"""
        d = datetime.now()
        hola = "Buenos días" if d.hour < 12 else "Buenas tardes" if d.hour < 19 else "Buenas noches"
        hora = d.hour % 12 or 12
        partes = [f"{'Es la' if hora == 1 else 'Son las'} {hora}{f' y {d.minute}' if d.minute else ' en punto'} "
                  f"del {DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]}."]

        def lista(rs):
            return "; ".join(r["texto"] for r in rs[:3]) + (f"; y {len(rs) - 3} más" if len(rs) > 3 else "")

        pasados = self.vencidos()
        if pasados:
            partes.append("Mientras no estabas " + ("venció un recordatorio" if len(pasados) == 1
                          else f"vencieron {len(pasados)} recordatorios") + f": {lista(pasados)}.")
        fin = d.replace(hour=23, minute=59, second=59).timestamp()
        hoy = sorted((r for r in self.recordatorios if r["vence"] <= fin), key=lambda r: r["vence"])
        partes.append(f"Para hoy tienes {'un pendiente' if len(hoy) == 1 else f'{len(hoy)} pendientes'}: {lista(hoy)}."
                      if hoy else "No tienes pendientes para hoy.")
        return f"{hola}, {self.nombre}.", " ".join(partes)

    def transcribir(self, pcm, palabras=None, seguida=False):
        if palabras is None:
            rec = vosk.KaldiRecognizer(self.vosk, HZ)
            rec.SetWords(True)
            rec.AcceptWaveform(pcm + b"\0" * HZ)
            palabras = json.loads(rec.FinalResult()).get("result", [])
        local = " ".join(p["word"] for p in palabras).strip()
        if not local:
            return ""
        # Las órdenes simples que se oyeron con claridad no salen de esta PC
        confianza = [p["conf"] for p in palabras]
        numerado = cifras(local)
        espera_si, dictando = self.pc.hay_pendiente(self.uid), self.pc.espera_numero(self.uid)
        if espera_si:
            respuesta = self._si_o_no(pcm, local)
            if respuesta:
                return respuesta
        dudoso = espera_si and self.pc.es_si(local)
        # «novecientos treinta y tres» lo convierte mejor Gemini
        dudoso = dudoso or (dictando and re.search(r"\w+cientos|\bciento\b|\bmil\b", local) is not None)
        # Si encaja entera con una orden conocida, basta menos claridad (lo delicado pregunta igualmente)
        dicta_rutina = self.pc.espera_rutina(self.uid) and not self.pc.es_no(local)
        if dicta_rutina:
            pass  # nombres de programas: los entiende mucho mejor Gemini
        elif min(confianza) >= 0.5 and not dudoso and (despedida(local) or self.pc.interpretar(self.uid, numerado)):
            return numerado
        if min(confianza) >= 0.85 and not dudoso and not dicta_rutina:  # se oyó con claridad: no hace falta subir el audio
            return numerado
        if seguida and not espera_si and sum(confianza) / len(confianza) < 0.6:
            return ""  # sin «Oye JLG» delante, un murmullo no se manda a Google
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(HZ)
            w.writeframes(pcm)
        try:
            t = self.s.types
            x = self.s.generar_simple(
                [t.Part.from_bytes(data=b.getvalue(), mime_type="audio/wav"),
                 "Transcribe exactamente lo que dice este audio en español, sin comentarios ni comillas. "
                 "Si no hay voz clara, responde solo: NADA"],
                t.GenerateContentConfig(temperature=0, http_options=t.HttpOptions(timeout=12000)),
                primero=self.s.MODELO_MEMORIA)
            x = (x.text or "").strip()
            # Con un ruido, a veces devuelve «00:00» o parecido
            if normal(x) == "nada" or (not dictando and not re.search(r"[a-záéíóúñ]", x.lower())):
                return ""
            return cifras(x)
        except Exception as e:
            print(f"Transcripción local por fallo de red: {str(e)[:100]}")
            return "" if dudoso else numerado  # un «sí» poco claro no autoriza nada

    def _si_o_no(self, pcm, libre):
        """Un «sí» autoriza algo delicado: tienen que coincidir dos reconocedores («así» y «seis» engañan a uno)."""
        rec = vosk.KaldiRecognizer(self.vosk, HZ, json.dumps(
            ["sí", "sí hazlo", "confirmo", "dale", "adelante", "no", "no lo hagas", "mejor no", "cancela", "[unk]"],
            ensure_ascii=False))
        rec.SetWords(True)
        rec.AcceptWaveform(pcm + b"\0" * HZ)
        palabras = json.loads(rec.FinalResult()).get("result", [])
        frase = " ".join(p["word"] for p in palabras)
        seguro = min((p["conf"] for p in palabras), default=0)
        if self.pc.es_no(frase) and seguro >= 0.8:
            return "no"
        libre = normal(libre)
        if self.pc.es_si(frase) and seguro >= 0.95 and len(libre.split()) <= 3 and (
                self.pc.es_si(libre) or libre.split()[0] == "si"):
            return "sí"
        return None

    def anotar(self, texto):
        """Guarda el resultado de un encargo en el chat, para poder seguir hablando de él."""
        if not self.conv:
            return
        with self.s.app.app_context():
            conv = self.s.db.session.get(self.s.Conversacion, int(self.conv))
            if conv:
                self.s.db.session.add(self.s.Mensaje(conversacion=conv, rol="model", contenido=texto))
                self.s.db.session.commit()

    def preguntar(self, texto):
        return "".join(self.preguntar_en_directo(texto))

    def preguntar_en_directo(self, texto):
        """La respuesta según se va escribiendo. Hay que recorrerla entera para que quede guardada."""
        datos = {"message": texto, "voz": "1"}
        if self.conv:
            datos["conversacion_id"] = str(self.conv)
        r = self.cliente.post("/api/chat", data=datos, content_type="multipart/form-data")
        if r.status_code != 200:
            print(f"Chat {r.status_code}: {r.get_data(as_text=True)[:200]}")
            self.conv = None
            yield "Tuve un problema para responder. Inténtalo otra vez."
            return
        self.conv = r.headers.get("X-Conversacion-Id") or self.conv
        if r.headers.get("X-Recordatorio"):
            self.recordar(json.loads(unquote(r.headers["X-Recordatorio"])))
        letras = codecs.getincrementaldecoder("utf-8")("replace")
        for bloque in r.iter_encoded():
            yield letras.decode(bloque)
        r.close()


_NUM = {n: i for i, n in enumerate(
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete "
    "dieciocho diecinueve veinte veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis veintisiete "
    "veintiocho veintinueve".split())}
_NUM.update({"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80,
             "noventa": 90, "cien": 100})


def cifras(texto):
    """«en treinta y cinco minutos» -> «en 35 minutos»: los recordatorios esperan números."""
    t = re.sub(r"\b(un|una) (?=(minuto|hora|segundo)\b)", "1 ", texto)
    t = re.sub(r"\bmedia hora\b", "30 minutos", t)
    decenas = "treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa"
    t = re.sub(rf"\b({decenas}) y (uno|un|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)\b",
               lambda m: str(_NUM[m[1]] + _NUM.get(m[2], 1)), t)
    t = re.sub(r"\b(" + "|".join(n for n in _NUM if n != "uno") + r")\b", lambda m: str(_NUM[m[1]]), t)
    return re.sub(r"\ba las (\d+) y (\d+)\b", lambda m: f"a las {m[1]}:{int(m[2]):02d}", t)


def despedida(texto):
    t = re.sub(r"\s*(jlg|jota ele ge)$", "", normal(texto))
    if re.fullmatch(r"(silencio|callate|para|basta|ya|nada|olvidalo|gracias|hasta luego|adios|eso es todo)", t):
        return "callar"
    if re.fullmatch(r"(deja de escuchar|apaga el microfono|silencia el microfono|descansa)", t):
        return "silenciar"
    return None


# ---------------------------------------------------------------- programa
class Asistente:
    def __init__(self):
        self.estado, self.silenciado, self.ultimo = "iniciando", False, ""
        self.cola = queue.Queue()
        self.relevar, self.version_fallida = False, None
        self.oido = self.cerebro = self.voz = None
        self.seguidas = 0
        self.abrir_reporte, self.respondido = False, ""
        self.movil = None
        try:
            with open(AJUSTES, encoding="utf-8") as f:
                self.seguir = json.load(f).get("seguir_escuchando", True) is True
        except (OSError, ValueError, AttributeError):
            self.seguir = True

    # ---- sonido y órdenes (hilos)
    def poner(self, estado):
        self.estado = estado
        if estado == "te_escucho":
            t = np.linspace(0, 0.14, int(HZ * 0.14), False)
            sd.play((np.sin(2 * np.pi * 880 * t) * np.hanning(len(t)) * 3500).astype(np.int16), HZ)

    def decir(self, texto, **opciones):
        self.poner("hablando")
        self._tras_hablar(texto, self.voz.decir(texto, **opciones))

    def activar(self):
        """Le hablaron a propósito: se calla y la cuenta de respuestas encadenadas vuelve a empezar."""
        self.voz.callar()
        self.seguidas = 0

    def cambiar_seguir(self):
        self.seguir = not self.seguir
        with open(AJUSTES, "w", encoding="utf-8") as f:
            json.dump({"seguir_escuchando": self.seguir}, f)

    def _tras_hablar(self, texto, seguido, charla=False):
        if self.estado in ("hablando", "pensando"):
            self.poner("silenciado" if self.silenciado else "espera" if self.oido else "iniciando")
        if not seguido or not self.oido or self.silenciado:
            return
        pc, uid = self.cerebro.pc, self.cerebro.uid
        en_juego = pc.hay_pendiente(uid) or pc.en_dialogo(uid)
        if self.seguidas >= MAX_SEGUIDAS and not en_juego:
            return
        # Si termina preguntando, se puede contestar sin repetir «Oye JLG»
        if re.search(r"(\?|dime cu[aá]l[^.\n]*[.»]*)\s*$", para_leer(texto), re.I):
            self.seguidas += 1
            time.sleep(0.25)
            if pc.espera_numero(uid) or pc.espera_rutina(uid):
                self.oido.escuchar(12, 25)  # al dictar un número se hacen pausas
            else:
                self.oido.escuchar(8 if pc.en_dialogo(uid) else 6, 10)
        elif charla and self.seguir and not en_juego:  # y tras una respuesta, se puede seguir charlando
            self.seguidas += 1
            time.sleep(0.25)
            self.oido.escuchar(6, 10, True)

    def atender(self, pcm, palabras=None, seguida=False):
        texto = self.cerebro.transcribir(pcm, palabras, seguida)
        if len(normal(texto)) < 2:
            if self.cerebro.pc.hay_pendiente(self.cerebro.uid):
                self.decir("No te oí bien. ¿Lo hago?")
            elif self.cerebro.pc.espera_rutina(self.cerebro.uid):
                self.decir("No te oí bien. ¿Me lo repites?")
            else:
                self.poner("espera")
            return
        if not re.match(r"(?:quiero\s+)?report", normal(texto)):
            self.ultimo = texto
        fin = despedida(texto)
        if seguida and re.fullmatch(r"(no|no gracias|nada mas|muchas gracias|ok gracias|gracias jlg|espera|detente|ya esta|eso era todo)", normal(texto)):
            fin = "callar"
        if fin == "callar":
            self.cerebro.pc.olvidar(self.cerebro.uid)
            self.poner("espera")
        elif fin == "silenciar":
            self.decir("Apago el micrófono. Para activarlo, haz clic en la esfera.")
            self.silenciar(True)
        else:
            self.responder(texto)

    def responder(self, texto):
        """Piensa y habla a la vez: cada frase se prepara mientras suena la anterior."""
        listas, completo = queue.Queue(), []

        def pensar():
            def trozos():
                for t in self.cerebro.preguntar_en_directo(texto):
                    if t.startswith("🔎 *"):  # va a buscar en internet, que tarda
                        listas.put(("Lo busco en internet.", self.voz.preparar("Lo busco en internet.", fija=True)))
                    completo.append(t)
                    yield t
            llegan = trozos()
            try:
                for frase in frases(llegan):
                    if not self.voz.parar.is_set():
                        listas.put((frase, self.voz.preparar(frase)))
                for _ in llegan:  # aunque ya no se lea, se termina para que quede guardada
                    pass
            except Exception as e:
                print(f"Error al responder: {type(e).__name__}: {str(e)[:200]}")
                fallo = self.cerebro.s.explicar_fallo(e)
                listas.put((fallo, self.voz.preparar(fallo)))
            finally:
                listas.put(None)

        def partes():
            avisado = False
            while True:
                try:
                    parte = listas.get(timeout=1 if avisado else 4)
                except queue.Empty:
                    if not avisado:
                        avisado = True
                        yield "Dame un momento.", self.voz.preparar("Dame un momento.", fija=True)
                    elif self.voz.parar.is_set():
                        return
                    continue
                if parte is None or self.voz.parar.is_set():
                    return
                self.poner("hablando")
                yield parte

        self.voz.parar.clear()
        hilo = threading.Thread(target=pensar, daemon=True)
        hilo.start()
        seguido = self.voz.decir_partes(partes())
        hilo.join(60)  # la siguiente orden espera a que esta quede guardada
        if not self.abrir_reporte:  # «reporta un problema» no es lo que falló
            self.respondido = para_leer("".join(completo))
        self._tras_hablar("".join(completo), seguido, charla=True)

    def trabajar(self):
        try:
            if not os.path.isdir(MODELO):
                raise RuntimeError("falta el modelo de voz: ejecuta activar_inicio.bat")
            self.voz, cerebro = Voz(sintetizar), Cerebro()
            saludo = None
            if cerebro.nombre:
                hola, resto = cerebro.saludo()
                preparado = self.voz.preparar(resto)

                def saludar():
                    if self.voz.decir(hola, fija=True):
                        self.decir(resto, preparado=preparado)
                self.poner("hablando")
                saludo = threading.Thread(target=saludar, daemon=True)
                saludo.start()
                try:
                    preparado.exception(25)  # lo pesado se carga cuando la voz ya está lista, para no frenarla
                except TimeoutError:
                    pass
            cargar_audio()
            vosk.SetLogLevel(-1)
            modelo = vosk.Model(MODELO)
            cerebro.cargar(modelo)
            import autonomo
            cerebro.pc.gestor = autonomo.Gestor(
                cerebro.s, lambda texto, tarea: self.cola.put(("encargo", (texto, tarea))), cerebro.recordar)
            cerebro.pc.actualizador = self.pedir_actualizacion
            cerebro.pc.rutinas.avisar = cerebro.recordar
            cerebro.pc.avisos.fuente = cerebro
            cerebro.pc.reportador = self.pedir_reporte
            self.cerebro = cerebro
            if self.cerebro.uid is None:
                self.voz.decir("Todavía no hay ninguna cuenta en esta computadora. Crea la tuya abriendo iniciar punto bat.")
                return
            if saludo:
                saludo.join()
            self.oido = Oido(modelo, lambda *oido: self.cola.put(("orden", oido)), self.poner,
                             self.activar, self.voz.diciendo)
        except Exception as e:
            print(f"No pude arrancar: {e}")
            ctypes.windll.user32.MessageBoxW(0, f"JLG IA no pudo arrancar:\n{str(e)[:300]}", "JLG IA", 0x10)
            os._exit(1)
        threading.Thread(target=self.microfono, daemon=True).start()
        threading.Thread(target=self.avisos, daemon=True).start()
        if not saludo:
            self.decir(" ".join(cerebro.saludo()))
        print(f"{datetime.now():%d/%m %H:%M:%S} listo para escuchar")
        import movil
        self.movil = movil.Enlace(lambda oid, texto: self.cola.put(("celular", (oid, texto, time.time()))),
                                  lambda: self.cola.put(("decir", "Desconectaron tu celular desde la web.")))
        cerebro.pc.al_movil = self.movil.enviar
        cerebro.pc.ultima_respuesta = lambda: self.respondido
        import actualizar
        marca = actualizar.leer_marca(borrar=True)
        if marca.get("resultado") == "bien":
            self.decir("Ya tengo la versión nueva.", fija=True)
        elif marca.get("resultado") == "mal":
            self.decir("La versión nueva no arrancó bien, así que volví a la anterior.", fija=True)
        self.version_fallida = marca.get("fallida") or (marca.get("version") if marca.get("resultado") == "mal" else None)
        if self.version_fallida:  # no se vuelve a ofrecer sola; pidiéndola sí
            actualizar.anotar(BASE, fallida=self.version_fallida)
        self.decir("Ya te escucho. ¿En qué te ayudo?", fija=True)
        threading.Thread(target=self.vigilar_versiones, daemon=True).start()
        while True:
            tipo, dato = self.cola.get()
            try:
                if tipo == "orden":
                    self.atender(*dato)
                elif tipo == "encargo":
                    self.contar_encargo(*dato)
                elif tipo == "celular":
                    self.atender_celular(*dato)
                elif tipo == "version":
                    self.ofrecer_version(dato)
                else:
                    self.decir(dato)
            except Exception as e:
                print(f"Error al atender: {type(e).__name__}: {str(e)[:200]}")
                self.poner("espera")
            if self.relevar:  # ya se ha dicho en voz alta: se cierra y arranca la versión nueva
                import actualizar
                actualizar.lanzar_relevo()
                os._exit(0)

    # ---- actualizaciones
    def vigilar_versiones(self):
        """Una vez al día. Si no hay internet o la web no contesta, lo intenta más tarde sin molestar."""
        import actualizar
        if actualizar.es_desarrollo():
            return
        time.sleep(180)  # primero que la PC termine de arrancar
        while True:
            espera = 24 * 3600
            try:
                datos = actualizar.buscar()
                if datos and datos["version"] != self.version_fallida:
                    self.cola.put(("version", datos))
            except Exception as e:
                print(f"Actualizaciones: {str(e)[:120]}")
                espera = 2 * 3600
            time.sleep(espera)

    def atender_celular(self, oid, texto, llego):
        """Una orden que llega del celular. Siempre se oye en la laptop, para que nadie la use a escondidas."""
        import movil
        if time.time() - llego > 30:
            self.movil.responder(oid, "La laptop estaba ocupada y no lo hizo. Prueba otra vez.")
            return
        try:
            respuesta = movil.hacer(self.cerebro, texto)
        except Exception as e:
            print(f"Error al atender: {type(e).__name__}: {str(e)[:200]}")
            respuesta = "No pude hacerlo en la laptop."
        self.movil.responder(oid, respuesta)
        self.decir(f"Desde tu celular: {re.sub(r'[?¿]', '', texto)}.")

    def conectar_celular(self, codigo):
        def probar():
            error = self.movil.vincular(codigo)
            self.cola.put(("decir", error or "Listo, conecté tu celular. Ya puedes pedirme cosas desde la web."))
        threading.Thread(target=probar, daemon=True).start()

    def desconectar_celular(self):
        def cortar():
            self.movil.desvincular()
            self.cola.put(("decir", "Desconecté tu celular."))
        threading.Thread(target=cortar, daemon=True).start()

    def pedir_reporte(self):
        self.abrir_reporte = True  # la ventana la abre el hilo de la esfera
        return "Te abrí el formulario. Escribe qué pasó y revisa el texto antes de enviarlo."

    def pedir_actualizacion(self):
        """Lo pidió la persona, con la voz o desde la esfera. Busca aparte, porque la web puede tardar en despertar."""
        import actualizar
        if actualizar.es_desarrollo():
            return "Esta es la copia donde se programa JLG, así que no se actualiza desde la web."

        def mirar():
            try:
                datos = actualizar.buscar()
                self.cola.put(("version", datos) if datos else ("decir", "Ya tienes la última versión."))
            except Exception as e:
                print(f"Actualizaciones: {str(e)[:120]}")
                self.cola.put(("decir", "No pude mirar si hay una versión nueva. Prueba más tarde."))
        threading.Thread(target=mirar, daemon=True).start()
        return "Voy a mirar. Puede tardar un minuto."

    def ofrecer_version(self, datos):
        pc, uid = self.cerebro.pc, self.cerebro.uid
        if pc.hay_pendiente(uid) or pc.en_dialogo(uid) or (pc.gestor and pc.gestor.tarea):
            threading.Timer(30, lambda: self.cola.put(("version", datos))).start()
            return

        def hacer():
            import actualizar
            self.poner("pensando")
            try:
                actualizar.instalar(datos)
            except Exception as e:
                print(f"Actualización: {type(e).__name__}: {str(e)[:200]}")
                return f"No pude actualizarme: {str(e)[:120]}. Sigo con la versión de siempre."
            self.relevar = True
            return "Listo. Me cierro un momento y vuelvo con la versión nueva."
        pc.ofrecer(uid, "", [("actualizar JLG", hacer)])
        novedades = re.sub(r"[^\w\s,.;:áéíóúñü¿?¡!-]", "", str(datos.get("novedades") or ""))[:200]
        self.decir(f"Hay una versión nueva de JLG{': ' + novedades if novedades else ''}. ¿La instalo?")

    def contar_encargo(self, texto, tarea):
        """Dice cómo va o cómo acabó un encargo y, si toca, ofrece abrir lo creado o hacer lo propuesto."""
        pc, uid = self.cerebro.pc, self.cerebro.uid
        if pc.hay_pendiente(uid) or pc.en_dialogo(uid):  # hay un «sí» en juego: no se mezcla con esto
            threading.Timer(5, lambda: self.cola.put(("encargo", (texto, tarea)))).start()
            return
        if tarea is None:
            self.decir(texto)
            return
        self.cerebro.anotar(texto)
        pregunta = ""
        if tarea.propuesta:
            r = pc.CONFIRMABLES[tarea.propuesta["accion"]](uid, tarea.propuesta)
            if isinstance(r, tuple) and pc.ofrecer(uid, texto, [r]):
                pregunta = f" Además, propongo {r[0]}. ¿Lo hago?"
            elif isinstance(r, str):
                pc.olvidar(uid)
        elif tarea.creado and os.path.isfile(tarea.creado):
            ruta = tarea.creado
            if pc.ofrecer(uid, texto, [("abrir el documento", lambda: pc._abrir_ruta(ruta))]):
                pregunta = " ¿Te lo abro?"
        self.decir(texto + pregunta)

    def microfono(self):
        avisado = False
        while True:
            if self.silenciado:
                time.sleep(0.2)
                continue
            try:
                # Con cola, si el reconocimiento se retrasa un momento no se pierde ni una sílaba
                sonido = queue.Queue()
                with sd.RawInputStream(samplerate=HZ, blocksize=BLOQUE, channels=1, dtype="int16",
                                       callback=lambda datos, *_: sonido.put(bytes(datos))):
                    avisado = False
                    while not self.silenciado:
                        try:
                            self.oido.bloque(sonido.get(timeout=5))
                        except queue.Empty:
                            raise TimeoutError("dejó de llegar sonido")
            except Exception as e:
                print(f"Micrófono: {str(e)[:120]}")
                if isinstance(e, TimeoutError):  # pasa al suspender la laptop: se reconecta sin decir nada
                    time.sleep(1)
                    continue
                if not avisado:
                    avisado = True
                    self.cola.put(("decir", "No puedo usar el micrófono. Revisa que esté conectado y permitido en Windows."))
                time.sleep(5)

    def avisos(self):
        while True:
            time.sleep(1)
            for r in self.cerebro.vencidos():
                self.cola.put(("decir", f"Recordatorio: {r['texto']}."))

    def silenciar(self, si):
        self.silenciado = si
        self.poner("silenciado" if si else "espera")

    # ---- esfera (hilo principal)
    def clic(self):
        if self.oido is None:
            return
        if self.voz.hablando:
            self.voz.callar()
        elif self.silenciado:
            self.silenciar(False)
        else:
            self.seguidas = 0
            self.oido.escuchar(6)

    def esfera(self):
        import tkinter as tk

        import esfera
        escala = esfera.escala_pantalla()
        raiz = tk.Tk()
        raiz.title("JLG IA")
        raiz.overrideredirect(True)
        raiz.attributes("-topmost", True)
        T = round(esfera.LADO * escala)
        raiz.geometry(f"{T}x{T}+{raiz.winfo_screenwidth() - T - round(4 * escala)}+{raiz.winfo_screenheight() - T - round(56 * escala)}")
        raiz.configure(cursor="hand2")
        raiz.update_idletasks()
        threading.Thread(target=self.trabajar, daemon=True).start()  # el saludo no espera al dibujo
        dibujo, superficie = esfera.Dibujo(escala), esfera.Superficie(raiz.winfo_id(), T)

        arrastre = {}

        def pulsar(e):
            arrastre.update(x=e.x, y=e.y, movido=False)

        def mover(e):
            if arrastre["movido"] or abs(e.x - arrastre["x"]) + abs(e.y - arrastre["y"]) > 6:
                arrastre["movido"] = True
                raiz.geometry(f"+{e.x_root - arrastre['x']}+{e.y_root - arrastre['y']}")

        def nuevo_contacto():
            from tkinter import messagebox, simpledialog
            nombre = simpledialog.askstring("JLG IA", "Nombre (por ejemplo, mamá):", parent=raiz)
            numero = simpledialog.askstring("JLG IA", f"Número de {nombre}:", parent=raiz) if nombre else None
            if numero:
                valido = self.cerebro.pc._telefono(numero)
                if valido:
                    self.cerebro.pc.guardar_contacto(nombre.strip()[:40], valido)
                messagebox.showinfo("JLG IA", f"Guardé a {nombre}." if valido else "Ese número no es válido.", parent=raiz)

        def conectar():
            from tkinter import simpledialog
            codigo = simpledialog.askstring("JLG IA", "En tu celular entra en la web de JLG, abre el menú, toca\n«Mi laptop» y pide un código. Escríbelo aquí:", parent=raiz)
            if codigo and codigo.strip():
                self.conectar_celular(codigo.strip())

        def menu(e):
            m = tk.Menu(raiz, tearoff=0)
            if self.ultimo:
                m.add_command(label=f"Oí: «{self.ultimo[:60]}»", state="disabled")
                m.add_separator()
            m.add_command(label="Activar micrófono" if self.silenciado else "Silenciar micrófono",
                          command=lambda: self.silenciar(not self.silenciado))
            m.add_command(label=("✓ " if self.seguir else "") + "Seguir escuchando tras responder", command=self.cambiar_seguir)
            if self.cerebro:
                m.add_command(label="Añadir contacto de WhatsApp…", command=nuevo_contacto)
                if self.movil:
                    m.add_command(label="Desconectar mi celular" if self.movil.clave else "Conectar con mi celular…",
                                  command=self.desconectar_celular if self.movil.clave else conectar)
                m.add_command(label="Buscar actualizaciones", command=lambda: self.cola.put(("decir", self.pedir_actualizacion())))
            m.add_command(label="Reportar un problema…", command=self.pedir_reporte)
            m.add_command(label="Cerrar JLG IA", command=lambda: os._exit(0))
            m.tk_popup(e.x_root, e.y_root)

        raiz.bind("<ButtonPress-1>", pulsar)
        raiz.bind("<B1-Motion>", mover)
        raiz.bind("<ButtonRelease-1>", lambda e: None if arrastre.get("movido") else self.clic())
        raiz.bind("<Button-3>", menu)

        suave = {"nivel": 0.0}
        formulario = {"v": None}

        def reportar():
            self.abrir_reporte = False
            if formulario["v"] is not None and formulario["v"].winfo_exists():
                formulario["v"].lift()
                return
            import reportar as r
            formulario["v"] = r.ventana(raiz, BASE, self.ultimo, self.respondido)

        def animar():
            if self.abrir_reporte:
                try:
                    reportar()
                except Exception as e:  # la esfera no se para por esto
                    print(f"Error al atender: {type(e).__name__}: {str(e)[:200]}")
            estado = self.estado
            activo = estado in ("escuchando", "te_escucho", "pensando", "hablando")
            nivel = self.oido.nivel if self.oido else 0.0
            suave["nivel"] += (nivel - suave["nivel"]) * 0.45  # sigue la voz sin dar saltos
            superficie.pintar(dibujo.fotograma(estado, time.time(), suave["nivel"]))
            raiz.after(40 if activo else 400 if estado == "silenciado" else 100, animar)

        animar()
        raiz.mainloop()


if __name__ == "__main__":
    Asistente().esfera()
