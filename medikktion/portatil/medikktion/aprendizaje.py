"""Aprendizaje guiado de datos propios del fabricante.

Cada fabricante manda por el cable datos que no publica (régimen del rotor, marcha
del rotor, temperaturas de reductoras, posiciones...). Sin su "diccionario" son
números sin significado. Aquí se aprenden comparándolos con la realidad:

* VALOR: el mecánico apunta lo que marca la pantalla de la cabina (o un reloj,
  un termómetro...) en 2-5 momentos distintos. Se busca qué bytes, con qué
  escala y desplazamiento, dan exactamente esos números.
* ENCENDIDO/APAGADO: el mecánico avisa cuándo algo está encendido y cuándo
  apagado (rotor, inversión, vibración...). Se busca qué bit o byte cambia
  siempre a la vez.

Lo aprendido se guarda para ESA máquina (número de serie) y en las siguientes
lecturas sale en vivo con su nombre. Nunca se envía nada a la máquina: solo se
escucha lo que ya circula.
"""
from __future__ import annotations

import bisect
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from .j1939 import J1939Id

SENALES_DIR = Path(__file__).parent / "kb" / "senales"

NICE_SCALES = [1.0, 0.5, 0.25, 0.2, 0.125, 0.1, 0.05, 0.04, 0.03125, 0.025, 0.02, 0.01, 0.005, 0.4, 2.0, 4.0,
               5.0, 10.0, 1 / 128, 1 / 256, 0.0078125 * 10]
NICE_OFFSETS = [0.0, -40.0, -50.0, -125.0, -273.0, -273.15, -32.0, -100.0]


def is_proprietary(pgn: int) -> bool:
    return pgn >= 0xFF00 or pgn == 0xEF00 or pgn == 0x1EF00 or 0x1FF00 <= pgn <= 0x1FFFF


# ------------------------------------------------------------------ campos
def decode(sig: dict, data: bytes) -> float | None:
    b = sig["byte"]
    if "bit" in sig:
        return float((data[b] >> sig["bit"]) & 1) if len(data) > b else None
    n = sig.get("len", 1)
    if len(data) < b + n:
        return None
    raw = int.from_bytes(data[b:b + n], sig.get("orden", "little"))
    if raw >= (0xFE << (8 * (n - 1))):
        return None                     # J1939: error / no disponible
    return raw * sig.get("escala", 1.0) + sig.get("offset", 0.0)


def _fields(maxlen: int, bits: bool):
    for b in range(maxlen):
        yield {"byte": b, "len": 1, "orden": "little"}
        if b + 1 < maxlen:
            yield {"byte": b, "len": 2, "orden": "little"}
            yield {"byte": b, "len": 2, "orden": "big"}
        if bits:
            for k in range(8):
                yield {"byte": b, "bit": k}


def _groups(frames) -> dict[tuple, tuple[list, list]]:
    """{(pgn, sa): (tiempos, datos)} solo de mensajes propios del fabricante.

    ``frames``: (hora, pgn, dirección, datos) o (hora, identificador CAN 29 bits, datos)."""
    g: dict[tuple, tuple[list, list]] = {}
    for fr in frames:
        if len(fr) == 3:
            jid = J1939Id.parse(fr[1])
            t, pgn, sa, data = fr[0], jid.pgn, jid.source, fr[2]
        else:
            t, pgn, sa, data = fr
        if not is_proprietary(pgn):
            continue
        ts, ds = g.setdefault((pgn, sa), ([], []))
        ts.append(t)
        ds.append(bytes(data))
    return g


def _window(ts, ds, t0, t1):
    i, j = bisect.bisect_left(ts, t0), bisect.bisect_right(ts, t1)
    return ds[i:j]


def _is_counter(vals: list[float]) -> bool:
    steps = [vals[i + 1] - vals[i] for i in range(len(vals) - 1)]
    return bool(steps) and sum(1 for s in steps if s in (1, -255, -65535)) > 0.7 * len(steps)


def _snap(x: float, options: list[float], tol: float) -> float | None:
    best = min(options, key=lambda o: abs(o - x))
    return best if abs(best - x) <= tol else None


