"""Control de esta PC por voz o texto (Windows).

La IA únicamente traduce la frase a acciones de la lista ACCIONES; quien decide qué se puede
ejecutar es este archivo. Borrar, mover, enviar, cerrar y apagar solo se preparan: se hacen cuando la
persona responde «sí», y esa respuesta la reconoce este archivo, nunca la IA.
"""
import ctypes
import difflib
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
from ctypes import wintypes
from datetime import datetime

DISPONIBLE = os.name == "nt"
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TITULO_PROPIO = "JLG IA"

# Se abren con su programa. Lo ejecutable (exe, bat, js, lnk...) solo se muestra en su carpeta
EXT_SEGURAS = {
    "pdf", "doc", "docx", "odt", "rtf", "txt", "md", "xls", "xlsx", "csv", "ods", "ppt", "pptx", "odp",
    "png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "mp3", "wav", "m4a", "flac", "ogg",
    "mp4", "mkv", "avi", "mov", "webm", "psd", "ai", "dwg", "dxf", "pbix", "zip", "rar", "7z", "epub",
}
TIPOS = {
    "documento": {"pdf", "doc", "docx", "odt", "rtf", "txt", "md"},
    "hoja": {"xls", "xlsx", "csv", "ods"},
    "presentacion": {"ppt", "pptx", "odp"},
    "imagen": {"png", "jpg", "jpeg", "gif", "webp", "bmp", "heic"},
    "audio": {"mp3", "wav", "m4a", "flac", "ogg"},
    "video": {"mp4", "mkv", "avi", "mov", "webm"},
    "pdf": {"pdf"},
}
CARPETAS_OMITIDAS = {"node_modules", "__pycache__", "venv", "env", "appdata", "site-packages", "$recycle.bin"}


def _norm(texto):
    t = "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9ñ+#]+", " ", t).strip()


_VACIAS = {"de", "del", "la", "el", "los", "las", "mi", "mis", "un", "una", "y", "en", "para", "sobre"}


def _parecido(pedido, nombre):
    p, n = _norm(pedido), _norm(nombre)
    if not p or not n:
        return 0.0
    if p == n or p.replace(" ", "") == n.replace(" ", ""):
        return 1.0
    palabras = n.split()
    if n.startswith(p + " "):
        return 0.95 - min(len(palabras), 10) * 0.005
    claves = [x for x in p.split() if x not in _VACIAS] or p.split()
    aciertos = sum(x in palabras or x.rstrip("s") in palabras or x + "s" in palabras for x in claves)
    if aciertos == len(claves):
        return 0.88 - min(len(palabras), 10) * 0.005
    if aciertos >= 2 and aciertos / len(claves) >= 0.6:
        return 0.7
    if len(p) >= 4 and p.replace(" ", "") in n.replace(" ", ""):
        return 0.8 - min(len(palabras), 10) * 0.005
    return difflib.SequenceMatcher(None, p, n).ratio() * 0.85


def _powershell(orden, espera=15):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + orden],
                       capture_output=True, timeout=espera, creationflags=SIN_VENTANA)
    return r.returncode, r.stdout.decode("utf-8", "replace").strip()


# ---------------------------------------------------------------- programas
_apps, _apps_ts, _apps_candado = [], 0.0, threading.Lock()
_abierto_ts = 0.0  # último programa abierto: su ventana tarda en aceptar teclas


def programas():
    """Todo lo que aparece en el menú Inicio: [(nombre, id)]."""
    global _apps, _apps_ts
    with _apps_candado:
        if not _apps or time.time() - _apps_ts > 1800:
            _, salida = _powershell("ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name,AppID)", 30)
            _apps = [(a["Name"].strip(), a["AppID"]) for a in json.loads(salida or "[]")
                     if a.get("Name") and not re.search(r"desinstalar|uninstall", a["Name"], re.I)]
            _apps_ts = time.time()
        return _apps


def buscar_programa(nombre, minimo=0.74):
    mejor = max(((_parecido(nombre, n), n, i) for n, i in programas()), default=(0, "", ""))
    return mejor if mejor[0] >= minimo else None


def abrir_programa(nombre):
    global _abierto_ts
    r = buscar_programa(nombre)
    if not r:
        return f"⚠️ No encontré ningún programa llamado **{nombre}**."
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{r[2]}"])
    _abierto_ts = time.time()
    return f"🚀 Abriendo **{r[1]}**."


# ---------------------------------------------------------------- archivos y carpetas
def carpetas_usuario():
    """Rutas reales aunque estén dentro de OneDrive."""
    ids = {"escritorio": "Desktop", "documentos": "Personal", "imagenes": "My Pictures",
           "musica": "My Music", "videos": "My Video", "descargas": "{374DE290-123F-4565-9164-39C4925E467B}"}
    import winreg
    rutas = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        for nombre, valor in ids.items():
            try:
                ruta = os.path.expandvars(winreg.QueryValueEx(k, valor)[0])
            except OSError:
                ruta = os.path.join(os.path.expanduser("~"), "Downloads") if nombre == "descargas" else ""
            if os.path.isdir(ruta):
                rutas[nombre] = ruta
    return rutas


def buscar_archivos(nombre, tipo=None, maximo=5, limite_s=5.0, carpetas=False):
    fin = time.time() + limite_s
    vistos, hallados = set(), []
    exts = TIPOS.get(_norm(tipo)) if tipo else None
    for raiz in carpetas_usuario().values():
        for ruta, dirs, archivos in os.walk(raiz):
            if time.time() > fin:
                break
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in CARPETAS_OMITIDAS]
            if ruta.lower() in vistos:
                dirs[:] = []
                continue
            vistos.add(ruta.lower())
            for a in (dirs if carpetas else archivos):
                base, ext = (a, "") if carpetas else os.path.splitext(a)
                if exts and ext[1:].lower() not in exts:
                    continue
                if a.startswith(("~$", ".")) or a.lower() == "desktop.ini":
                    continue
                puntos = max(_parecido(nombre, base), _parecido(nombre, a))
                if puntos >= 0.68:
                    completa = os.path.join(ruta, a)
                    try:
                        hallados.append((puntos, os.path.getmtime(completa), completa))
                    except OSError:
                        pass
    hallados.sort(key=lambda h: (round(h[0], 1), h[1]), reverse=True)
    return hallados[:maximo]


def _abrir_ruta(ruta):
    nombre = os.path.basename(ruta)
    if os.path.isdir(ruta):
        os.startfile(ruta)
        return f"📂 Abriendo la carpeta **{nombre}**."
    if os.path.splitext(ruta)[1][1:].lower() in EXT_SEGURAS:
        os.startfile(ruta)
        return f"📄 Abriendo **{nombre}**."
    subprocess.Popen(f'explorer.exe /select,"{ruta}"')
    return f"📂 **{nombre}** puede ejecutar código, así que solo te lo muestro en su carpeta."


_ultimos = {}  # uid -> rutas de la última búsqueda, para «abre el dos»


def _listar(uid, hallados):
    _ultimos[uid] = [h[2] for h in hallados]
    lineas = [f"{i}. **{os.path.basename(r)}** · {os.path.basename(os.path.dirname(r))}"
              for i, r in enumerate(_ultimos[uid], 1)]
    return "\n".join(lineas)


def buscar_o_abrir(uid, nombre, tipo, abrir):
    hallados = buscar_archivos(nombre, tipo)
    if not hallados:
        return f"🔎 No encontré archivos parecidos a **{nombre}** en tus carpetas."
    claro = len(hallados) == 1 or hallados[0][0] - hallados[1][0] >= 0.1
    if abrir and claro:
        return _abrir_ruta(hallados[0][2])
    return f"🔎 Encontré esto:\n\n{_listar(uid, hallados)}\n\nDime cuál abro, por ejemplo «abre el uno»."


def abrir_numero(uid, numero):
    rutas = _ultimos.get(uid) or []
    if not 1 <= numero <= len(rutas):
        return "⚠️ No tengo ese número en la última búsqueda."
    if not os.path.exists(rutas[numero - 1]):
        return "⚠️ Ese archivo ya no está ahí."
    return _abrir_ruta(rutas[numero - 1])


def abrir_carpeta(uid, nombre):
    clave = _norm(nombre).replace("mis ", "").replace("fotos", "imagenes")
    conocidas = carpetas_usuario()
    if clave in conocidas:
        return _abrir_ruta(conocidas[clave])
    hallados = buscar_archivos(nombre, carpetas=True)
    if not hallados:
        return f"📂 No encontré la carpeta **{nombre}**."
    if len(hallados) == 1 or hallados[0][0] - hallados[1][0] >= 0.1:
        return _abrir_ruta(hallados[0][2])
    return f"📂 Hay varias:\n\n{_listar(uid, hallados)}\n\nDime cuál abro."


