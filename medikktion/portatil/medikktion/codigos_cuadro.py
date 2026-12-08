"""Cuadro de la máquina: códigos que enseña la pantalla de la cabina.

Muchas máquinas (trituradoras, cribas, grúas de chatarra...) enseñan sus avisos en
su propia pantalla con códigos del fabricante (E-12, 4-7, F031...) que no salen
completos por el cable. El mecánico los apunta (o les hace una foto) y aquí se
buscan en la tabla de códigos de esa marca.

Las tablas NO vienen inventadas: se crean con ``importar-codigos`` a partir de
la lista del manual de la máquina (Excel o CSV con columnas
codigo;descripcion;gravedad;solucion;horas). Si el código no está en la tabla,
se guarda igualmente como «código del cuadro» para buscarlo en el manual.

``demo_simulacion.json`` solo sirve para las máquinas simuladas (serie «SIM»):
son códigos de ejemplo, inventados, para practicar.
"""
from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import kb

CODES_DIR = Path(__file__).parent / "kb" / "codigos_cuadro"

GRAVEDAD = {1: "Informativo", 2: "Aviso leve", 3: "Aviso", 4: "Grave: parar en cuanto se pueda", 5: "Parar la máquina"}


def norm(code: str) -> str:
    """«e 12», «E-12», «E012» → «E12» (para comparar lo que se apunta con la tabla)."""
    c = re.sub(r"[\s\-_.:/]", "", str(code).upper())
    return re.sub(r"(?<=[A-Z])0+(?=\d)", "", c) or c


def load_tables(folder: Path = CODES_DIR) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")) if folder.exists() else []:
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        t["_file"] = f.name
        t["_index"] = {norm(k): (k, v) for k, v in t.get("codigos", {}).items()}
        out.append(t)
    return out


def _applies(t: dict, brand_key: str, model: str, serial: str) -> bool:
    if t.get("marca") and t["marca"] != brand_key:
        return False
    if t.get("modelos") and not any(m.lower() in (model or "").lower() for m in t["modelos"]):
        return False
    pref = t.get("solo_serie_prefijo")
    return not pref or (serial or "").upper().startswith(pref.upper())


def lookup(code: str, info: dict, tables: list[dict] | None = None) -> tuple[str, dict, dict] | None:
    """Devuelve (código como está en la tabla, datos, tabla) o None."""
    n = norm(code)
    for t in tables if tables is not None else load_tables():
        # las tablas de simulación solo valen para series SIM; las reales, por marca (y modelo si lo indican)
        if t.get("solo_serie_prefijo") or t.get("marca"):
            if not _applies(t, info.get("brand_key", ""), info.get("model", ""), info.get("serial", "")):
                continue
        hit = t["_index"].get(n)
        if hit:
            return hit[0], hit[1], t
    return None


def enrich(entry: dict, info: dict, pricing=kb.LABOUR_RATE_EUR_H, tables: list[dict] | None = None) -> dict:
    """``entry``: {"code", "note", "active", "by", "photo"} apuntado en la estación o la app."""
    code = str(entry.get("code", "")).strip()
    hit = lookup(code, info, tables)
    active = entry.get("active", True) is not False
    base = {"code": code, "spn": None, "fmi": None, "protocol": "Cuadro", "kind": "cuadro" if active else "history",
            "active": active, "occurrences": 1, "mil": False, "source": "Cuadro", "source_name": "Pantalla de la cabina",
            "fault_type": "condicion", "critical": False, "warning": None, "parts": [], "brand_note": "",
            "cab_note": entry.get("note") or "", "cab_by": entry.get("by") or "", "photo": entry.get("photo")}
    if hit:
        key, d, t = hit
        sev = int(d.get("gravedad") or 3)
        hours = float(d.get("horas") or 1.0)
        steps = [s.strip() for s in re.split(r"[\n;|]+", d.get("solucion") or "") if s.strip()]
        demo = bool(t.get("solo_serie_prefijo", "").upper().startswith("SIM"))
        return {**base, "code": key, "name": d.get("descripcion") or f"Código {key}", "name_language": "es",
                "system": d.get("sistema") or "Pantalla de la máquina", "fmi_text": GRAVEDAD.get(sev, "Aviso"),
                "severity": max(1, min(5, sev)), "critical": sev >= 5,
                "causes": [d["causa"]] if d.get("causa") else [],
                "steps": steps or ["Seguir el manual de la máquina para este código"],
                "difficulty": 2 if hours <= 1 else 3 if hours <= 3 else 4,
                **kb.as_pricing(pricing).fault([], hours, key),
                "known": True, "proprietary": True,
                "cab_source": ("Código de ejemplo de la simulación (inventado)" if demo
                               else f"Tabla de códigos {t.get('nombre') or t['_file']}")}
    return {**base, "name": f"Código del cuadro {code}" + (f" — {entry['note']}" if entry.get("note") else ""),
            "name_language": "es", "system": "Pantalla de la máquina", "fmi_text": "Sin tabla de códigos",
            "severity": 3, "causes": ["El significado está en el manual de la máquina (tabla de códigos de la pantalla)"],
            "steps": [f"Buscar «{code}» en el manual de la máquina",
                      "Cuando lo tenga, añádalo a la tabla con «importar-codigos» y ya saldrá explicado la próxima vez"],
            "difficulty": 3, **kb.as_pricing(pricing).fault([], 1.5, code), "known": False, "proprietary": True,
            "cab_source": "Sin tabla de códigos para esta marca"}


