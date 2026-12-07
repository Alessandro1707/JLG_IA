"""Herramientas extra de JLG AI.

- Planos 2D y 3D para AutoCAD (DXF) con vista previa PNG, OBJ y visor 3D.
- Kit de Power BI: datos en Excel listos para importar, medidas DAX, tema de colores,
  guía paso a paso y vista previa del tablero.
- Plan de estudios por semanas (Excel con casillas de avance).
- Búsqueda de imágenes similares (DuckDuckGo Imágenes).

Este módulo no importa app.py: recibe una función `pedir_json(prompt) -> dict`
que llama al modelo y devuelve el JSON ya interpretado.
"""
import ast
import base64
import datetime as dt
import json
import math
import operator
import os
import random
import re
import secrets
import unicodedata
import zipfile

try:
    import ezdxf
    from ezdxf.enums import TextEntityAlignment
except ImportError:  # se avisa al usuario si falta
    ezdxf = None

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Arc, Polygon, Rectangle
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
except ImportError:
    plt = None

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo


# ---------------------------------------------------------------- utilidades
def _sin_tildes(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn")


def _slug(texto, defecto="archivo"):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", _sin_tildes(texto or "")).strip("_")[:40]
    return s or defecto


def _num(v, defecto=0.0):
    try:
        f = float(v)
        return f if math.isfinite(f) else defecto
    except (TypeError, ValueError):
        return defecto


def _nombre_unico(base, ext):
    return f"{_slug(base)}_{secrets.token_hex(3)}.{ext}"


# ---------------------------------------------------------------- detección de pedidos
_VERBOS = (r"(?:crea|crear|creame|genera|generar|generame|haz|has|hazme|hasme|hacer|dibuja|dibujar|dibujame|"
           r"disena|disenar|disename|arma|armar|armame|elabora|elaborar|elaborame|prepara|preparar|preparame|"
           r"quiero|necesito|dame|quisiera|podrias|puedes|organiza|organizame|planifica|planificame|monta|montame)")


def detectar_herramienta(texto, hay_imagen=False):
    """Devuelve (tipo, pedido): plano2d, plano3d, powerbi, plan_estudios, reunion o similares."""
    if not texto:
        return None, None
    t = _sin_tildes(texto.lower())
    hay_verbo = re.search(rf"\b{_VERBOS}\b", t) is not None

    if hay_imagen and re.search(
            r"\b(busca|buscame|encuentra|encuentrame|muestrame|ensename|dame|quiero|hay)\b.{0,40}"
            r"\b(similar|similares|parecid[oa]s?|igual(es)?|como (esta|este|esto)|otras? (fotos|imagenes))", t):
        return "similares", texto
    if hay_imagen and re.search(r"\b(imagenes|fotos) (similares|parecidas)\b", t):
        return "similares", texto

    if re.search(r"\bpower\s*-?\s*bi\b|\bpbix\b", t) and (
            hay_verbo or re.search(r"\b(dashboard|tablero|informe|reporte|kit)\b", t)):
        return "powerbi", texto

    if re.search(r"\b(plan(es)?|cronograma|horario|calendario|ruta)\s+(de\s+)?(estudios?|aprendizaje)\b"
                 r"|\bplan\s+para\s+(estudiar|aprender|prepararme)\b", t) and (
            hay_verbo or re.match(r"\s*(un\s+|el\s+|mi\s+)?(plan|cronograma|horario|ruta)", t)):
        return "plan_estudios", texto

    if re.search(r"\b(plano|planos|autocad|auto cad|autocat|dxf|planta arquitectonica|distribucion de (una |la )?(casa|vivienda|oficina|local|departamento|apartamento))\b", t) and (
            hay_verbo or re.search(r"\b(autocad|autocat|dxf)\b", t)):
        if re.search(r"\b3\s*d\b|tres dimensiones|tridimensional|maqueta|volumetri|en 3d", t):
            return "plano3d", texto
        return "plano2d", texto

    if _es_reunion(t):
        return "reunion", texto

    return None, None


_RE_REU_NOMBRE = r"(reunion(es)?|videollamada|videoconferencia|junta|meeting|llamada|cita virtual|call)"
_RE_REU_VERBO = (r"(agenda|agendar|agendame|agendamos|programa|programar|programame|programamos|convoca|convocar|convocame|"
                 r"organiza|organizar|organizame|coordina|coordinar|coordiname|crea|crear|creame|genera|generar|generame|"
                 r"haz|hazme|prepara|preparame|pon|ponme|arma|armame|monta|montame|cuadra|cuadrame|fija|fijame|"
                 r"necesito|quiero|tengo que tener|reserva|reservame|separa|separame|invita|invitar)")


def _es_reunion(t):
    if re.match(r"\s*(como|que es|por que|para que|cual|cuales|explica|explicame)\b", t):
        return False
    if re.search(r"\b(resumen|resume|resumir|resumeme|acta|minuta|transcri\w*|analiza|traduce)\b", t):
        return False
    if not re.search(rf"\b{_RE_REU_NOMBRE}\b", t):
        return False
    return re.search(rf"\b{_RE_REU_VERBO}\b", t) is not None


# ================================================================ PLANOS (DXF 2D / 3D)
PROMPT_PLANO = """Eres arquitecto y dibujante CAD. Diseña el plano que pide el usuario: «{pedido}».
{contexto}
Trabaja en METROS. El eje x crece hacia el este (derecha) y el eje y hacia el norte (arriba). Origen (0,0) en la esquina suroeste.
Responde SOLO JSON válido con este formato:
{{"nombre_archivo": "casa_2_dormitorios", "titulo": "Casa de 2 dormitorios", "descripcion": "1-2 frases con la idea del diseño",
 "altura_muros": 2.6, "espesor_muros": 0.15,
 "ambientes": [{{"nombre": "Sala-comedor", "x": 0, "y": 0, "ancho": 5.0, "largo": 4.0}}],
 "puertas": [{{"ambiente": "Sala-comedor", "lado": "sur", "pos": 1.0, "ancho": 0.9}}],
 "ventanas": [{{"ambiente": "Sala-comedor", "lado": "norte", "pos": 1.5, "ancho": 1.5}}],
 "muebles": [{{"nombre": "Sofá", "x": 0.4, "y": 0.4, "ancho": 2.0, "largo": 0.9}}],
 "lineas": [], "circulos": []}}
REGLAS:
- Cada ambiente es un rectángulo (x, y = esquina inferior izquierda; ancho en x, largo en y). Los ambientes se tocan compartiendo paredes, NO se solapan y forman un conjunto compacto sin huecos raros.
- Medidas realistas: dormitorio >= 3x3, dormitorio principal >= 3.5x3.5, baño >= 1.6x2.0, cocina >= 2.5x3, pasillo >= 1.0 de ancho.
- "lado" es norte, sur, este u oeste del ambiente. "pos" = metros desde el extremo oeste (lados norte/sur) o desde el extremo sur (lados este/oeste). La abertura debe caber en el lado (pos + ancho <= longitud del lado).
- Pon una puerta (0.8-0.9 m) entre ambientes que se comunican, una puerta principal (0.9-1.0 m) hacia el exterior y ventanas (1.0-2.0 m) solo en paredes exteriores. Los baños llevan ventana pequeña (0.6 m).
- Muebles opcionales (cama, sofá, mesa, inodoro, lavabo, ducha, cocina, refrigerador, escritorio) como rectángulos dentro de su ambiente, sin tapar puertas.
- Si el pedido NO es una vivienda (por ejemplo una pieza mecánica, un terreno o un mueble), usa "ambientes" para los contornos rectangulares, "lineas" ([x1, y1, x2, y2]) y "circulos" ([x, y, radio]) para el resto, y deja puertas y ventanas vacías.
- Si el usuario da medidas o número de ambientes, respétalos.
"""


def _norm_plano(data):
    amb = []
    for a in data.get("ambientes") or []:
        w, h = _num(a.get("ancho")), _num(a.get("largo"))
        if w <= 0.05 or h <= 0.05:
            continue
        amb.append({"nombre": str(a.get("nombre") or "Ambiente")[:40],
                    "x": _num(a.get("x")), "y": _num(a.get("y")), "w": w, "h": h})
    if not amb:
        raise ValueError("El modelo no devolvió ningún ambiente válido.")
    esp = min(max(_num(data.get("espesor_muros"), 0.15), 0.05), 0.5)
    alt = min(max(_num(data.get("altura_muros"), 2.6), 1.0), 6.0)
    por_nombre = {a["nombre"].lower(): a for a in amb}

    aberturas = []
    for tipo, lista in (("puerta", data.get("puertas")), ("ventana", data.get("ventanas"))):
        for o in lista or []:
            a = por_nombre.get(str(o.get("ambiente") or "").lower())
            lado = _sin_tildes(str(o.get("lado") or "").lower())
            if not a or lado not in ("norte", "sur", "este", "oeste"):
                continue
            largo_lado = a["w"] if lado in ("norte", "sur") else a["h"]
            ancho = min(max(_num(o.get("ancho"), 0.9), 0.4), max(largo_lado - 0.1, 0.4))
            pos = min(max(_num(o.get("pos"), 0.2), 0.05), max(largo_lado - ancho - 0.05, 0.0))
            if lado == "sur":
                linea, coord, ini, interior = "h", a["y"], a["x"] + pos, 1
            elif lado == "norte":
                linea, coord, ini, interior = "h", a["y"] + a["h"], a["x"] + pos, -1
            elif lado == "oeste":
                linea, coord, ini, interior = "v", a["x"], a["y"] + pos, 1
            else:
                linea, coord, ini, interior = "v", a["x"] + a["w"], a["y"] + pos, -1
            aberturas.append({"tipo": tipo, "linea": linea, "coord": round(coord, 3),
                              "a": round(ini, 3), "b": round(ini + ancho, 3), "interior": interior})

    muebles = []
    for m in data.get("muebles") or []:
        w, h = _num(m.get("ancho")), _num(m.get("largo"))
        if w > 0.05 and h > 0.05:
            muebles.append({"nombre": str(m.get("nombre") or "")[:24], "x": _num(m.get("x")), "y": _num(m.get("y")), "w": w, "h": h})
    lineas = [[_num(v) for v in l[:4]] for l in (data.get("lineas") or []) if isinstance(l, list) and len(l) >= 4]
    circulos = [[_num(v) for v in c[:3]] for c in (data.get("circulos") or []) if isinstance(c, list) and len(c) >= 3 and _num(c[2]) > 0]
    return {"titulo": str(data.get("titulo") or "Plano")[:80], "descripcion": str(data.get("descripcion") or "")[:300],
            "nombre_archivo": data.get("nombre_archivo") or data.get("titulo") or "plano",
            "ambientes": amb, "aberturas": aberturas, "muebles": muebles, "lineas": lineas,
            "circulos": circulos, "espesor": esp, "altura": alt}


def _unir(intervalos):
    res = []
    for a, b in sorted(intervalos):
        if res and a <= res[-1][1] + 1e-6:
            res[-1][1] = max(res[-1][1], b)
        else:
            res.append([a, b])
    return res


def _restar(intervalos, huecos):
    res = []
    for a, b in intervalos:
        piezas = [[a, b]]
        for ha, hb in huecos:
            nuevas = []
            for pa, pb in piezas:
                if hb <= pa or ha >= pb:
                    nuevas.append([pa, pb])
                    continue
                if ha > pa:
                    nuevas.append([pa, ha])
                if hb < pb:
                    nuevas.append([hb, pb])
            piezas = nuevas
        res.extend(p for p in piezas if p[1] - p[0] > 1e-3)
    return res


def _muros(plano):
    """Tramos de muro (sin huecos) y tramos con abertura, agrupados por línea."""
    lineas = {}
    for a in plano["ambientes"]:
        x, y, w, h = a["x"], a["y"], a["w"], a["h"]
        for clave, intervalo in ((("h", round(y, 3)), (x, x + w)), (("h", round(y + h, 3)), (x, x + w)),
                                 (("v", round(x, 3)), (y, y + h)), (("v", round(x + w, 3)), (y, y + h))):
            lineas.setdefault(clave, []).append(intervalo)
    solidos, huecos_por_linea = [], {}
    for o in plano["aberturas"]:
        huecos_por_linea.setdefault((o["linea"], o["coord"]), []).append((o["a"], o["b"]))
    for (orient, coord), ints in lineas.items():
        unidos = _unir(ints)
        for a, b in _restar(unidos, huecos_por_linea.get((orient, coord), [])):
            solidos.append((orient, coord, a, b))
    return solidos


def _rect_muro(orient, coord, a, b, e):
    """Esquinas (x, y) de un tramo de muro de espesor e; se alarga e/2 en los extremos para cerrar esquinas."""
    m = e / 2
    if orient == "h":
        return [(a - m, coord - m), (b + m, coord - m), (b + m, coord + m), (a - m, coord + m)]
    return [(coord - m, a - m), (coord + m, a - m), (coord + m, b + m), (coord - m, b + m)]


def _limites(plano):
    xs = [a["x"] for a in plano["ambientes"]] + [a["x"] + a["w"] for a in plano["ambientes"]]
    ys = [a["y"] for a in plano["ambientes"]] + [a["y"] + a["h"] for a in plano["ambientes"]]
    for l in plano["lineas"]:
        xs += [l[0], l[2]]; ys += [l[1], l[3]]
    for c in plano["circulos"]:
        xs += [c[0] - c[2], c[0] + c[2]]; ys += [c[1] - c[2], c[1] + c[2]]
    return min(xs), min(ys), max(xs), max(ys)


def _dxf_2d(plano, ruta):
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.M
    for nombre, color in (("MUROS", 8), ("PUERTAS", 3), ("VENTANAS", 4), ("MOBILIARIO", 9),
                          ("TEXTO", 2), ("COTAS", 1), ("GEOMETRIA", 7)):
        doc.layers.add(nombre, color=color)
    msp = doc.modelspace()
    e = plano["espesor"]

    for orient, coord, a, b in _muros(plano):
        pts = _rect_muro(orient, coord, a, b, e)
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "MUROS"})
        hatch = msp.add_hatch(color=8, dxfattribs={"layer": "MUROS"})
        hatch.paths.add_polyline_path(pts, is_closed=True)

    for o in plano["aberturas"]:
        a, b, c, s = o["a"], o["b"], o["coord"], o["interior"]
        ancho = b - a
        if o["tipo"] == "puerta":
            if o["linea"] == "h":
                bis, hoja = (a, c), (a, c + s * ancho)
                ang = (0, 90) if s > 0 else (270, 360)
            else:
                bis, hoja = (c, a), (c + s * ancho, a)
                ang = (0, 90) if s > 0 else (90, 180)
            msp.add_line(bis, hoja, dxfattribs={"layer": "PUERTAS"})
            msp.add_arc(bis, ancho, ang[0], ang[1], dxfattribs={"layer": "PUERTAS"})
        else:
            for off in (-e / 2, 0, e / 2):
                if o["linea"] == "h":
                    msp.add_line((a, c + off), (b, c + off), dxfattribs={"layer": "VENTANAS"})
                else:
                    msp.add_line((c + off, a), (c + off, b), dxfattribs={"layer": "VENTANAS"})

    for m in plano["muebles"]:
        msp.add_lwpolyline([(m["x"], m["y"]), (m["x"] + m["w"], m["y"]), (m["x"] + m["w"], m["y"] + m["h"]),
                            (m["x"], m["y"] + m["h"])], close=True, dxfattribs={"layer": "MOBILIARIO"})
        if m["nombre"]:
            msp.add_text(m["nombre"], height=0.12, dxfattribs={"layer": "MOBILIARIO"}).set_placement(
                (m["x"] + m["w"] / 2, m["y"] + m["h"] / 2), align=TextEntityAlignment.MIDDLE_CENTER)

    for a in plano["ambientes"]:
        cx, cy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
        msp.add_text(a["nombre"], height=0.22, dxfattribs={"layer": "TEXTO"}).set_placement(
            (cx, cy + 0.18), align=TextEntityAlignment.MIDDLE_CENTER)
        msp.add_text(f"{a['w']:.2f} x {a['h']:.2f} m · {a['w'] * a['h']:.1f} m2", height=0.13,
                     dxfattribs={"layer": "TEXTO"}).set_placement((cx, cy - 0.15), align=TextEntityAlignment.MIDDLE_CENTER)

    for l in plano["lineas"]:
        msp.add_line((l[0], l[1]), (l[2], l[3]), dxfattribs={"layer": "GEOMETRIA"})
    for c in plano["circulos"]:
        msp.add_circle((c[0], c[1]), c[2], dxfattribs={"layer": "GEOMETRIA"})

    x0, y0, x1, y1 = _limites(plano)
    sep = max(0.8, (x1 - x0) * 0.06)
    for p1, p2, base, angulo in (((x0, y0), (x1, y0), (x0, y0 - sep), 0),
                                 ((x0, y0), (x0, y1), (x0 - sep, y0), 90)):
        try:
            msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angulo, dimstyle="EZDXF",
                               override={"dimtxt": 0.2, "dimasz": 0.15, "dimdec": 2},
                               dxfattribs={"layer": "COTAS"}).render()
        except Exception:
            pass
    msp.add_text(plano["titulo"], height=0.35, dxfattribs={"layer": "TEXTO"}).set_placement(
        (x0, y0 - sep * 2.2), align=TextEntityAlignment.LEFT)
    doc.saveas(ruta)


