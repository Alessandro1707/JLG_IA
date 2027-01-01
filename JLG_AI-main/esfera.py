"""La esfera del asistente: la misma de la web, con transparencia real sobre el escritorio.

Las piezas (static/orbe) se componen con Pillow y se entregan a Windows píxel a píxel, porque las
ventanas de tkinter solo saben recortar un color y dejan los bordes dentados.
"""
import ctypes
import math
import os
from collections import OrderedDict
from ctypes import wintypes

LADO = 92  # ventana, en píxeles a escala 100 %
ESFERA = 46  # diámetro de la esfera en reposo
CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "orbe")

#          color del resplandor, fuerza, vuelta del anillo (s), viveza de la esfera
ESTADOS = {
    "iniciando": ((54, 224, 180), 0.10, 8.0, 0.55),
    "espera": ((54, 224, 180), 0.34, 8.0, 1.0),
    "escuchando": ((200, 255, 77), 0.75, 2.4, 1.15),
    "te_escucho": ((200, 255, 77), 0.75, 2.4, 1.15),
    "pensando": ((245, 185, 66), 0.60, 0.9, 1.0),
    "hablando": ((54, 224, 180), 0.80, 2.4, 1.1),
    "silenciado": ((120, 120, 130), 0.0, 0.0, 0.0),
}


class _BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alfa", ctypes.c_ubyte), ("formato", ctypes.c_byte)]


class _BMI(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPels", wintypes.LONG), ("biYPels", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class Dibujo:
    """Compone los fotogramas y guarda los que se repiten."""

    def __init__(self, escala=1.0):
        from PIL import Image, ImageChops, ImageEnhance
        self.I, self.C, self.E = Image, ImageChops, ImageEnhance
        self.lado = round(LADO * escala)
        self.base = ESFERA * escala * 1.5  # en las piezas, la esfera ocupa dos tercios
        # Se reducen una sola vez a un tamaño cercano al final: componer después cuesta muy poco
        cerca = round(self.base * 1.25)
        self.piezas = {n: Image.open(os.path.join(CARPETA, n + ".png")).convert("RGBA").resize((cerca, cerca), Image.LANCZOS)
                       for n in ("esfera", "anillo", "halo")}
        self.esferas = {1.0: self.piezas["esfera"]}
        self.guardados = OrderedDict()

    def _esfera(self, viveza):
        if viveza in self.esferas:
            return self.esferas[viveza]
        im = self.piezas["esfera"]
        a = im.getchannel("A")
        im = self.E.Color(im.convert("RGB")).enhance(0.12 if viveza == 0 else min(1.0, 0.35 + viveza * 0.65))
        im = self.E.Brightness(im).enhance(0.62 if viveza == 0 else viveza).convert("RGBA")
        im.putalpha(a)
        self.esferas[viveza] = im
        return im

    def fotograma(self, estado, t, nivel=0.0):
        """Bytes BGRA premultiplicados. Los valores se redondean para poder reutilizar fotogramas."""
        color, fuerza, vuelta, viveza = ESTADOS[estado]
        if estado in ("espera", "iniciando"):  # pasa aquí casi todo el día: 80 fotogramas en bucle, sin volver a dibujar
            t = int(t % 8 * 10) / 10
        if estado in ("escuchando", "te_escucho"):
            pulso = 0.25 + 0.75 * nivel
        elif estado == "hablando":
            pulso = 0.5 + 0.35 * math.sin(t * 7.3) + 0.15 * math.sin(t * 12.7)
        elif estado == "silenciado":
            pulso = 0.0
        else:
            pulso = 0.5 + 0.5 * math.sin(t * math.tau / 4)
        paso = round(max(0.0, min(1.0, pulso)) * 8)
        giro = round((t / vuelta) % 1 * 45) % 45 if vuelta else 0
        clave = (estado, paso, giro)
        if clave in self.guardados:
            self.guardados.move_to_end(clave)
            return self.guardados[clave]
        I = self.I
        amplitud = 0.22 if estado in ("escuchando", "te_escucho") else 0.12 if estado == "hablando" else 0.05
        lado = round(self.base * (1 + amplitud * paso / 8))
        ajustar = lambda im: im.resize((lado, lado), I.BICUBIC)
        capa = I.new("RGBA", (lado, lado))
        if fuerza:
            alfa = ajustar(self.piezas["halo"]).getchannel("A").point(lambda v: round(v * fuerza * (0.6 + 0.4 * paso / 8)))
            brillo = I.new("RGBA", (lado, lado), color + (0,))
            brillo.putalpha(alfa)
            capa.alpha_composite(brillo)
        capa.alpha_composite(ajustar(self._esfera(viveza)))
        if vuelta:
            capa.alpha_composite(ajustar(self.piezas["anillo"].rotate(-giro * 8, I.BILINEAR)))
        lienzo = I.new("RGBA", (self.lado, self.lado))
        margen = (self.lado - lado) // 2
        lienzo.alpha_composite(capa, (margen, margen)) if margen >= 0 else lienzo.alpha_composite(capa.crop(
            (-margen, -margen, -margen + self.lado, -margen + self.lado)))
        r, g, b, a = lienzo.split()
        m = self.C.multiply
        datos = I.merge("RGBA", (m(b, a), m(g, a), m(r, a), a)).tobytes()
        self.guardados[clave] = datos
        if len(self.guardados) > 240:
            self.guardados.popitem(last=False)
        return datos


class Superficie:
    """Lleva los fotogramas a la ventana, respetando la transparencia de cada píxel."""

    def __init__(self, ventana, lado):
        self.u, self.g = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
        u, g = self.u, self.g
        u.GetDC.restype = u.GetParent.restype = ctypes.c_void_p
        u.GetDC.argtypes = u.GetParent.argtypes = [ctypes.c_void_p]
        g.CreateCompatibleDC.restype = g.CreateDIBSection.restype = g.SelectObject.restype = ctypes.c_void_p
        g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
        u.UpdateLayeredWindow.argtypes = [ctypes.c_void_p] * 5 + [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
        self.h = u.GetParent(ventana)
        # Por capas, sin robar el foco al tocarla («escribe aquí» sigue apuntando a tu ventana) y fuera de Alt+Tab
        u.SetWindowLongW(self.h, -20, u.GetWindowLongW(self.h, -20) | 0x00080000 | 0x08000000 | 0x80)
        self.tam = wintypes.SIZE(lado, lado)
        self.origen, self.mezcla = wintypes.POINT(0, 0), _BLEND(0, 0, 255, 1)
        self.pantalla = u.GetDC(None)
        self.dc = g.CreateCompatibleDC(self.pantalla)
        info = _BMI(ctypes.sizeof(_BMI), lado, -lado, 1, 32, 0, lado * lado * 4, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.mapa = g.CreateDIBSection(self.dc, ctypes.byref(info), 0, ctypes.byref(self.bits), None, 0)
        g.SelectObject(self.dc, self.mapa)
        self.ultimo = None

    def pintar(self, datos):
        if datos is self.ultimo:
            return True
        self.ultimo = datos
        ctypes.memmove(self.bits, datos, len(datos))
        r = ctypes.byref
        return bool(self.u.UpdateLayeredWindow(self.h, self.pantalla, None, r(self.tam), self.dc, r(self.origen), 0, r(self.mezcla), 2))


def escala_pantalla():
    """Nítida también con la pantalla al 125 % o 150 %. Hay que llamarla antes de crear la ventana."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
    except (AttributeError, OSError):
        return 1.0

