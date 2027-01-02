"""Ver y cancelar por voz los avisos pendientes («recuérdame…», «avísame…» y los que pone una rutina). Sin IA."""
import re
import time
from datetime import datetime

import control_pc as pc

fuente = None  # lo pone el asistente de voz: tiene pendientes() -> [{texto, vence, de}] y quitar(avisos)
_QUE = r"(?:avisos?|recordatorios?|alarmas?|temporizador(?:es)?)"
_QUITAR = r"(?:cancela|cancelar|cancelame|quita|quitar|quitame|borra|borrar|elimina|eliminar|anula|anular|olvida|apaga|deten)"


def reconocer(t):
    """(«listar» | «cancelar» | «todos» | «rutina», de cuál) o None. Solo desde el asistente de voz."""
    if not fuente:
        return None
    if re.fullmatch(rf"(?:que|cuales|cuantos|cuantas|dime|lista|muestrame|tengo)\s+(?:(?:son|mis|los|las|que|algun|alguna)\s+)*{_QUE}(?:\s+(?:tengo|hay|tienes|pendientes?|puestos?|puestas?|activos?|activas?))*", t):
        return "listar", ""
    if re.fullmatch(rf"{_QUITAR}\s+(?:todos|todas)(?:\s+(?:mis|los|las))?\s+{_QUE}|{_QUITAR}\s+(?:mis|los|las)\s+(?:avisos|recordatorios|alarmas|temporizadores)", t):
        return "todos", ""
    m = re.fullmatch(rf"{_QUITAR}\s+(?:(?:el|la|mi|ese|esa|este|esta|un)\s+)?{_QUE}(?:\s+(?:(?:de|del|para|que|sobre|a|la|las|el)\s+)*(.+))?", t)
    if m:
        return "cancelar", m.group(1) or ""
    m = re.fullmatch(r"(?:cancela|cancelar|termina|terminar|deten|ya termine(?: con)?)\s+(?:el\s+|la\s+)?(?:rutina\s+(?:de\s+|del\s+)?)?(.+)", t)
    if m and m.group(1) in pc.rutinas._leer():
        return "rutina", m.group(1)
    return None


def acciones(t):
    r = reconocer(t)
    return [{"accion": f"aviso_{r[0]}", "cual": r[1]}] if r else []


def _cuando(vence):
    faltan, d, hoy = max(0, vence - time.time()), datetime.fromtimestamp(vence), datetime.now()
    if faltan < 90:
        return "en un minuto"
    if faltan < 3600:
        return f"en {round(faltan / 60)} minutos"
    hora = f"{'la' if d.hour % 12 == 1 else 'las'} {d.hour % 12 or 12}{f':{d.minute:02d}' if d.minute else ''} de la " + (
        "mañana" if d.hour < 12 else "tarde" if d.hour < 19 else "noche")
    dias = (d.date() - hoy.date()).days
    return f"{'' if dias == 0 else 'mañana ' if dias == 1 else f'el {d.day}/{d.month} '}a {hora}"


def _nombre(a):
    return f"**{a.get('de') or a['texto']}**, {_cuando(a['vence'])}"


def _lista(avisos):
    return "; ".join(f"{i}, {_nombre(a)}" for i, a in enumerate(avisos[:6], 1)) + (f"; y {len(avisos) - 6} más" if len(avisos) > 6 else "")


def _pendientes():
    return sorted(fuente.pendientes(), key=lambda a: a["vence"]) if fuente else []


def _buscar(cual, avisos):
    """Los que se llaman así. Basta con que estén todas las palabras importantes de lo que dijo."""
    palabras = [p for p in cual.split() if p not in pc._VACIAS and p not in ("que", "a", "al", "con")]
    return [a for a in avisos if palabras and all(
        p in pc._norm(f"{a['texto']} {a.get('de') or ''} {_cuando(a['vence'])}").split() for p in palabras)]


def _quitar(avisos):
    fuente.quitar(avisos)
    return f"🔕 Cancelé el aviso de {_nombre(avisos[0])}." if len(avisos) == 1 else f"🔕 Cancelé {len(avisos)} avisos."


def _preguntar(uid, avisos):
    pc._dialogos[uid] = {"falta": "aviso", "avisos": avisos[:6], "vence": time.time() + 60}
    return f"🔔 Tienes {len(avisos)}: {_lista(avisos)}. ¿Cuál cancelo?"


def listar(uid, a):
    avisos = _pendientes()
    return (f"🔔 Tienes uno: {_nombre(avisos[0])}." if len(avisos) == 1 else f"🔔 Tienes {len(avisos)}: {_lista(avisos)}.") if avisos else "🔔 No tienes ningún aviso pendiente."


def cancelar(uid, a):
    avisos = _pendientes()
    if not avisos:
        return "🔔 No tienes ningún aviso pendiente."
    if not a["cual"]:
        return _quitar(avisos) if len(avisos) == 1 else _preguntar(uid, avisos)
    hallados = _buscar(a["cual"], avisos)
    if len(hallados) == 1:
        return _quitar(hallados)
    return _preguntar(uid, hallados) if hallados else f"🔔 No encontré un aviso de {a['cual']}. {listar(uid, a)[2:]}"


def de_rutina(uid, a):
    suyos = [x for x in _pendientes() if x.get("de") == a["cual"]]
    return _quitar(suyos) if suyos else f"🔔 No hay ningún aviso pendiente de **{a['cual']}**."


def preparar_todos(uid, a):
    avisos = _pendientes()
    if len(avisos) < 2:
        return _quitar(avisos) if avisos else "🔔 No tienes ningún aviso pendiente."
    return f"cancelar tus {len(avisos)} avisos", lambda: _quitar(avisos)


def responder(d, t):
    """Contesta a «¿Cuál cancelo?» con el número, el nombre o «todos»."""
    if re.fullmatch(r"(?:cancela\s+)?(?:todos|todas|los \w+|ambos)", t) and t.split()[-1] not in pc._NUMEROS or t in ("los dos", "las dos"):
        return [{"accion": "aviso_elegido", "avisos": d["avisos"]}]
    limpio = re.sub(rf"^(?:{_QUITAR}\s+)?(?:(?:el|la)\s+)?(?:{_QUE}\s+)?(?:(?:numero|de|del|el|la)\s+)*", "", t)
    n = pc._NUMEROS.get(limpio)
    hallados = [d["avisos"][n - 1]] if n and n <= len(d["avisos"]) else _buscar(limpio, d["avisos"])
    return [{"accion": "aviso_elegido", "avisos": hallados if len(hallados) == 1 else []}]


def elegido(uid, a):
    return _quitar(a["avisos"]) if a["avisos"] else "🔔 No supe cuál, así que no cancelé ninguno. Di «cancela el aviso de» y su nombre."
