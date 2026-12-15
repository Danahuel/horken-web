"""Lectores CAN sencillos y prueba de conexión segura.

Además de los lectores RP1210 (Nexiq, DPA5...), la estación admite:

* WeAct USB2CANFD / CANable con firmware slcan: aparecen como puerto COM.
* PEAK PCAN-USB (con el driver de PEAK instalado).
* candleLight / gs_usb (WeAct o CANable con ese firmware), solo con velocidad fija.

La prueba de conexión abre el lector en **modo escucha**: el lector no envía nada,
ni siquiera el acuse de recibo, así que una velocidad equivocada no molesta a la
máquina. Se prueban las velocidades habituales hasta que la máquina «se oye».
"""
from __future__ import annotations

import contextlib
import logging
import time

import can

from . import j1939

log = logging.getLogger("medikktion.lectores")

# Velocidades a probar, de la más habitual a la menos
BITRATES = (250000, 500000, 125000, 1000000)

# VID:PID de USB conocidos
_USB = {
    (0x16D0, 0x117E): "CANable",
    (0x0483, 0x5740): "WeAct / CANable",       # puerto serie del chip STM32
    (0x1D50, 0x606F): "candleLight",
    (0x0C72, 0x000C): "PCAN-USB",
    (0x0403, 0x6001): "FTDI (puede ser un ELM327 de coche)",
}

TIPOS = {"slcan": "puerto COM (slcan)", "pcan": "PEAK PCAN", "gs_usb": "candleLight (gs_usb)"}


def list_lectores() -> list[dict]:
    """Lectores conectados ahora mismo (sin contar los RP1210, que se listan aparte)."""
    out: list[dict] = []
    try:
        from serial.tools import list_ports
        for p in sorted(list_ports.comports(), key=lambda x: x.device):
            if p.vid is None:          # puertos Bluetooth o internos: no son lectores
                continue
            name = _USB.get((p.vid, p.pid))
            desc = (p.description or "").strip()
            if name is None and "can" not in desc.lower():
                name = "Lector USB"
            out.append({"id": f"slcan:{p.device}", "tipo": "slcan", "canal": p.device,
                        "nombre": f"{name or desc} · {p.device}", "escucha": True})
    except Exception as e:  # noqa: BLE001
        log.info("No se pudieron listar los puertos COM: %s", e)
    for tipo in ("pcan", "gs_usb"):
        try:
            found = can.detect_available_configs(interfaces=[tipo])
        except Exception:  # noqa: BLE001
            found = []
        for c in found:
            ch = str(c.get("channel"))
            out.append({"id": f"{tipo}:{ch}", "tipo": tipo, "canal": ch,
                        "nombre": f"{'PCAN-USB' if tipo == 'pcan' else 'candleLight'} · {ch}",
                        "escucha": tipo == "pcan"})
    return out


def parse_id(lector_id: str) -> tuple[str, str]:
    tipo, _, canal = (lector_id or "").partition(":")
    if tipo not in ("slcan", "pcan", "gs_usb", "rp1210") or not canal:
        raise ValueError(f"Lector no válido: {lector_id!r}")
    return tipo, canal


def open_bus(tipo: str, canal: str, bitrate: int, listen_only: bool = False) -> can.BusABC:
    """Abre el lector. ``listen_only``: no envía nada al bus (ni el acuse de recibo)."""
    if tipo == "slcan":
        return can.Bus(interface="slcan", channel=canal, bitrate=bitrate, listen_only=listen_only,
                       sleep_after_open=0.5)
    if tipo == "pcan":
        state = can.BusState.PASSIVE if listen_only else can.BusState.ACTIVE
        return can.Bus(interface="pcan", channel=canal, bitrate=bitrate, state=state)
    if tipo == "gs_usb":
        if listen_only:
            raise RuntimeError("Este lector (candleLight) no tiene modo escucha: elija la velocidad a mano.")
        idx = int(canal) if canal.isdigit() else 0
        return can.Bus(interface="gs_usb", channel=canal, index=idx, bitrate=bitrate)
    raise ValueError(f"Tipo de lector desconocido: {tipo}")


