"""Control de esta PC por voz o texto (Windows): solo órdenes sin riesgo.

La IA únicamente traduce la frase a acciones de la lista ACCIONES; quien decide qué se puede
ejecutar es este archivo. Borrar, mover, enviar, cerrar y apagar no están aquí a propósito:
necesitan confirmación.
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


def captura():
    from PIL import ImageGrab
    carpeta = os.path.join(carpetas_usuario().get("imagenes") or os.path.expanduser("~"), "Capturas JLG IA")
    os.makedirs(carpeta, exist_ok=True)
    nombre = datetime.now().strftime("captura_%Y-%m-%d_%H-%M-%S.png")
    ImageGrab.grab(all_screens=True).save(os.path.join(carpeta, nombre))
    return f"📸 Guardé la captura en Imágenes, en la carpeta **Capturas JLG IA** ({nombre})."


# ---------------------------------------------------------------- entender y ejecutar
NECESITA_SI = ("🔒 Eso todavía no lo hago: borrar, mover, enviar mensajes, cerrar programas y apagar "
               "necesitan tu confirmación por voz, y esa parte aún no está activa.")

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
    "sin_respuesta": lambda uid, a: "⚠️ Gemini no respondió a tiempo y no hice nada. Repítemelo en un momento.",
    "necesita_confirmacion": lambda uid, a: NECESITA_SI,
}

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
- {"accion":"captura"}  captura de pantalla
- {"accion":"necesita_confirmacion"}  borrar, mover, renombrar, enviar mensajes o correos, cerrar programas, apagar, reiniciar, suspender, instalar, desinstalar
Si es una pregunta, una charla, algo de internet, o pide que TÚ le escribas o expliques algo en el chat, no es una acción: devuelve lista vacía.
%s
Usuario: %s

Responde JSON: {"acciones":[...]}"""

_PISTAS = re.compile(
    r"\b(abr\w+|inicia\w*|lanza\w*|ejecuta\w*|busca\w*|encuentra\w*|encontra\w*|donde (esta|deje|guarde)|escrib\w+|teclea\w*|"
    r"pon\w*|sub\w+|baj\w+|aument\w+|reduc\w+|minimiz\w+|maximiz\w+|ventanas?|escritorio|brillo|volumen|captur\w+|pantallazo|"
    r"muestra\w*|trae\w*|cambia\w*|pasa\w*|cierr\w+|cerrar|borr\w+|elimin\w+|muev\w+|mover|renombr\w+|envia\w*|manda\w*|"
    r"apag\w+|reinici\w+|suspend\w+|instal\w+|desinstal\w+|carpeta|archivo|el (uno|dos|tres|cuatro|cinco|primero|segundo|tercero))\b")
_NUMEROS = {"uno": 1, "primero": 1, "1": 1, "dos": 2, "segundo": 2, "2": 2, "tres": 3, "tercero": 3, "3": 3,
            "cuatro": 4, "cuarto": 4, "4": 4, "cinco": 5, "quinto": 5, "5": 5}


_CIFRAS = {"cero": 0, "minimo": 0, "diez": 10, "veinte": 20, "treinta": 30, "cuarenta": 40, "mitad": 50, "cincuenta": 50,
           "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "maximo": 100}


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
    if re.fullmatch(r"(apaga|reinicia|suspende|hiberna)r?\s+(la\s+|el\s+|mi\s+)?(laptop|pc|compu\w*|equipo|ordenador)(\s+en .*)?", t):
        return {"accion": "necesita_confirmacion"}
    return None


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


def interpretar(uid, texto, pedir_json=None):
    """Devuelve la lista de acciones que pide el texto (vacía si es una conversación normal)."""
    t = re.sub(r"^(oye|hey|hola|ok)?\s*(jlg|jota ele ge)?\s*(ia)?\s*(por favor\s+)?", "", _norm(texto)).strip()
    t = re.sub(r"\s+por favor$", "", t)
    if not t or len(t) > 1500 or not _PISTAS.search(t):
        return []
    m = re.fullmatch(r"(?:abre|abrir|abreme)?\s*(?:el|la)?\s*(?:numero\s+)?(\w+)", t)
    if m and _ultimos.get(uid) and m.group(1) in _NUMEROS:
        return [{"accion": "abrir_numero", "numero": _NUMEROS[m.group(1)]}]
    m = re.fullmatch(r"(?:abre|abrir|abreme|inicia|lanza|ejecuta)\s+(?:el\s+|la\s+)?(?:programa\s+|app\s+|juego\s+)?(.{2,40})", t)
    simple = _orden_simple(t)
    if simple:
        return [simple]
    if m and buscar_programa(m.group(1), 0.9):
        return [{"accion": "abrir_programa", "nombre": m.group(1)}]
    doble = _orden_doble(texto.strip())
    if doble:
        return doble
    if not pedir_json:
        return []
    lista = "\n".join(f"{i}. {os.path.basename(r)}" for i, r in enumerate(_ultimos.get(uid) or [], 1))
    datos = pedir_json(PROMPT % (f"Última lista de archivos:\n{lista}" if lista else "No hay lista de archivos.", texto[:1500]))
    if datos is None and re.match(r"(abr|pon|sub|baj|minimi|maximi|escrib|muestra|trae|cierra|borra|apaga|manda|envia)", t):
        return [{"accion": "sin_respuesta"}]
    acciones = datos.get("acciones") if isinstance(datos, dict) else None
    return [a for a in acciones or [] if isinstance(a, dict) and a.get("accion") in ACCIONES][:5]


def ejecutar(uid, acciones):
    respuestas = []
    for a in acciones:
        try:
            respuestas.append(ACCIONES[a["accion"]](uid, a))
        except Exception as e:
            print(f"⚠️ control_pc {a.get('accion')}: {str(e)[:150]}", flush=True)
            respuestas.append("⚠️ No pude hacer eso en tu PC.")
    return "\n\n".join(dict.fromkeys(respuestas))
