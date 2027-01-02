"""Rutinas del asistente: una lista de órdenes que se dicta una vez y se hace al decir su nombre.

La IA solo traduce lo dictado a pasos de una lista cerrada, y la persona los aprueba al guardarla. Usarla no
gasta consultas. Cerrar programas y apagar siguen pidiendo un «sí» cada vez, igual que fuera de una rutina.
"""
import json
import os
import re
import time

import control_pc as pc

ARCHIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rutinas_asistente.json")
MAX_RUTINAS, MAX_PASOS = 30, 8
avisar = None  # función del asistente de voz que programa un recordatorio: recibe {"segundos", "texto"}

PROMPT = """Alguien dicta por voz una rutina para SU PC con Windows: pasos que se harán juntos cada vez que diga su nombre.
Puede haber palabras mal oídas: corrige nombres de programas si es evidente.
Pasos posibles (usa solo estos, en el orden en que los dice):
- {"accion":"abrir_programa","nombre":"..."}  programa, juego o app
- {"accion":"abrir_archivo","nombre":"..."}  un archivo suyo
- {"accion":"abrir_carpeta","nombre":"descargas"}
- {"accion":"web","sitio":"youtube","busqueda":"...","reproducir":true}  abrir una página, o música y vídeos (youtube si no dice otro sitio). busqueda vacía si solo la abre
- {"accion":"volumen","nivel":30}  y  {"accion":"brillo","nivel":50}  de 0 a 100
- {"accion":"ventana","nombre":"...","como":"minimizar|maximizar|izquierda|derecha|escritorio"}  escritorio = minimizar todo
- {"accion":"cerrar","nombre":"..."}  cerrar un programa; «todo» = todas las ventanas
- {"accion":"avisar","minutos":50,"texto":"..."}  avisar o recordar algo al cabo de un tiempo. texto: solo si dice qué recordar («que tome agua» → «tomar agua»); vacío si solo pide que le avises
- {"accion":"bloquear"}  y  {"accion":"apagar","que":"apagar|reiniciar|suspender","minutos":30}
- {"accion":"imposible","que":"mandar mensajes"}  (que: en infinitivo) cualquier otra cosa: mensajes, correos, borrar o mover archivos, pagos, no molestar, ajustes…
No añadas pasos que no haya dicho.
%s
Dictado: %s

Responde JSON: {"es_rutina":true/false,"nombre":"...","pasos":[...]}
es_rutina es false si no está creando una rutina para su PC. nombre: cómo la llama, sin artículo («modo estudio»); vacío si no lo dice."""

_CREAR = re.compile(r"(?:(?:quiero|vamos a|puedes|podrias)\s+)?(?:crea|crear|creame|haz|hacer|hazme|arma|armar|guarda|guardar|graba|grabar|configura|configurar|nueva|cambia|cambiar)"
                    r"\s+(?:(?:una|un|la|el|mi|otra)\s+)?(?:nuev[oa]\s+)?(rutina|modo)\b\s*(.*)")
_CUANDO = re.compile(r"cuando\s+(?:yo\s+)?(?:te\s+)?diga\s+(?:que\s+)?(.+)")
_USAR = r"(?:(?:quiero|pon|ponme|ponte en|activa|activar|inicia|iniciar|empieza|empezar|comienza|haz|hazme|ejecuta|lanza|abre|entra en|vamos con)\s+)?(?:(?:el|la|mi)\s+)?(?:rutina\s+(?:de\s+|del\s+)?)?"


