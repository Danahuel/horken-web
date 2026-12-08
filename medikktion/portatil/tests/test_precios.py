"""Botón «Precios»: el informe sale con o sin importes según la lectura."""
import time

import can
from pypdf import PdfReader

from medikktion import collector, report, simulator


def _snap(scenario="terex820"):
    ch = f"precios-{scenario}"
    mbus, tbus = can.Bus(interface="virtual", channel=ch), can.Bus(interface="virtual", channel=ch)
    sim = simulator.SimulatedMachine(mbus, scenario)
    st = collector.MachineState(simulator.SCENARIOS[scenario]["machine_class"])
    sess = collector.DiagnosticSession(tbus, st)
    sim.start(); sess.start()
    try:
        time.sleep(1.3)
        sess.request_all()
        time.sleep(1.5)
        st.show_prices = False
        hidden = st.snapshot()
        st.show_prices = True
        shown = st.snapshot()
    finally:
        sess.stop(); sim.stop(); mbus.shutdown(); tbus.shutdown()
    return hidden, shown


def _text(path):
    return "".join(p.extract_text() for p in PdfReader(str(path)).pages)


def test_pdf_without_prices_has_no_euros(tmp_path):
    hidden, shown = _snap()
    assert hidden["show_prices"] is False and shown["show_prices"] is True
    for lang in ("es", "en"):
        with_p = _text(report.build_pdf(shown, tmp_path / f"con-{lang}.pdf", lang=lang))
        without = _text(report.build_pdf(hidden, tmp_path / f"sin-{lang}.pdf", lang=lang))
        assert "€" in with_p
        assert "€" not in without
        assert "4364" in without          # las averías siguen saliendo, solo sin importes
