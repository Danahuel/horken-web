"""Informe técnico en PDF (se adjunta al correo). Misma línea visual que la app:
grafito, oro champán y tipografía Inter."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, PolyLine, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

_FONTS = Path(__file__).parent / "fonts"
for _name, _file in (("Inter-Light", "Inter-Light.ttf"), ("Inter", "Inter-Regular.ttf"),
                     ("Inter-Medium", "Inter-Medium.ttf"), ("Inter-SemiBold", "Inter-SemiBold.ttf")):
    try:
        pdfmetrics.registerFont(TTFont(_name, str(_FONTS / _file)))
    except Exception:  # noqa: BLE001  si faltan las fuentes se usa Helvetica
        pass
_HAS_INTER = "Inter" in pdfmetrics.getRegisteredFontNames()
F_LIGHT = "Inter-Light" if _HAS_INTER else "Helvetica"
F_REG = "Inter" if _HAS_INTER else "Helvetica"
F_MED = "Inter-Medium" if _HAS_INTER else "Helvetica-Bold"
F_SEMI = "Inter-SemiBold" if _HAS_INTER else "Helvetica-Bold"

GRAPHITE = colors.HexColor("#0A0B0D")
INK = colors.HexColor("#15171A")
INK2 = colors.HexColor("#4C5159")
INK3 = colors.HexColor("#8B9099")
LINE = colors.HexColor("#E3E1DB")
PAPER2 = colors.HexColor("#F6F5F2")
GOLD = colors.HexColor("#A88445")
GOLD_LIGHT = colors.HexColor("#C9A86A")
OK = colors.HexColor("#23855D")
WARN = colors.HexColor("#B3741A")
DANGER = colors.HexColor("#C63A31")
SEV = {1: INK3, 2: INK2, 3: WARN, 4: colors.HexColor("#D0682C"), 5: DANGER}
SEV_TXT = {1: "Informativa", 2: "Leve", 3: "Moderada", 4: "Grave", 5: "Crítica"}
KIND_TXT = {"active": "ACTIVA", "emissions": "ACTIVA (EMISIONES)", "pending": "PENDIENTE", "permanent": "PERMANENTE",
            "emissions_prev": "EMISIONES ANTERIOR", "history": "HISTÓRICA", "prueba": "PRUEBA DE BOMBAS"}
VERDICT = {"ok": OK, "sospechoso": WARN, "manipulado": DANGER, "sin_datos": INK3}
_LANG = "es"


def _t(text: str) -> str:
    """Traduce al inglés si el informe se pide en inglés."""
    if _LANG != "en" or not text:
        return text
    from .report_en import tr
    return tr(text)

S_BODY = ParagraphStyle("b", fontName=F_REG, fontSize=8.8, leading=12.6, textColor=INK)
S_SMALL = ParagraphStyle("s", parent=S_BODY, fontSize=7.6, leading=10.5, textColor=INK2)
S_LABEL = ParagraphStyle("l", fontName=F_SEMI, fontSize=6.6, leading=9, textColor=INK3)
S_H2 = ParagraphStyle("h2", fontName=F_SEMI, fontSize=7.4, leading=10, textColor=GOLD, spaceBefore=14, spaceAfter=7)
S_TITLE = ParagraphStyle("t", fontName=F_LIGHT, fontSize=12.5, leading=16, textColor=INK)


def _n(v, d=1):
    if v is None:
        return "—"
    return f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _spaced(text: str, html: bool = True) -> str:
    """Rótulo pequeño. Antes eran versalitas espaciadas; ahora texto normal, como un informe de taller."""
    return _t(text)


def _section(title: str) -> Paragraph:
    return Paragraph(_spaced(title), S_H2)


def _health(snapshot: dict) -> dict:
    h = snapshot.get("health")
    if isinstance(h, dict):
        return h
    from .analysis import health_index
    return health_index([d for d in snapshot["dtcs"] if d["active"]], snapshot["tamper"], snapshot.get("modifications", {}))


def _trend_chart(tr: dict, label: str, unit: str, factor: float = 1.0, decimals: int = 1, limit: float | None = None):
    w, h = 82 * mm, 34 * mm
    d = Drawing(w, h)
    v = [x * factor for x in tr["v"]]
    t = tr["t"]
    if len(v) < 2:
        return d
    lo, hi = min(v), max(v)
    pad = max((hi - lo) * 0.15, 0.05 if decimals >= 2 else 0.5)
    lo, hi = lo - pad, hi + pad
    top, bottom, left, right = h - 13, 9, 0, w - 22

    def X(tt):
        return left + (tt - t[0]) / max(1e-6, t[-1] - t[0]) * (right - left)

    def Y(vv):
        return bottom + (vv - lo) / (hi - lo) * (top - bottom)
    d.add(String(0, h - 6, _spaced(label, html=False), fontName=F_SEMI, fontSize=5.6, fillColor=INK3))
    for i in range(4):
        yy = bottom + (top - bottom) * i / 3
        d.add(Line(left, yy, right, yy, strokeColor=LINE, strokeWidth=0.4))
        d.add(String(right + 3, yy - 2, _n(lo + (hi - lo) * i / 3, 1), fontName=F_REG, fontSize=5.4, fillColor=INK3))
    if limit is not None and lo < limit < hi:
        d.add(Line(left, Y(limit), right, Y(limit), strokeColor=DANGER, strokeWidth=0.5, strokeDashArray=[2, 2]))
    d.add(PolyLine([c for i in range(len(v)) for c in (X(t[i]), Y(v[i]))], strokeColor=GOLD, strokeWidth=1.0))
    mins = round((t[-1] - t[0]) / 60)
    d.add(String(left, 0, f"−{mins} min", fontName=F_REG, fontSize=5.4, fillColor=INK3))
    d.add(String(right - 14, 0, "now" if _LANG == "en" else "ahora", fontName=F_REG, fontSize=5.4, fillColor=INK3))
    d.add(String(right - 60, h - 6, f"{_n(v[-1], decimals)} {unit}", fontName=F_MED, fontSize=7, fillColor=INK))
    return d


def _header(canvas, doc, snapshot):
    canvas.saveState()
    W, H = A4
    canvas.setFillColor(GRAPHITE)
    canvas.rect(0, H - 30 * mm, W, 30 * mm, stroke=0, fill=1)
    # monograma
    x, y, s = 17 * mm, H - 19.5 * mm, 9 * mm
    canvas.setStrokeColor(GOLD_LIGHT)
    canvas.setLineWidth(0.9)
    p = canvas.beginPath()
    p.moveTo(x + s / 2, y + s)
    p.lineTo(x + s, y + s / 2)
    p.lineTo(x + s / 2, y)
    p.lineTo(x, y + s / 2)
    p.close()
    canvas.drawPath(p, stroke=1, fill=0)
    p = canvas.beginPath()
    p.moveTo(x + s * 0.3, y + s * 0.36)
    p.lineTo(x + s * 0.3, y + s * 0.62)
    p.lineTo(x + s * 0.5, y + s * 0.44)
    p.lineTo(x + s * 0.7, y + s * 0.62)
    p.lineTo(x + s * 0.7, y + s * 0.36)
    canvas.drawPath(p, stroke=1, fill=0)
    emp = company(snapshot)
    canvas.setFillColor(colors.HexColor("#EDEEF0"))
    canvas.setFont(F_SEMI, 14)
    canvas.drawString(x + s + 5 * mm, y + s / 2 - 1, emp["nombre"])
    canvas.setFont(F_REG, 7.2)
    canvas.setFillColor(colors.HexColor("#A2A8B0"))
    canvas.drawString(x + s + 5 * mm, y + s / 2 - 10, _t("Diagnosis de maquinaria y camiones"))
    canvas.setFont(F_SEMI, 9)
    canvas.setFillColor(GOLD_LIGHT)
    canvas.drawRightString(W - 17 * mm, y + s / 2 + 1, _t("Informe de diagnosis"))
    canvas.setFillColor(colors.HexColor("#A2A8B0"))
    canvas.setFont(F_REG, 7.2)
    canvas.drawRightString(W - 17 * mm, y + s / 2 - 9, f"{_t('Nº')} {snapshot.get('session_id', '')}")
    # pie: datos de contacto, como en cualquier informe de taller
    canvas.setFont(F_REG, 6.8)
    canvas.setFillColor(INK3)
    canvas.drawString(17 * mm, 10 * mm, "   ".join(x for x in (emp["nombre"], emp.get("telefono"), emp.get("email"),
                                                             emp.get("web")) if x))
    canvas.drawRightString(W - 17 * mm, 10 * mm, f"{_t('Página')} {doc.page}")
    canvas.restoreState()


def company(snapshot: dict) -> dict:
    """Datos de la empresa que firma el informe (config.json → «empresa»)."""
    emp = {"nombre": "Medikktion", **{k: v for k, v in (snapshot.get("empresa") or {}).items() if v}}
    if snapshot.get("operator") and not emp.get("firma"):
        emp["firma"] = snapshot["operator"]
    return emp


def show_prices(snapshot: dict) -> bool:
    """Precios visibles salvo que se hayan quitado para esta lectura (botón «Precios» en la estación o la app)."""
    return snapshot.get("show_prices") is not False


def _antifraude(snapshot: dict) -> list:
    """Veredicto de compra y comprobaciones contra las trampas del vendedor."""
    c = snapshot.get("compra") or {}
    ver, cks = c.get("veredicto") or {}, c.get("checks") or []
    if not ver or not cks:
        return []
    en = _LANG == "en"
    col = {"comprar": OK, "negociar": WARN, "no_comprar": DANGER}.get(ver.get("verdict"), INK2)
    out = [_section("Revisión antitrampas")]
    motivos = ver.get("motivos_en" if en else "motivos") or []
    banner = Table([[Paragraph(f"<font color='{col.hexval()}'>{ver.get('titulo_en' if en else 'titulo')}</font>",
                               ParagraphStyle("vb", fontName=F_SEMI, fontSize=17, leading=21)),
                     [Paragraph(f"· {_t(m)}", S_BODY) for m in motivos]]],
                   colWidths=[58 * mm, 118 * mm])
    banner.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.2, col), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    out += [banner, Spacer(1, 6)]
    word = {"ok": ("BIEN", "OK", OK), "alerta": ("OJO", "WARNING", DANGER), "sin_dato": ("SIN DATO", "NO DATA", INK3)}
    order = {"alerta": 0, "sin_dato": 2, "ok": 1}
    rows = []
    for k in sorted(cks, key=lambda k: (order.get(k["estado"], 3), not k.get("grave"))):
        w_es, w_en, wc = word.get(k["estado"], ("", "", INK3))
        tit = k.get("titulo_en") if en else k["titulo"]
        txt = k.get("texto_en") if en else k["texto"]
        rows.append([Paragraph(f"<font color='{wc.hexval()}' name='{F_SEMI}'>{w_en if en else w_es}</font>", S_SMALL),
                     Paragraph(f"<font name='{F_MED}'>{_t(tit)}</font>. {_t(txt)}", S_BODY)])
    t = Table(rows, colWidths=[20 * mm, 156 * mm])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    out.append(t)
    return out


def build_pdf(snapshot: dict, path: str | Path, lang: str = "es") -> Path:
    global _LANG
    _LANG = "en" if (lang or "").lower().startswith("en") else "es"
    path = Path(path)
    m, s, t = snapshot["machine"], snapshot["summary"], snapshot["tamper"]
    h = _health(snapshot)
    brand = (m.get("brand_name") or "").split(" (")[0]
    money = show_prices(snapshot)     # el cliente puede recibir el informe sin importes
    el = []

    # Portada: máquina + índice de estado
    when = (snapshot.get("updated_at") or "")[:16].replace("T", " ")
    head = Table([[
        [Paragraph(_spaced(brand), ParagraphStyle("br", fontName=F_SEMI, fontSize=7.5, textColor=GOLD, leading=10)),
         Spacer(1, 3),
         Paragraph(m.get("model") or "", ParagraphStyle("md", fontName=F_LIGHT, fontSize=26, leading=30, textColor=INK)),
         Spacer(1, 4),
         Paragraph(f"{_t(m.get('machine_class_label', ''))} · {_t('nº de serie')} {m.get('serial') or '—'}", S_SMALL),
         Paragraph(f"{snapshot.get('location') or ''} · {when} UTC"
                   + (f" · {_t(snapshot.get('operator'))}" if snapshot.get("operator") else ""), S_SMALL)],
        [Paragraph(_spaced("Índice de estado"), S_LABEL), Spacer(1, 2),
         Paragraph(str(h["score"]), ParagraphStyle("hs", fontName=F_LIGHT, fontSize=34, leading=38,
                                                   textColor={True: OK}.get(h["score"] >= 85,
                                                   GOLD if h["score"] >= 65 else WARN if h["score"] >= 40 else DANGER))),
         Paragraph(_spaced({"Óptimo": "Optimal", "Aceptable": "Acceptable", "Requiere atención": "Needs attention",
                            "Crítico": "Critical"}.get(h["label"], h["label"]) if _LANG == "en" else h["label"]), ParagraphStyle("hl", fontName=F_SEMI, fontSize=6.6, textColor=INK2))],
    ]], colWidths=[128 * mm, 48 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("LINEBEFORE", (1, 0), (1, 0), 0.6, LINE), ("LEFTPADDING", (1, 0), (1, 0), 12)]))
    el += [head, Spacer(1, 10)]

    kpis = [[Paragraph(_spaced(x), S_LABEL) for x in ("Averías activas", "Históricas", "Centralitas", "Coste estimado")[:4 if money else 3]],
            [Paragraph(str(s["active_dtcs"]), ParagraphStyle("k", fontName=F_LIGHT, fontSize=18, leading=22,
                                                             textColor=SEV.get(s["max_severity"], INK) if s["active_dtcs"] else OK)),
             Paragraph(str(s["history_dtcs"]), ParagraphStyle("k2", fontName=F_LIGHT, fontSize=18, leading=22)),
             Paragraph(str(s["ecus"]), ParagraphStyle("k3", fontName=F_LIGHT, fontSize=18, leading=22)),
             Paragraph(f"{_n(s['repair_cost_min_eur'], 0)} – {_n(s['repair_cost_max_eur'], 0)} €",
                       ParagraphStyle("k4", fontName=F_LIGHT, fontSize=14, leading=22))][:4 if money else 3]]
    kt = Table(kpis, colWidths=[38 * mm, 34 * mm, 34 * mm, 70 * mm] if money else [62 * mm, 57 * mm, 57 * mm])
    kt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), PAPER2), ("TOPPADDING", (0, 0), (-1, 0), 8),
                            ("BOTTOMPADDING", (0, 1), (-1, 1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                            ("LINEAFTER", (0, 0), (-2, -1), 0.6, colors.white)]))
    el.append(kt)

    # Revisión antitrampas (modo compra): veredicto grande y lo que se ha comprobado
    el.extend(_antifraude(snapshot))

    # Informe de compra
    buy = snapshot.get("purchase") or {}
    pr = snapshot.get("pricing") or {}
    if buy:
        vcol = {"comprar": OK, "negociar": WARN, "no_comprar": DANGER}.get(buy.get("verdict"), INK2)
        el.append(_section("Valoración de compra"))
        el.append(Paragraph(f"<font color='{vcol.hexval()}'>{_t(buy['label'])}</font>",
                            ParagraphStyle("bv", fontName=F_MED, fontSize=12.5, leading=16)))
        rows = [["Coste para dejarla a punto", f"{_n(buy['ready_min_eur'], 0)} – {_n(buy['ready_max_eur'], 0)} €"],
                ["  · Averías activas y permanentes", f"{_n(buy['repairs_min_eur'], 0)} – {_n(buy['repairs_max_eur'], 0)} €"],
                ["  · Averías pendientes (riesgo)", f"hasta {_n(buy['pending_risk_eur'], 0)} €"],
                ["  · Servicio de entrada (mantenimiento)", f"{_n(buy['entry_service_min_eur'], 0)} – {_n(buy['entry_service_max_eur'], 0)} €"],
                ["  · Desplazamiento y diagnóstico", f"{_n(buy['visit_eur'], 0)} €"]]
        if not money:      # sin importes: solo el veredicto y, si las hay, las horas ocultas
            rows = []
        if buy.get("hidden_hours"):
            rows.append(["Horas ocultas", f"{_n(buy['hidden_hours'], 0)} h × {_n(buy['eur_per_hour'], 1)} €/h = "
                                          f"{_n(buy['hidden_hours_value_eur'], 0)} €" if money else
                                          f"{_n(buy['hidden_hours'], 0)} h"])
        if money:
            rows.append(["Rebaja recomendada", f"{_n(buy['recommended_discount_eur'], 0)} €"])
        if money and buy.get("asking_price_eur"):
            rows += [["Precio que piden", f"{_n(buy['asking_price_eur'], 0)} €"],
                     ["Oferta máxima recomendada", f"{_n(buy['max_offer_eur'], 0)} €"]]
        bt = Table([[Paragraph(("  · " if a.startswith("  ") else "") + _t(a.lstrip(" ·")), S_SMALL if a.startswith("  ") else S_BODY),
                     Paragraph(f"<font name='{F_MED}'>{_t(b)}</font>", S_BODY)] for a, b in rows] or [["", ""]],
                   colWidths=[110 * mm, 66 * mm])
        bt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                                ("BACKGROUND", (0, len(rows) - (3 if buy.get('asking_price_eur') else 1)), (-1, -1),
                                 PAPER2 if money else colors.white)]))
        if rows:
            el.append(bt)
        if pr and money:
            el.append(Spacer(1, 3))
            el.append(Paragraph(_t(
                f"Tarifas aplicadas ({pr.get('country_name', '')}): {_n(pr.get('rate'), 0)} €/h de mano de obra, "
                f"{_n(pr.get('eur_km'), 2)} €/km, margen +{round((pr.get('parts_margin', 1) - 1) * 100)} % en piezas y "
                f"+{round((pr.get('hours_margin', 1) - 1) * 100)} % en horas. Siempre redondeado al alza."), S_SMALL))

    # Horómetro
    el.append(_section("Integridad del horómetro"))
    vc = VERDICT.get(t["verdict"], INK3)
    el.append(Paragraph(f"<font color='{vc.hexval()}'>{_t(t['label'])}</font>",
                        ParagraphStyle("v", fontName=F_MED, fontSize=12, leading=15)))
    el.append(Paragraph(_t(f"{t['checks']} comprobaciones cruzadas · índice de sospecha {t['score']}/100 · "
                           f"horas registradas {_n(t.get('reported_hours'))} h")
                        + (f" · <b>{_t('horas reales estimadas')} ≈ {_n(t['estimated_real_hours'], 0)} h</b>"
                           if t.get("estimated_real_hours") else ""), S_SMALL))
    el.append(Spacer(1, 6))
    for e in t["evidence"]:
        mark = "<font color='#23855D'>✓</font>" if e["level"] == "ok" else "<font color='#C63A31'>!</font>"
        el.append(Paragraph(f"{mark}&nbsp;&nbsp;<font name='{F_MED}'>{_t(e['title'])}</font>. {_t(e['detail'])}", S_BODY))
        el.append(Spacer(1, 3))
    u = snapshot.get("usage") or {}
    pl = (snapshot.get("machine") or {}).get("plate") or {}
    rows = []
    if u.get("idle_pct") is not None:
        rows.append(("Al ralentí", f"{_n(u['idle_pct'], 0)} % de su vida ({_n(u.get('idle_hours'), 0)} h, "
                                   f"{_n(u.get('idle_fuel_l'), 0)} L)"))
    if u.get("fuel_per_hour") is not None:
        rows.append(("Consumo medio de vida", f"{_n(u['fuel_per_hour'], 1)} L/h"))
    if u.get("avg_rpm") is not None:
        rows.append(("Régimen medio de vida", f"{_n(u['avg_rpm'], 0)} rpm"))
    if u.get("hours_per_year") is not None:
        rows.append(("Uso anual", f"{_n(u['hours_per_year'], 0)} h/año"))
    if u.get("cleared_min") is not None:
        rows.append(("Último borrado de averías", f"{_n(u['cleared_min'] / 60, 1)} engine hours ago" if _LANG == "en"
                     else f"hace {_n(u['cleared_min'] / 60, 1)} h de motor"))
    if u.get("mil_min"):
        rows.append(("Con testigo de avería encendido", f"{_n(u['mil_min'] / 60, 1)} h"))
    if m.get("vin"):
        rows.append(("VIN", m["vin"]))
    for k, lbl in (("serial", "Placa · nº de serie"), ("year", "Placa · año"), ("hours", "Cuadro · horas"), ("km", "Cuadro · km")):
        if pl.get(k) is not None:
            rows.append((lbl, _n(pl[k], 0) if isinstance(pl[k], (int, float)) and k != "year" else str(pl[k])))
    if rows:
        el.append(_section("Uso y procedencia"))
        ut = Table([[Paragraph(_t(k), S_SMALL), Paragraph(_t(v), S_BODY)] for k, v in rows], colWidths=[60 * mm, 116 * mm])
        ut.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        el.append(ut)
    mods = snapshot.get("modifications", {})
    if mods.get("findings"):
        el.append(_section("Modificaciones detectadas"))
        for f in mods["findings"]:
            el.append(Paragraph(f"<font color='#C63A31'>!</font>&nbsp;&nbsp;<font name='{F_MED}'>{_t(f['title'])}</font>. "
                                f"{_t(f['detail'])}", S_BODY))

    # Mediciones
    trend = snapshot.get("trend") or {}
    charts = [("hyd_oil_temp_c", "Aceite hidráulico", "°C", 1, 2, 85), ("coolant_c", "Refrigerante", "°C", 1, 2, 100),
              ("oil_pressure_kpa", "Presión de aceite", "bar", 0.01, 2, 2.5), ("rpm", "Régimen motor", "rpm", 1, 0, None)]
    charts = [c for c in charts if c[0] in trend and len(trend[c[0]].get("v", [])) > 2]
    if charts:
        el.append(_section("Mediciones registradas"))
        cells = [_trend_chart(trend[k], lbl, u, f, d, lim) for k, lbl, u, f, d, lim in charts]
        rows = [cells[i:i + 2] + [""] * (2 - len(cells[i:i + 2])) for i in range(0, len(cells), 2)]
        ct = Table(rows, colWidths=[88 * mm, 88 * mm])
        ct.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        el.append(ct)
    live = snapshot.get("live") or {}
    if live:
        rows, row = [], []
        for v in live.values():
            val, unit = (v["value"] / 100, "bar") if v["unit"] == "kPa" else (v["value"], v["unit"])
            shown = v.get("text") or f"{_n(val, 2)} {unit}"
            mark = " ·  aprendida" if v.get("learned") else ""
            row.append(Paragraph(f"<font color='#8B9099'>{_t(v['label'])}{_t(mark)}</font><br/>"
                                 f"<font name='{F_MED}' size='9.5'>{shown}</font>", S_SMALL))
            if len(row) == 4:
                rows.append(row)
                row = []
        if row:
            rows.append(row + [""] * (4 - len(row)))
        lt = Table(rows, colWidths=[44 * mm] * 4)
        lt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("TOPPADDING", (0, 0), (-1, -1), 5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        el += [Spacer(1, 4), Paragraph(_spaced("Últimos valores"), S_LABEL), Spacer(1, 3), lt]

    # Mantenimiento
    maint = snapshot.get("maintenance") or {}
    if maint.get("items"):
        el.append(_section(f"Mantenimiento según horas ({_n(maint['hours_basis'], 0)} h)"))
        rows = [[Paragraph(_spaced(x), S_LABEL) for x in ("Operación", "Cada", "Próximo a", "Faltan", "Coste")[:5 if money else 4]]]
        for it in maint["items"]:
            from .report_en import MAINT_EN
            iname = MAINT_EN.get(it.get("id"), it["name"]) if _LANG == "en" else it["name"]
            rows.append([Paragraph(iname, S_SMALL), Paragraph(f"{_n(it['every_h'], 0)} h", S_SMALL),
                         Paragraph(f"{_n(it['next_due_h'], 0)} h", S_SMALL),
                         Paragraph(f"<font color='{'#B3741A' if it['soon'] else '#4C5159'}'>{_n(it['remaining_h'], 0)} h</font>", S_SMALL),
                         Paragraph(f"{_n(it['cost_min_eur'], 0)} – {_n(it['cost_max_eur'], 0)} €", S_SMALL)][:5 if money else 4])
        mt = Table(rows, colWidths=[72 * mm, 22 * mm, 26 * mm, 22 * mm, 34 * mm][:5 if money else 4], repeatRows=1)
        mt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 3)]))
        el.append(mt)

    # Prueba de bombas
    pt = snapshot.get("pump_test") or {}
    res = pt.get("result") or {}
    if res.get("checks"):
        el.append(_section("Prueba de bombas hidráulicas"))
        col = {"ok": OK, "justa": WARN, "mal": DANGER}.get(res["verdict"], INK3)
        el.append(Paragraph(f"<font color='{col.hexval()}'>{_t(res['label'])}</font>",
                            ParagraphStyle("pv", fontName=F_MED, fontSize=12, leading=15)))
        el.append(Spacer(1, 4))
        st_txt = {"ok": "Bien", "justa": "Justa", "baja": "Baja", "alta": "Alta"}
        st_col = {"ok": "#23855D", "justa": "#B3741A", "baja": "#C63A31", "alta": "#C63A31"}
        rows = [[Paragraph(_spaced(_t(x)), S_LABEL) for x in ("Paso", "Canal", "Lectura", "Referencia", "Estado", "Fuente")]]
        for c in res["checks"]:
            ref = f"{c['range'][0]}-{c['range'][1]} bar" if c.get("range") else f"{_n(c.get('nominal'), 0)} bar"
            if c.get("deviation_pct") is not None:
                ref += f" ({c['deviation_pct']:+.0f} %)"
            rows.append([Paragraph(_t(c["title"]), S_SMALL), Paragraph(_t(c["label"]), S_SMALL),
                         Paragraph(f"{_n(c['value'], 1 if c['channel'] == 'pilot_bar' else 0)} bar", S_SMALL),
                         Paragraph(ref, S_SMALL),
                         Paragraph(f"<font color='{st_col.get(c['status'], '#4C5159')}'>{_t(st_txt.get(c['status'], c['status']))}</font>", S_SMALL),
                         Paragraph(_t({"centralita": "centralita", "manometro": "manómetro"}.get(c["source"], c["source"])), S_SMALL)])
        pt_t = Table(rows, colWidths=[52 * mm, 24 * mm, 24 * mm, 36 * mm, 18 * mm, 22 * mm], repeatRows=1)
        pt_t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 3)]))
        el.append(pt_t)
        notes = [res["comparison"]["text"]] if res.get("comparison") else []
        notes.append(res.get("note", ""))
        notes.append("Referencias del manual de la máquina." if pt.get("spec_source") == "manual"
                     else f"Referencias orientativas ({pt.get('spec_note', '')}): confirmar con el manual de la máquina.")
        el.append(Spacer(1, 4))
        el.append(Paragraph(_t(" ".join(n for n in notes if n)), S_SMALL))
        if res.get("faults"):
            el.append(Paragraph(_t("Lo que sale de la prueba aparece en Averías con su procedimiento y coste." if money else
                                   "Lo que sale de la prueba aparece en Averías con su procedimiento."), S_SMALL))

    # Averías
    el.append(_section("Averías"))
    for d in snapshot["dtcs"]:
        sc = SEV[d["severity"]]
        parts = "; ".join(f"{p['nombre']} ({_n(p['min'], 0)}–{_n(p['max'], 0)} €)" if money else p["nombre"]
                          for p in d["parts"]) or _t("No requiere piezas")
        from . import report_en as EN
        sev_txt = (EN.SEV_EN if _LANG == "en" else SEV_TXT)[d["severity"]]
        kind_txt = (EN.KIND_EN if _LANG == "en" else KIND_TXT).get(d.get("kind"), _t("ACTIVA") if d["active"] else _t("HISTÓRICA"))
        d_name = EN.dtc_name(d) if _LANG == "en" else d["name"]
        d_fmi = EN.fmi_text(d) if _LANG == "en" else d["fmi_text"]
        rows = [
            [Paragraph(f"<font name='{F_SEMI}' color='{sc.hexval()}' size='6.6'>{_spaced(sev_txt)}</font>"
                       f"&nbsp;&nbsp;&nbsp;<font color='#8B9099' size='7'>{d['code']} · "
                       f"{kind_txt} · {_t(d['source_name'])}</font>", S_BODY)],
            [Paragraph(f"<font name='{F_MED}' size='10.5'>{d_name}</font><br/><font color='#4C5159'>{d_fmi}</font>", S_BODY)],
        ]
        if d.get("warning"):
            rows.append([Paragraph(f"<font color='#C63A31' name='{F_MED}'>{d['warning']}</font>", S_BODY)])
        fz = d.get("freeze") or {}
        if fz:
            bits = [f"{_n(fz['rpm'], 0)} rpm" if "rpm" in fz else "", f"refrigerante {_n(fz['coolant_c'], 0)} °C" if "coolant_c" in fz else "",
                    f"carga {_n(fz['load_pct'], 0)} %" if "load_pct" in fz else "", f"sobrealim. {_n(fz['boost_kpa'] / 100, 2)} bar" if "boost_kpa" in fz else "",
                    f"{_n(fz['speed_kmh'], 0)} km/h" if fz.get("speed_kmh") else ""]
            rows.append([Paragraph(f"<font color='#8B9099'>{_t('Cuando saltó:')}</font> " + _t(" · ".join(b for b in bits if b)), S_SMALL)])
        if d["causes"]:
            rows.append([Paragraph(f"<font color='#8B9099'>{_t('Causas probables:')}</font> " + "; ".join(d["causes"]), S_SMALL)])
        rows.append([Paragraph(f"<font color='#8B9099'>{_t('Procedimiento:')}</font> "
                               + "  ".join(f"<b>{i + 1}</b>. {x}" for i, x in enumerate(d["steps"])), S_SMALL)])
        rows.append([Paragraph(f"<font color='#8B9099'>{_t('Piezas:')}</font> {parts} · <font color='#8B9099'>{_t('Mano de obra:')}</font> "
                               f"{_n(d['labour_hours'])} h · <font color='#8B9099'>{_t('Dificultad:')}</font> {d['difficulty']}/5"
                               + (f" · <font name='{F_MED}' color='#A88445'>{_t('Recambio alternativo')} {_n(d['cost_min_eur'], 0)} € · "
                                  f"{_t('original')} {_n(d['cost_max_eur'], 0)} €</font>" if money else ""), S_SMALL)])
        tb = Table(rows, colWidths=[176 * mm])
        tb.setStyle(TableStyle([("LINEBEFORE", (0, 0), (0, -1), 2, sc if d["active"] else LINE),
                                ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("BACKGROUND", (0, 0), (-1, -1), PAPER2)]))
        el += [KeepTogether(tb), Spacer(1, 6)]

    # Revisión visual (de la app): vale la última marca de cada punto
    journal = snapshot.get("journal") or []
    rev: dict[str, dict] = {}
    for j in sorted([j for j in journal if j.get("type") == "revision" and j.get("item")], key=lambda j: str(j.get("at", ""))):
        rev[j["item"]] = j
    if rev:
        import base64
        import io as _io
        from reportlab.platypus import Image as RLImage
        word = {"bien": "Bien", "regular": "Regular", "mal": "Mal"}
        colr = {"bien": OK, "regular": WARN, "mal": DANGER}
        order = {"mal": 0, "regular": 1, "bien": 2}
        items = sorted(rev.values(), key=lambda j: order.get(j.get("estado"), 3))
        el.append(_section("Revisión visual"))
        n_bad = sum(1 for j in items if j.get("estado") == "mal")
        n_reg = sum(1 for j in items if j.get("estado") == "regular")
        el.append(Paragraph(_t(f"{len(items)} puntos revisados: {n_bad} mal, {n_reg} regular, "
                               f"{len(items) - n_bad - n_reg} bien."), S_SMALL))
        el.append(Spacer(1, 4))
        rows = []
        for j in items:
            st = j.get("estado")
            pic = ""
            if j.get("image"):
                try:
                    pic = RLImage(_io.BytesIO(base64.b64decode(j["image"])))
                    ratio = pic.imageHeight / max(1, pic.imageWidth)
                    pic.drawWidth, pic.drawHeight = 34 * mm, 34 * mm * ratio
                except Exception:  # noqa: BLE001
                    pic = ""
            rows.append([Paragraph(f"<font name='{F_MED}'>{_t(j['item'])}</font>"
                                   + (f"<br/><font color='#4C5159'>{j.get('text')}</font>" if j.get("text") else ""), S_BODY),
                         Paragraph(f"<font color='{colr.get(st, INK3).hexval()}' name='{F_SEMI}'>"
                                   f"{_t(word.get(st, st or ''))}</font>", S_BODY), pic])
        rt = Table(rows, colWidths=[110 * mm, 26 * mm, 40 * mm])
        rt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 4),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        el.append(rt)

    # Fotos y notas del taller (de la app)
    if [j for j in journal if j.get("type") in ("nota", "foto")]:
        import base64
        import io as _io
        from reportlab.platypus import Image as RLImage
        el.append(_section("Fotos y notas del taller"))
        for n in [j for j in journal if j.get("type") == "nota"]:
            el.append(Paragraph(f"<font color='#8B9099'>{n.get('by', '')} · {str(n.get('at', ''))[:16].replace('T', ' ')}</font><br/>"
                                f"{n.get('text', '')}", S_BODY))
            el.append(Spacer(1, 4))
        cells = []
        for ph in [j for j in journal if j.get("type") == "foto" and j.get("image")][:9]:
            try:
                img = RLImage(_io.BytesIO(base64.b64decode(ph["image"])))
                ratio = img.imageHeight / max(1, img.imageWidth)
                img.drawWidth, img.drawHeight = 56 * mm, 56 * mm * ratio
                cells.append([img, Paragraph(ph.get("text") or "", S_SMALL)])
            except Exception:  # noqa: BLE001
                continue
        if cells:
            rows = [cells[i:i + 3] for i in range(0, len(cells), 3)]
            grid = Table([[c if c else "" for c in r] + [""] * (3 - len(r)) for r in rows], colWidths=[59 * mm] * 3)
            grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
            el.append(grid)

    # Centralitas
    el.append(_section("Unidades de control"))
    rows = [[Paragraph(_spaced(x), S_LABEL) for x in ("Dir.", "Unidad", "Software / calibración", "Horas", "Act.", "Hist.")]]
    for e in snapshot["ecus"]:
        sw = list(e.get("software") or []) + [f"{c['cal_id']} · CVN {c['cvn']}" for c in e.get("calibrations") or []]
        rows.append([Paragraph(e["address_hex"], S_SMALL), Paragraph(_t(e["name"]), S_SMALL),
                     Paragraph("<br/>".join(sw) or "—", S_SMALL), Paragraph(_n(e.get("engine_hours")), S_SMALL),
                     Paragraph(str(e["active_dtcs"]), S_SMALL), Paragraph(str(e["history_dtcs"]), S_SMALL)])
    et = Table(rows, colWidths=[20 * mm, 50 * mm, 62 * mm, 20 * mm, 12 * mm, 12 * mm], repeatRows=1)
    et.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 4)]))
    el.append(et)

    el += [Spacer(1, 12), Paragraph(
        _t("Importes orientativos (recambio alternativo – original, más mano de obra). Verificar referencias por número de serie.")
        + f" {m.get('brand_note') or ''}", S_SMALL),
        Paragraph(f"{_t('Generado el')} {datetime.now().strftime('%d/%m/%Y %H:%M')}.", S_SMALL)]

    # Firma: el informe lo revisa y lo firma una persona
    emp = company(snapshot)
    sig = Table([[Paragraph(f"{_t('Revisado por')}<br/><font name='{F_MED}' size='10'>{emp.get('firma') or ''}</font>", S_SMALL),
                  Paragraph(f"{_t('Fecha')}<br/><font name='{F_MED}' size='10'>{datetime.now().strftime('%d/%m/%Y')}</font>", S_SMALL),
                  Paragraph(_t("Firma"), S_SMALL)]], colWidths=[70 * mm, 40 * mm, 66 * mm], rowHeights=[22 * mm])
    sig.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEABOVE", (0, 0), (-1, 0), 0.6, INK3),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    el += [Spacer(1, 18), KeepTogether(sig)]

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm,
                            topMargin=38 * mm, bottomMargin=18 * mm, title="Informe Medikktion",
                            author="Medikktion")
    doc.build(el, onFirstPage=lambda c, d: _header(c, d, snapshot), onLaterPages=lambda c, d: _header(c, d, snapshot))
    return path