# ---------------------------------------------------------------- ventanas
if DISPONIBLE:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    for _f in ("IsWindowVisible", "SetForegroundWindow", "IsIconic"):
        getattr(user32, _f).argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):  # solo para que la unión tenga el tamaño correcto
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _UNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]

    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]


def _titulo(h):
    b = ctypes.create_unicode_buffer(300)
    user32.GetWindowTextW(h, b, 300)
    return b.value


def _clase(h):
    b = ctypes.create_unicode_buffer(120)
    user32.GetClassNameW(h, b, 120)
    return b.value


def ventanas():
    """Ventanas normales, de la más cercana al frente a la más lejana, sin contar la de JLG IA."""
    lista = []

    def visitar(h, _):
        oculta = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(oculta), 4)
        t = _titulo(h)
        if (user32.IsWindowVisible(h) and t and not oculta.value
                and not user32.GetWindowLongW(h, -20) & 0x80  # ventanas de herramientas
                and _clase(h) not in ("Progman", "WorkerW", "Shell_TrayWnd")
                and not t.startswith(TITULO_PROPIO)):
            lista.append((h, t))
        return True

    user32.EnumWindows(_ENUM(visitar), 0)
    return lista


def _buscar_ventana(nombre, espera=0.0):
    fin = time.time() + espera
    while True:
        vs = ventanas()
        if not _norm(nombre) or _norm(nombre) in ("activa", "actual", "esta", "ventana"):
            abiertas = [v for v in vs if not user32.IsIconic(v[0])]
            return abiertas[0] if abiertas else None
        # El nombre del programa suele ir al final: «Documento1 - Word»
        def puntos(v):
            return max([_parecido(nombre, v[1])] + [_parecido(nombre, p) for p in re.split(r"\s[-–—|]\s", v[1])])
        mejor = max(vs, key=puntos, default=None)
        if mejor and puntos(mejor) >= 0.74:
            return mejor
        if time.time() >= fin:
            return None
        time.sleep(0.3)


def _tecla(vk=0, letra=0, soltar=False):
    e = _INPUT(type=1)
    e.u.ki = _KEYBDINPUT(vk, letra, (4 if letra else 0) | (2 if soltar else 0), 0, 0)
    return e


def _enviar(teclas):
    return not teclas or user32.SendInput(
        len(teclas), (_INPUT * len(teclas))(*teclas), ctypes.sizeof(_INPUT)) == len(teclas)


def _al_frente(h):
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)
    if user32.GetForegroundWindow() != h:
        _enviar([_tecla(0x12), _tecla(0x12, soltar=True)])  # Alt: Windows solo cede el foco tras una tecla
        user32.SetForegroundWindow(h)
        time.sleep(0.25)
    return user32.GetForegroundWindow() == h


def mover_ventana(nombre, como):
    como = _norm(como)
    if como == "escritorio":
        for h, _ in ventanas():
            user32.ShowWindow(h, 6)
        return "🖥️ Minimicé las ventanas."
    v = _buscar_ventana(nombre)
    if not v:
        return f"⚠️ No veo una ventana de **{nombre}** abierta." if _norm(nombre) else "⚠️ No hay ventanas abiertas."
    h, t = v
    if como == "minimizar":
        user32.ShowWindow(h, 6)
        return f"🗕 Minimicé **{t}**."
    if como == "maximizar":
        user32.ShowWindow(h, 3)
        return f"🗖 Maximicé **{t}**."
    if como in ("izquierda", "derecha"):
        user32.ShowWindow(h, 9)
        info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        user32.GetMonitorInfoW(user32.MonitorFromWindow(h, 2), ctypes.byref(info))
        r = info.rcWork
        medio = (r.right - r.left) // 2
        x = r.left if como == "izquierda" else r.left + medio
        user32.SetWindowPos(h, None, x, r.top, medio, r.bottom - r.top, 0x0014)
        return f"🪟 Puse **{t}** a la {como}."
    return f"🪟 Aquí está **{t}**." if _al_frente(h) else f"⚠️ Windows no me dejó traer **{t}** al frente."


def escribir(texto, ventana=""):
    texto = "".join(c for c in str(texto)[:3000].replace("\r\n", "\n") if c == "\n" or c.isprintable())
    if not texto.strip():
        return "⚠️ No entendí qué texto escribir."
    inicio = time.time()
    v = _buscar_ventana(ventana, espera=10 if _norm(ventana) else 0)
    if not v:
        return "⚠️ No encontré la ventana donde escribir."
    if time.time() - inicio > 0.2 or time.time() - _abierto_ts < 12:
        time.sleep(2)  # recién abierta: se le da tiempo y se vuelve a localizar
        v = _buscar_ventana(ventana) or v
    h, t = v
    if _clase(h) in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
        return "⚠️ No escribo en terminales, porque el texto podría ejecutarse."
    if not _al_frente(h):
        return f"⚠️ No pude poner **{t}** al frente, así que no escribí nada."
    for i in range(0, len(texto), 40):
        if user32.GetForegroundWindow() != h:
            return "⚠️ Cambiaste de ventana y dejé de escribir."
        teclas = []
        for c in texto[i:i + 40]:
            if c == "\n":  # Mayús+Enter: salta de línea sin enviar el mensaje en los chats
                teclas += [_tecla(0x10), _tecla(0x0D), _tecla(0x0D, soltar=True), _tecla(0x10, soltar=True)]
                continue
            b = c.encode("utf-16-le")
            for j in range(0, len(b), 2):
                u = int.from_bytes(b[j:j + 2], "little")
                teclas += [_tecla(letra=u), _tecla(letra=u, soltar=True)]
        if not _enviar(teclas):
            return f"⚠️ Windows no me dejó escribir en **{t}**."
        time.sleep(0.03)
    return f"⌨️ Escribí el texto en **{t}**. No lo he enviado."


# ---------------------------------------------------------------- páginas web
SITIOS = {  # nombre: (portada, búsqueda)
    "youtube": ("https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "google": ("https://www.google.com", "https://www.google.com/search?q={q}"),
    "imagenes": ("https://images.google.com", "https://www.google.com/search?tbm=isch&q={q}"),
    "maps": ("https://www.google.com/maps", "https://www.google.com/maps/search/{q}"),
    "spotify": ("https://open.spotify.com", "https://open.spotify.com/search/{q}"),
    "tiktok": ("https://www.tiktok.com", "https://www.tiktok.com/search?q={q}"),
    "facebook": ("https://www.facebook.com", "https://www.facebook.com/search/top?q={q}"),
    "instagram": ("https://www.instagram.com", None),
    "wikipedia": ("https://es.wikipedia.org", "https://es.wikipedia.org/w/index.php?search={q}"),
    "github": ("https://github.com", "https://github.com/search?q={q}"),
    "netflix": ("https://www.netflix.com", "https://www.netflix.com/search?q={q}"),
    "twitch": ("https://www.twitch.tv", "https://www.twitch.tv/search?term={q}"),
    "gmail": ("https://mail.google.com", None), "drive": ("https://drive.google.com", None),
    "chatgpt": ("https://chatgpt.com", None), "gemini": ("https://gemini.google.com", None),
    "canva": ("https://www.canva.com", None), "whatsapp": ("https://web.whatsapp.com", None),
}
_OTROS_NOMBRES = {"google maps": "maps", "mapa": "maps", "mapas": "maps", "google imagenes": "imagenes", "yutub": "youtube",
                  "you tube": "youtube", "navegador": "google", "brave": "google", "chrome": "google", "internet": "google"}


def _primer_video(busqueda):
    """Enlace al primer vídeo, para que suene sin tocar nada. None si YouTube no lo deja ver."""
    from urllib.parse import quote
    from urllib.request import Request, urlopen
    try:
        url = SITIOS["youtube"][1].format(q=quote(busqueda))
        with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "es"}), timeout=6) as r:
            m = re.search(rb'"videoRenderer":\{"videoId":"([\w-]{11})"', r.read(3_000_000))
        return f"https://www.youtube.com/watch?v={m.group(1).decode()}" if m else None
    except Exception as e:
        print(f"⚠️ YouTube: {str(e)[:100]}", flush=True)
        return None


def abrir_web(sitio, busqueda="", reproducir=False):
    from urllib.parse import quote
    s, busqueda = _norm(sitio), str(busqueda or "").strip()[:200]
    s = _OTROS_NOMBRES.get(s, s) or "google"
    if s not in SITIOS:  # nunca se inventa una dirección: lo desconocido se busca
        busqueda, s = f"{sitio} {busqueda}".strip(), "google"
    portada, buscador = SITIOS[s]
    if not busqueda:
        os.startfile(portada)
        return f"🌐 Abriendo **{s.capitalize()}**."
    if not buscador:
        os.startfile(portada)
        return f"🌐 Abrí **{s.capitalize()}**, pero ahí no puedo buscar por ti."
    video = _primer_video(busqueda) if s == "youtube" and reproducir else None
    os.startfile(video or buscador.format(q=quote(busqueda)))
    return f"🎵 Pongo **{busqueda}** en YouTube." if video else f"🔎 Te abrí **{busqueda}** en {s.capitalize()}."