# ------------------------------------------------------------- VALOR
def learn_value(frames, marks: list[dict], top: int = 5, before: float = 3.0) -> list[dict]:
    """``marks``: [{"t": hora, "value": lo que marcaba el cuadro}] (2 o más, mejor con valores distintos)."""
    marks = [m for m in marks if m.get("t") is not None and m.get("value") is not None]
    if len(marks) < 2:
        return []
    values = [float(m["value"]) for m in marks]
    span = max(max(values) - min(values), max(abs(v) for v in values) * 0.05, 1e-6)
    distinct = len({round(v, 3) for v in values}) >= 2
    out = []
    for (pgn, sa), (ts, ds) in _groups(frames).items():
        if len(ts) < 10:
            continue
        maxlen = max(len(d) for d in ds)
        for f in _fields(maxlen, bits=False):
            raws, jit, ok = [], 0.0, True
            for m in marks:
                w = [decode(f, d) for d in _window(ts, ds, m["t"] - before, m["t"] + 0.3)]
                w = [x for x in w if x is not None]
                if not w:
                    ok = False
                    break
                raws.append(statistics.median(w))
                jit += (max(w) - min(w))
            if not ok:
                continue
            allv = [x for x in (decode(f, d) for d in ds[:: max(1, len(ds) // 400)]) if x is not None]
            if len(allv) < 5 or _is_counter(allv) or max(allv) == min(allv):
                continue
            fits = []
            if distinct:
                if len({round(r, 6) for r in raws}) < 2:
                    continue
                # mínimos cuadrados valor = a·bruto + b, y se "redondea" a escalas típicas de los fabricantes
                n = len(raws)
                mx, my = sum(raws) / n, sum(values) / n
                sxx = sum((r - mx) ** 2 for r in raws)
                a = sum((r - mx) * (v - my) for r, v in zip(raws, values)) / sxx
                if a <= 0:
                    continue
                sa_ = _snap(a, NICE_SCALES, a * 0.03)
                if sa_ is None:
                    continue
                b0 = my - sa_ * mx
                sb = _snap(b0, NICE_OFFSETS, max(1.0, abs(sa_) * 2))
                fits.append((sa_, sb if sb is not None else round(b0, 1), sb is None))
            else:
                for sc in NICE_SCALES:
                    for off in NICE_OFFSETS:
                        fits.append((sc, off, False))
            for sc, off, free_off in fits:
                pred = [r * sc + off for r in raws]
                err = sum(abs(p - v) for p, v in zip(pred, values)) / len(values) / span
                if err > 0.08:
                    continue
                score = 1 - err * 10 - (0.4 if free_off else 0) - (0.25 if f["orden"] == "big" else 0) \
                    - (0.15 if f["len"] == 2 and f["byte"] % 2 else 0) - min(jit * sc / len(marks) / span, 0.5)
                lo, hi = min(allv) * sc + off, max(allv) * sc + off
                out.append({"pgn": pgn, "sa": sa, **f, "escala": sc, "offset": off,
                            "error_pct": round(err * 100, 2), "rango": [round(lo, 2), round(hi, 2)],
                            "lecturas": [round(p, 2) for p in pred], "score": round(score, 3)})
    return _best(out, top)


# --------------------------------------------------- ENCENDIDO / APAGADO
def learn_state(frames, windows: list[dict], top: int = 5, settle: float = 1.0) -> list[dict]:
    """``windows``: [{"t0", "t1", "on": bool}] — tramos en que el mecánico dijo encendido / apagado."""
    wins = [w for w in windows if w.get("t1") and w["t1"] - w["t0"] > settle + 0.5]
    if not any(w["on"] for w in wins) or all(w["on"] for w in wins):
        return []
    out = []
    for (pgn, sa), (ts, ds) in _groups(frames).items():
        if len(ts) < 10:
            continue
        maxlen = max(len(d) for d in ds)
        for f in _fields(maxlen, bits=True):
            meds = {True: [], False: []}
            spread, ok = 0.0, True
            for w in wins:
                vals = [x for x in (decode(f, d) for d in _window(ts, ds, w["t0"] + settle, w["t1"])) if x is not None]
                if len(vals) < 2:
                    ok = False
                    break
                meds[w["on"]].append(statistics.median(vals))
                spread = max(spread, statistics.pstdev(vals))
            if not ok:
                continue
            on, off = meds[True], meds[False]
            if min(on) > max(off):
                gap, higher = min(on) - max(off), True
            elif max(on) < min(off):
                gap, higher = min(off) - max(on), False
            else:
                continue                                    # no separa encendido de apagado
            whole = max(on + off) - min(on + off) or 1.0
            score = min(gap / (spread + 0.05 * whole + 1e-9), 40) / 40 + (0.3 if "bit" in f else 0) \
                - (0.25 if f.get("orden") == "big" else 0)
            out.append({"pgn": pgn, "sa": sa, **f, "umbral": (max(off) + min(on)) / 2 if higher else (max(on) + min(off)) / 2,
                        "on_si_mayor": higher, "ventanas": len(wins), "score": round(score, 3),
                        "valor_on": round(statistics.median(on), 3), "valor_off": round(statistics.median(off), 3)})
    return _best(out, top)


def _best(cands: list[dict], top: int) -> list[dict]:
    cands.sort(key=lambda c: -c["score"])
    seen, best = set(), []
    for c in cands:
        k = (c["pgn"], c["sa"], c["byte"], c.get("bit"), c.get("len"), c.get("orden"))
        if k in seen:
            continue
        seen.add(k)
        best.append(c)
    return best[:top]


def state_value(sig: dict, data: bytes) -> float | None:
    v = decode({k: sig[k] for k in ("byte", "bit", "len", "orden") if k in sig}, data)
    if v is None:
        return None
    return 1.0 if (v > sig["umbral"]) == sig.get("on_si_mayor", True) else 0.0


# ------------------------------------------------------------ perfiles
def load_profiles(folder: Path = SENALES_DIR) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")) if folder.exists() else []:
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
            p["_file"] = f.name
            out.append(p)
        except Exception:  # noqa: BLE001
            continue
    return out


def save_signal(info: dict, key: str, sig: dict, folder: Path = SENALES_DIR) -> Path:
    """Añade una señal aprendida al perfil de esta máquina (marca + modelo + nº de serie)."""
    folder.mkdir(parents=True, exist_ok=True)
    serial = (info.get("serial") or "").strip()
    name = "auto_{}_{}_{}".format(info.get("brand_key") or "generico", (info.get("model") or "x").replace(" ", ""),
                                  serial or "sin-serie")
    path = folder / f"{''.join(c for c in name if c.isalnum() or c in '_-')}.json"
    prof = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "marca": info.get("brand_key") or "", "modelos": [info.get("model")] if info.get("model") else [],
        "solo_serie_prefijo": serial or None, "creado": datetime.now(timezone.utc).isoformat(), "senales": {}}
    prof["senales"][key] = sig
    prof["actualizado"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(prof, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def slug(text: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return "".join(c if c.isalnum() else "_" for c in t).strip("_")[:40] or "senal"


class LearnSession:
    """Lo que el mecánico va apuntando mientras se aprende una señal."""

    SUGGESTIONS = {
        "valor": [("Régimen del rotor", "rpm"), ("Temperatura de la reductora", "°C"),
                  ("Temperatura del aceite hidráulico (cuadro)", "°C"), ("Presión de trabajo", "bar"),
                  ("Posición del joystick", "%"), ("Velocidad de la cinta", "m/min"), ("Carga del rotor", "%"),
                  ("Frecuencia de vibración", "Hz"), ("Velocidad de avance", "km/h")],
        "estado": [("Rotor en marcha", ""), ("Giro inverso del rotor", ""), ("Vibración activa", ""),
                   ("Cinta en marcha", ""), ("Imán activo", ""), ("Freno de estacionamiento", "")],
    }

    def __init__(self, name: str, unit: str, kind: str):
        self.name, self.unit, self.kind = name.strip() or "Señal", unit.strip(), kind
        self.key = slug(self.name)
        self.marks: list[dict] = []
        self.windows: list[dict] = []
        self.current: dict | None = None
        self.started = time.time()
        self.candidates: list[dict] = []
        self.saved: str | None = None

    def mark(self, value: float) -> dict:
        m = {"t": time.time(), "value": float(value)}
        self.marks.append(m)
        return m

    def set_state(self, on: bool) -> None:
        now = time.time()
        if self.current:
            self.current["t1"] = now
            self.windows.append(self.current)
        self.current = {"t0": now, "t1": None, "on": bool(on)}

    def close_state(self) -> list[dict]:
        wins = list(self.windows)
        if self.current:
            wins.append({**self.current, "t1": time.time()})
        return wins

    def ready(self) -> tuple[bool, str]:
        if self.kind == "valor":
            vals = {round(m["value"], 3) for m in self.marks}
            if len(self.marks) < 2:
                return False, "Apunte al menos 2 lecturas (mejor 3-4 con valores distintos)."
            if len(vals) < 2:
                return True, "Todas las lecturas son iguales: el resultado será menos seguro."
            return True, ""
        wins = self.close_state()
        if not any(w["on"] for w in wins) or all(w["on"] for w in wins):
            return False, "Hace falta al menos un tramo ENCENDIDO y otro APAGADO (mejor 2 de cada)."
        return True, ""

    def to_dict(self) -> dict:
        return {"name": self.name, "unit": self.unit, "kind": self.kind, "key": self.key,
                "marks": [{"value": m["value"], "ago_s": round(time.time() - m["t"])} for m in self.marks],
                "windows": [{"on": w["on"], "s": round((w["t1"] or time.time()) - w["t0"])} for w in self.close_state()],
                "current": None if not self.current else self.current["on"],
                "candidates": self.candidates, "saved": self.saved, "ready": self.ready()}
