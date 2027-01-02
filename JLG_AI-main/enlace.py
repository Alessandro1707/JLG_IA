"""La parte de la web que une el celular con la laptop. La web solo pasa recados: no decide ni ejecuta nada.

La laptop pregunta cada pocos segundos si hay algo para ella, así que no abre ningún puerto. Qué se puede hacer
desde lejos lo decide la propia laptop (movil.py). Las órdenes viven en memoria y caducan en un minuto: una que no
se recogió a tiempo no se hace horas después.
"""
import hashlib
import secrets
import threading
import time

from flask import jsonify, request, session

from database import EnvioMovil, Equipo, db

LETRAS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sin las que se confunden al copiarlas
CODIGO_S, ORDEN_S, CONECTADO_S = 600, 60, 45
MAX_ENVIOS = 30

_candado = threading.RLock()
_codigos = {}   # huella del código -> (uid, vence)
_intentos = {}  # dirección -> momentos de códigos fallados
_visto = {}     # uid -> última vez que preguntó su laptop
_ordenes = {}   # uid -> [orden]
_claves = {}    # huella de la clave -> uid


def _huella(t):
    return hashlib.sha256(t.encode()).hexdigest()


def _limpiar(uid):
    ahora = time.time()
    for o in _ordenes.get(uid, []):
        if o["estado"] in ("espera", "tomada") and ahora - o["creado"] > ORDEN_S:
            o.update(estado="vencida", respuesta="Tu laptop no contestó a tiempo.")
    _ordenes[uid] = [o for o in _ordenes.get(uid, []) if ahora - o["creado"] < 600]


def equipo_de(uid):
    return db.session.get(Equipo, uid)


def conectado(uid):
    return time.time() - _visto.get(uid, 0) < CONECTADO_S


def pedir(uid, texto):
    """(id, None) o (None, por qué no)."""
    texto = " ".join(str(texto or "").split())[:300]
    if not texto:
        return None, "Escribe qué quieres que haga."
    if not equipo_de(uid):
        return None, "Todavía no conectaste tu laptop. Hazlo en el menú, en «Mi laptop»."
    if not conectado(uid):
        return None, "Tu laptop no está conectada ahora. Tiene que estar encendida, con internet y con JLG abierto."
    with _candado:
        _limpiar(uid)
        if len([o for o in _ordenes[uid] if time.time() - o["creado"] < 300]) >= 15:
            return None, "Son muchas órdenes seguidas. Espera un par de minutos."
        orden = {"id": secrets.token_urlsafe(9), "texto": texto, "creado": time.time(), "estado": "espera", "respuesta": ""}
        _ordenes[uid].append(orden)
    return orden["id"], None


def estado(uid, oid):
    with _candado:
        _limpiar(uid)
        return next((dict(o) for o in _ordenes[uid] if o["id"] == oid), None)


def esperar(uid, oid, segundos=35):
    """Lo que contestó la laptop. Para el chat, que ya tiene un hilo ocupado en responder."""
    fin = time.time() + segundos
    while time.time() < fin:
        o = estado(uid, oid)
        if not o or o["estado"] not in ("espera", "tomada"):
            return o["respuesta"] if o else "Se perdió la orden. Repítela."
        time.sleep(0.5)
    with _candado:  # que no se haga cuando ya se dijo que no
        for o in _ordenes.get(uid, []):
            if o["id"] == oid and o["estado"] == "espera":
                o["estado"] = "vencida"
                return "Tu laptop no contestó a tiempo, así que la orden quedó anulada."
    return "Tu laptop recibió la orden, pero todavía no dijo si terminó."


def olvidar(uid):
    """Al desconectar la laptop o borrar la cuenta."""
    Equipo.query.filter_by(usuario_id=uid).delete()
    db.session.commit()
    with _candado:
        for d in (_visto, _ordenes):
            d.pop(uid, None)
        for h in [h for h, u in _claves.items() if u == uid]:
            del _claves[h]
        for h in [h for h, (u, _) in _codigos.items() if u == uid]:
            del _codigos[h]


