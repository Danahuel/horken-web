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


def send_report(smtp: dict, recipients: list[str], snapshot: dict, pdf_path: Path) -> None:
    recipients = sorted({r.strip() for r in recipients if r and "@" in r})
    if not recipients:
        raise ValueError("No hay destinatarios")
    m, s, t = snapshot["machine"], snapshot["summary"], snapshot["tamper"]
    msg = EmailMessage()
    msg["Subject"] = (f"[Medikktion] {m.get('brand_name')} {m.get('model')} {m.get('serial')} · "
                      f"{s['active_dtcs']} averías activas · {t['label']}")
    msg["From"] = smtp.get("from") or smtp["user"]
    msg["To"] = ", ".join(recipients)
    lines = [f"Máquina: {m.get('brand_name')} {m.get('model')} · Nº serie {m.get('serial')}",
             f"Horas marcadas: {t.get('reported_hours')} · {t['label']} ({t['score']}/100)",
             f"Averías activas: {s['active_dtcs']} · históricas: {s['history_dtcs']}",
             *([f"Coste estimado: {s['repair_cost_min_eur']} – {s['repair_cost_max_eur']} €"]
               if snapshot.get("show_prices") is not False else []), ""]
    for d in snapshot["dtcs"]:
        if d["active"]:
            lines.append(f"[{d['severity']}/5] {d['code']} {d['name']}: {d['fmi_text']} ({d['source_name']})")
    lines += ["", "Informe completo en el PDF adjunto."]
    msg.set_content("\n".join(lines))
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