# ---------------------------------------------------------------- sonido, brillo y captura
def _entero(v, minimo, maximo):
    try:
        return max(minimo, min(maximo, int(float(v))))
    except (TypeError, ValueError):
        return None


def volumen(nivel=None, cambio=None):
    n, c = _entero(nivel, 0, 100), _entero(cambio, -100, 100)

    def pulsar(vk, veces):
        for _ in range(veces):
            _enviar([_tecla(vk), _tecla(vk, soltar=True)])
            time.sleep(0.005)

    if n is not None:  # cada pulsación mueve 2 puntos: se baja a cero y se sube
        pulsar(0xAE, 50)
        pulsar(0xAF, round(n / 2))
        return f"🔊 Volumen al {n} %."
    if c:
        pulsar(0xAF if c > 0 else 0xAE, max(1, round(abs(c) / 2)))
        return "🔊 Subí el volumen." if c > 0 else "🔉 Bajé el volumen."
    return "⚠️ No entendí a qué volumen."


def brillo(nivel=None, cambio=None):
    n, c = _entero(nivel, 0, 100), _entero(cambio, -100, 100)
    if n is None and not c:
        return "⚠️ No entendí a qué brillo."
    objetivo = str(n) if n is not None else (
        f"[Math]::Max(5,[Math]::Min(100,({c})+(Get-CimInstance -Namespace root/WMI WmiMonitorBrightness)[0].CurrentBrightness))")
    if n is not None:
        objetivo = str(max(5, n))  # nunca la pantalla a oscuras
    codigo, salida = _powershell(
        "$ErrorActionPreference='Stop'; "
        f"$n={objetivo}; Get-CimInstance -Namespace root/WMI WmiMonitorBrightnessMethods | "
        "Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{Timeout=[uint32]0;Brightness=[byte]$n} | Out-Null; $n")
    return f"🔆 Brillo al {salida} %." if codigo == 0 else "⚠️ Esta pantalla no deja cambiar el brillo."


# Ventanas que no se mandan a ningún sitio, aunque se pida mirarlas
_DELICADAS = re.compile(r"\b(contrasenas?|passwords?|bitwarden|1password|keepass\w*|lastpass|dashlane|banca|bancos?|banco|bcp|bbva|interbank|"
                        r"scotiabank|yape|plin|paypal|tarjetas?|cvv|api ?keys?|claves? (?:de )?api|api env|env|authenticator)\b")


def mirar(toda=False):
    """(imagen JPEG, título) de la ventana actual o de toda la pantalla; (None, motivo) si no se debe o no se puede.

    La imagen no se guarda en el disco: solo sirve para responder a esa pregunta.
    """
    import io
    from PIL import ImageGrab
    abiertas = [v for v in ventanas() if not user32.IsIconic(v[0])]
    for _, t in (abiertas if toda else abiertas[:1]):
        if _DELICADAS.search(_norm(t)):
            return None, ("🔒 Veo una ventana que parece de banco, claves o contraseñas, así que no la envío a Google. "
                          "Ciérrala o pon delante la que quieres que mire.")
    if not toda and not abiertas:
        return None, "👀 No hay ninguna ventana abierta que mirar."
    zona, titulo = None, "toda la pantalla"
    if not toda:
        h, titulo = abiertas[0]
        r = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) or r.right - r.left < 40 or r.bottom - r.top < 40:
            return None, "⚠️ No pude ver esa ventana."
        zona = (r.left, r.top, r.right, r.bottom)
    im = ImageGrab.grab(zona, all_screens=True).convert("RGB")
    im.thumbnail((1600, 1600))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return b.getvalue(), titulo


_sugerencias = {}  # uid -> último texto propuesto para usar («escríbelo», «cópialo»)


def sugerir(uid, respuesta):
    """Recuerda el texto que se propuso entre comillas de cita, listo para escribir o copiar."""
    citas = re.findall(r"^>\s?(.+)$", respuesta, re.M)
    if citas:
        _sugerencias[uid] = "\n".join(c.strip() for c in citas)[:1500]


def usar_sugerencia(uid, a):
    texto = _sugerencias.get(uid)
    if not texto:
        return "⚠️ No tengo ningún texto preparado. Pídeme primero que te proponga uno."
    if a.get("como") == "escribir":
        return escribir(texto)
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "[Console]::InputEncoding=[Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                       input=texto.encode("utf-8"), timeout=10, creationflags=SIN_VENTANA)
    return "📋 Copiado. Pégalo donde quieras con Control V." if r.returncode == 0 else "⚠️ No pude copiarlo."


def captura():
    from PIL import ImageGrab
    carpeta = os.path.join(carpetas_usuario().get("imagenes") or os.path.expanduser("~"), "Capturas JLG IA")
    os.makedirs(carpeta, exist_ok=True)
    nombre = datetime.now().strftime("captura_%Y-%m-%d_%H-%M-%S.png")
    ImageGrab.grab(all_screens=True).save(os.path.join(carpeta, nombre))
    return f"📸 Guardé la captura en Imágenes, en la carpeta **Capturas JLG IA** ({nombre})."


# ---------------------------------------------------------------- órdenes delicadas: solo tras un «sí»
# preparar_*() no toca nada: devuelve (lo que se va a hacer, función que lo hace). La función queda
# guardada con los datos ya resueltos y solo la ejecuta un «sí» de la persona. La IA no puede darlo.
SEGUNDOS_PARA_CONFIRMAR = 45
al_movil = None  # función del asistente de voz que manda un texto al celular de la persona
ultima_respuesta = lambda: ""  # noqa: E731  lo último que contestó, también del asistente de voz
reportador = None  # función del asistente de voz que abre el formulario para reportar un problema
actualizador = None  # función del asistente de voz que busca una versión nueva y la ofrece
def explicar_fallo():  # app.py la cambia por una que distingue sin internet, sin cuota…
    return "Gemini no respondió a tiempo. Repítemelo en un momento."


gestor = None  # modo autónomo (autonomo.Gestor); lo pone el asistente de voz
_dialogos = {}  # uid -> mensaje o contacto a medias, mientras se preguntan los datos que faltan
_pendientes = {}  # uid -> (vence, [(descripción, función)])
_apagado = {"n": 0, "que": None}
CONTACTOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "contactos_asistente.json")
_SI = re.compile(r"(si|si si|si hazlo|si por favor|si confirmo|si claro|si dale|si envialo|si borralo|si cierralo|si apagala|"
                 r"confirmo|confirmar|confirmado|dale|hazlo|adelante|claro|claro que si|de acuerdo|correcto)")
_NO = re.compile(r"(no|no no|no gracias|mejor no|no lo hagas|cancela|cancelar|cancelalo|olvidalo|dejalo|detente|espera|para)")


def olvidar(uid):
    _pendientes.pop(uid, None)
    _dialogos.pop(uid, None)


def hay_pendiente(uid):
    p = _pendientes.get(uid)
    if p and p[0] < time.time():
        olvidar(uid)
        p = None
    return bool(p)


def es_si(texto):
    return bool(_SI.fullmatch(_norm(texto)))


def es_no(texto):
    return bool(_NO.fullmatch(_norm(texto)))


def confirmar(uid):
    if not hay_pendiente(uid):
        return "No tengo nada pendiente de confirmar."
    _, tareas = _pendientes.pop(uid)
    respuestas = []
    for descripcion, hacer in tareas:
        try:
            respuestas.append(hacer())
        except Exception as e:
            print(f"⚠️ {descripcion[:60]}: {str(e)[:150]}", flush=True)
            respuestas.append(f"⚠️ No pude: {descripcion}.")
    return "\n\n".join(respuestas)


def cancelar(uid):
    habia = hay_pendiente(uid) or bool(_dialogo(uid))
    olvidar(uid)
    if _apagado["que"]:
        que, _apagado["que"] = _apagado["que"], None
        _apagado["n"] += 1
        return f"👍 Cancelado, no voy a {que}."
    if habia:
        return "👍 Cancelado, no hice nada."
    return (gestor and gestor.cancelar()) or "No había nada que cancelar."


def _ruta_segura(ruta):
    """Dentro de tus carpetas, y nunca una de esas carpetas entera."""
    real = os.path.normcase(os.path.realpath(ruta))
    raices = [os.path.normcase(os.path.realpath(r)) for r in carpetas_usuario().values()]
    return real not in raices and any(real.startswith(r + os.sep) for r in raices)


