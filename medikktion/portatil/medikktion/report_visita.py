"""Resumen de una visita: varias máquinas del mismo cliente en una sola hoja.

Va delante de los informes de cada máquina en el mismo correo. Las máquinas se
ordenan de peor a mejor estado para que el cliente vea primero lo urgente.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import report as R


def _row_health(snap: dict) -> int:
    try:
        return int(R._health(snap)["score"])
    except Exception:  # noqa: BLE001
        return 0


def _urgent(snap: dict) -> str:
    act = sorted((d for d in snap.get("dtcs", []) if d.get("active")), key=lambda d: -(d.get("severity") or 0))
    if not act:
        return R._t("Sin averías activas")
    d = act[0]
    more = len(act) - 1
    return f"{R._t(d.get('name') or d.get('code'))}" + (f" (+{more})" if more > 0 else "")


def build_visit_pdf(snaps: list[dict], path: str | Path, title: str = "", lang: str = "es") -> Path:
    R._LANG = "en" if (lang or "").lower().startswith("en") else "es"
    path = Path(path)
    snaps = sorted(snaps, key=_row_health)
    money = all(R.show_prices(s) for s in snaps)
    title = title or R._t("Visita")
    when = datetime.now().strftime("%d/%m/%Y")
    el = [Paragraph(R._spaced("Resumen de la visita"), R.S_LABEL), Spacer(1, 3),
          Paragraph(title, ParagraphStyle("vt", fontName=R.F_LIGHT, fontSize=24, leading=28, textColor=R.INK)),
          Spacer(1, 3),
          Paragraph(f"{len(snaps)} {R._t('máquinas leídas')} · {when}"
                    + (f" · {R._t(snaps[0].get('operator'))}" if snaps and snaps[0].get("operator") else ""), R.S_SMALL),
          Spacer(1, 10)]

    bad = sum(1 for s in snaps if _row_health(s) < 65)
    act = sum(s["summary"]["active_dtcs"] for s in snaps)
    cmin = sum(s["summary"].get("repair_cost_min_eur") or 0 for s in snaps)
    cmax = sum(s["summary"].get("repair_cost_max_eur") or 0 for s in snaps)
    kp = [[Paragraph(R._spaced(x), R.S_LABEL) for x in
           ("Máquinas", "Necesitan atención", "Averías activas", "Coste estimado")[:4 if money else 3]],
          [Paragraph(str(len(snaps)), ParagraphStyle("k1", fontName=R.F_LIGHT, fontSize=18, leading=22)),
           Paragraph(str(bad), ParagraphStyle("k2", fontName=R.F_LIGHT, fontSize=18, leading=22,
                                              textColor=R.WARN if bad else R.OK)),
           Paragraph(str(act), ParagraphStyle("k3", fontName=R.F_LIGHT, fontSize=18, leading=22,
                                              textColor=R.WARN if act else R.OK)),
           Paragraph(f"{R._n(cmin, 0)} - {R._n(cmax, 0)} €",
                     ParagraphStyle("k4", fontName=R.F_LIGHT, fontSize=14, leading=22))][:4 if money else 3]]
    kt = Table(kp, colWidths=[34 * mm, 44 * mm, 40 * mm, 58 * mm] if money else [58 * mm, 60 * mm, 58 * mm])
    kt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), R.PAPER2), ("TOPPADDING", (0, 0), (-1, 0), 8),
                            ("BOTTOMPADDING", (0, 1), (-1, 1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 10)]))
    el += [kt, R._section("Máquinas, de la más urgente a la mejor")]

    hdr = ["Máquina", "Horas", "Estado", "Activas", "Lo más importante"] + (["Coste"] if money else [])
    rows = [[Paragraph(R._t(h).upper(), R.S_LABEL) for h in hdr]]
    for s in snaps:
        m = s["machine"]
        h = _row_health(s)
        col = R.OK if h >= 85 else R.GOLD if h >= 65 else R.WARN if h >= 40 else R.DANGER
        name = f"<font name='{R.F_MED}'>{(m.get('brand_name') or '').split(' (')[0]} {m.get('model') or ''}</font>" \
               f"<br/><font size='7' color='{R.INK3.hexval()}'>{R._t('nº')} {m.get('serial') or '-'}</font>"
        r = [Paragraph(name, R.S_BODY),
             Paragraph(R._n(s.get("tamper", {}).get("reported_hours"), 0), R.S_BODY),
             Paragraph(f"<font color='{col.hexval()}' name='{R.F_MED}'>{h}</font>", R.S_BODY),
             Paragraph(str(s["summary"]["active_dtcs"]), R.S_BODY),
             Paragraph(_urgent(s), R.S_SMALL)]
        if money:
            lo, hi = s["summary"].get("repair_cost_min_eur") or 0, s["summary"].get("repair_cost_max_eur") or 0
            r.append(Paragraph(f"{R._n(lo, 0)} - {R._n(hi, 0)} €" if hi else "-", R.S_SMALL))
        rows.append(r)
    widths = [44 * mm, 16 * mm, 17 * mm, 17 * mm, 50 * mm, 32 * mm] if money else [50 * mm, 18 * mm, 18 * mm,
                                                                                    18 * mm, 72 * mm]
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, R.LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    el.append(t)
    el += [Spacer(1, 10), Paragraph(R._t("El estado va de 0 a 100: desde 85 está bien, por debajo de 65 conviene "
                                         "revisarla. El detalle de cada máquina va en su propio informe adjunto."),
                                    R.S_SMALL)]

    ref = {"session_id": title}
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm,
                            topMargin=38 * mm, bottomMargin=18 * mm, title=title)
    doc.build(el, onFirstPage=lambda c, d: R._header(c, d, ref), onLaterPages=lambda c, d: R._header(c, d, ref))
    return path
