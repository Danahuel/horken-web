"""Dónde está el enchufe de diagnosis y qué cable lleva.

Las ubicaciones son orientativas (cambian con el año y la versión). Cuando se
guarda una foto del enchufe de una marca y modelo, esa foto manda: la próxima
vez que se lea ese modelo, sale la foto con la nota.
"""
from __future__ import annotations

import base64
import json
import re
import unicodedata
from pathlib import Path

FOTOS = Path(__file__).parent / "kb" / "enchufes"

CABLES = {
    "j1939": {
        "nombre": "J1939 redondo de 9 pines",
        "cable": "Cable J1939 Deutsch 9 pines → DB9",
        "forma": "Redondo, con rosca para girar. 9 agujeros. Suele ser verde o negro.",
        "pines": [("C", "CAN-H"), ("D", "CAN-L"), ("A", "masa"), ("B", "batería: no se usa")],
    },
    "cat9": {
        "nombre": "Caterpillar de 9 pines",
        "cable": "Cable Caterpillar 9 pines → DB9",
        "forma": "Redondo de 9 pines como el J1939, pero de Caterpillar. Con el cable J1939 NO: los pines van cambiados.",
        "pines": [("G", "CAN-H"), ("F", "CAN-L"), ("B", "masa"), ("A", "batería: no se usa")],
    },
    "cat14": {
        "nombre": "Caterpillar de 14 pines",
        "cable": "Cable Caterpillar 14 pines → DB9",
        "forma": "Redondo y más grande, 14 agujeros. Máquinas Caterpillar más antiguas o grandes.",
        "pines": [],
    },
    "obd2": {
        "nombre": "OBD2 de 16 pines",
        "cable": "Cable OBD2 → DB9",
        "forma": "Trapecio de 2 filas de 8 pines, como el de los coches.",
        "pines": [("6", "CAN-H"), ("14", "CAN-L"), ("4 y 5", "masa"), ("16", "batería: no se usa")],
    },
}

# Pistas por marca (orientativas)
MARCAS = {
    "caterpillar": ("cat9", "En la cabina: consola lateral, detrás o debajo del asiento. A veces con la etiqueta "
                            "«Service Tool». Si no tiene 9 pines y es más grande, es el de 14."),
    "vermeer": ("j1939", "En el panel de mando o en el armario eléctrico, cerca del motor."),
    "arjes": ("j1939", "En el armario eléctrico o junto al panel de mando."),
    "hammel": ("j1939", "En el armario eléctrico o junto al panel de mando."),
    "terex_ecotec": ("j1939", "En el armario eléctrico o junto al panel de mando."),
    "doppstadt": ("j1939", "En el armario eléctrico o junto al panel de mando."),
    "keestrack": ("j1939", "En el armario eléctrico o junto al panel de mando."),
    "sennebogen": ("j1939", "En la cabina: consola lateral o debajo del asiento. En algunas, en la caja eléctrica "
                            "detrás de la cabina."),
    "fuchs": ("j1939", "En la cabina: consola lateral o debajo del asiento."),
    "liebherr": ("j1939", "En la cabina, consola lateral o detrás del asiento."),
    "hamm": ("j1939", "En la cabina o bajo el panel del puesto de mando."),
    "scania": ("obd2", "Bajo el salpicadero, lado del conductor."),
    "volvo": ("j1939", "Máquinas: en la cabina, consola o detrás del asiento. Camiones: OBD2 bajo el salpicadero."),
    "camion_eu": ("obd2", "Bajo el salpicadero, lado del conductor (DAF, MAN, Mercedes, Iveco, Renault)."),
}

CLASES = {
    "camion": ("obd2", "Bajo el salpicadero, lado del conductor."),
    "trituradora": ("j1939", "En el panel de mando o en el armario eléctrico."),
    "manipuladora": ("j1939", "En la cabina: consola lateral o debajo del asiento."),
}
GENERICO = ("j1939", "Casi siempre en la cabina: consola lateral, debajo o detrás del asiento, o bajo el panel. "
                     "En trituradoras y cribas, en el armario eléctrico.")

_ALIAS = {"cat": "caterpillar", "terex": "terex_ecotec", "daf": "camion_eu", "man": "camion_eu",
          "mercedes": "camion_eu", "iveco": "camion_eu", "renault": "camion_eu"}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def brand_key(marca: str) -> str | None:
    n = _norm(marca)
    if not n:
        return None
    first = n.split("_")[0]
    for k in (n, first):
        if k in MARCAS:
            return k
        if k in _ALIAS:
            return _ALIAS[k]
    return next((k for k in MARCAS if n.startswith(k)), None)


def _foto_name(marca: str, modelo: str) -> str:
    return f"{brand_key(marca) or _norm(marca) or 'x'}__{_norm(modelo) or 'x'}"


def info(marca: str = "", modelo: str = "", clase: str = "") -> dict:
    bk = brand_key(marca)
    tipo, donde = MARCAS.get(bk) or CLASES.get(clase) or GENERICO
    out = {"tipo": tipo, **CABLES[tipo], "donde": donde, "marca": bk, "otros": [
        {"tipo": k, "nombre": v["nombre"], "cable": v["cable"], "forma": v["forma"]} for k, v in CABLES.items() if k != tipo]}
    name = _foto_name(marca, modelo)
    meta = FOTOS / f"{name}.json"
    if (marca or modelo) and meta.exists():
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
            out["foto"] = f"/enchufes/{name}.jpg"
            out["nota"] = m.get("nota", "")
            if m.get("tipo") in CABLES:
                out.update({"tipo": m["tipo"], **CABLES[m["tipo"]]})
            out["donde"] = m.get("nota") or out["donde"]
            out["confirmado"] = True
        except Exception:  # noqa: BLE001
            pass
    return out


def save_photo(marca: str, modelo: str, image_b64: str, nota: str = "", tipo: str = "") -> dict:
    if not (marca or modelo):
        raise ValueError("Escriba marca y modelo en «Datos de la placa» para guardar la foto de su enchufe.")
    raw = image_b64.split(",", 1)[-1]
    data = base64.b64decode(raw)
    if len(data) > 6 * 1024 * 1024:
        raise ValueError("La foto es demasiado grande (máx. 6 MB).")
    FOTOS.mkdir(parents=True, exist_ok=True)
    name = _foto_name(marca, modelo)
    (FOTOS / f"{name}.jpg").write_bytes(data)
    (FOTOS / f"{name}.json").write_text(json.dumps({"marca": marca, "modelo": modelo, "nota": nota.strip(),
                                                    "tipo": tipo if tipo in CABLES else ""}, ensure_ascii=False),
                                        encoding="utf-8")
    return info(marca, modelo)