def _elegir(uid, a, verbo):
    """Encuentra el único archivo al que se refiere, o devuelve la pregunta para aclararlo."""
    n = _entero(a.get("numero"), 1, 99)
    if n:
        rutas = _ultimos.get(uid) or []
        if n > len(rutas):
            return None, "⚠️ No tengo ese número en la última búsqueda."
        ruta = rutas[n - 1]
    else:
        nombre = str(a.get("nombre") or "")[:100]
        carpeta = bool(a.get("es_carpeta"))
        hallados = buscar_archivos(nombre, a.get("tipo"), carpetas=carpeta) if _norm(nombre) else []
        if not hallados:
            return None, f"🔎 No encontré {'la carpeta' if carpeta else 'el archivo'} **{nombre}** en tus carpetas."
        if len(hallados) > 1 and hallados[0][0] - hallados[1][0] < 0.1:
            return None, f"🔎 Hay varios parecidos:\n\n{_listar(uid, hallados)}\n\nDime el número, por ejemplo «{verbo} el dos»."
        ruta = hallados[0][2]
    if not os.path.exists(ruta):
        return None, "⚠️ Ese archivo ya no está ahí."
    if not _ruta_segura(ruta):
        return None, "⚠️ Solo toco archivos dentro de tus carpetas personales."
    return ruta, None


def _describir(ruta):
    donde = os.path.basename(os.path.dirname(ruta))
    if os.path.isdir(ruta):
        n = sum(len(f) for _, _, f in os.walk(ruta))
        return f"la carpeta **{os.path.basename(ruta)}**, con {n} archivo{'' if n == 1 else 's'} dentro, que está en {donde}"
    return f"**{os.path.basename(ruta)}**, que está en {donde}"


def _a_papelera(ruta):
    class OP(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_ushort), ("abortado", wintypes.BOOL), ("mapa", ctypes.c_void_p), ("titulo", wintypes.LPCWSTR)]
    # ALLOWUNDO | NOCONFIRMATION | WANTNUKEWARNING: si no cupiera en la papelera, Windows pregunta antes de borrarlo del todo
    op = OP(None, 3, os.path.abspath(ruta) + "\0", None, 0x0040 | 0x0010 | 0x4000, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.abortado and not os.path.exists(ruta)


def preparar_borrar(uid, a):
    ruta, aviso = _elegir(uid, a, "borra")
    if aviso:
        return aviso

    def hacer():
        if not os.path.exists(ruta):
            return "⚠️ Ese archivo ya no está ahí."
        nombre = os.path.basename(ruta)
        return (f"🗑️ Mandé **{nombre}** a la papelera. Puedes recuperarlo desde ahí." if _a_papelera(ruta)
                else f"⚠️ No pude borrar **{nombre}**; puede que esté abierto.")
    return f"mandar a la papelera {_describir(ruta)}", hacer


def preparar_mover(uid, a):
    import shutil
    ruta, aviso = _elegir(uid, a, "mueve")
    if aviso:
        return aviso
    destino = _norm(a.get("destino")).replace("mis ", "").replace("fotos", "imagenes")
    carpeta = carpetas_usuario().get(destino)
    if not carpeta:
        hallados = buscar_archivos(str(a.get("destino") or "")[:80], carpetas=True) if destino else []
        if not hallados:
            return f"📂 No encontré la carpeta **{a.get('destino') or ''}**."
        if len(hallados) > 1 and hallados[0][0] - hallados[1][0] < 0.1:
            return "📂 Hay varias carpetas con ese nombre. Dime una más concreta."
        carpeta = hallados[0][2]
    nuevo = os.path.join(carpeta, os.path.basename(ruta))
    if os.path.normcase(os.path.dirname(ruta)) == os.path.normcase(carpeta):
        return f"**{os.path.basename(ruta)}** ya está en esa carpeta."
    if os.path.normcase(carpeta + os.sep).startswith(os.path.normcase(ruta + os.sep)):
        return "⚠️ No puedo mover una carpeta dentro de sí misma."

    def hacer():
        if os.path.exists(nuevo):
            return f"⚠️ En {os.path.basename(carpeta)} ya hay algo llamado **{os.path.basename(nuevo)}**. No moví nada."
        shutil.move(ruta, nuevo)
        return f"📦 Moví **{os.path.basename(nuevo)}** a {os.path.basename(carpeta)}."
    return f"mover {_describir(ruta)}, a la carpeta **{os.path.basename(carpeta)}**", hacer


def preparar_renombrar(uid, a):
    ruta, aviso = _elegir(uid, a, "renombra")
    if aviso:
        return aviso
    nuevo = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(a.get("nuevo") or "")).strip(" .")[:120]
    ext = "" if os.path.isdir(ruta) else os.path.splitext(ruta)[1]
    if ext and nuevo.lower().endswith(ext.lower()):
        nuevo = nuevo[:-len(ext)].rstrip(" .")
    if not nuevo:
        return "⚠️ No entendí el nombre nuevo."
    final = os.path.join(os.path.dirname(ruta), nuevo + ext)

    def hacer():
        if os.path.exists(final) and os.path.normcase(final) != os.path.normcase(ruta):
            return f"⚠️ Ya existe **{nuevo + ext}**. No cambié nada."
        os.rename(ruta, final)
        return f"✏️ Ahora se llama **{nuevo + ext}**."
    return f"cambiar el nombre de {_describir(ruta)}, por **{nuevo + ext}**", hacer


def preparar_cerrar(uid, a):
    nombre = str(a.get("nombre") or "")[:80]
    if _norm(nombre) in ("todo", "todas", "todo lo abierto", "todos los programas", "todas las ventanas"):
        elegidas, que = ventanas(), "todas las ventanas"
    else:
        v = _buscar_ventana(nombre)
        if not v:
            return f"⚠️ No veo ninguna ventana de **{nombre or 'ese programa'}** abierta."
        programa = re.split(r"\s[-–—|]\s", v[1])[-1]
        # Todas las ventanas del mismo programa, salvo que haya pedido solo la actual
        elegidas = [v] if not _norm(nombre) or _norm(nombre) in ("activa", "actual", "esta", "ventana") else [
            x for x in ventanas() if x[1] == v[1] or (programa != v[1] and re.split(r"\s[-–—|]\s", x[1])[-1] == programa)]
        que = f"**{v[1] if len(elegidas) == 1 else programa}**"
    if not elegidas:
        return "No hay ventanas abiertas."

    def hacer():
        for h, t in elegidas:
            if _titulo(h):
                user32.PostMessageW(h, 0x0010, 0, 0)  # como pulsar la X: el programa puede pedir guardar
        fin = time.time() + 4
        while time.time() < fin and any(user32.IsWindow(h) and user32.IsWindowVisible(h) for h, _ in elegidas):
            time.sleep(0.2)
        quedan = [t for h, t in elegidas if user32.IsWindow(h) and user32.IsWindowVisible(h)]
        return f"🛑 Cerré {que}." if not quedan else f"🛑 Pedí cerrar {que}, pero sigue abierto. Puede que te pregunte si quieres guardar."
    return f"cerrar {que}" + (f", {len(elegidas)} ventanas" if len(elegidas) > 1 else ""), hacer


def preparar_apagar(uid, a):
    que = {"reiniciar": "reiniciar", "suspender": "suspender"}.get(_norm(a.get("que")), "apagar")
    minutos = _entero(a.get("minutos"), 0, 720) or 0
    espera = minutos * 60 or 30

    def hacer():
        _apagado["n"] += 1
        turno, _apagado["que"] = _apagado["n"], f"{que} la laptop"

        def cumplir():
            time.sleep(espera)
            if _apagado["n"] != turno:
                return
            _apagado["que"] = None
            _ejecutar_energia(que)
        threading.Thread(target=cumplir, daemon=True).start()
        cuando = f"{minutos} minuto{'' if minutos == 1 else 's'}" if minutos else "30 segundos"
        return f"⏻ Voy a {que} la laptop en {cuando}. Para evitarlo, llámame y di cancela."
    return f"{que} la laptop" + (f" en {minutos} minutos" if minutos else ""), hacer


def _ejecutar_energia(que):
    if que == "suspender":
        _powershell("Add-Type -AssemblyName System.Windows.Forms; "
                    "[System.Windows.Forms.Application]::SetSuspendState('Suspend',$false,$false)")
    else:  # con /t 0 Windows no fuerza el cierre: si hay algo sin guardar, avisa
        subprocess.Popen(["shutdown", "/r" if que == "reiniciar" else "/s", "/t", "0"], creationflags=SIN_VENTANA)