def _cajas_3d(plano):
    """Cajas (x0, y0, z0, x1, y1, z1, material) del modelo 3D."""
    e, H = plano["espesor"], plano["altura"]
    cajas = []
    for orient, coord, a, b in _muros(plano):
        (xa, ya), _, (xb, yb), _ = _rect_muro(orient, coord, a, b, e)
        cajas.append((xa, ya, 0, xb, yb, H, "muro"))
    for o in plano["aberturas"]:
        pts = _rect_muro(o["linea"], o["coord"], o["a"] + e / 2, o["b"] - e / 2, e)
        (xa, ya), _, (xb, yb), _ = pts
        dintel = min(2.1, H - 0.1)
        cajas.append((xa, ya, dintel, xb, yb, H, "muro"))
        if o["tipo"] == "ventana":
            cajas.append((xa, ya, 0, xb, yb, 0.9, "muro"))
            m = e * 0.4
            if o["linea"] == "h":
                cajas.append((xa, ya + m, 0.9, xb, yb - m, dintel, "vidrio"))
            else:
                cajas.append((xa + m, ya, 0.9, xb - m, yb, dintel, "vidrio"))
    for a in plano["ambientes"]:
        cajas.append((a["x"], a["y"], -0.05, a["x"] + a["w"], a["y"] + a["h"], 0, "piso"))
    for m in plano["muebles"]:
        cajas.append((m["x"], m["y"], 0, m["x"] + m["w"], m["y"] + m["h"], 0.6, "mueble"))
    return cajas


def _caras(c):
    x0, y0, z0, x1, y1, z1 = c[:6]
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    idx = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, idx


COLORES_3D = {"muro": ("#f1f1ee", 7), "piso": ("#c8a27a", 33), "vidrio": ("#7cc6f2", 4), "mueble": ("#8b8f99", 8)}