def _listen(bus: can.BusABC, secs: float) -> dict:
    frames, errors, sources, ext = 0, 0, set(), 0
    end = time.time() + secs
    while time.time() < end:
        msg = bus.recv(timeout=0.1)
        if msg is None:
            continue
        if msg.is_error_frame:
            errors += 1
            continue
        frames += 1
        if msg.is_extended_id:
            ext += 1
            sources.add(msg.arbitration_id & 0xFF)
    return {"frames": frames, "errors": errors, "sources": sorted(sources), "extended": ext}


def _step(ok: bool | None, title: str, text: str) -> dict:
    return {"estado": "ok" if ok else ("pendiente" if ok is None else "fallo"), "titulo": title, "texto": text}


CONSEJOS_SIN_SEÑAL = [
    "Llave de contacto en ON (o motor en marcha). Con la llave quitada la máquina no habla.",
    "El cable está en el enchufe de diagnosis, bien metido y girado hasta el tope.",
    "En el enchufe de tornillos: tornillo 7 = CAN-H, tornillo 2 = CAN-L, tornillo 3 = masa. Ninguno más.",
    "Si es una Caterpillar, use el cable CAT: el de J1939 no lleva los pines en el mismo sitio.",
    "Si el lector tiene interruptor o puente de 120 Ω, déjelo quitado.",
]


def probe(tipo: str, canal: str, bitrate: int | None = None, secs: float = 1.5,
          opener=open_bus) -> dict:
    """Prueba de conexión en modo escucha. Devuelve los pasos del semáforo y la velocidad encontrada."""
    pasos = []
    candidates = (bitrate,) if bitrate else BITRATES
    if tipo == "gs_usb" and not bitrate:
        return {"ok": False, "bitrate": None, "pasos": [
            _step(False, "Lector", "Este lector (candleLight) no tiene modo escucha. Elija la velocidad (250 o 500) "
                                   "o cárguele el firmware slcan para que la busque sola.")], "consejos": []}
    best = None
    opened = False
    for br in candidates:
        try:
            bus = opener(tipo, canal, br, listen_only=tipo != "gs_usb")
        except Exception as e:  # noqa: BLE001
            msg = str(e) or e.__class__.__name__
            pasos.append(_step(False, "Lector", f"No se puede abrir el lector en {canal}: {msg}. "
                                                "¿Está enchufado al USB? ¿Lo está usando otro programa?"))
            return {"ok": False, "bitrate": None, "pasos": pasos, "consejos": []}
        opened = True
        try:
            r = _listen(bus, secs)
        finally:
            with contextlib.suppress(Exception):
                bus.shutdown()
        r["bitrate"] = br
        if best is None or r["frames"] > best["frames"]:
            best = r
        if r["frames"] >= 5:
            break
    pasos.append(_step(opened, "Lector", f"Lector encontrado en {canal}."))
    if not best or best["frames"] < 5:
        errs = best["errors"] if best else 0
        if errs:
            pasos.append(_step(False, "Máquina", "Llega señal pero con errores. Lo más probable: los tornillos 7 y 2 "
                                                 "están al revés. Cámbielos de sitio y vuelva a probar."))
        else:
            pasos.append(_step(False, "Máquina", "La máquina no habla todavía (no llega nada por el cable)."))
        pasos.append(_step(None, "Centralitas", "Se buscan cuando la máquina hable."))
        return {"ok": False, "bitrate": None, "pasos": pasos, "consejos": CONSEJOS_SIN_SEÑAL}
    fps = best["frames"] / secs
    pasos.append(_step(True, "Máquina", f"La máquina habla a {best['bitrate'] // 1000} kbit/s "
                                        f"({fps:.0f} mensajes por segundo)."))
    names = [j1939.source_name(sa) for sa in best["sources"]]
    if names:
        pasos.append(_step(True, "Centralitas", f"{len(names)} encontrada(s): {', '.join(names[:8])}"
                                                f"{'…' if len(names) > 8 else ''}."))
    else:
        pasos.append(_step(None, "Centralitas", "Mensajes de formato antiguo (11 bits): se leerá lo que se pueda."))
    return {"ok": True, "bitrate": best["bitrate"], "pasos": pasos, "consejos": [],
            "centralitas": names, "mensajes_s": round(fps)}