def _contactos():
    try:
        with open(CONTACTOS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _telefono(numero):
    n = re.sub(r"\D", "", str(numero or ""))
    if len(n) == 9 and n.startswith("9"):
        n = "51" + n  # móvil de Perú sin prefijo
    return n if 10 <= len(n) <= 15 else None


def guardar_contacto(nombre, numero):
    c = _contactos()
    c[_clave_contacto(nombre)] = {"nombre": nombre, "numero": numero}
    with open(CONTACTOS, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)


def _clave_contacto(nombre):
    return re.sub(r"^(mi|a|al|la|el|para)\s+", "", re.sub(r"^(a|para)\s+", "", _norm(nombre)))


_DIGITOS = {"cero": "0", "uno": "1", "dos": "2", "tres": "3", "cuatro": "4", "cinco": "5",
            "seis": "6", "siete": "7", "ocho": "8", "nueve": "9"}


def _cifras_dictadas(texto):
    return re.sub(r"\D", "", " ".join(_DIGITOS.get(p, p) for p in _norm(texto).split()))


def _dialogo(uid):
    d = _dialogos.get(uid)
    if d and d["vence"] < time.time():
        _dialogos.pop(uid, None)
        d = None
    return d


def en_dialogo(uid):
    return bool(_dialogo(uid))


def espera_rutina(uid):
    d = _dialogo(uid)
    return bool(d and d["falta"] in ("nombre_rutina", "pasos_rutina"))


def sobre_rutinas(texto):
    """True si habla de una rutina o de sus avisos: app.py no debe tomarlo por «abre…», un recordatorio o un documento."""
    t = _sin_saludo(texto)
    return bool(avisos.reconocer(t) or rutinas.reconocer(t) or (al_movil and movil.reconocer(texto)))


def espera_numero(uid):
    d = _dialogo(uid)
    return bool(d and d["falta"] == "numero")


def _seguir(uid, d):
    """Pregunta lo que falte o, si ya está todo, deja la acción lista para el «sí»."""
    if d["para"] and not d["numero"]:
        conocido = _contactos().get(_clave_contacto(d["para"]))
        if conocido and not d["contacto"]:
            d["para"], d["numero"], d["nuevo"] = conocido["nombre"], conocido["numero"], False
    d["falta"] = ("para" if not d["para"] else "numero" if not d["numero"] else
                  "texto" if not d["contacto"] and not d["texto"] else None)
    if d["falta"]:
        d["vence"] = time.time() + 90
        _dialogos[uid] = d
        if d["falta"] == "para":
            return "👤 ¿Cómo se llama el contacto?" if d["contacto"] else "💬 ¿A quién se lo mando?"
        if d["falta"] == "numero":
            return f"📇 No tengo el número de **{d['para']}**. Puedes decirlo por partes. ¿Cuál es?"
        return f"💬 ¿Qué le digo a **{d['para']}**?"
    _dialogos.pop(uid, None)
    if d["contacto"]:
        def hacer():
            guardar_contacto(d["para"], d["numero"])
            return f"📇 Guardé el número de **{d['para']}**."
        return f"guardar a **{d['para']}** con el número {' '.join(d['numero'][-9:])}", hacer
    return _envio(d)


def responder_dialogo(uid, a):
    d, dato = _dialogo(uid), str(a.get("dato") or "").strip()
    if not d:
        return "⚠️ Se me pasó el tiempo. Pídemelo otra vez."
    if d["falta"] == "numero":
        d["cifras"] += _cifras_dictadas(dato)
        d["vence"] = time.time() + 90
        c = d["cifras"]
        prefijo = 2 if c.startswith("51") else 0
        if not c:
            return "📇 No oí ninguna cifra. ¿Me dices el número?"
        if len(c) < 9 + prefijo:
            return f"📇 Llevo {' '.join(c)}. ¿Qué sigue?"
        if not _telefono(c):
            d["cifras"] = ""
            return f"📇 Me salió {' '.join(c)}, y no parece un número válido. Empecemos de nuevo: ¿cuál es?"
        d["numero"] = _telefono(c)
    elif d["falta"] == "para":
        d["para"] = re.sub(r"^(?:a|para|se llama|es)\s+", "", dato, flags=re.I).strip(" .,;¿?¡!")[:40]
    else:
        d["texto"] = re.sub(r"^(?:dile|que diga|ponle)\s+(?:que\s+)?", "", dato, flags=re.I)[:1500]
    r = _seguir(uid, d)
    return r


def _nuevo_dialogo(uid, para, texto, numero, contacto):
    return _seguir(uid, {"para": str(para or "").strip(" .,;")[:40], "texto": str(texto or "").strip()[:1500],
                         "numero": _telefono(numero), "cifras": "", "contacto": contacto, "nuevo": True, "falta": None,
                         "vence": 0})


def preparar_contacto(uid, a):
    return _nuevo_dialogo(uid, a.get("nombre"), "", a.get("numero"), True)


def preparar_mensaje(uid, a):
    return _nuevo_dialogo(uid, a.get("para"), a.get("texto"), None, False)


def _envio(d):
    from urllib.parse import quote
    nombre, numero, texto = d["para"], d["numero"], d["texto"]

    def hacer():
        if d["nuevo"]:
            guardar_contacto(nombre, numero)
        if not buscar_programa("WhatsApp", 0.99):
            return "⚠️ No encontré WhatsApp instalado en esta laptop."
        os.startfile(f"whatsapp://send?phone={numero}&text={quote(texto)}")
        fin = time.time() + 20
        while time.time() < fin and not _titulo(user32.GetForegroundWindow()).startswith("WhatsApp"):
            time.sleep(0.3)
        time.sleep(5)  # el chat tarda en cargar el texto
        if not _titulo(user32.GetForegroundWindow()).startswith("WhatsApp"):
            return "⚠️ Dejé el mensaje escrito en WhatsApp, pero no lo envié porque la ventana no quedó delante."
        _enviar([_tecla(0x0D), _tecla(0x0D, soltar=True)])
        return f"💬 Mandé el mensaje a **{nombre}**. Míralo en WhatsApp por si acaso."
    cual = f"al número {' '.join(numero[-9:])}" if d["nuevo"] else f"número terminado en {' '.join(numero[-3:])}"
    return f"enviar por WhatsApp a **{nombre}**, {cual}: «{texto}»", hacer


def encargar(uid, a):
    return gestor.iniciar(uid, a.get("objetivo")) if gestor else "🧠 Los encargos de varios pasos solo los hago desde el asistente de voz."


def ofrecer(uid, texto, tareas):
    """Deja algo a la espera del «sí» al acabar un encargo. No pisa nada que ya se estuviera preguntando."""
    if hay_pendiente(uid) or _dialogo(uid):
        return False
    _pendientes[uid] = (time.time() + SEGUNDOS_PARA_CONFIRMAR, tareas)
    return True


def mandar_movil(uid, a):
    """A su propio celular. Lo copiado se enseña y pide un «sí»: puede ser algo que no recordaba haber copiado."""
    que, texto = a.get("que"), str(a.get("texto") or "").strip()
    if not al_movil:
        return "📱 Eso lo hago desde el asistente de voz de la laptop."
    if que == "no":
        return "📱 Por ahora solo puedo mandar texto y enlaces a tu celular, no archivos ni imágenes."
    if que == "texto":
        return al_movil(texto[:1].upper() + texto[1:])
    if que == "respuesta":
        return al_movil(ultima_respuesta()) if ultima_respuesta() else "📱 Todavía no te contesté nada que mandar."
    codigo, copiado = _powershell("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw")
    copiado = copiado.strip()[:4000] if codigo == 0 else ""
    if not copiado:
        return "📱 No tienes ningún texto copiado. Cópialo primero con Control C."
    if re.match(r"https?://\S+$", copiado):
        muestra = f"el enlace de {re.sub(r'^https?://(?:www[.])?|[/?#].*$', '', copiado)}"
    elif not re.search(r"\s", copiado) and re.search(r"\d", copiado) and len(copiado) >= 6:  # puede ser una clave: no se lee en voz alta
        muestra = f"lo que copiaste, un texto sin espacios de {len(copiado)} caracteres"
    else:
        corto = " ".join(copiado.split())
        muestra = f"lo que copiaste: «{corto[:80]}{'…' if len(corto) > 80 else ''}»"
    return f"mandar a tu celular {muestra}", lambda: al_movil(copiado)


def borrador_correo(uid, a):
    from urllib.parse import quote
    para = str(a.get("para") or "").strip()
    para = para if re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", para) else ""
    os.startfile(f"mailto:{para}?subject={quote(str(a.get('asunto') or '')[:150])}&body={quote(str(a.get('texto') or '')[:1500])}")
    return "✉️ Te dejé el correo escrito. Revísalo y envíalo tú."


CONFIRMABLES = {
    "borrar": preparar_borrar, "mover": preparar_mover, "renombrar": preparar_renombrar, "cerrar": preparar_cerrar,
    "apagar": preparar_apagar, "dato": responder_dialogo, "guardar_contacto": preparar_contacto, "mensaje": preparar_mensaje,
    "movil_mandar": mandar_movil,
    "aviso_todos": lambda uid, a: avisos.preparar_todos(uid, a),
    "rutina_guardar": lambda uid, a: rutinas.preparar_guardar(uid, a), "rutina_borrar": lambda uid, a: rutinas.preparar_borrar(uid, a),
}


# ---------------------------------------------------------------- entender y ejecutar
NO_PERMITIDO = "🔒 Eso no lo hago por voz: instalar o quitar programas, pagos, contraseñas y ajustes de seguridad van de tu mano."

ACCIONES = {
    "abrir_programa": lambda uid, a: abrir_programa(str(a.get("nombre", ""))[:80]),
    "abrir_archivo": lambda uid, a: buscar_o_abrir(uid, str(a.get("nombre", ""))[:100], a.get("tipo"), True),
    "buscar_archivo": lambda uid, a: buscar_o_abrir(uid, str(a.get("nombre", ""))[:100], a.get("tipo"), False),
    "abrir_numero": lambda uid, a: abrir_numero(uid, _entero(a.get("numero"), 0, 99) or 0),
    "abrir_carpeta": lambda uid, a: abrir_carpeta(uid, str(a.get("nombre", ""))[:80]),
    "ventana": lambda uid, a: mover_ventana(str(a.get("nombre") or "")[:80], a.get("como") or "frente"),
    "escribir": lambda uid, a: escribir(a.get("texto") or "", str(a.get("ventana") or "")[:80]),
    "volumen": lambda uid, a: volumen(a.get("nivel"), a.get("cambio")),
    "brillo": lambda uid, a: brillo(a.get("nivel"), a.get("cambio")),
    "captura": lambda uid, a: captura(),
    "sugerencia": usar_sugerencia,
    "aviso_listar": lambda uid, a: avisos.listar(uid, a),
    "aviso_cancelar": lambda uid, a: avisos.cancelar(uid, a),
    "aviso_rutina": lambda uid, a: avisos.de_rutina(uid, a),
    "aviso_elegido": lambda uid, a: avisos.elegido(uid, a),
    "rutina_pregunta": lambda uid, a: rutinas.preguntar(uid, a),
    "rutina_listar": lambda uid, a: rutinas.listar(uid, a),
    "rutina_explicar": lambda uid, a: rutinas.explicar(uid, a),
    "actualizar": lambda uid, a: actualizador() if actualizador else "Las actualizaciones se piden desde el asistente de voz.",
    # La responde el chat con la imagen delante (app.py); aquí solo se llega sin el asistente de voz
    "pantalla": lambda uid, a: "👀 Mirar la pantalla solo lo hago desde el asistente de voz.",
    "web": lambda uid, a: abrir_web(str(a.get("sitio") or ""), a.get("busqueda"), bool(a.get("reproducir"))),
    "sin_respuesta": lambda uid, a: f"⚠️ No hice nada. {explicar_fallo()}",
    "reportar": lambda uid, a: reportador() if reportador else "Los problemas del asistente se reportan desde su esfera, con clic derecho.",
    "no_permitido": lambda uid, a: NO_PERMITIDO,
    "correo": borrador_correo,
    "tarea": encargar,
    "estado_tarea": lambda uid, a: gestor.estado() if gestor else "No tengo ningún encargo en marcha.",
    "bloquear": lambda uid, a: "🔒 Bloqueé la laptop." if user32.LockWorkStation() else "⚠️ No pude bloquear la laptop.",
}
# Solo las crea este archivo al reconocer la respuesta de la persona; si la IA las devuelve, se descartan
RESPUESTAS = {"confirmar": lambda uid, a: confirmar(uid), "cancelar": lambda uid, a: cancelar(uid)}

PROMPT = """Traduce lo que pide el usuario a acciones sobre SU PC con Windows. Viene de voz: puede tener errores.
Acciones (usa solo estas, en el orden en que las pide):
- {"accion":"abrir_programa","nombre":"..."}  programa, juego o app instalada
- {"accion":"abrir_archivo","nombre":"...","tipo":null}  abrir un archivo suyo. tipo: documento, hoja, presentacion, imagen, audio, video, pdf o null. En nombre solo las palabras del nombre del archivo
- {"accion":"buscar_archivo","nombre":"...","tipo":null}  buscar o encontrar un archivo suyo
- {"accion":"abrir_numero","numero":2}  elegir de la última lista de archivos. Solo si hay lista
- {"accion":"abrir_carpeta","nombre":"descargas"}
- {"accion":"ventana","nombre":"...","como":"minimizar|maximizar|izquierda|derecha|frente|escritorio"}  nombre vacío = la ventana actual; escritorio = minimizar todo
- {"accion":"escribir","texto":"...","ventana":"..."}  teclear texto en otra ventana. Solo si dice dónde («en Word», «en el bloc de notas», «aquí», «en esta ventana»). ventana vacía = la actual. Si pide redactar algo, redáctalo en texto
- {"accion":"volumen","nivel":30} o {"accion":"volumen","cambio":-10}
- {"accion":"brillo","nivel":50} o {"accion":"brillo","cambio":20}
- {"accion":"web","sitio":"youtube","busqueda":"...","reproducir":false}  abrir una página o buscar en ella. sitio: youtube, google, imagenes, maps, spotify, tiktok, facebook, instagram, wikipedia, github, netflix, twitch, gmail, drive, chatgpt, gemini, canva o el nombre que diga. Úsala si nombra una web, el navegador o una pestaña, o si pide una canción, música o un vídeo (youtube si no dice otro sitio; reproducir true si quiere oírlo o verlo ya). busqueda: solo lo que hay que buscar, corrigiendo nombres mal oídos si es evidente
- {"accion":"captura"}  guardar una captura de pantalla
- {"accion":"pantalla","toda":false}  mirar lo que tiene abierto para responder sobre ello: leer un error, explicar, resumir, traducir o contestar un chat que está viendo. toda true solo si dice toda la pantalla
- {"accion":"borrar","nombre":"...","numero":null,"es_carpeta":false}  borrar un archivo o carpeta suyos. numero si elige de la última lista
- {"accion":"mover","nombre":"...","numero":null,"es_carpeta":false,"destino":"documentos"}
- {"accion":"renombrar","nombre":"...","numero":null,"es_carpeta":false,"nuevo":"..."}
- {"accion":"cerrar","nombre":"..."}  cerrar un programa o ventana. nombre vacío = la ventana actual; «todo» = todas
- {"accion":"apagar","que":"apagar|reiniciar|suspender","minutos":null}
- {"accion":"bloquear"}  bloquear la sesión
- {"accion":"mensaje","para":"mamá","texto":"..."}  mensaje de WhatsApp. texto escrito como lo diría el usuario en primera persona: «dile que llego tarde» → «Llego tarde». Si no dice a quién o qué, deja ese campo vacío
- {"accion":"guardar_contacto","nombre":"mamá","numero":"9..."}  guardar un teléfono. Deja vacío lo que no diga
- {"accion":"correo","para":"","asunto":"...","texto":"..."}  redactar un correo
- {"accion":"tarea","objetivo":"..."}  encargo que necesita varios pasos: investigar un tema, comparar cosas, preparar un documento, presentación o informe, resumir archivos suyos, organizar algo. En objetivo pon TODO lo que pidió, con sus detalles y lo que haga falta de sus mensajes anteriores. Si es un encargo, devuelve solo esta acción
- {"accion":"no_permitido"}  instalar, desinstalar, formatear, pagar, contraseñas, antivirus, ajustes de seguridad, vaciar la papelera
Pide UN archivo cada vez; si quiere borrar o mover muchos a la vez, usa buscar_archivo para que elija.
Si dice «búscalo», «eso» o «ábrelo», mira sus mensajes anteriores para saber de qué habla.
Si es una pregunta que solo quiere saber algo (noticias, resultados, datos) sin pedir abrir nada, una charla, o pide que TÚ le escribas o expliques algo en el chat, no es una acción: devuelve lista vacía.
%s
%sUsuario: %s

Responde JSON: {"acciones":[...]}"""

_PISTAS = re.compile(
    r"\b(report\w+|actualiz\w+|version|pantalla|mira\w*|lee\w*|esto|este|esta|error|traduc\w+|explica\w*|respond\w+|contest\w+|copia\w*|youtube|yutub|google|spotify|netflix|tiktok|navegador|internet|pestan\w+|pagina|web|cancion\w*|musica|videos?|"
    r"reproduc\w+|escuchar|abr\w+|abre\w*|inicia\w*|lanza\w*|ejecuta\w*|busca\w*|encuentra\w*|encontra\w*|donde (esta|deje|guarde)|escrib\w+|teclea\w*|"
    r"pon\w*|sub\w+|baj\w+|aument\w+|reduc\w+|minimiz\w+|maximiz\w+|ventanas?|escritorio|brillo|volumen|captur\w+|pantallazo|"
    r"muestra\w*|trae\w*|cambia\w*|pasa\w*|cierr\w+|cerrar|borr\w+|elimin\w+|muev\w+|mover|renombr\w+|envia\w*|manda\w*|"
    r"investig\w+|averigu\w+|prepar\w+|resum\w+|compar\w+|redact\w+|haz\w*|hac\w+|crea\w*|document\w+|informes?|presentacion|"
    r"organiz\w+|planific\w+|encargo|tarea|analiz\w+|apag\w+|reinici\w+|suspend\w+|bloque\w+|cancel\w+|guard\w+|dile|avisale|mensaje|correo|whatsapp|vaci\w+|quita\w*|instal\w+|desinstal\w+|carpeta|archivo|el (uno|dos|tres|cuatro|cinco|primero|segundo|tercero))\b")
_NUMEROS = {"uno": 1, "primero": 1, "1": 1, "dos": 2, "segundo": 2, "2": 2, "tres": 3, "tercero": 3, "3": 3,
            "cuatro": 4, "cuarto": 4, "4": 4, "cinco": 5, "quinto": 5, "5": 5}


_CIFRAS = {"cero": 0, "minimo": 0, "diez": 10, "veinte": 20, "treinta": 30, "cuarenta": 40, "mitad": 50, "cincuenta": 50,
           "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "maximo": 100}


_VER = re.compile(
    r"(?:(?:mira|ve|revisa|lee|leeme|analiza|observa|fijate en)\s+(?:en\s+)?(?:toda\s+)?(?:mi|la|esta|este|esto|lo que)\b.*"
    r"|(?:explica|explicame|resume|resumeme|traduce|traduceme|corrige|corrigeme|resuelve|resuelveme)\s+(?:esto\b.*|(?:este|esta|estos|estas|ese|esa)\s+\w+.*|lo que (?:veo|hay|sale|aparece|dice).*)"
    r"|.*\b(?:en|de)\s+(?:toda\s+)?(?:mi|la|esta)\s+(?:pantalla|ventana)\b.*"
    r"|(?:que|cual)\s+(?:dice|es|significa|pone|hay|ves|pasa con)\s+(?:este|esta|esto|aqui|ese|esa)\b.*"
    r"|(?:por que|porque)\s+(?:me\s+)?(?:sale|aparece|da)\s+(?:este|esta|esto)\b.*"
    r"|(?:como\s+)?(?:ayudame|arreglo|soluciono|resuelvo|lleno)\s+(?:con\s+|a\s+\w+\s+)?(?:este|esta|esto)\b.*"
    r"|(?:que\s+(?:le\s+)?(?:respondo|contesto|digo|pongo)|(?:responde|respondele|contesta|contestale)(?:\s+(?:a|al))?\s+(?:este|esta|esto|ese)\b.*|ayudame a (?:responder|contestar))(?:\s+(?:a|aqui|en)\b.*)?)")


def _quiere_ver(t):
    # Lo que ya es otra orden («lee esta página https…», «mira mi calendario») no necesita la pantalla
    if not _VER.fullmatch(t) or re.search(r"\bhttps?\b|\b(captura|foto|archivo|documento|carpeta|correo|calendario|minimiza|maximiza|cierra|brillo|volumen|sube|baja|apaga|divide)\b", t):
        return None
    return {"accion": "pantalla", "toda": bool(re.search(r"\btoda (?:mi|la) pantalla\b", t))}


def _orden_simple(t):
    """Órdenes frecuentes que se entienden sin IA: inmediatas y también sin internet."""
    m = re.fullmatch(r"(?:(?:pon|sube|baja|deja|cambia)\w*\s+)?(?:el\s+)?(volumen|brillo)\s+(?:al?|en|a la)\s+(\w+)(?:\s+por ciento)?", t)
    if m:
        n = int(m.group(2)) if m.group(2).isdigit() else _CIFRAS.get(m.group(2))
        if n is not None and n <= 100:
            return {"accion": m.group(1), "nivel": n}
    m = re.fullmatch(r"(sube|subir|subele|aumenta|baja|bajar|bajale|reduce)\s+(un poco\s+)?(?:el\s+|al\s+)?(volumen|brillo)(\s+un poco)?", t)
    if m:
        paso = 10 if m.group(2) or m.group(4) else 20
        return {"accion": m.group(3), "cambio": paso if m.group(1)[0] in "sa" else -paso}
    if re.fullmatch(r"(?:(?:haz|toma|saca|hazme|tomame)\s+)?(?:una?\s+)?(?:captura|pantallazo)(?:\s+(?:de\s+)?(?:la\s+|mi\s+)?pantalla)?", t):
        return {"accion": "captura"}
    if re.fullmatch(r"minimiza(?:r|lo)?\s+tod[oa]s?(?:\s+las\s+ventanas)?|(?:muestra|muestrame|ve al?|ensename)\s+(?:el\s+)?escritorio", t):
        return {"accion": "ventana", "nombre": "", "como": "escritorio"}
    m = re.fullmatch(r"(minimiza|maximiza)r?(?:\s+(?:la\s+|el\s+)?(?:ventana(?:\s+de)?\s*)?((?:(?! y ).)*))?", t)
    if m:
        return {"accion": "ventana", "nombre": (m.group(2) or "").strip(), "como": m.group(1) + "r"}
    m = re.fullmatch(r"(?:pon|mueve|coloca)\s+(?:la\s+ventana\s*(?:de\s+)?|el\s+)?((?:(?! y ).)*?)\s*a la (izquierda|derecha)", t)
    if m:
        return {"accion": "ventana", "nombre": m.group(1), "como": m.group(2)}
    m = re.fullmatch(r"abr\w+\s+(?:la\s+|mis?\s+|el\s+)?(?:carpeta\s+(?:de\s+)?)?(?:mis\s+)?(descargas|documentos|imagenes|fotos|musica|videos|escritorio)", t)
    if m:
        return {"accion": "abrir_carpeta", "nombre": m.group(1)}
    equipo = r"(?:la\s+|el\s+|mi\s+)?(?:laptop|pc|compu\w*|equipo|ordenador)"
    m = re.fullmatch(rf"(apaga|reinicia|suspende)r?\s+{equipo}(?:\s+en\s+(\w+)\s+minutos?)?", t)
    if m:
        n = None if not m.group(2) else int(m.group(2)) if m.group(2).isdigit() else _CIFRAS.get(m.group(2))
        if not m.group(2) or n:
            return {"accion": "apagar", "que": m.group(1) + "r", "minutos": n}
    m = re.fullmatch(r"(?:puedes\s+|podrias\s+|quiero\s+)?(?:manda|envia|escribe)(?:r|me)?\s+(?:un\s+)?(?:mensaje|whatsapp|wasap)"
                     r"(?:\s+(?:a|por|en|de)\s+(?:whatsapp|wasap))?(?:\s+a\s+((?:(?! (?:que|diciendo|y) ).){2,30}))?", t)
    if m:
        return {"accion": "mensaje", "para": m.group(1) or "", "texto": ""}
    if re.fullmatch(rf"bloquear?\s+{equipo}", t):
        return {"accion": "bloquear"}
    if re.fullmatch(r"(?:busca|buscar|hay|instala|revisa si hay|mira si hay)\s+(?:una\s+|la\s+|las\s+|alguna\s+)?(?:actualizacion(?:es)?|version nueva|nueva version)|actualizate|actualiza(?:r)? jlg", t):
        return {"accion": "actualizar"}
    if re.fullmatch(r"(?:quiero\s+)?report(?:a|ar|alo)(?:\s+(?:un|el|este|ese|esto|eso)(?:\s+(?:problema|error|fallo))?)?", t):
        return {"accion": "reportar"}
    if re.fullmatch(r"(?:como|que tal) (?:vas|va)(?: (?:con )?(?:la tarea|el encargo|eso))?|(?:ya )?terminaste|cuanto (?:te )?falta|que estas haciendo", t):
        return {"accion": "estado_tarea"}
    if re.fullmatch(r"cancela(?:r|lo)?(?:\s+(?:el|la|eso|lo)(?:\s+(?:apagado|reinicio|orden|tarea|encargo))?)?|para (?:la tarea|el encargo)", t):
        return {"accion": "cancelar"}
    m = re.fullmatch(r"cierra(?:r|me)?\s+(?!sesion|la sesion)(?:el\s+|la\s+)?(?:programa\s+|app\s+)?((?:(?! y ).)+)", t)
    if m:
        return {"accion": "cerrar", "nombre": re.sub(r"^ventana( actual)?( de)?\s*", "", m.group(1))}
    m = re.fullmatch(r"(borra|elimina)r?\s+(?:el\s+|la\s+)?(?:numero\s+)?(\w+)", t)
    if m and m.group(2) in _NUMEROS:
        return {"accion": "borrar", "numero": _NUMEROS[m.group(2)]}
    return None


_EN_SITIO = r"(youtube|you tube|google maps|google|spotify|tiktok|wikipedia|netflix|el navegador|brave|chrome)"


def _orden_web(texto):
    """«busca X en YouTube», «pon X en Spotify»: directo, sin esperar a la IA."""
    t = re.sub(r"^\W*(?:oye\W+)?(?:jlg\W+)?|[\s.!?¡¿]+$", "", texto.strip(), flags=re.I)
    cortesia = r"(?:por favor,?\s+)?(?:(?:me\s+)?(?:puedes|podr[ií]as)\s+|ay[uú]dame\s+a\s+|quiero\s+(?:que\s+)?(?:me\s+)?)?"
    verbo = r"(busca|b[uú]scame|buscar|busques|pon|ponme|poner|pongas|mu[eé]strame|mostrar|reproduce|reproducir|abre|[aá]breme|ver|escuchar|o[ií]r)"
    m = re.fullmatch(cortesia + verbo + r"\s+(.{2,120}?)\s+en\s+" + _EN_SITIO, t, re.I)
    if m:
        que, sitio = m.group(2), m.group(3)
    else:
        m = re.fullmatch(cortesia + verbo + r"\s+en\s+" + _EN_SITIO + r"\s+(.{2,120})", t, re.I)
        if not m:
            return None
        sitio, que = m.group(2), m.group(3)
    if re.search(r"\s+y\s+(?:abre|pon|sube|baja|cierra|busca|manda|escribe)\b", que, re.I) or _norm(que) in ("eso", "esto", "lo", "la", "una cancion"):
        return None
    suena = not _norm(m.group(1)).startswith(("busc", "busq"))
    return {"accion": "web", "sitio": re.sub(r"^el\s+", "", sitio, flags=re.I), "busqueda": que, "reproducir": suena}


def _orden_doble(texto):
    """«abre X y escribe Y», «abre X y pon el volumen al 20»: también sin IA."""
    m = re.fullmatch(r"\W*(?:oye\s+)?(?:jlg\W+)?(abre\s+.+?),?\s+y\s+(.+?)\W*", texto, re.I | re.S)
    if not m:
        return []
    primera = re.fullmatch(r"abre (?:el |la )?(.{2,40})", _norm(m.group(1)))
    if not primera or not buscar_programa(primera.group(1), 0.9):
        return []
    abrir = {"accion": "abrir_programa", "nombre": primera.group(1)}
    # «escribe un poema» es redactar y eso sí lo hace la IA; «escribe comprar pan» es un dictado
    dictado = re.fullmatch(r"escribe:?\s+(?!una?\b|algo\b)(.+)", m.group(2), re.I | re.S)
    if dictado:
        return [abrir, {"accion": "escribir", "texto": dictado.group(1), "ventana": primera.group(1)}]
    segunda = _orden_simple(_norm(m.group(2)))
    return [abrir, segunda] if segunda else []


def _sin_saludo(texto):
    return re.sub(r"^(oye|hey|hola|ok)?\s*(jlg|jota ele ge)?\s*(ia)?\s*(por favor\s+)?", "", _norm(texto)).strip()


def interpretar(uid, texto, pedir_json=None, previos=()):
    """Devuelve la lista de acciones que pide el texto (vacía si es una conversación normal)."""
    t = _sin_saludo(texto)
    if hay_pendiente(uid):
        if _SI.fullmatch(t):
            return [{"accion": "confirmar"}]
        if _NO.fullmatch(t):
            return [{"accion": "cancelar"}]
    if espera_rutina(uid) and t:
        return [{"accion": "cancelar"}] if _NO.fullmatch(t) else rutinas.responder(_dialogo(uid), texto.strip(), pedir_json)
    if t and (_dialogo(uid) or {}).get("falta") == "aviso":
        return [{"accion": "cancelar"}] if _NO.fullmatch(t) or t in ("ninguno", "ninguna") else avisos.responder(_dialogo(uid), t)
    if texto.strip() and _dialogo(uid):  # con el texto entero: «Hola» también puede ser el mensaje
        return [{"accion": "cancelar"}] if _NO.fullmatch(_norm(texto)) and t != "espera" else [{"accion": "dato", "dato": texto.strip()}]
    t = re.sub(r"\s+por favor$", "", t)
    if gestor and gestor.activa(uid) and (_orden_simple(t) or {}).get("accion") == "estado_tarea":
        return [{"accion": "estado_tarea"}]
    if t and len(t) <= 1500:
        al_cel = al_movil and movil.reconocer(texto)
        if al_cel:
            return [{"accion": "movil_mandar", "que": al_cel[0], "texto": al_cel[1]}]
        de_rutina = avisos.acciones(t) or rutinas.acciones(t, texto.strip(), pedir_json)
        if de_rutina:
            return de_rutina
    if not t or len(t) > 1500 or not _PISTAS.search(t):
        return []
    m = re.fullmatch(r"(?:abre|abrir|abreme)?\s*(?:el|la)?\s*(?:numero\s+)?(\w+)", t)
    if m and _ultimos.get(uid) and m.group(1) in _NUMEROS:
        return [{"accion": "abrir_numero", "numero": _NUMEROS[m.group(1)]}]
    m = re.fullmatch(r"(?:abre|abrir|abreme|inicia|lanza|ejecuta)\s+(?:el\s+|la\s+)?(?:programa\s+|app\s+|juego\s+)?(.{2,40})", t)
    if uid in _sugerencias:
        usa = re.fullmatch(r"(escribe|pon|copia)(?:lo|la|melo)?(?:\s+(?:eso|esa respuesta|ese mensaje|la respuesta|el mensaje|ahi|aqui|por mi|en el chat))*", t)
        if usa:
            return [{"accion": "sugerencia", "como": "copiar" if usa.group(1) == "copia" else "escribir"}]
    simple = _quiere_ver(t) or _orden_simple(t)
    if simple:
        return [simple]
    if m and buscar_programa(m.group(1), 0.9):
        return [{"accion": "abrir_programa", "nombre": m.group(1)}]
    web = _orden_web(texto)
    if web:
        return [web]
    doble = _orden_doble(texto.strip())
    if doble:
        return doble
    if not pedir_json:
        return []
    lista = "\n".join(f"{i}. {os.path.basename(r)}" for i, r in enumerate(_ultimos.get(uid) or [], 1))
    datos = pedir_json(PROMPT % (f"Última lista de archivos:\n{lista}" if lista else "No hay lista de archivos.",
                                "".join(f"Antes dijo: {p[:200]}\n" for p in previos), texto[:1500]))
    if datos is None and re.match(r"(abr|pon|sub|baj|minimi|maximi|escrib|muestra|trae|cierra|borra|apaga|manda|envia)", t):
        return [{"accion": "sin_respuesta"}]
    acciones = datos.get("acciones") if isinstance(datos, dict) else None
    return [a for a in acciones or [] if isinstance(a, dict) and a.get("accion") != "dato" and not str(a.get("accion")).startswith(("rutina_", "aviso_", "movil_"))
            and (a.get("accion") in ACCIONES or a.get("accion") in CONFIRMABLES)][:5]


def ejecutar(uid, acciones):
    if acciones and acciones[0]["accion"] in RESPUESTAS:
        return RESPUESTAS[acciones[0]["accion"]](uid, acciones[0])
    if not acciones or acciones[0]["accion"] != "dato":
        olvidar(uid)  # pedir otra cosa anula lo que estuviera esperando el «sí»
    respuestas, tareas = [], []
    for a in acciones:
        try:
            if a["accion"] == "rutina_usar":
                texto, suyas = rutinas.usar(uid, a)
                respuestas.append(texto)
                tareas += suyas
            elif a["accion"] in CONFIRMABLES:
                r = CONFIRMABLES[a["accion"]](uid, a)
                tareas.append(r) if isinstance(r, tuple) else respuestas.append(r)
            else:
                respuestas.append(ACCIONES[a["accion"]](uid, a))
        except Exception as e:
            print(f"⚠️ control_pc {a.get('accion')}: {str(e)[:150]}", flush=True)
            respuestas.append("⚠️ No pude hacer eso en tu PC.")
    if tareas:
        _pendientes[uid] = (time.time() + SEGUNDOS_PARA_CONFIRMAR, tareas)
        respuestas.append("❓ Voy a " + "; y también a ".join(d for d, _ in tareas) + ". ¿Lo hago?")
    return "\n\n".join(dict.fromkeys(respuestas))


import movil  # noqa: E402
import avisos  # noqa: E402  al final: usan lo definido arriba
import rutinas  # noqa: E402