def _dxf_3d(plano, ruta):
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.M
    for mat, (_, color) in COLORES_3D.items():
        doc.layers.add(mat.upper() + "_3D", color=color)
    msp = doc.modelspace()
    for c in _cajas_3d(plano):
        v, idx = _caras(c)
        for f in idx:
            msp.add_3dface([v[i] for i in f], dxfattribs={"layer": c[6].upper() + "_3D"})
    doc.saveas(ruta)


def _obj(plano, ruta):
    lineas, n = [f"# {plano['titulo']} - JLG AI"], 0
    for c in _cajas_3d(plano):
        v, idx = _caras(c)
        lineas.append(f"usemtl {c[6]}")
        lineas += [f"v {x:.3f} {z:.3f} {-y:.3f}" for x, y, z in v]  # OBJ: y hacia arriba
        lineas += ["f " + " ".join(str(n + i + 1) for i in f) for f in idx]
        n += 8
    with open(ruta, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lineas))


def _png_2d(plano, ruta):
    fig, ax = plt.subplots(figsize=(10, 8), dpi=110)
    e = plano["espesor"]
    for a in plano["ambientes"]:
        ax.add_patch(Rectangle((a["x"], a["y"]), a["w"], a["h"], facecolor="#f7f5ef", edgecolor="none"))
        cx, cy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
        ax.text(cx, cy + 0.15, a["nombre"], ha="center", va="center", fontsize=9, weight="bold", color="#1f2937")
        ax.text(cx, cy - 0.2, f"{a['w']:.2f} x {a['h']:.2f} m\n{a['w'] * a['h']:.1f} m²", ha="center",
                va="center", fontsize=7, color="#4b5563")
    for m in plano["muebles"]:
        ax.add_patch(Rectangle((m["x"], m["y"]), m["w"], m["h"], facecolor="#e5e7eb", edgecolor="#9ca3af", lw=0.8))
        if m["nombre"] and m["w"] > 0.5:
            ax.text(m["x"] + m["w"] / 2, m["y"] + m["h"] / 2, m["nombre"], ha="center", va="center", fontsize=6, color="#6b7280")
    for muro in _muros(plano):
        ax.add_patch(Polygon(_rect_muro(*muro, e), closed=True, facecolor="#1f2937", edgecolor="#1f2937", lw=0.4))
    for o in plano["aberturas"]:
        a, b, c, s = o["a"], o["b"], o["coord"], o["interior"]
        ancho = b - a
        if o["tipo"] == "puerta":
            if o["linea"] == "h":
                bis, hoja, ang = (a, c), (a, c + s * ancho), ((0, 90) if s > 0 else (270, 360))
            else:
                bis, hoja, ang = (c, a), (c + s * ancho, a), ((0, 90) if s > 0 else (90, 180))
            ax.plot([bis[0], hoja[0]], [bis[1], hoja[1]], color="#16a34a", lw=1.4)
            ax.add_patch(Arc(bis, 2 * ancho, 2 * ancho, theta1=ang[0], theta2=ang[1], color="#16a34a", lw=0.9, ls="--"))
        else:
            for off in (-e / 2, 0, e / 2):
                if o["linea"] == "h":
                    ax.plot([a, b], [c + off, c + off], color="#0284c7", lw=1.2)
                else:
                    ax.plot([c + off, c + off], [a, b], color="#0284c7", lw=1.2)
    for l in plano["lineas"]:
        ax.plot([l[0], l[2]], [l[1], l[3]], color="#374151", lw=1)
    for c in plano["circulos"]:
        ax.add_patch(plt.Circle((c[0], c[1]), c[2], fill=False, color="#374151", lw=1))
    x0, y0, x1, y1 = _limites(plano)
    sep = max(0.6, (x1 - x0) * 0.05)
    ax.annotate("", (x0, y0 - sep), (x1, y0 - sep), arrowprops={"arrowstyle": "<->", "color": "#dc2626", "lw": 0.9})
    ax.text((x0 + x1) / 2, y0 - sep - 0.15, f"{x1 - x0:.2f} m", ha="center", va="top", fontsize=8, color="#dc2626")
    ax.annotate("", (x0 - sep, y0), (x0 - sep, y1), arrowprops={"arrowstyle": "<->", "color": "#dc2626", "lw": 0.9})
    ax.text(x0 - sep - 0.15, (y0 + y1) / 2, f"{y1 - y0:.2f} m", ha="right", va="center", fontsize=8, color="#dc2626", rotation=90)
    ax.set_xlim(x0 - sep * 2.2, x1 + sep)
    ax.set_ylim(y0 - sep * 2.2, y1 + sep)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(plano["titulo"], fontsize=13, weight="bold", color="#111827")
    fig.tight_layout()
    fig.savefig(ruta, facecolor="white")
    plt.close(fig)


def _png_3d(plano, ruta):
    fig = plt.figure(figsize=(10, 8), dpi=110)
    ax = fig.add_subplot(projection="3d")
    for c in _cajas_3d(plano):
        v, idx = _caras(c)
        color = COLORES_3D[c[6]][0]
        alfa = 0.45 if c[6] == "vidrio" else 1.0
        ax.add_collection3d(Poly3DCollection([[v[i] for i in f] for f in idx], facecolors=color,
                                             edgecolors="#6b7280", linewidths=0.25, alpha=alfa))
    x0, y0, x1, y1 = _limites(plano)
    H = plano["altura"]
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_zlim(0, H)
    ax.set_box_aspect((x1 - x0, y1 - y0, H), zoom=0.95)
    ax.view_init(elev=38, azim=-58)
    ax.set_axis_off()
    ax.set_title(plano["titulo"] + " · 3D", fontsize=13, weight="bold")
    fig.tight_layout()
    fig.savefig(ruta, facecolor="white")
    plt.close(fig)


def generar_plano(pedido, pedir_json, carpeta, en_3d=False, contexto=""):
    """Crea el plano y devuelve dict con archivos, o lanza una excepción con el motivo."""
    if ezdxf is None:
        raise RuntimeError("Falta instalar ezdxf (pip install ezdxf).")
    ctx = f"Contexto de la conversación (úsalo si el pedido se refiere a algo anterior):\n{contexto}\n" if contexto else ""
    plano = _norm_plano(pedir_json(PROMPT_PLANO.format(pedido=pedido, contexto=ctx)))
    base = _slug(plano["nombre_archivo"], "plano")
    sufijo = secrets.token_hex(3)
    archivos = {}
    archivos["dxf2d"] = f"{base}_2D_{sufijo}.dxf"
    _dxf_2d(plano, os.path.join(carpeta, archivos["dxf2d"]))
    if plt is not None:
        archivos["png2d"] = f"{base}_2D_{sufijo}.png"
        _png_2d(plano, os.path.join(carpeta, archivos["png2d"]))
    if en_3d:
        archivos["dxf3d"] = f"{base}_3D_{sufijo}.dxf"
        _dxf_3d(plano, os.path.join(carpeta, archivos["dxf3d"]))
        archivos["obj"] = f"{base}_3D_{sufijo}.obj"
        _obj(plano, os.path.join(carpeta, archivos["obj"]))
        if plt is not None:
            archivos["png3d"] = f"{base}_3D_{sufijo}.png"
            _png_3d(plano, os.path.join(carpeta, archivos["png3d"]))
    x0, y0, x1, y1 = _limites(plano)
    area = sum(a["w"] * a["h"] for a in plano["ambientes"])
    return {"plano": plano, "archivos": archivos, "area": area, "dim": (x1 - x0, y1 - y0)}


def markdown_plano(res, url_archivo, url_imagen, url_visor):
    p, f = res["plano"], res["archivos"]
    partes = [f"### 📐 {p['titulo']}"]
    if p["descripcion"]:
        partes.append(p["descripcion"])
    if f.get("png3d"):
        partes.append(f"![Vista 3D]({url_imagen(f['png3d'])})")
    if f.get("png2d"):
        partes.append(f"![Planta 2D]({url_imagen(f['png2d'])})")
    filas = "\n".join(f"| {a['nombre']} | {a['w']:.2f} × {a['h']:.2f} m | {a['w'] * a['h']:.1f} m² |" for a in p["ambientes"])
    partes.append(f"| Ambiente | Medidas | Área |\n|---|---|---|\n{filas}\n| **Total** | {res['dim'][0]:.2f} × {res['dim'][1]:.2f} m | **{res['area']:.1f} m²** |")
    descargas = [f"[⬇️ Plano 2D para AutoCAD (.dxf)]({url_archivo(f['dxf2d'])})"]
    if f.get("dxf3d"):
        descargas.append(f"[⬇️ Modelo 3D para AutoCAD (.dxf)]({url_archivo(f['dxf3d'])})")
        descargas.append(f"[⬇️ Modelo 3D (.obj, para SketchUp, Blender o Revit)]({url_archivo(f['obj'])})")
        descargas.append(f"[🧊 Abrir visor 3D interactivo]({url_visor(f['obj'])})")
    partes.append("\n\n".join(descargas))
    partes.append("*Ábrelo en AutoCAD con **Abrir → Archivo DXF**. Unidades en metros; capas separadas: MUROS, PUERTAS, VENTANAS, MOBILIARIO, TEXTO y COTAS"
                  + (" (en 3D usa *Estilo visual → Realista* y **3DORBIT**)" if f.get("dxf3d") else "") + ".*")
    return "\n\n".join(partes)