def montar(app, login_requerido):
    def datos():
        d = request.get_json(silent=True) if (request.content_length or 0) <= 20_000 else None
        return d if isinstance(d, dict) else {}

    def laptop():
        """La cuenta a la que pertenece la clave que manda la laptop, o None."""
        clave = (request.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        if not 30 <= len(clave) <= 100:
            return None
        h = _huella(clave)
        if h not in _claves:
            e = Equipo.query.filter_by(clave_hash=h).first()
            if not e:
                return None
            _claves[h] = e.usuario_id
        return _claves[h]

    # ---- desde la web, con la sesión iniciada
    @app.get("/api/equipo")
    @login_requerido
    def ver_equipo():
        uid = session["uid"]
        envios = EnvioMovil.query.filter_by(usuario_id=uid).order_by(EnvioMovil.id.desc()).limit(MAX_ENVIOS).all()
        return jsonify({"vinculado": bool(equipo_de(uid)), "conectado": conectado(uid),
                        "envios": [{"id": e.id, "texto": e.texto, "creado": e.creado} for e in envios]})

    @app.post("/api/equipo/codigo")
    @login_requerido
    def crear_codigo():
        codigo, uid = "".join(secrets.choice(LETRAS) for _ in range(8)), session["uid"]
        with _candado:
            for h in [h for h, (u, v) in _codigos.items() if u == uid or v < time.time()]:
                del _codigos[h]
            _codigos[_huella(codigo)] = (uid, time.time() + CODIGO_S)
        return jsonify({"codigo": f"{codigo[:4]}-{codigo[4:]}", "minutos": CODIGO_S // 60})

    @app.delete("/api/equipo")
    @login_requerido
    def quitar_equipo():
        olvidar(session["uid"])
        return jsonify({"ok": True})

    @app.post("/api/equipo/orden")
    @login_requerido
    def mandar_orden():
        if not request.is_json:
            return jsonify({"error": "Formato no válido."}), 400
        oid, error = pedir(session["uid"], datos().get("texto"))
        return (jsonify({"error": error}), 409) if error else jsonify({"id": oid})

    @app.get("/api/equipo/orden/<oid>")
    @login_requerido
    def ver_orden(oid):
        o = estado(session["uid"], oid)
        return jsonify({"estado": o["estado"], "respuesta": o["respuesta"]}) if o else (jsonify({"error": "No existe."}), 404)

    @app.delete("/api/equipo/envios/<int:eid>")
    @login_requerido
    def borrar_envio(eid):
        EnvioMovil.query.filter_by(id=eid, usuario_id=session["uid"]).delete()
        db.session.commit()
        return jsonify({"ok": True})

    # ---- desde la laptop, con su clave
    @app.post("/equipo/vincular")
    def vincular():
        ip, t = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip(), time.time()
        codigo = "".join(c for c in str(datos().get("codigo") or "").upper() if c in LETRAS)
        with _candado:
            for k in [k for k, v in _intentos.items() if v[-1] < t - 600]:
                del _intentos[k]
            recientes = [x for v in _intentos.values() for x in v if x > t - 600]
            if len([x for x in _intentos.get(ip, []) if x > t - 600]) >= 8 or len(recientes) >= 200:
                return jsonify({"error": "Demasiados intentos. Espera diez minutos."}), 429
            uid, vence = _codigos.pop(_huella(codigo), (None, 0))
            if not uid or vence < t:
                _intentos.setdefault(ip, []).append(t)
                return jsonify({"error": "Ese código no es válido o ya caducó. Pide otro en la web."}), 400
        olvidar(uid)  # una laptop por cuenta: la nueva sustituye a la anterior
        clave = secrets.token_urlsafe(32)
        db.session.add(Equipo(usuario_id=uid, clave_hash=_huella(clave), creado=int(t)))
        db.session.commit()
        _visto[uid] = t
        return jsonify({"clave": clave})

    @app.post("/equipo/consultar")
    def consultar():
        uid = laptop()
        if not uid:
            return jsonify({"error": "Sin vincular."}), 401
        _visto[uid] = time.time()
        with _candado:
            _limpiar(uid)
            o = next((o for o in _ordenes[uid] if o["estado"] == "espera"), None)
            if o:
                o["estado"] = "tomada"  # se entrega una sola vez
        return jsonify({"orden": {"id": o["id"], "texto": o["texto"]} if o else None})

    @app.post("/equipo/responder")
    def responder():
        uid, d = laptop(), datos()
        if not uid:
            return jsonify({"error": "Sin vincular."}), 401
        with _candado:
            for o in _ordenes.get(uid, []):
                if o["id"] == d.get("id") and o["estado"] in ("tomada", "vencida"):
                    o.update(estado="hecha", respuesta=str(d.get("respuesta") or "Hecho.")[:1000])
        return jsonify({"ok": True})

    @app.post("/equipo/enviar")
    def enviar():
        uid, texto = laptop(), str(datos().get("texto") or "").replace("\x00", "").strip()[:4000]
        if not uid:
            return jsonify({"error": "Sin vincular."}), 401
        if not texto:
            return jsonify({"error": "Nada que enviar."}), 400
        db.session.add(EnvioMovil(usuario_id=uid, texto=texto, creado=int(time.time())))
        db.session.commit()
        sobran = [i for (i,) in db.session.query(EnvioMovil.id).filter_by(usuario_id=uid).order_by(EnvioMovil.id.desc()).offset(MAX_ENVIOS)]
        if sobran:
            EnvioMovil.query.filter(EnvioMovil.id.in_(sobran)).delete(synchronize_session=False)
            db.session.commit()
        return jsonify({"ok": True})

    @app.post("/equipo/desvincular")
    def desvincular():
        uid = laptop()
        if uid:
            olvidar(uid)
        return jsonify({"ok": True})
