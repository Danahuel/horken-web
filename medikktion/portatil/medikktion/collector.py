"""Lectura del bus: agrupa en un estado único todo lo que emiten las centralitas,
venga del protocolo que venga (J1939, UDS, J1587, OBD-II)."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

import can

from collections import deque

from . import analysis, aprendizaje, hidraulica, j1939, kb, seguridad

log = logging.getLogger("medikktion.collector")

COUNTER_KEYS = ("engine_hours", "total_revolutions", "total_fuel_l", "total_km", "total_km_hr",
                "idle_hours", "idle_fuel_l", "mil_km", "cleared_km", "mil_min", "cleared_min")


class MachineState:
    def __init__(self, machine_class: str = "generica", history: list | None = None,
                 previous_software: dict | None = None, labour_rate: float = kb.LABOUR_RATE_EUR_H,
                 dbc=None):
        self.machine_class = machine_class
        self.history = history or []
        self.previous_software = previous_software
        from .pricing import Pricing
        self.pricing = labour_rate if isinstance(labour_rate, Pricing) else Pricing(
            rate=max(float(labour_rate or 0), kb.LABOUR_RATE_EUR_H), machine_class=machine_class)
        self.ecus: dict = {}            # clave: dirección J1939 (int) o texto ("UDS 0x7E0", "J1587 MID 128")
        self.live: dict[str, dict] = {}
        # tipo de lista → {dirección: (testigos, averías)}
        self.dms: dict[str, dict[int, tuple]] = {k: {} for k in set(j1939.DM_KIND.values())}
        self.freeze: dict[tuple, dict] = {}   # (dirección, spn, fmi) → imagen congelada
        self.extra_dtcs: dict[str, list[dict]] = {}   # DTC ya enriquecidos de otros protocolos
        self.protocols: set[str] = set()
        self.notes: list[str] = []
        self.extra_evidence: list[dict] = []
        self.plate: dict = {}           # datos de la placa que escribe el usuario (opcionales)
        self.asking_price: float | None = None   # precio que piden (informe de compra)
        self.show_prices: bool = True             # botón «Precios»: con o sin importes para este cliente
        self.trend: dict[str, dict] = {}
        self._last_trend = 0.0
        self.frames = 0
        self.unknown_pgns: dict[int, int] = {}
        self.lock = threading.Lock()
        self.tp = j1939.TransportReassembler()
        self.dbc = dbc                  # DBC opcional (cantools) para mensajes del fabricante
        # Presiones hidráulicas por CAN (perfiles por máquina) y prueba de bombas guiada
        self.pressure_profiles = hidraulica.load_profiles()
        self.pressure_log: dict[str, deque] = {ch: deque(maxlen=900) for ch in hidraulica.CHANNELS}
        self._pressure_map: dict[tuple, list] = {}
        self._pressure_map_at = 0.0
        self.pressure_profile: str | None = None
        self.pump_test: hidraulica.PumpTest | None = None
        # Datos propios del fabricante: memoria de los últimos minutos para aprender señales
        self.prop_frames: deque = deque(maxlen=150000)
        self.learned_profiles = aprendizaje.load_profiles()
        self._learned_map: dict[tuple, list] = {}
        self._learned_map_at = 0.0
        self.learn: aprendizaje.LearnSession | None = None
        self.cab_codes: list[dict] = []           # códigos que marca la pantalla de la cabina
        from . import antifraude
        self.af = antifraude.Tracker()            # modo compra: cómo estaba al llegar y qué sale trabajando

    @property
    def labour_rate(self):
        """Compatibilidad: los enriquecedores reciben el objeto Pricing completo."""
        return self.pricing

    def _ecu(self, sa) -> dict:
        return self.ecus.setdefault(sa, {"address": sa, "name": j1939.source_name(sa) if isinstance(sa, int) else str(sa),
                                         "protocol": "J1939"})

    # ---------------------------------------------------------------- J1939
    def process(self, can_id: int, data: bytes) -> None:
        jid = j1939.J1939Id.parse(can_id)
        with self.lock:
            self.frames += 1
            if jid.pgn in (0xDA00, 0xDB00):   # ISO-TP de UDS sobre 29 bits: lo gestiona uds.py
                return
            self.protocols.add("J1939")
            self._ecu(jid.source)["last_seen"] = time.time()
            if jid.pgn in (j1939.PGN_TP_CM, j1939.PGN_TP_DT):
                done = self.tp.feed(jid, data)
                if done:
                    self._handle(*done)
                return
            self._handle(jid.pgn, jid.source, bytes(data), can_id)

    def _handle(self, pgn: int, sa: int, data: bytes, can_id: int | None = None) -> None:
        ecu = self._ecu(sa)
        if pgn in j1939.DM_KIND:
            kind = j1939.DM_KIND[pgn]
            self.dms[kind][sa] = j1939.decode_dm(data, sa, active=kind in ("active", "emissions"))
        elif pgn == j1939.PGN_DM4:
            for fr in j1939.decode_dm4(data):
                self.freeze[(sa, fr["spn"], fr["fmi"])] = fr
        elif pgn == j1939.PGN_VI:
            vin = j1939.decode_vin(data)
            if vin:
                ecu["vin"] = vin
        elif pgn == j1939.PGN_DM19:
            ecu["calibrations"] = j1939.decode_dm19(data)
        elif pgn == j1939.PGN_COMPONENT_ID:
            ecu["component"] = j1939.decode_component_id(data)
        elif pgn == j1939.PGN_SOFTWARE_ID:
            ecu["software"] = j1939.decode_software_id(data)
        elif pgn == j1939.PGN_ECU_ID:
            ecu["ecu_id"] = j1939.decode_ecu_id(data)
        elif pgn in j1939.PGN_DECODERS:
            self.set_values(sa, j1939.decode_params(pgn, data))
        elif pgn == j1939.PGN_ADDRESS_CLAIM:
            nm = j1939.decode_name(data)
            if nm:
                ecu["name_info"] = nm
                if nm.get("function_name") and ecu.get("name", "").startswith(("Controlador del fabricante", "Centralita 0x")):
                    ecu["name"] = f"{nm['function_name']} (0x{sa:02X})"
        elif pgn != j1939.PGN_REQUEST:
            if aprendizaje.is_proprietary(pgn):
                ecu["proprietary_msgs"] = ecu.get("proprietary_msgs", 0) + 1
                self.prop_frames.append((time.time(), pgn, sa, data))
                learned = self._try_learned(pgn, sa, data)
                if self._try_pressure(pgn, sa, data) or learned:
                    return
            if not self._try_dbc(pgn, sa, data):
                self.unknown_pgns[pgn] = self.unknown_pgns.get(pgn, 0) + 1

    def _pressure_signals(self) -> dict[tuple, list]:
        """Qué mensajes propios llevan presiones en ESTA máquina (según marca, modelo y serie)."""
        now = time.time()
        if now - self._pressure_map_at < 2 and self._pressure_map_at:
            return self._pressure_map
        self._pressure_map_at = now
        info = self.machine_info()
        m: dict[tuple, list] = {}
        self.pressure_profile = None
        for p in self.pressure_profiles:
            if hidraulica.profile_applies(p, info["brand_key"], info.get("model", ""), info.get("serial", "")):
                for ch, sig in p.get("senales", {}).items():
                    m.setdefault((sig["pgn"], sig["sa"]), []).append((ch, sig))
                self.pressure_profile = p["_file"]
                break
        self._pressure_map = m
        return m

    def _try_pressure(self, pgn: int, sa: int, data: bytes) -> bool:
        sigs = self._pressure_signals().get((pgn, sa))
        if not sigs:
            return False
        now = time.time()
        for ch, sig in sigs:
            v = hidraulica.decode_signal(sig, data)
            if v is None:
                continue
            self.live[ch] = {"value": round(v, 1), "unit": "bar", "label": f"Presión {hidraulica.CHANNELS[ch].lower()}",
                             "source": sa, "t": now}
            self.pressure_log[ch].append((now, v))
        return True

    # ------------------------------------------------- señales aprendidas
    def _learned_signals(self) -> dict[tuple, list]:
        now = time.time()
        if self._learned_map_at and now - self._learned_map_at < 2:
            return self._learned_map
        self._learned_map_at = now
        info = self.machine_info()
        m: dict[tuple, list] = {}
        for p in self.learned_profiles:
            if hidraulica.profile_applies(p, info["brand_key"], info.get("model", ""), info.get("serial", "")):
                for key, sig in p.get("senales", {}).items():
                    m.setdefault((sig["pgn"], sig["sa"]), []).append((key, sig))
        self._learned_map = m
        return m

    def _try_learned(self, pgn: int, sa: int, data: bytes) -> bool:
        sigs = self._learned_signals().get((pgn, sa))
        if not sigs:
            return False
        now = time.time()
        for key, sig in sigs:
            if sig.get("tipo") == "estado":
                v = aprendizaje.state_value(sig, data)
                if v is None:
                    continue
                self.live[f"sig.{key}"] = {"value": v, "text": "SÍ" if v else "NO", "unit": "",
                                           "label": sig["nombre"], "source": sa, "t": now, "learned": True}
            else:
                v = aprendizaje.decode(sig, data)
                if v is None:
                    continue
                self.live[f"sig.{key}"] = {"value": round(v, 2), "unit": sig.get("unidad", ""), "label": sig["nombre"],
                                           "source": sa, "t": now, "learned": True}
        return True

    def learn_action(self, action: str, **kw) -> dict:
        """empezar | apuntar | encendido | apagado | buscar | guardar | cancelar."""
        with self.lock:
            if action == "empezar":
                self.learn = aprendizaje.LearnSession(kw.get("name", ""), kw.get("unit", ""),
                                                      "estado" if kw.get("kind") == "estado" else "valor")
                return self.learn.to_dict()
            ls = self.learn
            if ls is None:
                raise ValueError("Primero pulse «Empezar» con el nombre de la señal.")
            if action == "apuntar":
                ls.mark(float(str(kw.get("value")).replace(",", ".")))
            elif action in ("encendido", "apagado"):
                ls.set_state(action == "encendido")
            elif action == "deshacer":
                if ls.kind == "valor" and ls.marks:
                    ls.marks.pop()
                elif ls.current:
                    ls.current = ls.windows.pop() if ls.windows else None
                    if ls.current:
                        ls.current["t1"] = None
            elif action == "cancelar":
                self.learn = None
                return {"cancelled": True}
            elif action in ("buscar", "guardar"):
                frames = list(self.prop_frames)
            else:
                raise ValueError(f"Acción desconocida: {action}")
        if action == "buscar":
            ok, msg = ls.ready()
            if not ok:
                raise ValueError(msg)
            if not frames:
                raise ValueError("La máquina no manda datos propios del fabricante por el cable (o aún no ha dado tiempo).")
            ls.candidates = (aprendizaje.learn_value(frames, ls.marks) if ls.kind == "valor"
                             else aprendizaje.learn_state(frames, ls.close_state()))
            for c in ls.candidates:
                c["pgn_hex"] = f"0x{c['pgn']:04X}"
            if not ls.candidates:
                ls.candidates = []
        elif action == "guardar":
            idx = int(kw.get("index", 0))
            if not ls.candidates or idx >= len(ls.candidates):
                raise ValueError("Primero pulse «Buscar».")
            c = ls.candidates[idx]
            sig = {k: c[k] for k in ("pgn", "sa", "byte", "bit", "len", "orden", "escala", "offset", "umbral",
                                     "on_si_mayor") if k in c}
            sig.update({"nombre": ls.name, "unidad": ls.unit, "tipo": ls.kind,
                        "aprendido": datetime.now(timezone.utc).isoformat(), "error_pct": c.get("error_pct")})
            with self.lock:
                path = aprendizaje.save_signal(self.machine_info(), ls.key, sig)
                self.learned_profiles = aprendizaje.load_profiles()
                self._learned_map_at = 0.0
            ls.saved = path.name
        with self.lock:
            return ls.to_dict()

    def learned_list(self) -> list[dict]:
        with self.lock:
            return [{"key": k, **s} for sigs in self._learned_signals().values() for k, s in sigs]

    # ----------------------------------------------------- prueba de bombas
    def start_pump_test(self, alivio=None, pilotaje=None, on_step=None) -> dict:
        with self.lock:
            self.pump_test = hidraulica.PumpTest(self.machine_class, alivio, pilotaje, on_step)
            return self.pump_test.to_dict(self.pricing)

    def pump_action(self, action: str, values: dict | None = None) -> dict:
        """capturar | manual | siguiente | anterior | terminar | cancelar."""
        with self.lock:
            pt = self.pump_test
            if pt is None:
                raise ValueError("No hay ninguna prueba de bombas en marcha.")
            info = {}
            if action == "capturar":
                info = pt.capture({k: list(v) for k, v in self.pressure_log.items()})
            elif action == "manual":
                for ch, v in (values or {}).items():
                    if ch in hidraulica.CHANNELS and v not in (None, ""):
                        info[ch] = pt.manual(ch, float(str(v).replace(",", ".")))
            elif action == "siguiente":
                pt.go(+1)
            elif action == "anterior":
                pt.go(-1)
            elif action == "terminar":
                pt.finish()
            elif action == "cancelar":
                pt.finish()
                self.pump_test = None
                return {"cancelled": True}
            return {"captured": info, "test": pt.to_dict(self.pricing)}

    def _try_dbc(self, pgn: int, sa: int, data: bytes) -> bool:
        if not self.dbc:
            return False
        try:
            name, values = self.dbc.decode(pgn, data)
        except Exception:  # noqa: BLE001
            return False
        if name is None:
            return False
        now = time.time()
        for sig, (v, unit) in values.items():
            if isinstance(v, (int, float)):
                self.live[f"dbc.{sig}"] = {"value": round(float(v), 3), "unit": unit or "", "label": sig,
                                           "source": sa, "t": now}
        return True

    def set_values(self, source, values: dict[str, float]) -> None:
        """Contadores y datos en vivo (lo usan todos los protocolos)."""
        ecu = self._ecu(source)
        now = time.time()
        for k, v in values.items():
            if source == 0 or source not in self.ecus or k not in self.af.last:
                self.af.feed(k, v, now)
            if k in COUNTER_KEYS:
                ecu[k] = v
            if k in COUNTER_KEYS or k.startswith("trip_") or k not in j1939.PARAM_INFO:
                continue
            desc, unit = j1939.PARAM_INFO[k]
            prev = self.live.get(k)
            # El motor J1939 (0x00) manda sobre los demás para datos en vivo
            if prev is None or source == 0 or prev["source"] == source or (prev["source"] != 0 and now - prev["t"] > 3):
                self.live[k] = {"value": v, "unit": unit, "label": desc, "source": source, "t": now}

    # ---------------------------------------------------------- otros protocolos
    def add_ecu(self, key: str, name: str, protocol: str, **info) -> dict:
        with self.lock:
            self.protocols.add(protocol)
            e = self.ecus.setdefault(key, {"address": key, "name": name, "protocol": protocol})
            e.update({k: v for k, v in info.items() if v not in (None, [], {})})
            return e

    def set_dtcs(self, key: str, dtcs: list[dict]) -> None:
        with self.lock:
            self.extra_dtcs[key] = dtcs

    TREND_KEYS = ("rpm", "coolant_c", "hyd_oil_temp_c", "oil_temp_c", "oil_pressure_kpa", "boost_kpa",
                  "fuel_rate_lh", "battery_v", "trans_oil_temp_c", "pump1_bar", "pump2_bar")

    def record_trend(self, every: float = 5.0, keep: int = 180) -> None:
        """Guarda una muestra cada ``every`` s (15 min con los valores por defecto)."""
        now = time.time()
        if now - self._last_trend < every:
            return
        self._last_trend = now
        with self.lock:
            for k in self.TREND_KEYS:
                p = self.live.get(k)
                if not p:
                    continue
                tr = self.trend.setdefault(k, {"label": p["label"], "unit": p["unit"], "t": [], "v": []})
                tr["t"].append(round(now, 1))
                tr["v"].append(p["value"])
                del tr["t"][:-keep], tr["v"][:-keep]

    # -------------------------------------------------------------------
    def machine_info(self) -> dict:
        comp = next((e["component"] for _, e in sorted(self.ecus.items(), key=lambda x: str(x[0]))
                     if e.get("component") and e["component"].get("make")), {})
        vin = next((e.get("vin") for e in self.ecus.values() if e.get("vin")), "")
        pl = self.plate or {}
        info = {"make": "", "model": "", "serial": "", "unit": ""}
        info.update(comp)
        identified = "centralita" if comp.get("make") else None
        # Lo que no da la máquina se completa con la placa
        if not info.get("make") and pl.get("make"):
            info["make"], identified = pl["make"], "placa"
        if not info.get("model") and pl.get("model"):
            info["model"] = pl["model"]
        if not info.get("serial"):
            info["serial"] = vin or pl.get("serial") or ""
        brand = kb.detect_brand(info.get("make"))
        b = kb.brands()[brand]
        if brand == "generico" and info.get("make"):
            name = info["make"].strip().title()
        else:
            name = b["nombre"]
        return {**info, "vin": vin, "identified_by": identified, "plate": pl,
                "brand_key": brand, "brand_name": name, "connector": b["conector"],
                "official_software": b["software_oficial"], "brand_note": b["notas"],
                "machine_class": self.machine_class,
                "machine_class_label": analysis.MACHINE_CLASSES.get(self.machine_class, analysis.MACHINE_CLASSES["generica"])[0]}

    def snapshot(self) -> dict:
        with self.lock:
            info = self.machine_info()
            dtcs = []
            lamps_all = {"mil": False, "red_stop": False, "amber_warning": False, "protect": False}
            merged: dict[tuple, dict] = {}
            # Prioridad: activa > emisiones > pendiente > permanente > emisiones anteriores > histórica
            for kind in ("active", "emissions", "pending", "permanent", "emissions_prev", "history"):
                for sa, (lamps, codes) in self.dms[kind].items():
                    ld = lamps.as_dict()
                    if kind in ("active", "emissions"):
                        lamps_all = {k: lamps_all[k] or ld[k] for k in lamps_all}
                    for d in codes:
                        key = (sa, d.spn, d.fmi)
                        if key in merged:
                            if kind not in merged[key]["kinds"]:
                                merged[key]["kinds"].append(kind)
                            merged[key]["occurrences"] = max(merged[key]["occurrences"], d.occurrences)
                            continue
                        e = kb.enrich_dtc(d, info["brand_key"], self.pricing, ld if d.active else None)
                        e.update({"protocol": "J1939", "kind": kind, "kinds": [kind]})
                        if kind == "pending":
                            e["severity"] = max(1, e["severity"] - 1)
                        fr = self.freeze.get(key)
                        if fr:
                            e["freeze"] = {k: v for k, v in fr.items() if k not in ("spn", "fmi")}
                        merged[key] = e
            dtcs.extend(merged.values())
            pump = self.pump_test.to_dict(self.pricing) if self.pump_test else None
            if pump:
                dtcs.extend(pump["result"]["faults"])     # lo que sale de la prueba cuenta como avería con coste
            permanent_cleared = [d for d in merged.values() if d["kind"] == "permanent"]
            for key, codes in self.extra_dtcs.items():
                for d in codes:
                    dtcs.append({**d, "source": str(key)})
                    if d.get("active") and d.get("mil"):
                        lamps_all["mil"] = True
            order = {"active": 0, "prueba": 0, "emissions": 0, "pending": 1, "permanent": 2, "emissions_prev": 3, "history": 4}
            dtcs.sort(key=lambda d: (order.get(d.get("kind"), 0 if d["active"] else 4), -d["severity"], str(d["code"])))
            ecus = {sa: dict(e) for sa, e in self.ecus.items() if sa not in (0xF9, 0xFA)}
            usage, plate_ev, plate_mods = analysis.cross_checks(ecus, self.plate)
            if permanent_cleared:
                plate_ev.append({"title": "Averías permanentes que alguien borró",
                                 "detail": f"La centralita guarda {len(permanent_cleared)} avería(s) permanente(s) que ya no "
                                           "aparecen como activas: " + ", ".join(d["code"] for d in permanent_cleared)
                                           + ". Se borraron sin reparar; volverán a salir al trabajar.",
                                 "weight": 25, "level": "alta"})
            tamper = analysis.analyze_counters(ecus, self.machine_class, self.history, self.extra_evidence + plate_ev)
            mods = analysis.analyze_modifications(ecus, self.previous_software, plate_mods)
            active = [d for d in dtcs if d["active"]]
            ecu_list = []
            for sa, e in sorted(ecus.items(), key=lambda x: (not isinstance(x[0], int), str(x[0]) if not isinstance(x[0], int) else f"{x[0]:03d}")):
                ecu_list.append({
                    "address": sa if isinstance(sa, int) else str(sa),
                    "address_hex": f"0x{sa:02X}" if isinstance(sa, int) else str(sa),
                    "name": e["name"], "protocol": e.get("protocol", "J1939"),
                    "software": e.get("software", []), "ecu_id": e.get("ecu_id"),
                    "component": e.get("component"), "calibrations": e.get("calibrations", []),
                    "vin": e.get("vin"), "name_info": e.get("name_info"), "ident": e.get("ident"),
                    "proprietary_msgs": e.get("proprietary_msgs", 0),
                    **{k: e.get(k) for k in COUNTER_KEYS},
                    "active_dtcs": sum(1 for d in active if str(d["source"]) == str(sa)),
                    "history_dtcs": sum(1 for d in dtcs if not d["active"] and str(d["source"]) == str(sa)),
                })
            health = analysis.health_index(active, tamper, mods)
            visit = self.pricing.visit()
            from . import purchase
            has_scr = any(k == 0x3D or k == 0x3E for k in ecus) or "def_level_pct" in self.live
            basis = tamper.get("estimated_real_hours") or tamper.get("reported_hours")
            maint = purchase.maintenance(basis, self.machine_class, self.pricing, has_scr)
            buy = purchase.purchase_report(dtcs, tamper, health, usage, maint, self.pricing, self.machine_class,
                                           self.asking_price)
            from . import antifraude
            self.af.see_dtcs(dtcs)
            track = self.af.to_dict()
            cks = antifraude.checks(track, dtcs, usage, tamper, mods, self.plate)
            ver = antifraude.veredicto(buy, cks, dtcs)
            if ver["verdict"] != buy["verdict"]:
                buy["verdict"] = ver["verdict"]
                buy["label"] = {"negociar": "Negociar el precio con este informe",
                                "no_comprar": "No comprar sin una inspección a fondo en taller"}.get(ver["verdict"], buy["label"])
            compra = {"checks": cks, "pasos": antifraude.pasos(track), "veredicto": ver,
                      "llegada": track["arrival"], "minutos_en_marcha": track["run_min"]}
            return {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "show_prices": self.show_prices,
                "health": health,
                "usage": usage,
                "pricing": self.pricing.describe(),
                "maintenance": maint, "purchase": buy, "compra": compra,
                "history": sorted(self.history, key=lambda h: h.get("date") or ""),
                "trend": {k: {**v, "t": list(v["t"]), "v": list(v["v"])} for k, v in self.trend.items()},
                "machine": info,
                "lamps": lamps_all,
                "protocols": sorted(self.protocols),
                "notes": list(self.notes),
                "summary": {
                    "active_dtcs": len(active),
                    "history_dtcs": sum(1 for d in dtcs if not d["active"] and d.get("kind") not in ("pending", "permanent")),
                    "max_severity": max([d["severity"] for d in active], default=0),
                    "ecus": len(ecu_list), "frames": self.frames,
                    "repair_cost_min_eur": sum(d["cost_min_eur"] for d in active) + (visit["eur"] if active else 0),
                    "repair_cost_max_eur": sum(d["cost_max_eur"] for d in active) + (visit["eur"] if active else 0),
                    "visit_eur": visit["eur"] if active else 0,
                    "pending_dtcs": sum(1 for d in dtcs if d.get("kind") == "pending"),
                    "permanent_dtcs": sum(1 for d in dtcs if d.get("kind") == "permanent"),
                },
                "dtcs": dtcs, "ecus": ecu_list,
                "live": {k: {kk: vv for kk, vv in v.items() if kk != "t"} for k, v in self.live.items()},
                "tamper": tamper, "modifications": mods,
                "pump_test": pump,
                "pressures": {"available": any(self.pressure_log[c] for c in self.pressure_log),
                              "profile": self.pressure_profile},
                "unknown_pgns": [{"pgn": p, "count": c} for p, c in sorted(self.unknown_pgns.items())][:50],
            }


class _Feed(can.Listener):
    def __init__(self, state: MachineState):
        self.state = state

    def on_message_received(self, msg: can.Message) -> None:
        if msg.is_extended_id and not msg.is_error_frame:
            self.state.process(msg.arbitration_id, bytes(msg.data))

    def on_error(self, exc: Exception) -> None:
        log.warning("Error en el bus: %s", exc)


class DiagnosticSession:
    """Escucha el bus, pide los datos que solo se envían bajo petición y publica.

    Usa un ``can.Notifier`` para que otros protocolos (UDS sobre ISO-TP) puedan
    compartir el mismo adaptador a la vez.
    """

    def __init__(self, bus: can.BusABC, state: MachineState, tool_address: int = 0xF9, listen_only: bool = False):
        # Candado de solo lectura: nada que no sea una pregunta sale al bus
        self.bus, self.state, self.addr = seguridad.guard(bus), state, tool_address
        self.listen_only = listen_only   # «solo escuchar»: no sale nada, ni preguntas
        self.state.tp.send = self._send
        self.state.tp.our_address = tool_address
        self.notifier: can.Notifier | None = None

    def _send(self, can_id: int, data: bytes) -> None:
        if self.listen_only:
            return
        try:
            self.bus.send(can.Message(arbitration_id=can_id, data=data, is_extended_id=True))
        except can.CanError as e:
            log.warning("Error enviando trama: %s", e)

    def start(self):
        self.notifier = can.Notifier(self.bus, [_Feed(self.state)], timeout=0.2)

    def request_all(self, pause: float = 0.05):
        """Pide a todas las centralitas los PGN que no emiten solas."""
        for pgn in j1939.ON_REQUEST_PGNS:
            self._send(*j1939.build_request(pgn, self.addr, 0xFF))
            time.sleep(pause)
        # Algunas centralitas solo responden a peticiones dirigidas
        for sa in [s for s in list(self.state.ecus) if isinstance(s, int) and s != self.addr]:
            for pgn in (j1939.PGN_HOURS, j1939.PGN_SOFTWARE_ID, j1939.PGN_COMPONENT_ID, j1939.PGN_DM19):
                self._send(*j1939.build_request(pgn, self.addr, sa))
                time.sleep(pause)

    def stop(self):
        if self.notifier:
            self.notifier.stop()