def _leer():
    try:
        with open(ARCHIVO, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar(d):
    with open(ARCHIVO + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(ARCHIVO + ".tmp", ARCHIVO)


def _clave(nombre):
    return re.sub(r"^(?:el|la|mi|una?|rutina)\s+(?:de\s+)?", "", pc._norm(nombre)).strip()


def _cual(t, prefijo):
    """La rutina guardada a la que se refiere «prefijo + nombre». Exacta, para no lanzarla en mitad de una charla."""
    for clave in _leer():
        if re.fullmatch(prefijo + re.escape(clave), t):
            return clave
    return None


# ---------------------------------------------------------------- entender
def reconocer(t):
    """Qué pide sobre rutinas un texto ya normalizado: (qué, dato), o None si no va de esto. No usa la IA."""
    clave = _cual(t, _USAR)
    if clave:
        return "usar", clave
    if re.fullmatch(r"(?:que|cuales|dime|lista|muestrame)\s+(?:(?:son|mis|las|que)\s+)*rutinas(?:\s+(?:tengo|hay|tienes|guardadas))*", t):
        return "listar", None
    clave = _cual(t, r"(?:que hace|que tiene|explicame|dime que hace)\s+" + _USAR)
    if clave:
        return "explicar", clave
    clave = _cual(t, r"(?:borra|borrar|elimina|eliminar|quita|olvida)\s+(?:(?:el|la|mi)\s+)?(?:rutina\s+(?:de\s+|del\s+)?)?")
    if clave:
        return "borrar", clave
    m = _CREAR.fullmatch(t)
    if m:
        resto = re.sub(r"^(?:(?:que se llame|llamada|llamado|de nombre|para|de|del)\s+)+", "", m.group(2)).strip()
        nombre = (f"modo {resto}" if m.group(1) == "modo" else resto) if resto else ""
        # Corto y sin verbos: solo ha dicho el nombre. Si no, ya viene con los pasos
        if len(nombre.split()) <= 4 and not re.search(r"\b(que|y|abr\w+|cierr\w+|pon\w*|avis\w+|sub\w+|baj\w+)\b", resto):
            return "crear", nombre
        return "dictado", None
    m = _CUANDO.fullmatch(t)
    if m:
        return ("crear", m.group(1)) if re.fullmatch(r"modo( \w+){1,3}", m.group(1)) and " y " not in m.group(1) else ("dictado", None)
    return None


def _preguntar(texto, falta, nombre=""):
    return [{"accion": "rutina_pregunta", "texto": texto, "falta": falta, "nombre": nombre}]


def acciones(t, original, pedir_json):
    """Las acciones para lo reconocido, o [] si no va de rutinas."""
    r = reconocer(t)
    if not r:
        return []
    que, dato = r
    if que in ("usar", "listar", "explicar", "borrar"):
        return [{"accion": f"rutina_{que}", "clave": dato}]
    if que == "crear":
        if not dato:
            return _preguntar("📋 ¿Cómo quieres llamar a la rutina?", "nombre_rutina")
        return _pedir_pasos(dato)
    return traducir(original, "", pedir_json) if pedir_json else []


def _pedir_pasos(nombre):
    return _preguntar(f"📋 Vale, **{nombre}**. Dime todo seguido qué hago, por ejemplo: abre Word, pon música tranquila y "
                      "avísame en 50 minutos. ¿Qué pongo?", "pasos_rutina", nombre)


def responder(d, texto, pedir_json):
    """Contestan a una de las dos preguntas de arriba."""
    if d["falta"] == "nombre_rutina":
        nombre = re.sub(r"^(?:(?:se llama|llamala|llamalo|ponle|que se llame|sera)\s+)+", "", pc._norm(texto))
        return _pedir_pasos(nombre) if _clave(nombre) and len(nombre.split()) <= 5 else _preguntar(
            "📋 Dime un nombre corto, como modo estudio. ¿Cuál le pongo?", "nombre_rutina")
    return traducir(texto, d["nombre"], pedir_json)


def traducir(dictado, nombre, pedir_json):
    datos = pedir_json(PROMPT % (f"La rutina se llama «{nombre}» y el dictado son solo sus pasos: es_rutina es true.\n" if nombre else "", dictado[:1500])) if pedir_json else None
    if not isinstance(datos, dict):
        return _preguntar(f"⚠️ {pc.explicar_fallo()} Cuando quieras, repíteme los pasos. ¿Qué hago?", "pasos_rutina", nombre) if nombre else [{"accion": "sin_respuesta"}]
    if not nombre and datos.get("es_rutina") is not True:
        return []
    nombre = nombre or " ".join(pc._norm(datos.get("nombre")).split()[:5])
    validos, fuera = [], []
    for p in (datos.get("pasos") if isinstance(datos.get("pasos"), list) else []):
        limpio, motivo = _validar(p)
        if limpio:
            validos.append(limpio)
        elif motivo and motivo not in fuera:
            fuera.append(motivo)
    if not validos:
        aviso = f" {' '.join(fuera)}" if fuera else ""
        return _preguntar(f"📋 No saqué ningún paso que pueda hacer.{aviso} Puedo abrir y cerrar programas, poner música, cambiar volumen o "
                          "brillo y avisarte. ¿Qué pongo?", "pasos_rutina", nombre) if nombre else []
    if len(validos) > MAX_PASOS:
        fuera.append(f"Solo caben {MAX_PASOS} pasos.")
    if not _clave(nombre):
        return _preguntar("📋 Me falta el nombre. Dime otra vez la rutina empezando por él. ¿Cómo la llamo?", "nombre_rutina")
    return [{"accion": "rutina_guardar", "nombre": nombre, "pasos": validos[:MAX_PASOS], "fuera": fuera}]


def _validar(p):
    """(paso limpio, None) o (None, por qué no). Solo pasan los campos y valores de la lista."""
    if not isinstance(p, dict):
        return None, None
    que, nombre = p.get("accion"), str(p.get("nombre") or "").strip()[:80]
    if que == "abrir_programa":
        hallado = pc.buscar_programa(nombre) if nombre else None
        if hallado:
            return {"accion": que, "nombre": hallado[1]}, None
        sitio = pc._OTROS_NOMBRES.get(pc._norm(nombre), pc._norm(nombre))
        if sitio in pc.SITIOS:  # Netflix, Gmail…: si no hay programa, su página
            return {"accion": "web", "sitio": sitio, "busqueda": "", "reproducir": False}, None
        return None, f"No encontré el programa {nombre or 'que dices'}."
    if que in ("abrir_archivo", "abrir_carpeta", "cerrar"):
        return ({"accion": que, "nombre": nombre}, None) if nombre else (None, None)
    if que == "web":
        sitio, busqueda = str(p.get("sitio") or "")[:40], str(p.get("busqueda") or "").strip()[:200]
        return ({"accion": que, "sitio": sitio, "busqueda": busqueda, "reproducir": bool(p.get("reproducir"))}, None) if sitio or busqueda else (None, None)
    if que in ("volumen", "brillo"):
        n = pc._entero(p.get("nivel"), 0, 100)
        return ({"accion": que, "nivel": n}, None) if n is not None else (None, f"Para el {que} necesito un número.")
    if que == "ventana" and p.get("como") in ("minimizar", "maximizar", "izquierda", "derecha", "escritorio"):
        return {"accion": que, "nombre": nombre, "como": p["como"]}, None
    if que == "avisar":
        n = pc._entero(p.get("minutos"), 1, 1440)
        return ({"accion": que, "minutos": n, "texto": str(p.get("texto") or "").strip()[:150]}, None) if n else (None, "No entendí en cuántos minutos avisarte.")
    if que == "bloquear":
        return {"accion": que}, None
    if que == "apagar":
        return {"accion": que, "que": p.get("que") if p.get("que") in ("reiniciar", "suspender") else "apagar", "minutos": pc._entero(p.get("minutos"), 0, 720) or 0}, None
    return None, f"No puedo {str(p.get('que') or 'hacer uno de los pasos')[:60]} en una rutina."


def _decir(p):
    que, n = p["accion"], p.get("nombre")
    if que == "web":
        sitio = (p["sitio"] or "google").capitalize().replace("Youtube", "YouTube")
        return f"abrir {sitio}" if not p["busqueda"] else f"{'poner' if p['reproducir'] else 'buscar'} «{p['busqueda']}» en {sitio}"
    if que == "ventana":
        return "minimizar todo" if p["como"] == "escritorio" else f"{p['como']} {n}" if p["como"].endswith("ar") else f"poner {n} a la {p['como']}"
    if que == "avisar":
        return f"avisarte a los {p['minutos']} minutos" if p["minutos"] != 1 else "avisarte al minuto"
    if que == "apagar":
        return f"{p['que']} la laptop" + (f" en {p['minutos']} minutos" if p["minutos"] else "")
    return {"abrir_programa": f"abrir {n}", "abrir_archivo": f"abrir el archivo {n}", "abrir_carpeta": f"abrir la carpeta {n}",
            "cerrar": f"cerrar {n}", "bloquear": "bloquear la laptop"}.get(que) or f"{que} al {p['nivel']} %"


def _lista(pasos):
    textos = [_decir(p) for p in pasos]
    return ", ".join(textos[:-1]) + " y " + textos[-1] if len(textos) > 1 else textos[0]


# ---------------------------------------------------------------- hacer
def preguntar(uid, a):
    pc._dialogos[uid] = {"falta": a["falta"], "nombre": a["nombre"], "vence": time.time() + 90}
    return a["texto"]


def preparar_guardar(uid, a):
    clave, d = _clave(a["nombre"]), _leer()
    if len(clave) < 4 or pc.es_si(clave) or pc.es_no(clave) or pc._orden_simple(clave) or pc._quiere_ver(clave):
        return f"⚠️ «{clave}» se confunde con otras órdenes. Créala con otro nombre, como modo {clave}."
    if clave not in d and len(d) >= MAX_RUTINAS:
        return f"⚠️ Ya tienes {MAX_RUTINAS} rutinas. Borra alguna antes."

    def hacer():
        todas = _leer()
        todas[clave] = a["pasos"]
        _guardar(todas)
        return f"📋 Guardada. Cuando quieras, di «Oye JLG, {clave}»."
    verbo = "cambiar" if clave in d else "guardar"
    nota = f" ({' '.join(a['fuera'])})" if a["fuera"] else ""
    return f"{verbo} la rutina **{clave}**: {_lista(a['pasos'])}{nota}", hacer


def preparar_borrar(uid, a):
    def hacer():
        todas = _leer()
        todas.pop(a["clave"], None)
        _guardar(todas)
        return f"🗑️ Borré la rutina **{a['clave']}**."
    return f"borrar la rutina **{a['clave']}**", hacer


def listar(uid, a):
    d = _leer()
    if not d:
        return "📋 Todavía no tienes rutinas. Di, por ejemplo: crea la rutina modo estudio."
    return f"📋 Tienes {len(d)}: " + ", ".join(f"**{k}**" for k in d) + "."


def explicar(uid, a):
    pasos = _leer().get(a["clave"])
    return f"📋 **{a['clave'].capitalize()}**: {_lista(pasos)}." if pasos else "⚠️ Esa rutina ya no está."


def usar(uid, a):
    """(respuesta, tareas que esperan el «sí»). Lo que solo abre o ajusta se hace ya."""
    pasos = []
    for p in _leer().get(a["clave"]) or []:  # el archivo se puede editar a mano: se vuelve a comprobar
        if isinstance(p, dict) and p.get("accion") == "abrir_programa":
            pasos.append({"accion": "abrir_programa", "nombre": str(p.get("nombre") or "")[:80]})
        elif _validar(p)[0]:
            pasos.append(_validar(p)[0])
    if not pasos:
        return "⚠️ Esa rutina está vacía. Vuelve a crearla.", []
    fallos, tareas, aviso = [], [], ""
    # Lo que hay que cerrar se elige antes de abrir nada: «cierra todo» no incluye lo que abre la propia rutina
    for p in pasos:
        if p["accion"] in ("cerrar", "apagar"):
            r = pc.CONFIRMABLES[p["accion"]](uid, p)
            if isinstance(r, tuple):  # si ya estaba cerrado, no hay nada que decir
                tareas.append(r)
    for p in pasos:
        if p["accion"] in ("cerrar", "apagar"):
            continue
        try:
            if p["accion"] == "avisar":
                if not avisar:
                    fallos.append("⚠️ Los avisos solo los pongo desde el asistente de voz.")
                    continue
                avisar({"segundos": p["minutos"] * 60, "texto": p["texto"] or f"ya pasó el tiempo de {a['clave']}",
                        "de": a["clave"]})
                aviso = f" Te aviso en {p['minutos']} minuto{'' if p['minutos'] == 1 else 's'}."
                continue
            if p["accion"] == "ventana" and p["nombre"]:
                pc._buscar_ventana(p["nombre"], 8)  # puede que la acabe de abrir esta misma rutina
            r = pc.ACCIONES[p["accion"]](uid, p)
            if r.startswith(("⚠️", "🔎 No", "🔎 Hay")):
                fallos.append(r.split("\n")[0])
        except Exception as e:
            print(f"⚠️ Rutina, {p['accion']}: {str(e)[:150]}", flush=True)
            fallos.append(f"⚠️ No pude {_decir(p)}.")
    return "\n\n".join([f"▶️ Listo, **{a['clave']}**.{aviso}"] + fallos), tareas
