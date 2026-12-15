"""Modo compra: las trampas típicas del vendedor y el veredicto final.

Cuando vas a ver una máquina para un cliente, lo que importa es que nadie te la cuele:
  * que no la hayan calentado antes de que llegues (en caliente se esconden humos,
    arranques malos y ruidos);
  * que no le hayan borrado las averías justo antes;
  * que no tenga horas rebajadas ni centralitas de otra máquina;
  * que las averías que solo salen trabajando aparezcan durante la prueba.

Todo se saca de lo que ya se lee. Nada se envía a la máquina.
"""
from __future__ import annotations

import time

CALIENTE_C = 50        # refrigerante por encima de esto al conectar = ya estaba caliente
FRIO_MARGEN_C = 15     # hasta ambiente + 15 °C se considera arranque en frío
EN_MARCHA_RPM = 400
CARGA_MIN = 10         # minutos de trabajo para dar por buena la prueba con carga
TEMP_TRABAJO_C = 75
TARDE_S = 120          # una avería que aparece pasados 2 min ha salido trabajando


class Tracker:
    """Apunta cómo estaba la máquina al llegar y lo que pasa durante la prueba."""

    def __init__(self):
        self.t0: float | None = None
        self.arrival: dict[str, float] = {}
        self.last: dict[str, float] = {}
        self.started_at: float | None = None      # arranque visto por nosotros
        self.run_s = 0.0
        self._last_t: float | None = None
        self.max_coolant: float | None = None
        self.dtc_seen: dict[str, dict] = {}

    def feed(self, key: str, value: float, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if self.t0 is None:
            self.t0 = now
        if key in ("coolant_c", "rpm", "oil_temp_c", "ambient_c", "hyd_oil_temp_c"):
            # Lo que se ve en los primeros 20 s es «cómo estaba al llegar»
            if key not in self.arrival and now - self.t0 < 20:
                self.arrival[key] = value
            self.last[key] = value
        if key == "coolant_c":
            self.max_coolant = value if self.max_coolant is None else max(self.max_coolant, value)
        if key == "rpm":
            running = value >= EN_MARCHA_RPM
            if running and self._last_t is not None:
                self.run_s += min(now - self._last_t, 5)
            if running and self.started_at is None and self.arrival.get("rpm", 0) < EN_MARCHA_RPM:
                self.started_at = now
            self._last_t = now if running else None

    def see_dtcs(self, dtcs: list[dict], now: float | None = None) -> None:
        now = time.time() if now is None else now
        for d in dtcs:
            if not d.get("active"):
                continue
            k = f"{d.get('source')}|{d.get('code')}"
            if k not in self.dtc_seen:
                self.dtc_seen[k] = {"t": now, "code": d.get("code"), "name": d.get("name"),
                                    "coolant_c": self.last.get("coolant_c"), "rpm": self.last.get("rpm"),
                                    "late": self.t0 is not None and now - self.t0 > TARDE_S}

    def to_dict(self) -> dict:
        return {"t0": self.t0, "arrival": dict(self.arrival), "started_at": self.started_at,
                "run_min": round(self.run_s / 60, 1), "max_coolant": self.max_coolant,
                "late_dtcs": [v for v in self.dtc_seen.values() if v["late"]]}


def _c(estado, titulo, texto, grave=False):
    """titulo y texto pueden ser (español, inglés)."""
    ti = titulo if isinstance(titulo, tuple) else (titulo, titulo)
    te = texto if isinstance(texto, tuple) else (texto, texto)
    return {"estado": estado, "titulo": ti[0], "texto": te[0], "titulo_en": ti[1], "texto_en": te[1], "grave": grave}


def _n(v, d=0):
    return f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pl(n, uno, varios):
    return f"{n} {uno if n == 1 else varios}"


def checks(track: dict, dtcs: list[dict], usage: dict, tamper: dict, mods: dict, plate: dict) -> list[dict]:
    """Lista de comprobaciones antitrampa. estado: ok, alerta o sin_dato."""
    out = []
    arr = track.get("arrival") or {}
    cool, rpm, amb = arr.get("coolant_c"), arr.get("rpm"), arr.get("ambient_c")

    # 1. ¿Estaba caliente o en marcha al llegar?
    if rpm is not None and rpm >= EN_MARCHA_RPM:
        ct = f" con el refrigerante a {_n(cool)} °C" if cool is not None else ""
        ce = f" with coolant at {_n(cool)} °C" if cool is not None else ""
        out.append(_c("alerta", ("El motor ya estaba en marcha al conectar", "Engine was already running when connected"),
                      (f"Giraba a {_n(rpm)} rpm{ct}. No has podido ver el arranque en frío. "
                       "Pide que la dejen enfriar y vuelve a probar.",
                       f"Running at {_n(rpm)} rpm{ce}. The cold start could not be checked. "
                       "Ask for it to cool down and test again.")))
    elif cool is not None:
        frio = (amb + FRIO_MARGEN_C) if amb is not None else 40
        if cool >= CALIENTE_C:
            fa = (f" (fuera hace {_n(amb)} °C)", f" (outside {_n(amb)} °C)") if amb is not None else ("", "")
            out.append(_c("alerta", ("El motor estaba caliente al llegar", "Engine was warm on arrival"),
                          (f"Refrigerante a {_n(cool)} °C con el motor parado{fa[0]}. Alguien lo ha arrancado antes. "
                           "En caliente se esconden humos, arranques difíciles y ruidos.",
                           f"Coolant at {_n(cool)} °C with the engine stopped{fa[1]}. Someone ran it before. "
                           "A warm engine hides smoke, hard starting and noises.")))
        elif cool <= frio:
            out.append(_c("ok", ("Motor frío al llegar", "Engine cold on arrival"),
                          (f"Refrigerante a {_n(cool)} °C. Has visto el arranque en frío.",
                           f"Coolant at {_n(cool)} °C. The cold start was checked.")))
        else:
            out.append(_c("alerta", ("Motor templado al llegar", "Engine lukewarm on arrival"),
                          (f"Refrigerante a {_n(cool)} °C. Puede que lo arrancaran hace un rato.",
                           f"Coolant at {_n(cool)} °C. It may have been run a while ago.")))
    else:
        out.append(_c("sin_dato", ("Temperatura al llegar", "Temperature on arrival"),
                      ("La máquina no ha dado la temperatura del motor al conectar.",
                       "The machine did not report engine temperature when connected.")))

    # 2. Averías borradas
    cm = usage.get("cleared_min")
    if cm is not None:
        h = cm / 60
        if h < 10:
            out.append(_c("alerta", ("Le han borrado las averías hace poco", "Fault codes cleared recently"),
                          (f"Hace solo {_n(h, 1)} h de motor. Antes de vender es la trampa más típica. "
                           "Trabaja la máquina un buen rato: lo que se borró sin reparar vuelve a salir.",
                           f"Only {_n(h, 1)} engine hours ago. The most common trick before a sale. "
                           "Work the machine for a good while: faults cleared without repair come back."), grave=h < 2))
        else:
            out.append(_c("ok", ("Sin borrado reciente de averías", "No recent fault clearing"),
                          (f"El último fue hace {_n(h)} h de motor.", f"Last cleared {_n(h)} engine hours ago.")))
    else:
        out.append(_c("sin_dato", ("Borrado de averías", "Fault clearing"),
                      ("Esta centralita no guarda cuándo se borraron las averías. No se puede comprobar.",
                       "This ECU does not store when faults were cleared. Cannot be checked.")))
    perm = [d for d in dtcs if d.get("kind") == "permanent"]
    if perm:
        codes = ", ".join(str(d.get("code")) for d in perm[:4])
        out.append(_c("alerta", ("Averías borradas sin reparar", "Faults cleared without repair"),
                      (f"La centralita guarda {_pl(len(perm), 'avería permanente', 'averías permanentes')} "
                       f"que ya no salen como activas: {codes}.",
                       f"The ECU keeps {len(perm)} permanent fault(s) no longer shown as active: {codes}."), grave=True))

    # 3. Averías que salen trabajando
    late = track.get("late_dtcs") or []
    if late:
        def one(v, en=False):
            t = f"{v['code']} {v.get('name') or ''}".strip()
            if v.get("coolant_c") is not None:
                t += f" ({'engine at' if en else 'motor a'} {_n(v['coolant_c'])} °C)"
            return t
        out.append(_c("alerta", ("Averías que aparecen al trabajar", "Faults that appear under work"),
                      ("No estaban al conectar y han salido durante la prueba: " + "; ".join(one(v) for v in late[:4])
                       + ". En una parada no se habrían visto.",
                       "Not present when connected, they appeared during the test: "
                       + "; ".join(one(v, True) for v in late[:4]) + ". They would not show on a stopped machine."),
                      grave=True))
    elif (track.get("run_min") or 0) >= CARGA_MIN:
        out.append(_c("ok", ("Sin averías nuevas trabajando", "No new faults under work"),
                      (f"{_n(track['run_min'])} min en marcha sin que salga nada nuevo.",
                       f"{_n(track['run_min'])} min running with nothing new.")))

    # 4. Horas
    v = tamper.get("verdict")
    if v == "manipulado":
        out.append(_c("alerta", ("Horas rebajadas", "Hours rolled back"),
                      (tamper.get("label") or "El horómetro no cuadra.", "The hour meter does not add up."), grave=True))
    elif v == "sospechoso":
        out.append(_c("alerta", ("Horas dudosas", "Doubtful hours"),
                      (tamper.get("label") or "Hay datos que no cuadran con las horas.",
                       "Some data does not match the hours.")))
    elif v and v != "sin_datos":
        n = tamper.get("checks", 0)
        out.append(_c("ok", ("Horas coherentes", "Hours consistent"),
                      (f"{_pl(n, 'comprobación cruzada', 'comprobaciones cruzadas')} sin problemas.",
                       f"{n} cross-check(s) without problems.")))

    # 5. Centralitas, software y nº de serie
    f = mods.get("findings") or []
    serie = [x for x in f if "serie" in x.get("title", "").lower()]
    for x in f:
        out.append(_c("alerta", x["title"], x.get("detail", ""), grave=x in serie or x.get("level") == "alta"))
    if not serie:
        if (plate or {}).get("serial"):
            out.append(_c("ok", ("Nº de serie de la placa", "Plate serial number"),
                          ("No se contradice con lo que dicen las centralitas.", "Does not contradict what the ECUs report.")))
        else:
            out.append(_c("sin_dato", ("Nº de serie de la placa", "Plate serial number"),
                          ("Escribe el nº de la placa del bastidor para compararlo con las centralitas.",
                           "Enter the frame plate number to compare it with the ECUs.")))

    # 6. Testigo de avería en su vida
    if usage.get("mil_min"):
        hh = _n(usage["mil_min"] / 60, 1)
        out.append(_c("alerta", ("Ha trabajado con el testigo de avería encendido", "Has worked with the fault lamp on"),
                      (f"{hh} h con el testigo encendido.", f"{hh} h with the fault lamp on.")))
    return out


def pasos(track: dict) -> list[dict]:
    """La revisión guiada: en qué punto vas."""
    arr = track.get("arrival") or {}
    cool, rpm = arr.get("coolant_c"), arr.get("rpm")
    mx, run = track.get("max_coolant"), track.get("run_min") or 0
    ya_marcha = rpm is not None and rpm >= EN_MARCHA_RPM
    p = []
    if cool is None and rpm is None:
        p.append(("pendiente", "Conecta con la llave en contacto y el motor parado", "Esperando datos de la máquina."))
    elif ya_marcha:
        p.append(("fallo", "Conectar antes de arrancar", "El motor ya estaba en marcha."))
    else:
        p.append(("ok", "Conectar antes de arrancar",
                  f"Motor a {_n(cool)} °C al llegar." if cool is not None else "Conectado con el motor parado."))
    if ya_marcha:
        p.append(("fallo", "Arranque en frío", "No se ha podido ver."))
    elif track.get("started_at"):
        p.append(("ok", "Arranque en frío", "Visto. Fíjate en el humo y el ruido los primeros segundos."))
    else:
        p.append(("pendiente", "Arranque en frío", "Arranca ahora y mira el humo del escape."))
    p.append(("manual", "Revisión visual", "Hazla con la app mientras se calienta: fugas, bulones, cadenas, desgaste."))
    hot = mx is not None and mx >= TEMP_TRABAJO_C
    if run >= CARGA_MIN and (hot or mx is None):
        p.append(("ok", "Trabajar con carga", f"{_n(run)} min en marcha" + (f", motor a {_n(mx)} °C." if mx else ".")))
    else:
        falta = []
        if run < CARGA_MIN:
            falta.append(f"{_n(CARGA_MIN - run)} min más")
        if mx is not None and not hot:
            falta.append(f"llegar a {TEMP_TRABAJO_C} °C (ahora {_n(mx)} °C)")
        p.append(("pendiente", "Trabajar con carga",
                  "Pon la máquina a trabajar de verdad (triturar, cribar, mover la grúa). Falta: " + " y ".join(falta) + "."))
    p.append(("ok" if p[-1][0] == "ok" else "pendiente", "Lectura final en caliente",
              "Guarda la lectura ahora: las averías que salen trabajando ya están dentro." if p[-1][0] == "ok"
              else "Cuando acabe la prueba con carga, guarda la lectura."))
    return [{"estado": e, "titulo": t, "texto": x} for e, t, x in p]


def veredicto(buy: dict, cks: list[dict], dtcs: list[dict]) -> dict:
    """Ajusta el veredicto con las trampas y lo explica en pocas palabras."""
    graves = [c for c in cks if c["estado"] == "alerta" and c["grave"]]
    leves = [c for c in cks if c["estado"] == "alerta" and not c["grave"]]
    order = {"comprar": 0, "negociar": 1, "no_comprar": 2}
    v = buy.get("verdict", "comprar")
    if graves and order[v] < 1:
        v = "negociar"
    if len(graves) >= 2 or any("serie" in c["titulo"].lower() or "rebajadas" in c["titulo"] for c in graves):
        v = "no_comprar"
    if v == "comprar":
        motivos = [("Sin trampas graves ni averías serias", "No serious tricks or faults")] if leves else []
        motivos += [("Ojo: " + c["titulo"].lower(), "Note: " + c["titulo_en"].lower()) for c in leves][:2]
    else:
        motivos = [(c["titulo"], c["titulo_en"]) for c in graves + leves][:3]
    act = [d for d in dtcs if d.get("active") and d.get("severity", 0) >= 4]
    if act:
        names = ", ".join(str(d.get("name") or d.get("code")) for d in act[:2])
        motivos.append((_pl(len(act), "avería seria activa", "averías serias activas") + ": " + names,
                        f"{len(act)} serious active fault(s): " + names))
    if buy.get("hidden_hours"):
        motivos.append((f"{_n(buy['hidden_hours'])} horas ocultas", f"{_n(buy['hidden_hours'])} hidden hours"))
    if not motivos:
        motivos.append(("No se ha encontrado ninguna trampa ni avería seria", "No tricks and no serious faults found"))
    titulos = {"comprar": "COMPRAR, CON RESERVAS" if leves else "COMPRAR", "negociar": "NEGOCIAR", "no_comprar": "NO COMPRAR"}
    sin = [c for c in cks if c["estado"] == "sin_dato"]
    en = {"comprar": "BUY, WITH CAUTION" if leves else "BUY", "negociar": "NEGOTIATE", "no_comprar": "DO NOT BUY"}
    return {"verdict": v, "titulo": titulos[v], "titulo_en": en[v],
            "motivos": [m[0] for m in motivos[:4]], "motivos_en": [m[1] for m in motivos[:4]],
            "trampas": len(graves) + len(leves), "sin_comprobar": [c["titulo"] for c in sin]}