VISOR_3D_HTML = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Visor 3D · JLG AI</title>
<style>html,body{margin:0;height:100%;background:#0b0b10;color:#e5e7eb;font-family:system-ui,sans-serif;overflow:hidden}
#info{position:fixed;top:12px;left:14px;font-size:13px;background:rgba(0,0,0,.45);padding:8px 12px;border-radius:10px}
#info b{color:#c4f25a}</style>
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>
</head><body><div id="info"><b>JLG AI · Visor 3D</b> — arrastra para girar · rueda para zoom · clic derecho para mover</div>
<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';
const escena = new THREE.Scene(); escena.background = new THREE.Color(0x14141c);
const cam = new THREE.PerspectiveCamera(50, innerWidth / innerHeight, 0.05, 500);
const render = new THREE.WebGLRenderer({ antialias: true }); render.setSize(innerWidth, innerHeight);
render.setPixelRatio(devicePixelRatio); render.shadowMap.enabled = true; document.body.appendChild(render.domElement);
escena.add(new THREE.HemisphereLight(0xffffff, 0x444455, 1.6));
const sol = new THREE.DirectionalLight(0xffffff, 1.4); sol.position.set(12, 20, 8); escena.add(sol);
const mats = { muro: new THREE.MeshStandardMaterial({ color: 0xf1f1ee, roughness: .9 }),
  piso: new THREE.MeshStandardMaterial({ color: 0xc8a27a, roughness: .8 }),
  vidrio: new THREE.MeshStandardMaterial({ color: 0x7cc6f2, transparent: true, opacity: .45 }),
  mueble: new THREE.MeshStandardMaterial({ color: 0x8b8f99 }) };
const ctl = new OrbitControls(cam, render.domElement); ctl.enableDamping = true;
new OBJLoader().load(__URL__, (obj) => {
  obj.traverse(m => { if (!m.isMesh) return;
    const pon = (mt) => mats[mt?.name] || mats.muro;
    m.material = Array.isArray(m.material) ? m.material.map(pon) : pon(m.material);
    m.geometry.computeVertexNormals(); });
  escena.add(obj);
  const caja = new THREE.Box3().setFromObject(obj), c = caja.getCenter(new THREE.Vector3()), t = caja.getSize(new THREE.Vector3());
  const d = Math.max(t.x, t.z) * 1.3; cam.position.set(c.x + d * .7, c.y + d * .9, c.z + d * .9); ctl.target.copy(c); ctl.update();
  escena.add(new THREE.GridHelper(Math.max(t.x, t.z) * 3, 30, 0x333344, 0x222230));
});
addEventListener('resize', () => { cam.aspect = innerWidth / innerHeight; cam.updateProjectionMatrix(); render.setSize(innerWidth, innerHeight); });
(function loop() { requestAnimationFrame(loop); ctl.update(); render.render(escena, cam); })();
</script></body></html>"""


# ================================================================ POWER BI
PROMPT_POWERBI = """Eres consultor experto en Power BI y modelado estrella. El usuario pide: «{pedido}».
{contexto}
Diseña un modelo de datos de ejemplo realista y un informe. Responde SOLO JSON válido:
{{"nombre_archivo": "ventas_retail", "titulo": "Dashboard de Ventas", "descripcion": "1-2 frases",
 "dimensiones": [{{"nombre": "Productos", "clave": "ProductoID", "columnas": ["ProductoID", "Producto", "Categoria", "PrecioUnitario"],
                  "filas": [[1, "Laptop Pro", "Tecnología", 950], [2, "Mouse", "Accesorios", 25]]}}],
 "hechos": {{"nombre": "Ventas", "filas": 800, "desde": "2025-01-01", "hasta": "2025-12-31",
   "columnas": [
     {{"nombre": "Fecha", "tipo": "fecha"}},
     {{"nombre": "ProductoID", "tipo": "clave", "dimension": "Productos"}},
     {{"nombre": "Cantidad", "tipo": "entero", "min": 1, "max": 8}},
     {{"nombre": "Descuento", "tipo": "decimal", "min": 0, "max": 0.15}},
     {{"nombre": "Canal", "tipo": "categoria", "valores": ["Online", "Tienda"], "pesos": [60, 40]}},
     {{"nombre": "Importe", "tipo": "formula", "expresion": "Cantidad * Productos.PrecioUnitario * (1 - Descuento)"}}]}},
 "medidas": [{{"nombre": "Ventas Totales", "dax": "SUM(Ventas[Importe])", "formato": "$ #,##0", "descripcion": "Suma del importe"}}],
 "paginas": [{{"nombre": "Resumen", "visuales": [
     {{"tipo": "tarjeta", "titulo": "Ventas Totales", "medida": "Ventas Totales"}},
     {{"tipo": "barras", "titulo": "Ventas por categoría", "medida": "Ventas Totales", "eje": "Productos[Categoria]"}},
     {{"tipo": "lineas", "titulo": "Tendencia mensual", "medida": "Ventas Totales", "eje": "Calendario[Mes]"}},
     {{"tipo": "anillo", "titulo": "Ventas por canal", "medida": "Ventas Totales", "eje": "Ventas[Canal]"}}]}}],
 "colores": ["#4F46E5", "#06B6D4", "#F59E0B", "#10B981", "#EF4444", "#8B5CF6"]}}
REGLAS:
- 2 a 4 dimensiones con 4 a 15 filas cada una y datos verosímiles del sector pedido. La primera columna de cada dimensión es su clave numérica.
- La tabla de hechos tiene una columna "clave" por dimensión, una "fecha" y columnas numéricas. "formula" solo usa + - * / ( ), números, columnas de hechos y Dimension.Columna.
- Ya existe una tabla Calendario (Fecha, Año, Mes, MesNum, Trimestre, DiaSemana) relacionada por Fecha: úsala en los ejes de tiempo.
- 6 a 10 medidas DAX correctas y útiles (totales, promedios, márgenes, % del total con DIVIDE, variación con CALCULATE y DATEADD o SAMEPERIODLASTYEAR, ranking...). Usa los nombres exactos de tablas y columnas.
- 1 o 2 páginas con 4 a 7 visuales: tarjeta, barras, columnas, lineas, anillo o tabla. Los visuales de la vista previa deben usar medidas simples (SUM, AVERAGE, COUNTROWS o DISTINCTCOUNT de una columna).
"""

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _evaluar(expr_ast, fila, dims_por_tabla, claves):
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            return 0.0 if (isinstance(n.op, ast.Div) and b == 0) else _OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.Name):
            return _num(fila.get(n.id))
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
            tabla = n.value.id
            dim = dims_por_tabla.get(tabla)
            if dim is None:
                return 0.0
            registro = dim["por_clave"].get(fila.get(claves.get(tabla)))
            return _num((registro or {}).get(n.attr))
        raise ValueError("expresión no permitida")
    return ev(expr_ast)


MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]


def _fecha(txt, defecto):
    try:
        return dt.date.fromisoformat(str(txt)[:10])
    except ValueError:
        return defecto


def _modelo_powerbi(spec):
    rnd = random.Random(42)
    dims = []
    for d in (spec.get("dimensiones") or [])[:5]:
        cols = [str(c) for c in (d.get("columnas") or [])][:12]
        if not cols:
            continue
        filas = [list(f)[:len(cols)] + [None] * (len(cols) - len(f)) for f in (d.get("filas") or []) if isinstance(f, list)][:60]
        if not filas:
            continue
        nombre = _slug(d.get("nombre") or "Dimension", "Dimension")
        clave = d.get("clave") if d.get("clave") in cols else cols[0]
        registros = [dict(zip(cols, f)) for f in filas]
        dims.append({"nombre": nombre, "clave": clave, "columnas": cols, "filas": filas,
                     "por_clave": {r[clave]: r for r in registros}})
    dims_por_tabla = {d["nombre"]: d for d in dims}

    h = spec.get("hechos") or {}
    nombre_h = _slug(h.get("nombre") or "Hechos", "Hechos")
    n = int(min(max(_num(h.get("filas"), 600), 50), 3000))
    hoy = dt.date.today()
    desde = _fecha(h.get("desde"), dt.date(hoy.year - 1, 1, 1))
    hasta = _fecha(h.get("hasta"), dt.date(hoy.year - 1, 12, 31))
    if hasta <= desde:
        hasta = desde + dt.timedelta(days=364)
    dias = (hasta - desde).days

    col_specs = [c for c in (h.get("columnas") or []) if isinstance(c, dict) and c.get("nombre")][:15]
    if not any(c.get("tipo") == "fecha" for c in col_specs):
        col_specs.insert(0, {"nombre": "Fecha", "tipo": "fecha"})
    claves = {}
    for c in col_specs:
        if c.get("tipo") == "clave" and c.get("dimension") in dims_por_tabla:
            claves[c["dimension"]] = c["nombre"]
    formulas = {}
    for c in col_specs:
        if c.get("tipo") == "formula":
            try:
                formulas[c["nombre"]] = ast.parse(str(c.get("expresion") or "0"), mode="eval")
            except SyntaxError:
                formulas[c["nombre"]] = ast.parse("0", mode="eval")

    cols_h = [c["nombre"] for c in col_specs]
    filas_h = []
    for _ in range(n):
        fila = {}
        for c in col_specs:
            tipo, nom = c.get("tipo"), c["nombre"]
            if tipo == "fecha":
                fila[nom] = desde + dt.timedelta(days=rnd.randint(0, dias))
            elif tipo == "clave":
                dim = dims_por_tabla.get(c.get("dimension"))
                fila[nom] = rnd.choice([f[dim["columnas"].index(dim["clave"])] for f in dim["filas"]]) if dim else rnd.randint(1, 10)
            elif tipo == "entero":
                lo, hi = int(_num(c.get("min"), 1)), int(_num(c.get("max"), 10))
                fila[nom] = rnd.randint(min(lo, hi), max(lo, hi))
            elif tipo == "decimal":
                lo, hi = _num(c.get("min"), 0), _num(c.get("max"), 1)
                fila[nom] = round(rnd.uniform(min(lo, hi), max(lo, hi)), 2)
            elif tipo == "categoria":
                valores = c.get("valores") or ["A", "B"]
                pesos = c.get("pesos") if isinstance(c.get("pesos"), list) and len(c.get("pesos")) == len(valores) else None
                fila[nom] = rnd.choices(valores, weights=pesos)[0]
            else:
                fila[nom] = None
        for nom, expr in formulas.items():
            try:
                fila[nom] = round(_evaluar(expr, fila, dims_por_tabla, claves), 2)
            except Exception:
                fila[nom] = 0.0
        filas_h.append(fila)
    filas_h.sort(key=lambda f: next((v for v in f.values() if isinstance(v, dt.date)), desde))

    col_fecha = next(c["nombre"] for c in col_specs if c.get("tipo") == "fecha")
    calendario = []
    d = dt.date(desde.year, 1, 1)
    while d <= dt.date(hasta.year, 12, 31):
        calendario.append([d, d.year, MESES[d.month - 1], d.month, f"T{(d.month - 1) // 3 + 1}", DIAS[d.weekday()]])
        d += dt.timedelta(days=1)
    return {"dims": dims, "hechos": {"nombre": nombre_h, "columnas": cols_h, "filas": filas_h, "col_fecha": col_fecha,
                                     "claves": claves},
            "calendario": calendario}


def _agregar(modelo, dax, eje=None):
    """Calcula una medida simple (SUM/AVERAGE/COUNTROWS/DISTINCTCOUNT) agrupada por un eje."""
    h = modelo["hechos"]
    m = re.match(r"\s*(SUM|AVERAGE|COUNTROWS|DISTINCTCOUNT|COUNT)\s*\(\s*'?(\w+)'?\s*(?:\[\s*([^\]]+?)\s*\])?\s*\)\s*$", dax or "", re.I)
    if not m:
        return None
    func, _, col = m.group(1).upper(), m.group(2), m.group(3)
    if func != "COUNTROWS" and col not in h["columnas"]:
        return None

    def valor_eje(fila):
        if not eje:
            return "Total"
        me = re.match(r"'?(\w+)'?\[(.+)\]", eje)
        if not me:
            return "Total"
        tabla, c = me.group(1), me.group(2)
        if tabla == "Calendario":
            f = fila[h["col_fecha"]]
            return {"Mes": (f.month, MESES[f.month - 1]), "MesNum": (f.month, str(f.month)), "Año": (f.year, str(f.year)),
                    "Trimestre": ((f.month - 1) // 3, f"T{(f.month - 1) // 3 + 1}"),
                    "DiaSemana": (f.weekday(), DIAS[f.weekday()])}.get(c, (0, "Total"))
        if tabla == h["nombre"]:
            return fila.get(c)
        dim = next((d for d in modelo["dims"] if d["nombre"] == tabla), None)
        if dim and tabla in h["claves"]:
            return (dim["por_clave"].get(fila.get(h["claves"][tabla])) or {}).get(c)
        return None

    grupos = {}
    for f in h["filas"]:
        k = valor_eje(f)
        if k is None:
            continue
        grupos.setdefault(k, []).append(f)
    res = {}
    for k, filas in grupos.items():
        if func == "COUNTROWS":
            v = len(filas)
        elif func in ("DISTINCTCOUNT",):
            v = len({f.get(col) for f in filas})
        elif func == "COUNT":
            v = sum(1 for f in filas if f.get(col) is not None)
        else:
            vals = [_num(f.get(col)) for f in filas]
            v = sum(vals) if func == "SUM" else (sum(vals) / len(vals) if vals else 0)
        res[k] = v
    orden = sorted(res.items(), key=lambda kv: kv[0][0] if isinstance(kv[0], tuple) else (-kv[1] if eje and "Calendario" not in eje else str(kv[0])))
    return [(k[1] if isinstance(k, tuple) else str(k), v) for k, v in orden]


def _fmt(v):
    if abs(v) >= 1e6:
        return f"{v / 1e6:,.1f} M"
    if abs(v) >= 1e4:
        return f"{v / 1e3:,.1f} K"
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}"


def _png_dashboard(spec, modelo, ruta):
    medidas = {m.get("nombre"): m.get("dax") for m in spec.get("medidas") or []}
    colores = [c for c in (spec.get("colores") or []) if re.match(r"^#[0-9a-fA-F]{6}$", str(c))] or ["#4F46E5", "#06B6D4", "#F59E0B", "#10B981", "#EF4444"]
    visuales = [v for p in (spec.get("paginas") or [])[:1] for v in (p.get("visuales") or [])]
    tarjetas, graficos = [], []
    for v in visuales:
        datos = _agregar(modelo, medidas.get(v.get("medida"), ""), None if v.get("tipo") == "tarjeta" else v.get("eje"))
        if not datos:
            continue
        (tarjetas if v.get("tipo") == "tarjeta" else graficos).append((v, datos))
    tarjetas, graficos = tarjetas[:4], graficos[:4]
    if not (tarjetas or graficos):
        return False
    filas_g = math.ceil(len(graficos) / 2) if graficos else 0
    fig = plt.figure(figsize=(16, 3 + 4.2 * filas_g), dpi=90, facecolor="#f3f4f6")
    fig.suptitle(spec.get("titulo") or "Dashboard", x=0.02, ha="left", fontsize=20, weight="bold", color="#111827")
    gs = fig.add_gridspec(1 + filas_g, 4, height_ratios=[1.4] + [4] * filas_g, hspace=0.45, wspace=0.25,
                          left=0.09, right=0.98, top=0.9 if filas_g else 0.7, bottom=0.05)
    for i, (v, datos) in enumerate(tarjetas):
        ax = fig.add_subplot(gs[0, i])
        ax.set_facecolor("white"); ax.set_xticks([]); ax.set_yticks([])
        for s in ax.spines.values():
            s.set_color("#e5e7eb")
        ax.text(0.06, 0.62, _fmt(datos[0][1]), fontsize=24, weight="bold", color=colores[i % len(colores)], transform=ax.transAxes)
        ax.text(0.06, 0.2, v.get("titulo") or v.get("medida"), fontsize=11, color="#4b5563", transform=ax.transAxes)
    for i, (v, datos) in enumerate(graficos):
        ax = fig.add_subplot(gs[1 + i // 2, (i % 2) * 2:(i % 2) * 2 + 2])
        ax.set_facecolor("white")
        etiquetas, valores = [str(d[0])[:18] for d in datos[:12]], [d[1] for d in datos[:12]]
        tipo = v.get("tipo")
        if tipo == "anillo":
            ax.pie(valores, labels=etiquetas, colors=colores, wedgeprops={"width": 0.4}, autopct="%1.0f%%", textprops={"fontsize": 9})
        elif tipo == "lineas":
            ax.plot(etiquetas, valores, color=colores[0], marker="o", lw=2.2)
            ax.fill_between(range(len(valores)), valores, alpha=0.12, color=colores[0])
        elif tipo == "barras":
            ax.barh(etiquetas[::-1], valores[::-1], color=colores[1 % len(colores)])
        else:
            ax.bar(etiquetas, valores, color=colores[2 % len(colores)])
        if tipo != "anillo":
            ax.tick_params(labelsize=8)
            for s in ("top", "right"):
                ax.spines[s].set_visible(False)
            if tipo in ("lineas", "columnas", "tabla") and len(etiquetas) > 6:
                plt.setp(ax.get_xticklabels(), rotation=35, ha="right")
        ax.set_title(v.get("titulo") or "", fontsize=12, weight="bold", loc="left", color="#111827")
    fig.savefig(ruta, facecolor=fig.get_facecolor())
    plt.close(fig)
    return True


def _excel_powerbi(modelo, ruta):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    estilo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    h = modelo["hechos"]
    tablas = [(d["nombre"], d["columnas"], d["filas"]) for d in modelo["dims"]]
    tablas.append((h["nombre"], h["columnas"], [[f.get(c) for c in h["columnas"]] for f in h["filas"]]))
    tablas.append(("Calendario", ["Fecha", "Año", "Mes", "MesNum", "Trimestre", "DiaSemana"], modelo["calendario"]))
    for nombre, cols, filas in tablas:
        ws = wb.create_sheet(nombre[:31])
        ws.append(cols)
        for f in filas:
            ws.append(f)
        for j, c in enumerate(cols, 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = max(12, min(30, len(str(c)) + 4))
            if any(isinstance(f[j - 1], dt.date) for f in filas[:5]):
                for celda in ws.iter_cols(min_col=j, max_col=j, min_row=2):
                    for x in celda:
                        x.number_format = "yyyy-mm-dd"
        ref = f"A1:{openpyxl.utils.get_column_letter(len(cols))}{len(filas) + 1}"
        tabla = Table(displayName=_slug(nombre, "Tabla")[:30], ref=ref)
        tabla.tableStyleInfo = estilo
        ws.add_table(tabla)
    wb.save(ruta)


def generar_powerbi(pedido, pedir_json, carpeta, contexto=""):
    ctx = f"Contexto de la conversación:\n{contexto}\n" if contexto else ""
    spec = pedir_json(PROMPT_POWERBI.format(pedido=pedido, contexto=ctx))
    modelo = _modelo_powerbi(spec)
    if not modelo["dims"] or not modelo["hechos"]["filas"]:
        raise ValueError("El modelo no devolvió tablas válidas.")
    titulo = str(spec.get("titulo") or "Dashboard Power BI")[:80]
    base = _slug(spec.get("nombre_archivo") or titulo, "powerbi")
    suf = secrets.token_hex(3)
    tmp = os.path.join(carpeta, f"_pbi_{suf}")
    os.makedirs(tmp, exist_ok=True)
    medidas = [m for m in (spec.get("medidas") or []) if m.get("nombre") and m.get("dax")]
    h = modelo["hechos"]

    _excel_powerbi(modelo, os.path.join(tmp, "datos.xlsx"))
    with open(os.path.join(tmp, "medidas_DAX.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"// Medidas DAX para «{titulo}»\n// En Power BI: Inicio → Nueva medida → pega cada línea completa.\n\n")
        for m in medidas:
            if m.get("descripcion"):
                fh.write(f"// {m['descripcion']}\n")
            fh.write(f"{m['nombre']} = {m['dax']}\n\n")
    colores = [c for c in (spec.get("colores") or []) if re.match(r"^#[0-9a-fA-F]{6}$", str(c))] or ["#4F46E5", "#06B6D4", "#F59E0B", "#10B981"]
    with open(os.path.join(tmp, "tema.json"), "w", encoding="utf-8") as fh:
        json.dump({"name": titulo, "dataColors": colores, "background": "#FFFFFF", "foreground": "#111827",
                   "tableAccent": colores[0]}, fh, ensure_ascii=False, indent=2)
    relaciones = "\n".join(f"   - {h['nombre']}[{col}]  →  {dim}[{next(d['clave'] for d in modelo['dims'] if d['nombre'] == dim)}]  (muchos a uno)"
                           for dim, col in h["claves"].items())
    paginas = ""
    for p in spec.get("paginas") or []:
        paginas += f"\n   Página «{p.get('nombre', 'Página')}»:\n"
        for v in p.get("visuales") or []:
            eje = f"  ·  eje: {v['eje']}" if v.get("eje") else ""
            paginas += f"     - {v.get('tipo', 'visual')}: {v.get('titulo', '')}  ·  valor: [{v.get('medida', '')}]{eje}\n"
    guia = f"""GUÍA PASO A PASO · {titulo}
{spec.get('descripcion', '')}

1. Abre Power BI Desktop → Obtener datos → Libro de Excel → elige datos.xlsx.
   Marca todas las tablas: {', '.join(d['nombre'] for d in modelo['dims'])}, {h['nombre']} y Calendario → Cargar.
2. Vista de modelo → crea estas relaciones (arrastra una columna sobre la otra):
   - {h['nombre']}[{h['col_fecha']}]  →  Calendario[Fecha]  (muchos a uno)
{relaciones}
3. Selecciona la tabla Calendario → Herramientas de tabla → Marcar como tabla de fechas → columna Fecha.
   En Calendario, ordena la columna Mes por MesNum (Herramientas de columna → Ordenar por columna).
4. Selecciona la tabla {h['nombre']} → Inicio → Nueva medida → pega cada medida de medidas_DAX.txt.
5. Vista → Temas → Examinar temas → elige tema.json para aplicar los colores.
6. Crea los visuales:{paginas}
7. Guarda como .pbix. vista_previa.png muestra cómo quedará.
"""
    with open(os.path.join(tmp, "GUIA.txt"), "w", encoding="utf-8") as fh:
        fh.write(guia)
    png = None
    if plt is not None and _png_dashboard(spec, modelo, os.path.join(tmp, "vista_previa.png")):
        png = f"{base}_dashboard_{suf}.png"
        import shutil
        shutil.copy(os.path.join(tmp, "vista_previa.png"), os.path.join(carpeta, png))
    nombre_zip = f"{base}_powerbi_{suf}.zip"
    with zipfile.ZipFile(os.path.join(carpeta, nombre_zip), "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(tmp)):
            z.write(os.path.join(tmp, f), f)
            os.remove(os.path.join(tmp, f))
    os.rmdir(tmp)
    return {"titulo": titulo, "descripcion": spec.get("descripcion") or "", "zip": nombre_zip, "png": png,
            "medidas": medidas, "tablas": [d["nombre"] for d in modelo["dims"]] + [h["nombre"], "Calendario"],
            "filas": len(h["filas"]), "guia": guia}


def markdown_powerbi(res, url_archivo, url_imagen):
    partes = [f"### 📊 {res['titulo']}"]
    if res["descripcion"]:
        partes.append(res["descripcion"])
    if res["png"]:
        partes.append(f"![Vista previa del dashboard]({url_imagen(res['png'])})")
    partes.append(f"**Modelo:** {', '.join(res['tablas'])} · {res['filas']} filas de datos de ejemplo.")
    if res["medidas"]:
        partes.append("**Medidas DAX** (Inicio → Nueva medida):\n\n```dax\n"
                      + "\n".join(f"{m['nombre']} = {m['dax']}" for m in res["medidas"]) + "\n```")
    partes.append(f"[⬇️ Descargar kit de Power BI (.zip)]({url_archivo(res['zip'])})")
    partes.append("*El kit trae `datos.xlsx` (tablas listas para importar), `medidas_DAX.txt`, `tema.json` con los colores, "
                  "`GUIA.txt` paso a paso y la vista previa. Power BI no permite crear el .pbix desde fuera de Power BI Desktop: "
                  "con la guía lo montas en unos 10 minutos.*")
    return "\n\n".join(partes)


# ================================================================ PLAN DE ESTUDIOS
PROMPT_PLAN = """Eres un pedagogo experto en aprendizaje efectivo (repetición espaciada, práctica activa, recuperación).
Crea un plan de estudios para lo que pide el usuario: «{pedido}».
{contexto}
Si el usuario no dice el tema, dedúcelo de la conversación. Si no dice duración ni tiempo, usa 4 semanas y unas 5 horas por semana.
"hora_estudio" es la hora a la que estudiará (formato 24 h HH:MM): usa la que diga el usuario («a las 7 de la tarde» = 19:00, «por la mañana» = 08:00); si no dice nada, 19:00.
Responde SOLO JSON válido:
{{"nombre_archivo": "plan_calculo_integral", "titulo": "Plan de estudio · Cálculo integral", "tema": "Cálculo integral",
 "nivel": "principiante", "objetivo": "Qué sabrá hacer al terminar", "semanas_total": 4, "horas_por_semana": 5, "hora_estudio": "19:00",
 "semanas": [{{"numero": 1, "enfoque": "Bases y antiderivadas", "meta": "Resolver integrales inmediatas",
   "dias": [{{"dia": "Lunes", "tarea": "Ver teoría de antiderivadas y hacer 10 ejercicios", "minutos": 60, "tipo": "teoría"}}],
   "recursos": ["Khan Academy: Integrales indefinidas"]}}],
 "tecnicas": ["Pomodoro 25/5", "Autoexamen al final de cada sesión"],
 "consejos": ["Consejo práctico corto"]}}
REGLAS:
- Entre 4 y 6 días por semana; "tipo" es teoría, práctica, repaso, proyecto o evaluación. Las tareas son concretas (qué ver, cuántos ejercicios, qué producir).
- Incluye repasos espaciados de semanas anteriores y una evaluación al final de cada semana.
- Los recursos son reales y gratuitos cuando sea posible (canales, cursos, libros, documentación oficial).
- Ajusta la dificultad al nivel que se deduzca del usuario.
"""

COLORES_TIPO = {"teoría": "DBEAFE", "teoria": "DBEAFE", "práctica": "DCFCE7", "practica": "DCFCE7", "repaso": "FEF3C7",
                "proyecto": "EDE9FE", "evaluación": "FEE2E2", "evaluacion": "FEE2E2"}


def generar_plan_estudios(pedido, pedir_json, carpeta, contexto=""):
    ctx = f"Conversación reciente (el tema que está estudiando puede estar aquí):\n{contexto}\n" if contexto else ""
    plan = pedir_json(PROMPT_PLAN.format(pedido=pedido, contexto=ctx))
    semanas = [s for s in (plan.get("semanas") or []) if isinstance(s, dict)][:16]
    if not semanas:
        raise ValueError("El modelo no devolvió semanas.")
    titulo = str(plan.get("titulo") or "Plan de estudio")[:80]
    hoy = dt.date.today()
    inicio = hoy + dt.timedelta(days=(7 - hoy.weekday()) % 7 or 7)  # próximo lunes
    idx_dia = {_sin_tildes(d.lower()): i for i, d in enumerate(DIAS)}

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Plan"
    ws.append([titulo])
    ws["A1"].font = Font(bold=True, size=14, color="111827")
    ws.append([f"Objetivo: {plan.get('objetivo', '')}"])
    ws.append(["Avance:", None, None, None, None, None, None])
    ws.append([])
    cab = ["Semana", "Fecha", "Día", "Tarea", "Tipo", "Minutos", "Hecho"]
    ws.append(cab)
    fila_cab = ws.max_row
    for c in ws[fila_cab]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="4F46E5")
    total_min = 0
    sesiones = []
    for s in semanas:
        num = int(_num(s.get("numero"), semanas.index(s) + 1))
        for d in (s.get("dias") or [])[:7]:
            i = idx_dia.get(_sin_tildes(str(d.get("dia") or "").lower()), 0)
            fecha = inicio + dt.timedelta(weeks=num - 1, days=i)
            minutos = int(_num(d.get("minutos"), 45))
            total_min += minutos
            tipo = str(d.get("tipo") or "")
            ws.append([num, fecha, DIAS[i], d.get("tarea", ""), tipo, minutos, ""])
            sesiones.append({"f": fecha.isoformat(), "m": minutos, "t": str(d.get("tarea") or "")[:110]})
            r = ws.max_row
            ws.cell(r, 2).number_format = "dd/mm/yyyy"
            ws.cell(r, 4).alignment = Alignment(wrap_text=True, vertical="top")
            color = COLORES_TIPO.get(tipo.lower())
            if color:
                ws.cell(r, 5).fill = PatternFill("solid", fgColor=color)
    ultima = ws.max_row
    dv = DataValidation(type="list", formula1='"✓"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"G{fila_cab + 1}:G{ultima}")
    ws["B3"] = f'=IFERROR(COUNTIF(G{fila_cab + 1}:G{ultima},"✓")/COUNTA(D{fila_cab + 1}:D{ultima}),0)'
    ws["B3"].number_format = "0%"
    ws["A3"].font = ws["B3"].font = Font(bold=True)
    for col, ancho in zip("ABCDEFG", (8, 12, 11, 60, 12, 9, 8)):
        ws.column_dimensions[col].width = ancho
    ws.freeze_panes = ws.cell(fila_cab + 1, 1)

    ws2 = wb.create_sheet("Semanas")
    ws2.append(["Semana", "Enfoque", "Meta", "Recursos"])
    for c in ws2[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="4F46E5")
    for s in semanas:
        ws2.append([s.get("numero"), s.get("enfoque", ""), s.get("meta", ""), "\n".join(s.get("recursos") or [])])
        for c in ws2[ws2.max_row]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for col, ancho in zip("ABCD", (8, 32, 40, 50)):
        ws2.column_dimensions[col].width = ancho
    ws3 = wb.create_sheet("Técnicas")
    ws3.append(["Técnicas de estudio"])
    for t in plan.get("tecnicas") or []:
        ws3.append([t])
    ws3.append([])
    ws3.append(["Consejos"])
    for t in plan.get("consejos") or []:
        ws3.append([t])
    ws3["A1"].font = Font(bold=True)
    ws3.column_dimensions["A"].width = 90

    nombre = _nombre_unico(plan.get("nombre_archivo") or titulo, "xlsx")
    wb.save(os.path.join(carpeta, nombre))
    hora = str(plan.get("hora_estudio") or "19:00")
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", hora):
        hora = "19:00"
    sesiones.sort(key=lambda x: x["f"])
    return {"plan": plan, "semanas": semanas, "titulo": titulo, "archivo": nombre, "inicio": inicio,
            "horas": total_min / 60, "hora": hora.zfill(5), "sesiones": sesiones}


def markdown_plan(res, url_archivo):
    p = res["plan"]
    partes = [f"### 📚 {res['titulo']}",
              f"**Objetivo:** {p.get('objetivo', '')}  \n**Nivel:** {p.get('nivel', '—')} · **Duración:** {len(res['semanas'])} semanas · "
              f"**Total:** {res['horas']:.0f} h · **Empieza:** lunes {res['inicio'].strftime('%d/%m/%Y')}"]
    filas = "\n".join(f"| {s.get('numero', '')} | {s.get('enfoque', '')} | {s.get('meta', '')} |" for s in res["semanas"])
    partes.append(f"| Semana | Enfoque | Meta |\n|---|---|---|\n{filas}")
    primera = res["semanas"][0]
    if primera.get("dias"):
        dias = "\n".join(f"- **{d.get('dia', '')}** ({int(_num(d.get('minutos'), 45))} min · {d.get('tipo', '')}): {d.get('tarea', '')}"
                         for d in primera["dias"])
        partes.append(f"**Semana 1, día a día:**\n{dias}")
    if p.get("tecnicas"):
        partes.append("**Cómo estudiar:** " + " · ".join(p["tecnicas"][:5]))
    partes.append(f"[⬇️ Descargar plan en Excel (con fechas y casillas de avance)]({url_archivo(res['archivo'])})")
    if res.get("sesiones"):
        # Marcador que la app convierte en recordatorios de cada sesión (no se muestra como texto)
        datos = {"id": os.path.splitext(res["archivo"])[0], "titulo": str(p.get("tema") or res["titulo"])[:60],
                 "hora": res["hora"], "sesiones": res["sesiones"]}
        codigo = base64.urlsafe_b64encode(json.dumps(datos, ensure_ascii=False).encode("utf-8")).decode("ascii")
        partes.append(f"[[RECORDATORIOS:{codigo}]]")
    return "\n\n".join(partes)


# ================================================================ REUNIONES (Meet, Teams, Zoom, Outlook, .ics)
PROMPT_REUNION = """Eres asistente de agenda. Organiza la reunión que pide el usuario: «{pedido}».
{contexto}
Ahora mismo, para el usuario, es {ahora_txt} (zona horaria {tz}).
Responde SOLO JSON válido con este formato:
{{"titulo": "Revisión del proyecto", "fecha": "AAAA-MM-DD", "hora": "HH:MM", "duracion_min": 30,
 "plataforma": "meet", "invitados": ["ana@empresa.com"], "nombres_invitados": ["Ana"], "lugar": "",
 "agenda": ["punto 1", "punto 2"], "aviso_min": 10,
 "mensaje": "Invitación corta y cordial (2 a 4 frases) en el idioma del usuario, sin fecha ni enlaces."}}
REGLAS:
- Interpreta fechas relativas (hoy, mañana, el jueves, la próxima semana, en 2 horas) respecto a la fecha y hora actuales. Nunca pongas una fecha u hora que ya pasó.
- Si no dice hora, usa 10:00 (mañana por la tarde = 16:00; por la noche = 19:00). Si no dice día, el siguiente día laborable.
- Si no dice duración: 30 minutos (60 para talleres, clases o entrevistas).
- plataforma: "meet" si menciona Google Meet, Meet, Gmail o Google; "teams" si menciona Teams, Outlook o Microsoft; "zoom" si menciona Zoom;
  "presencial" si es en un lugar físico (pon el sitio en "lugar"); si no lo dice, "sin_definir".
- invitados: solo correos que aparezcan escritos. Los nombres sin correo van en "nombres_invitados".
- agenda: de 2 a 5 puntos útiles según el tema de la reunión.
- aviso_min: minutos de antelación del recordatorio (10 si no lo dice).
"""

_PLATAFORMAS = {"meet": "Google Meet", "teams": "Microsoft Teams", "zoom": "Zoom", "presencial": "Presencial",
                "sin_definir": "Videollamada (elige la plataforma)"}
_DIAS_LARGOS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_RE_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _zona(tz):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz or "UTC")
    except Exception:
        return dt.timezone.utc


def _ics_txt(v):
    return str(v or "").replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\r", "").replace("\n", r"\n")


def _ics_plegar(linea):
    # RFC 5545: líneas de máximo 75 octetos, la continuación empieza con un espacio
    datos, partes = linea.encode("utf-8"), []
    while len(datos) > 75:
        corte = 75 if not partes else 74
        while corte > 0 and (datos[corte] & 0xC0) == 0x80:
            corte -= 1
        partes.append(datos[:corte].decode("utf-8"))
        datos = datos[corte:]
    partes.append(datos.decode("utf-8"))
    return "\r\n ".join(partes)


def generar_reunion(pedido, pedir, carpeta, contexto="", tz="UTC"):
    zona = _zona(tz)
    tz_nombre = getattr(zona, "key", "UTC")
    ahora_l = dt.datetime.now(zona).replace(second=0, microsecond=0)
    ahora_txt = f"{_DIAS_LARGOS[ahora_l.weekday()]} {ahora_l.strftime('%Y-%m-%d %H:%M')}"
    data = pedir(PROMPT_REUNION.format(pedido=pedido, contexto=(f"Conversación reciente (puede tener nombres, correos o el tema de la reunión):\n{contexto}\n" if contexto else ""), ahora_txt=ahora_txt, tz=tz_nombre))
    if not isinstance(data, dict):
        raise ValueError("La IA no devolvió los datos de la reunión")

    titulo = re.sub(r"\s+", " ", str(data.get("titulo") or "Reunión")).strip()[:90] or "Reunión"
    try:
        fecha = dt.date.fromisoformat(str(data.get("fecha") or "")[:10])
    except ValueError:
        fecha = ahora_l.date() + dt.timedelta(days=1)
    m = re.match(r"\s*(\d{1,2})[:.h](\d{2})", str(data.get("hora") or ""))
    hh, mm = (min(int(m.group(1)), 23), min(int(m.group(2)), 59)) if m else (10, 0)
    inicio = dt.datetime(fecha.year, fecha.month, fecha.day, hh, mm, tzinfo=zona)
    if inicio < ahora_l - dt.timedelta(minutes=5):
        # La IA dejó una hora pasada: se mueve al siguiente día a esa misma hora
        inicio = dt.datetime.combine(ahora_l.date(), dt.time(hh, mm), tzinfo=zona)
        if inicio < ahora_l:
            inicio += dt.timedelta(days=1)
    duracion = int(min(max(_num(data.get("duracion_min"), 30), 5), 600))
    fin = inicio + dt.timedelta(minutes=duracion)

    plataforma = str(data.get("plataforma") or "sin_definir").lower().strip()
    if plataforma not in _PLATAFORMAS:
        plataforma = "sin_definir"
    correos = []
    for c in list(_RE_CORREO.findall(pedido or "")) + [str(x) for x in (data.get("invitados") or [])]:
        c = c.strip().strip(".,;").lower()
        if _RE_CORREO.fullmatch(c) and c not in correos:
            correos.append(c)
    nombres = [re.sub(r"\s+", " ", str(n)).strip()[:40] for n in (data.get("nombres_invitados") or []) if str(n).strip()][:12]
    agenda = [re.sub(r"\s+", " ", str(x)).strip()[:140] for x in (data.get("agenda") or []) if str(x).strip()][:6]
    lugar = re.sub(r"\s+", " ", str(data.get("lugar") or "")).strip()[:120]
    if plataforma in ("meet", "teams", "zoom") and not lugar:
        lugar = _PLATAFORMAS[plataforma]
    aviso = int(min(max(_num(data.get("aviso_min"), 10), 0), 1440))
    mensaje = str(data.get("mensaje") or "").strip()[:700]

    descripcion = mensaje
    if agenda:
        descripcion += ("\n\n" if descripcion else "") + "Agenda:\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(agenda, 1))
    descripcion += "\n\nCreada con JLG IA"

    uid = secrets.token_hex(6)
    archivo = f"reunion_{_slug(titulo, 'reunion')}_{uid}.ics"
    utc = dt.timezone.utc
    f_utc = lambda d: d.astimezone(utc).strftime("%Y%m%dT%H%M%SZ")
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JLG IA//Reuniones//ES", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
              "BEGIN:VEVENT", f"UID:{uid}@jlg-ia", f"DTSTAMP:{f_utc(dt.datetime.now(utc))}",
              f"DTSTART:{f_utc(inicio)}", f"DTEND:{f_utc(fin)}", f"SUMMARY:{_ics_txt(titulo)}",
              f"DESCRIPTION:{_ics_txt(descripcion)}"]
    if lugar:
        lineas.append(f"LOCATION:{_ics_txt(lugar)}")
    lineas += [f"ATTENDEE;ROLE=REQ-PARTICIPANT;RSVP=TRUE:mailto:{c}" for c in correos]
    if aviso:
        lineas += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_txt(titulo)}", f"TRIGGER:-PT{aviso}M", "END:VALARM"]
    lineas += ["END:VEVENT", "END:VCALENDAR"]
    with open(os.path.join(carpeta, archivo), "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(_ics_plegar(l) for l in lineas) + "\r\n")

    return {"titulo": titulo, "inicio": inicio, "fin": fin, "duracion": duracion, "tz": tz_nombre, "plataforma": plataforma,
            "correos": correos, "nombres": nombres, "agenda": agenda, "lugar": lugar, "aviso": aviso, "mensaje": mensaje,
            "descripcion": descripcion, "archivo": archivo, "id": f"reu_{uid}"}


def enlaces_reunion(r):
    from urllib.parse import quote, urlencode
    q = lambda d: urlencode({k: v for k, v in d.items() if v}, quote_via=quote)
    utc = dt.timezone.utc
    g = lambda d: d.astimezone(utc).strftime("%Y%m%dT%H%M%SZ")
    iso_local = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S")
    para = ",".join(r["correos"])
    return {
        "google": "https://calendar.google.com/calendar/render?" + q({
            "action": "TEMPLATE", "text": r["titulo"], "dates": f"{g(r['inicio'])}/{g(r['fin'])}",
            "details": r["descripcion"], "location": r["lugar"], "ctz": r["tz"], "add": para}),
        "teams": "https://teams.microsoft.com/l/meeting/new?" + q({
            "subject": r["titulo"], "startTime": r["inicio"].isoformat(), "endTime": r["fin"].isoformat(),
            "content": r["descripcion"], "attendees": para}),
        "outlook": "https://outlook.office.com/calendar/deeplink/compose?" + q({
            "path": "/calendar/action/compose", "rru": "addevent", "subject": r["titulo"],
            "startdt": r["inicio"].isoformat(), "enddt": r["fin"].isoformat(), "body": r["descripcion"],
            "location": r["lugar"], "to": para, "online": "true" if r["plataforma"] == "teams" else ""}),
        "outlook_live": "https://outlook.live.com/calendar/0/deeplink/compose?" + q({
            "path": "/calendar/action/compose", "rru": "addevent", "subject": r["titulo"],
            "startdt": iso_local(r["inicio"]), "enddt": iso_local(r["fin"]), "body": r["descripcion"],
            "location": r["lugar"], "to": para}),
        "meet_ya": "https://meet.google.com/new",
        "zoom": "https://zoom.us/meeting/schedule",
    }


def markdown_reunion(r, url_archivo):
    e = enlaces_reunion(r)
    ini, fin = r["inicio"], r["fin"]
    cuando = (f"{_DIAS_LARGOS[ini.weekday()]} {ini.strftime('%d/%m/%Y')} · {ini.strftime('%H:%M')}–{fin.strftime('%H:%M')}"
              f" ({r['duracion']} min · {r['tz']})")
    quienes = ", ".join(r["correos"] + [n for n in r["nombres"] if n.lower() not in " ".join(r["correos"])])
    partes = [f"### 📅 {r['titulo']}",
              f"**Cuándo:** {cuando}  \n**Dónde:** {_PLATAFORMAS[r['plataforma']]}"
              + (f" · {r['lugar']}" if r["plataforma"] == "presencial" and r["lugar"] else "")
              + (f"  \n**Invitados:** {quienes}" if quienes else "")]
    if r["agenda"]:
        partes.append("**Agenda:**\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(r["agenda"], 1)))

    opciones = {
        "meet": f"- [🟢 **Crear en Google Calendar con Meet**]({e['google']}) — se abre el evento ya rellenado; al guardarlo Google añade el enlace de Meet y envía las invitaciones",
        "teams": f"- [🟣 **Crear reunión de Microsoft Teams**]({e['teams']}) — abre Teams con título, hora, invitados y agenda; pulsa «Enviar» y se crea el enlace",
        "outlook": f"- [🔵 Outlook (cuenta de trabajo)]({e['outlook']}) · [Outlook.com (personal)]({e['outlook_live']})",
        "zoom": f"- [🎥 Programar en Zoom]({e['zoom']}) — Zoom no deja rellenar datos por enlace: usa la invitación de abajo o importa el .ics",
    }
    orden = {"meet": ["meet", "teams", "outlook", "zoom"], "teams": ["teams", "outlook", "meet", "zoom"],
             "zoom": ["zoom", "meet", "teams", "outlook"]}.get(r["plataforma"], ["meet", "teams", "outlook", "zoom"])
    lista = [opciones[k] for k in orden]
    lista.append(f"- [⬇️ Archivo .ics para cualquier calendario (iPhone, Apple, Outlook, Google)]({url_archivo(r['archivo'])})")
    if r["plataforma"] == "meet":
        lista.append(f"- [⚡ Abrir una sala de Meet ahora mismo]({e['meet_ya']})")
    if r["correos"]:
        from urllib.parse import quote
        cuerpo = f"{r['mensaje']}\n\n📅 {cuando}\n📍 {_PLATAFORMAS[r['plataforma']]}\n\n" + (
            "Agenda:\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(r["agenda"], 1)) if r["agenda"] else "")
        mailto = f"mailto:{','.join(r['correos'])}?subject={quote(r['titulo'])}&body={quote(cuerpo.strip())}"
        lista.append(f"- [📧 Enviar la invitación por correo]({mailto})")
    partes.append("**Créala en un clic:**\n" + "\n".join(lista))

    invitacion = (r["mensaje"] + "\n\n" if r["mensaje"] else "") + f"📅 {cuando}\n📍 {_PLATAFORMAS[r['plataforma']]}"
    if r["agenda"]:
        invitacion += "\n📝 " + " · ".join(r["agenda"])
    partes.append("**Invitación para copiar** (WhatsApp, Slack, correo):\n\n" + "\n".join("> " + l if l else ">" for l in invitacion.split("\n")))

    if r["aviso"]:
        ts = int(r["inicio"].timestamp() * 1000)
        datos = {"id": r["id"], "tipo": "reunion", "titulo": r["titulo"][:60], "aviso_min": r["aviso"], "inicio": ts,
                 "avisos": [{"ts": ts - r["aviso"] * 60000,
                             "t": f"Tu reunión «{r['titulo'][:60]}» empieza en {r['aviso']} min ({_PLATAFORMAS[r['plataforma']]})"}]}
        codigo = base64.urlsafe_b64encode(json.dumps(datos, ensure_ascii=False).encode("utf-8")).decode("ascii")
        partes.append(f"[[RECORDATORIOS:{codigo}]]")
    return "\n\n".join(partes)


# ================================================================ IMÁGENES SIMILARES
def buscar_imagenes(consultas, maximo=12):
    from ddgs import DDGS
    vistas, res = set(), []
    for q in consultas[:3]:
        try:
            with DDGS(timeout=10) as d:
                filas = d.images(q, max_results=10, safesearch="moderate")
        except Exception as e:
            print(f"⚠️ Búsqueda de imágenes «{q}»: {str(e)[:100]}", flush=True)
            continue
        for f in filas or []:
            img, mini = f.get("image"), f.get("thumbnail") or f.get("image")
            if not img or img in vistas or not str(mini).startswith("https://"):
                continue
            vistas.add(img)
            res.append({"titulo": (f.get("title") or "").strip()[:80], "miniatura": mini, "imagen": img,
                        "pagina": f.get("url") or img, "fuente": f.get("source") or ""})
            if len(res) >= maximo:
                return res
    return res


def _esc(t):
    return (str(t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def markdown_similares(descripcion, consultas, imagenes):
    partes = [f"🔎 **Lo que veo:** {descripcion}" if descripcion else "🔎 **Imágenes similares**"]
    if not imagenes:
        partes.append("No encontré imágenes parecidas ahora mismo. Prueba con otra captura o describe qué buscas.")
        return "\n\n".join(partes)
    celdas = "".join(
        f'<a class="img-sim" href="{_esc(i["pagina"])}" target="_blank" rel="noopener noreferrer" title="{_esc(i["titulo"])}">'
        f'<img src="{_esc(i["miniatura"])}" alt="{_esc(i["titulo"])}" loading="lazy" referrerpolicy="no-referrer">'
        f'<span>{_esc(i["fuente"] or i["titulo"])}</span></a>' for i in imagenes)
    partes.append(f'<div class="img-grid">{celdas}</div>')
    partes.append("Búsquedas usadas: " + " · ".join(f"*{_esc(q)}*" for q in consultas))
    return "\n\n".join(partes)
