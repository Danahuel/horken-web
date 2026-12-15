"""Modo compra: trampas del vendedor y veredicto."""
from medikktion import antifraude as af


def _titles(cks, estado="alerta"):
    return [c["titulo"] for c in cks if c["estado"] == estado]


def test_cold_arrival_is_ok_and_warm_is_flagged():
    t = af.Tracker()
    t.feed("ambient_c", 5, 100.0); t.feed("coolant_c", 8, 100.0); t.feed("rpm", 0, 100.0)
    ck = af.checks(t.to_dict(), [], {}, {}, {}, {})
    assert "Motor frío al llegar" in _titles(ck, "ok")
    t = af.Tracker()
    t.feed("coolant_c", 78, 100.0); t.feed("rpm", 0, 100.0)
    assert "El motor estaba caliente al llegar" in _titles(af.checks(t.to_dict(), [], {}, {}, {}, {}))


def test_fault_that_appears_while_working_and_cleared_codes_mean_no_buy():
    t = af.Tracker()
    t.feed("coolant_c", 10, 0.0); t.feed("rpm", 0, 0.0)
    t.see_dtcs([], 1.0)
    t.feed("rpm", 1500, 60.0); t.feed("coolant_c", 85, 400.0)
    t.see_dtcs([{"active": True, "code": "SPN 3251 FMI 16", "name": "DPF", "source": 0}], 400.0)
    track = t.to_dict()
    assert track["started_at"] == 60.0 and len(track["late_dtcs"]) == 1
    ck = af.checks(track, [], {"cleared_min": 30}, {"verdict": "ok", "checks": 5}, {}, {})
    assert "Averías que aparecen al trabajar" in _titles(ck)
    assert "Le han borrado las averías hace poco" in _titles(ck)
    v = af.veredicto({"verdict": "comprar"}, ck, [])
    assert v["verdict"] == "no_comprar" and v["titulo"] == "NO COMPRAR"
    assert [p["estado"] for p in af.pasos(track)][:2] == ["ok", "ok"]
