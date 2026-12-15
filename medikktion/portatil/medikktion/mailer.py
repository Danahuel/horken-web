"""Envío del informe por email (SMTP, gratis, sin plan de pago de Firebase).

Por defecto, el correo de tu dominio en Hostinger:
    host smtp.hostinger.com · puerto 465 (SSL) · usuario = la dirección completa ·
    contraseña = la del buzón (hPanel → Correos → Cuentas de correo).
También vale Gmail (smtp.gmail.com, 587, contraseña de aplicación) u otro servidor.
"""
from __future__ import annotations

import smtplib
from email.message import EmailMessage
from pathlib import Path


PROVIDERS = {
    "hostinger": {"host": "smtp.hostinger.com", "port": 465},
    "gmail": {"host": "smtp.gmail.com", "port": 587},
}


def guess_provider(email: str) -> dict:
    """Gmail si la dirección es de Gmail; si no, se supone el correo del dominio en Hostinger."""
    dom = (email or "").rsplit("@", 1)[-1].lower()
    return PROVIDERS["gmail"] if dom in ("gmail.com", "googlemail.com") else PROVIDERS["hostinger"]


def connect(smtp: dict, timeout: int = 30) -> smtplib.SMTP:
    """Abre la conexión y entra. Puerto 465 → SSL directo (Hostinger); otro → STARTTLS (587, Gmail)."""
    host = smtp.get("host") or PROVIDERS["hostinger"]["host"]
    port = int(smtp.get("port") or (465 if "hostinger" in host else 587))
    if port == 465:
        s = smtplib.SMTP_SSL(host, port, timeout=timeout)
    else:
        s = smtplib.SMTP(host, port, timeout=timeout)
        s.starttls()
    s.login(smtp["user"], smtp["password"])
    return s


def _machine(snapshot: dict) -> str:
    m = snapshot.get("machine", {})
    return f"{(m.get('brand_name') or '').split(' (')[0]} {m.get('model') or ''}".strip() or "la máquina"


def report_subject(snapshot: dict) -> str:
    m = snapshot.get("machine", {})
    return f"Informe {_machine(snapshot)}" + (f" (nº {m['serial']})" if m.get("serial") else "")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def report_body(snaps: list[dict], visit: str = "") -> str:
    """Texto del correo, escrito como lo escribiría una persona."""
    first = snaps[0]
    emp = {"nombre": "Medikktion", **{k: v for k, v in (first.get("empresa") or {}).items() if v}}
    who = first.get("operator") or ""
    money = all(x.get("show_prices") is not False for x in snaps)
    if len(snaps) == 1:
        s, m = first, first.get("machine", {})
        act = s["summary"]["active_dtcs"]
        intro = (f"Te mando el informe de la {_machine(s)}"
                 + (f" (nº de serie {m['serial']})" if m.get("serial") else "") + ".")
        if act == 0:
            res = "No tiene averías activas."
        else:
            names = [d["name"] for d in s["dtcs"] if d.get("active")][:3]
            res = (f"Tiene {_plural(act, 'avería')} activa{'s' if act != 1 else ''}: " + "; ".join(names)
                   + ("..." if act > 3 else "") + ".")
            hi = s["summary"].get("repair_cost_max_eur")
            if money and hi:
                res += (f" La reparación saldría más o menos entre {s['summary']['repair_cost_min_eur']:,.0f} y "
                        f"{hi:,.0f} €.").replace(",", ".")
        hours = (s.get("tamper") or {}).get("reported_hours")
        if hours:
            res += f" Marca {hours:,.0f} horas.".replace(",", ".")
        body = [intro, "", res]
    else:
        intro = (f"Te mando el resumen de la visita{f' ({visit})' if visit else ''} "
                 f"con las {len(snaps)} máquinas que leímos.")
        lines = []
        for s in snaps:
            act = s["summary"]["active_dtcs"]
            lines.append(f"- {_machine(s)}: " + ("sin averías activas" if not act else
                                                 f"{_plural(act, 'avería')} activa{'s' if act != 1 else ''}"))
        body = [intro, "", *lines, "",
                "Delante va una hoja con todas, de la más urgente a la mejor, y detrás el informe de cada una."]
    body += ["", "Todo el detalle está en el PDF. Cualquier duda, contesta a este correo o llámame.", "",
             "Un saludo,", who or emp["nombre"]]
    if who and emp["nombre"] != who:
        body.append(emp["nombre"])
    if emp.get("telefono"):
        body.append(emp["telefono"])
    return "\n".join(body)


def send_report(smtp: dict, recipients: list[str], snapshot: dict, pdf_path: Path) -> None:
    recipients = sorted({r.strip() for r in recipients if r and "@" in r})
    if not recipients:
        raise ValueError("No hay destinatarios")
    msg = EmailMessage()
    msg["Subject"] = report_subject(snapshot)
    msg["From"] = smtp.get("from") or smtp["user"]
    msg["To"] = ", ".join(recipients)
    msg.set_content(report_body([snapshot]))
    msg.add_attachment(Path(pdf_path).read_bytes(), maintype="application", subtype="pdf",
                       filename=Path(pdf_path).name)
    with connect(smtp) as s_:
        s_.send_message(msg)


def send_files(smtp: dict, recipients: list[str], subject: str, body: str, files: list[Path]) -> None:
    """Correo con varios PDF adjuntos (informe de una visita con varias máquinas, o reenvío desde el libro)."""
    recipients = sorted({r.strip() for r in recipients if r and "@" in r})
    if not recipients:
        raise ValueError("No hay destinatarios")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp.get("from") or smtp["user"]
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)
    for f in files:
        msg.add_attachment(Path(f).read_bytes(), maintype="application", subtype="pdf", filename=Path(f).name)
    with connect(smtp) as s_:
        s_.send_message(msg)