# ----------------------------------------------------------- importación
COLS = {"codigo": ("codigo", "código", "code", "fehlercode", "nr", "error"),
        "descripcion": ("descripcion", "descripción", "description", "beschreibung", "texto", "significado"),
        "gravedad": ("gravedad", "severity", "nivel", "prioridad"),
        "solucion": ("solucion", "solución", "solution", "remedio", "abhilfe", "que hacer"),
        "horas": ("horas", "hours", "tiempo", "h"),
        "sistema": ("sistema", "system", "grupo"),
        "causa": ("causa", "cause", "ursache")}


def _rows(path: Path) -> list[dict]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True, data_only=True).active
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it)]
        return [dict(zip(head, ["" if v is None else str(v) for v in r])) for r in it]
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    dialect = csv.Sniffer().sniff(text[:2000], delimiters=";,\t")
    return list(csv.DictReader(text.splitlines(), dialect=dialect))


def import_table(path: str | Path, marca: str, nombre: str = "", modelos: list[str] | None = None,
                 folder: Path = CODES_DIR) -> tuple[Path, int]:
    path = Path(path)
    rows = _rows(path)
    if not rows:
        raise ValueError("El archivo está vacío.")
    head = {h: h.strip().lower() for h in rows[0]}
    col = {k: next((h for h, low in head.items() if low in names), None) for k, names in COLS.items()}
    if not col["codigo"] or not col["descripcion"]:
        raise ValueError("Hacen falta al menos las columnas «codigo» y «descripcion».")
    codes = {}
    for r in rows:
        c = str(r.get(col["codigo"]) or "").strip()
        if not c:
            continue
        d = {"descripcion": str(r.get(col["descripcion"]) or "").strip()}
        for k in ("gravedad", "horas"):
            v = str(r.get(col[k]) or "").replace(",", ".").strip() if col[k] else ""
            if v:
                try:
                    d[k] = int(float(v)) if k == "gravedad" else float(v)
                except ValueError:
                    pass
        for k in ("solucion", "sistema", "causa"):
            if col[k] and str(r.get(col[k]) or "").strip():
                d[k] = str(r[col[k]]).strip()
        codes[c] = d
    brand = kb.detect_brand(marca) if marca else ""
    if brand == "generico":
        brand = kb.normalize(marca).replace(" ", "_") if hasattr(kb, "normalize") else marca.lower()
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{brand}{'_' + '_'.join(m.replace(' ', '') for m in modelos) if modelos else ''}.json"
    old = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    merged = {**old.get("codigos", {}), **codes}
    out.write_text(json.dumps({"marca": brand, "nombre": nombre or f"{marca} ({path.name})", "modelos": modelos or [],
                               "fuente": path.name, "importado": datetime.now(timezone.utc).isoformat(),
                               "codigos": merged}, ensure_ascii=False, indent=2), encoding="utf-8")
    return out, len(codes)
