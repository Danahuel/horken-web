"""Aprendizaje guiado: se generan los mensajes propios de una trituradora con valores conocidos y se
comprueba que, con lo que apuntaría el mecánico, se encuentra el byte, la escala y el bit correctos."""
import math

from medikktion import aprendizaje, collector


def _frames(seconds=80.0, step=0.2):
    """Mensaje 0xFF31 de 0x28: rpm×10 (2 bytes LE), bits rotor/inverso, reductora +40 y un contador."""
    out, truth = [], []
    t, tick = 1000.0, 0
    while t < 1000 + seconds:
        ph = (t - 1000) % 40
        on = ph < 28
        rev = on and 17 < ph < 19.5
        rpm = 39 * (0.72 + 0.1 * math.sin(t / 3)) if on else 0.0
        temp = 64 + 4 * math.sin(t / 20)
        data = round(rpm * 10).to_bytes(2, "little") + bytes([(1 if on else 0) | (2 if rev else 0), int(temp + 40),
                                                              tick % 256, 0xFF, 0xFF, 0xFF])
        out.append((t, 0xFF31, 0x28, data))
        out.append((t, 0xFF10, 0x00, bytes([tick % 256, 0x55, 0x10, 0x20, 0xFF, 0xFF, 0xFF, 0xFF])))  # ruido
        truth.append((t, rpm, temp, on))
        t += step
        tick += 1
    return out, truth


def _at(truth, t):
    return min(truth, key=lambda x: abs(x[0] - t))


def test_learn_value_rotor_rpm():
    frames, truth = _frames()
    marks = [{"t": t, "value": round(_at(truth, t)[1], 1)} for t in (1003.0, 1011.0, 1022.0, 1034.0)]
    best = aprendizaje.learn_value(frames, marks)[0]
    assert (best["pgn"], best["sa"], best["byte"], best["len"]) == (0xFF31, 0x28, 0, 2)
    assert best["escala"] == 0.1 and best["offset"] == 0


def test_learn_value_temperature_with_offset():
    frames, truth = _frames()
    marks = [{"t": t, "value": int(_at(truth, t)[2])} for t in (1002.0, 1020.0, 1045.0, 1065.0)]
    best = aprendizaje.learn_value(frames, marks)[0]
    assert (best["pgn"], best["byte"], best["len"]) == (0xFF31, 3, 1)
    assert best["escala"] == 1.0 and best["offset"] == -40


def test_learn_state_rotor_on_bit():
    frames, _ = _frames()
    wins = [{"t0": 1000.5, "t1": 1027.5, "on": True}, {"t0": 1028.5, "t1": 1039.5, "on": False},
            {"t0": 1040.5, "t1": 1067.5, "on": True}, {"t0": 1068.5, "t1": 1079.5, "on": False}]
    best = aprendizaje.learn_state(frames, wins)[0]
    assert (best["pgn"], best["byte"], best.get("bit")) == (0xFF31, 2, 0)
    assert aprendizaje.state_value(best, bytes([0, 0, 1, 0])) == 1.0


def test_learned_signal_appears_live(tmp_path, monkeypatch):
    monkeypatch.setattr(aprendizaje, "SENALES_DIR", tmp_path)
    st = collector.MachineState()
    sig = {"pgn": 0xFF31, "sa": 0x28, "byte": 0, "len": 2, "orden": "little", "escala": 0.1, "offset": 0,
           "nombre": "Régimen del rotor", "unidad": "rpm", "tipo": "valor"}
    aprendizaje.save_signal(st.machine_info(), "regimen_rotor", sig, folder=tmp_path)
    st.learned_profiles = aprendizaje.load_profiles(tmp_path)
    st.process(0x18FF3128, (285).to_bytes(2, "little") + bytes([1, 105, 0, 0xFF, 0xFF, 0xFF]))
    live = st.snapshot()["live"]["sig.regimen_rotor"]
    assert live["value"] == 28.5 and live["unit"] == "rpm" and live["learned"]
    assert st.ecus[0x28]["proprietary_msgs"] == 1


def test_learn_session_needs_on_and_off():
    ls = aprendizaje.LearnSession("Rotor en marcha", "", "estado")
    ls.set_state(True)
    assert not ls.ready()[0]
    ls.set_state(False)
    assert ls.ready()[0]
