"""Actualizaciones del asistente: mira si hay versión nueva en la web, la instala y la prueba.

Nunca instala sin que la persona lo haya aprobado (eso lo pide asistente.pyw). Si la versión nueva no
arranca, se recupera la anterior. La clave, los chats y los contactos no se tocan.
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from urllib.request import Request, urlopen

BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.getenv("JLG_WEB") or "https://jlg-ai-574z.onrender.com"
ANTERIOR, NUEVA, MARCA = ".version_anterior", ".version_nueva", "actualizado.json"
TIPOS = (".py", ".pyw", ".bat", ".ps1", ".txt", ".md", ".json", ".html", ".css", ".js", ".png", ".ico")
# Aunque llegaran en el paquete, esto es de la persona y no se sobrescribe
INTOCABLES = {"api.env", ".env", "asistente.db", "contactos_asistente.json", "recordatorios_asistente.json",
              "ajustes_asistente.json", "rutinas_asistente.json", "enlace_asistente.json", MARCA}
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def numero(version):
    try:
        return tuple(int(n) for n in str(version).split("."))
    except ValueError:
        return ()


def instalada(base=BASE):
    try:
        with open(os.path.join(base, "version.json"), encoding="utf-8") as f:
            return json.load(f).get("version", "0")
    except (OSError, ValueError):
        return "0"


def es_desarrollo(base=BASE):
    """La copia del repositorio se actualiza con git, no desde la web."""
    return os.path.exists(os.path.join(base, ".git")) or os.path.exists(os.path.join(os.path.dirname(base), ".git"))


def _pedir(ruta, maximo, espera=90):  # el servidor gratuito puede tardar un minuto en despertar
    with urlopen(Request(WEB + ruta, headers={"User-Agent": "JLG-IA-asistente"}), timeout=espera) as r:
        datos = r.read(maximo + 1)
    if len(datos) > maximo:
        raise ValueError("la descarga es más grande de lo esperado")
    return datos


def buscar(base=BASE):
    """Los datos de la versión nueva, o None si ya está al día. Lanza una excepción si no se pudo mirar."""
    d = json.loads(_pedir("/asistente/version", 20_000))
    return d if numero(d.get("version")) > numero(instalada(base)) else None


def _ruta_valida(nombre):
    partes = nombre.split("/")
    return (bool(nombre) and not nombre.startswith("/") and "\\" not in nombre and ":" not in nombre
            and not any(p in ("", ".", "..") for p in partes) and nombre.lower().endswith(TIPOS)
            and partes[-1].lower() not in INTOCABLES and not partes[0].startswith("."))


def instalar(datos, base=BASE):
    """Descarga, comprueba y coloca la versión nueva, guardando la actual. Aún hay que reiniciar."""
    paquete = _pedir("/asistente/descargar", 30_000_000)
    if hashlib.sha256(paquete).hexdigest() != datos.get("sha256"):
        raise ValueError("la descarga llegó incompleta; inténtalo otra vez en unos minutos")
    nueva, anterior = os.path.join(base, NUEVA), os.path.join(base, ANTERIOR)
    shutil.rmtree(nueva, ignore_errors=True)
    archivos = []
    with zipfile.ZipFile(io.BytesIO(paquete)) as z:
        for i in z.infolist():
            nombre = i.filename.split("/", 1)[-1]  # dentro todo cuelga de una carpeta
            if i.is_dir():
                continue
            if not _ruta_valida(nombre) or i.file_size > 20_000_000:
                raise ValueError(f"el paquete trae algo inesperado ({nombre[:60]})")
            destino = os.path.join(nueva, *nombre.split("/"))
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            with z.open(i) as a, open(destino, "wb") as b:
                shutil.copyfileobj(a, b)
            archivos.append(nombre)
    if "asistente.pyw" not in archivos or instalada(nueva) != datos.get("version"):
        raise ValueError("el paquete no corresponde a la versión anunciada")
    for n in archivos:
        if n.endswith((".py", ".pyw")):
            with open(os.path.join(nueva, n), "rb") as f:
                compile(f.read(), n, "exec")
    for req in ("requirements.txt", "requirements_asistente.txt"):
        nuevo, actual = os.path.join(nueva, req), os.path.join(base, req)
        if os.path.isfile(nuevo) and _texto(nuevo) != _texto(actual):
            python = os.path.join(os.path.dirname(sys.executable), "python.exe")
            r = subprocess.run([python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", nuevo],
                               capture_output=True, timeout=900, creationflags=SIN_VENTANA)
            if r.returncode:
                raise RuntimeError("no se pudieron instalar los componentes nuevos")
    shutil.rmtree(anterior, ignore_errors=True)
    for n in archivos:
        actual = os.path.join(base, *n.split("/"))
        if os.path.isfile(actual):
            guardada = os.path.join(anterior, *n.split("/"))
            os.makedirs(os.path.dirname(guardada), exist_ok=True)
            shutil.copy2(actual, guardada)
    try:
        _colocar(nueva, base, archivos)
    except OSError:
        recuperar(base)
        raise
    shutil.rmtree(nueva, ignore_errors=True)


def _texto(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return f.read().split()
    except OSError:
        return None


def _colocar(origen, base, archivos):
    for n in archivos:
        final = os.path.join(base, *n.split("/"))
        os.makedirs(os.path.dirname(final), exist_ok=True)
        os.replace(os.path.join(origen, *n.split("/")), final)


def recuperar(base=BASE):
    """Vuelve a poner los archivos de la versión anterior."""
    anterior = os.path.join(base, ANTERIOR)
    for raiz, _, archivos in os.walk(anterior):
        for a in archivos:
            origen = os.path.join(raiz, a)
            final = os.path.join(base, os.path.relpath(origen, anterior))
            os.makedirs(os.path.dirname(final), exist_ok=True)
            shutil.copy2(origen, final)


def anotar(base, **datos):
    with open(os.path.join(base, MARCA), "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False)


def leer_marca(base=BASE, borrar=False):
    ruta = os.path.join(base, MARCA)
    try:
        with open(ruta, encoding="utf-8") as f:
            d = json.load(f)
        if borrar:
            os.remove(ruta)
        return d
    except (OSError, ValueError):
        return {}


def lanzar_relevo(base=BASE):
    """Deja un proceso aparte que, cuando este termine, abre la versión nueva y vigila que arranque."""
    vigilante = os.path.join(base, ANTERIOR, "actualizar.py")  # el de antes, que ya se sabe que funciona
    if not os.path.isfile(vigilante):
        vigilante = os.path.join(base, "actualizar.py")
    subprocess.Popen([sys.executable, vigilante, "--relevo", base, str(os.getpid())], cwd=base, close_fds=True,
                     creationflags=SIN_VENTANA | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


def _abrir(base):
    return subprocess.Popen([sys.executable, "asistente.pyw"], cwd=base, close_fds=True)


def _arranco(proceso, base, desde, espera=240):
    """True si llega a estar listo para escuchar, o si sigue vivo al agotarse la espera."""
    registro = os.path.join(base, "asistente.log")
    while time.time() - desde < espera:
        if proceso.poll() is not None:
            return False
        try:
            if os.path.getmtime(registro) >= desde - 1:
                with open(registro, encoding="utf-8", errors="replace") as f:
                    texto = f.read()
                if "listo para escuchar" in texto:
                    return True
                if "No pude arrancar" in texto:
                    return False
        except OSError:
            pass
        time.sleep(1)
    return True


def relevo(base, pid):
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000, False, pid)
    if h:
        k.WaitForSingleObject(ctypes.c_void_p(h), 30000)
    time.sleep(1.5)
    desde = time.time()
    anotar(base, resultado="bien", version=instalada(base))
    p = _abrir(base)
    if _arranco(p, base, desde):
        return True
    if p.poll() is None:
        p.kill()
        p.wait(10)
    fallida = instalada(base)
    recuperar(base)
    anotar(base, resultado="mal", version=fallida)
    time.sleep(1)
    _abrir(base)
    return False


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--relevo":
    relevo(sys.argv[2], int(sys.argv[3]))
