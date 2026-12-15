"""Prueba de conexión en modo escucha y resumen de visita."""
import threading
import time

import can

from medikktion import lectores


def _opener_with_machine(speed_ok: int, channel: str):
    """Simula una máquina que solo «se oye» a una velocidad."""
    def opener(tipo, canal, bitrate, listen_only=False):
        assert listen_only, "la prueba de conexión debe abrir en modo escucha"
        bus = can.Bus(interface="virtual", channel=channel)
        if bitrate == speed_ok:
            tx = can.Bus(interface="virtual", channel=channel)

            def talk():
                for i in range(40):
                    tx.send(can.Message(arbitration_id=0x0CF00400 | (i % 2) * 0x3D, data=bytes(8), is_extended_id=True))
                    time.sleep(0.01)
                tx.shutdown()
            threading.Thread(target=talk, daemon=True).start()
        return bus
    return opener


def test_probe_finds_500k_in_listen_only():
    r = lectores.probe("slcan", "COM9", secs=0.6, opener=_opener_with_machine(500000, "p500"))
    assert r["ok"] and r["bitrate"] == 500000
    assert [p["estado"] for p in r["pasos"]] == ["ok", "ok", "ok"]


def test_probe_silent_machine_gives_tips():
    r = lectores.probe("slcan", "COM9", secs=0.2, opener=_opener_with_machine(0, "psil"))
    assert not r["ok"] and r["consejos"]
    assert any("tornillo 7" in c for c in r["consejos"])


def test_probe_cannot_open():
    def bad(*a, **k):
        raise OSError("acceso denegado")
    r = lectores.probe("slcan", "COM9", opener=bad)
    assert not r["ok"] and "COM9" in r["pasos"][0]["texto"]


def test_visit_pdf(tmp_path):
    from medikktion import demos  # noqa: F401
    import json
    from pathlib import Path
    from medikktion.report_visita import build_visit_pdf
    demo = Path(__file__).resolve().parents[2] / "app" / "assets" / "demo"
    snaps = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(demo.glob("*.json"))[:3]]
    snaps = [s.get("session", s) if "machine" not in s else s for s in snaps]
    snaps = [s for s in snaps if "machine" in s and "summary" in s]
    assert snaps
    out = build_visit_pdf(snaps, tmp_path / "v.pdf", "Planta de prueba")
    assert out.stat().st_size > 2000


def test_enchufes(tmp_path):
    import base64
    from medikktion import enchufes
    enchufes.FOTOS = tmp_path
    assert enchufes.info("Caterpillar", "MH3024")["tipo"] == "cat9"
    assert enchufes.info("CAT", "")["tipo"] == "cat9"
    assert enchufes.info("Vermeer", "HG4000")["tipo"] == "j1939"
    assert enchufes.info("DAF", "LF 55")["tipo"] == "obd2"
    assert enchufes.info("", "", "camion")["tipo"] == "obd2"
    r = enchufes.save_photo("Sennebogen", "830", "data:image/jpeg;base64," + base64.b64encode(b"x" * 50).decode(),
                            "debajo del asiento", "j1939")
    assert r["confirmado"] and r["donde"] == "debajo del asiento" and r["foto"].endswith(".jpg")
