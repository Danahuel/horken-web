"""UDS (ISO 14229) sobre CAN/ISO-TP con udsoncan + can-isotp.

Lo usan las centralitas modernas de coches, furgonetas, camiones y muchas
máquinas recientes (además de J1939). Aquí:
  * Busca centralitas en direcciones típicas: 11 bits (0x7E0-0x7E7 → +8) y
    29 bits "normal fixed" (0x18DA<destino><origen>), que es lo habitual en
    redes J1939.
  * Lee averías (servicio 0x19 / 0x02) con su estado.
  * Lee identificación: VIN (F190), referencias y versiones (F187/F188/F189/F191/F18C/F197).
Solo servicios de LECTURA.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import can
import isotp
import udsoncan
from udsoncan.client import Client
from udsoncan.connections import PythonIsoTpConnection

from . import kb

log = logging.getLogger("medikktion.uds")
logging.getLogger("UdsClient").setLevel(logging.CRITICAL)  # "nadie contesta" es normal al buscar centralitas
logging.getLogger("Connection").setLevel(logging.CRITICAL)

# Tipo de fallo (byte FTB, ISO 15031-6 / SAE J2012) → texto
FTB = {
    0x00: "Sin subtipo / fallo general", 0x01: "Fallo eléctrico general", 0x02: "Fallo de señal general",
    0x11: "Circuito en corto a masa", 0x12: "Circuito en corto a positivo", 0x13: "Circuito abierto",
    0x14: "Corto a masa o circuito abierto", 0x15: "Corto a positivo o circuito abierto",
    0x16: "Tensión del circuito por debajo del umbral", 0x17: "Tensión del circuito por encima del umbral",
    0x19: "Corriente por encima del umbral", 0x1C: "Tensión del circuito fuera de rango",
    0x1F: "Circuito intermitente", 0x21: "Amplitud de señal por debajo del mínimo",
    0x22: "Amplitud de señal por encima del máximo", 0x29: "Señal no válida", 0x2F: "Señal errática",
    0x31: "Sin señal", 0x36: "Frecuencia de señal demasiado baja", 0x37: "Frecuencia de señal demasiado alta",
    0x4B: "Temperatura excesiva", 0x54: "Falta calibración", 0x55: "No configurado",
    0x62: "Fallo de comparación de señal", 0x64: "Fallo de plausibilidad de señal", 0x71: "Actuador bloqueado",
    0x72: "Actuador bloqueado abierto", 0x73: "Actuador bloqueado cerrado", 0x77: "Posición no alcanzable",
    0x87: "Falta mensaje (comunicación)", 0x88: "Bus desactivado (bus off)", 0x92: "Rendimiento o actuación incorrecta",
    0x96: "Fallo interno del componente", 0x98: "Componente sobrecalentado",
}
ELECTRICAL_FTB = set(range(0x11, 0x20)) | {0x01, 0x21, 0x22, 0x31, 0x36, 0x37}

# Identificación estándar ISO 14229 (F180-F19F). Se leen todas las que la centralita tenga.
DIDS = {0xF180: "boot_software", 0xF181: "application_software", 0xF182: "application_data",
        0xF183: "boot_fingerprint", 0xF184: "application_fingerprint", 0xF186: "active_session",
        0xF187: "part_number", 0xF188: "ecu_software", 0xF189: "software_version", 0xF18A: "supplier",
        0xF18B: "manufacture_date", 0xF18C: "ecu_serial", 0xF190: "vin", 0xF191: "hardware_number",
        0xF192: "supplier_hardware_number", 0xF193: "supplier_hardware_version",
        0xF194: "supplier_software_number", 0xF195: "supplier_software_version", 0xF197: "system_name",
        0xF198: "repair_shop_code", 0xF199: "programming_date", 0xF19D: "install_date"}
DID_LABELS = {"boot_software": "Software de arranque", "application_software": "Software de aplicación",
              "application_data": "Datos de aplicación", "boot_fingerprint": "Huella (arranque)",
              "application_fingerprint": "Huella (último programado)", "active_session": "Sesión activa",
              "part_number": "Referencia", "ecu_software": "Software", "software_version": "Versión de software",
              "supplier": "Fabricante de la centralita", "manufacture_date": "Fecha de fabricación",
              "ecu_serial": "Nº de serie", "vin": "Bastidor", "hardware_number": "Hardware",
              "supplier_hardware_number": "Hardware (proveedor)", "supplier_hardware_version": "Versión de hardware",
              "supplier_software_number": "Software (proveedor)", "supplier_software_version": "Versión (proveedor)",
              "system_name": "Sistema", "repair_shop_code": "Taller que la programó",
              "programming_date": "Fecha de programación", "install_date": "Fecha de montaje",
              "ecu_identification": "Identificación", "spare_part_number": "Referencia de recambio",
              "vehicle_manufacturer_ecu_software": "Software", "vehicle_manufacturer_ecu_software_version": "Versión de software",
              "software_number": "Software", "programming_date_kwp": "Fecha de programación"}

ADDRESS_NAMES_29 = {0x00: "Motor", 0x03: "Transmisión", 0x0B: "Frenos", 0x17: "Cuadro", 0x21: "Cabina",
                    0x3D: "Postratamiento", 0x10: "Retardador", 0x27: "Gestión"}
ADDRESS_NAMES_11 = {0x7E0: "Motor (OBD)", 0x7E1: "Transmisión (OBD)", 0x7E2: "Centralita 0x7E2", 0x7E3: "Centralita 0x7E3",
                    0x7E4: "Centralita 0x7E4", 0x7E5: "Centralita 0x7E5", 0x7E6: "Centralita 0x7E6", 0x7E7: "Centralita 0x7E7"}


class _TextCodec(udsoncan.DidCodec):
    def encode(self, *a):
        raise NotImplementedError

    def decode(self, payload: bytes):
        from .kwp import _text
        return _text(payload)

    def __len__(self):
        raise udsoncan.DidCodec.ReadAllRemainingData


def format_dtc(dtc_id: int) -> str:
    """0x01234A → 'P0123-4A' (SAE J2012)."""
    b1, b2, ftb = (dtc_id >> 16) & 0xFF, (dtc_id >> 8) & 0xFF, dtc_id & 0xFF
    letter = "PCBU"[b1 >> 6]
    return f"{letter}{(b1 >> 4) & 3}{b1 & 0xF:X}{b2:02X}-{ftb:02X}"


def _description(code: str) -> tuple[str, bool]:
    base = code.split("-")[0]
    try:
        from obd.codes import DTC  # base de 2.000+ códigos SAE genéricos (python-OBD)
        if base in DTC:
            return DTC[base], True
    except ImportError:
        pass
    if base[1] in "13" or base[0] in "BCU" and base[1] == "1":
        return "Código específico del fabricante", False
    return "Código no catalogado", False


def enrich_uds(dtc_id: int, status: int, source_name: str, labour_rate: float = kb.LABOUR_RATE_EUR_H) -> dict:
    code = format_dtc(dtc_id)
    ftb = dtc_id & 0xFF
    desc, known = _description(code)
    active = bool(status & 0x01)
    confirmed = bool(status & 0x08)
    pending = bool(status & 0x04)
    mil = bool(status & 0x80)
    electrical = ftb in ELECTRICAL_FTB
    severity = 4 if (mil and active) else 3 if active else 2 if confirmed else 1
    if code[0] == "U":
        system = "Comunicación entre centralitas"
    else:
        system = {"P": "Motor / transmisión", "C": "Chasis", "B": "Carrocería / cabina"}[code[0]]
    steps = (kb.ELECTRICAL_STEPS.get({0x11: "4", 0x12: "3", 0x13: "5", 0x14: "5", 0x15: "5", 0x1F: "2"}.get(ftb, ""),
                                     kb.GENERIC_ELECTRICAL_STEPS) if electrical else
             ["Comprobar la descripción del código en la documentación del fabricante",
              "Revisar el componente indicado y su conexión",
              "Borrar el código y comprobar si vuelve a aparecer en una prueba de trabajo"])
    if code[0] == "U":
        steps = kb.spn_table()["639"]["condicion"]["pasos"]
    labour = 1.5 if electrical else 2.0
    return {
        "code": code, "spn": None, "fmi": None, "protocol": "UDS",
        "active": active, "occurrences": 1 if active or confirmed else 0, "mil": mil,
        "status_text": ", ".join(t for t, b in [("activa", active), ("pendiente", pending),
                                                 ("confirmada", confirmed), ("testigo", mil)] if b) or "almacenada",
        "source_name": source_name,
        "name": desc + ("" if known else f" ({code.split('-')[0]})"),
        "name_language": "en" if known else "es",
        "system": system, "fmi_text": FTB.get(ftb, f"Tipo de fallo 0x{ftb:02X}"),
        "fault_type": "electrico" if electrical else "condicion",
        "severity": severity, "critical": False, "warning": None,
        "causes": ["Fallo de circuito: cableado, conector o el propio componente"] if electrical else [],
        "steps": steps, "parts": [], "difficulty": 2 if electrical else 3,
        **kb.as_pricing(labour_rate).fault([], labour, code),
        "known": known, "proprietary": not known, "brand_note": "",
    }


@dataclass
class UdsTarget:
    key: str
    name: str
    address: isotp.Address


def default_targets(tester: int = 0xF9) -> list[UdsTarget]:
    t = [UdsTarget(f"UDS 0x{tx:03X}", n, isotp.Address(isotp.AddressingMode.Normal_11bits, txid=tx, rxid=tx + 8))
         for tx, n in ADDRESS_NAMES_11.items()]
    t += [UdsTarget(f"UDS 29b 0x{ta:02X}", n,
                    isotp.Address(isotp.AddressingMode.NormalFixed_29bits, source_address=tester, target_address=ta))
          for ta, n in ADDRESS_NAMES_29.items()]
    return t


def discover(bus: can.BusABC, notifier: can.Notifier, tester: int = 0xF9, wait: float = 0.8,
             sweep: bool = True) -> list[UdsTarget]:
    """Pregunta "¿quién está?" a todas las centralitas a la vez (TesterPresent funcional)
    en 29 bits (red J1939) y en 11 bits (OBD), y devuelve las que contestan."""
    found: dict[str, UdsTarget] = {}

    class _L(can.Listener):
        def on_message_received(self, m: can.Message) -> None:
            d = bytes(m.data)
            if len(d) < 2 or d[1] != 0x7E:
                return
            if m.is_extended_id and (m.arbitration_id >> 16) & 0xFF == 0xDA and (m.arbitration_id >> 8) & 0xFF == tester:
                sa = m.arbitration_id & 0xFF
                name = ADDRESS_NAMES_29.get(sa, f"Centralita 0x{sa:02X}")
                found.setdefault(f"UDS 29b 0x{sa:02X}", UdsTarget(f"UDS 29b 0x{sa:02X}", name, isotp.Address(
                    isotp.AddressingMode.NormalFixed_29bits, source_address=tester, target_address=sa)))
            elif not m.is_extended_id and 0x7E8 <= m.arbitration_id <= 0x7EF:
                tx = m.arbitration_id - 8
                found.setdefault(f"UDS 0x{tx:03X}", UdsTarget(f"UDS 0x{tx:03X}", ADDRESS_NAMES_11.get(tx, f"Centralita 0x{tx:03X}"),
                                                          isotp.Address(isotp.AddressingMode.Normal_11bits, txid=tx, rxid=tx + 8)))

    lst = _L()
    notifier.add_listener(lst)
    try:
        tp = bytes([0x02, 0x3E, 0x00, 0xCC, 0xCC, 0xCC, 0xCC, 0xCC])
        for arb, ext in ((0x18DB0000 | (0xFF << 8) | tester, True), (0x7DF, False)):
            try:
                bus.send(can.Message(arbitration_id=arb, data=tp, is_extended_id=ext))
            except can.CanError:
                pass
        if sweep:
            # Barrido: "¿estás ahí?" a cada dirección de diagnóstico (0x18DA..), una a una. Algunas centralitas
            # solo contestan a peticiones dirigidas. Es la misma pregunta inofensiva (TesterPresent) y va
            # solo por el canal de diagnóstico, nunca por identificadores de control de la máquina.
            for ta in range(0x00, 0xFE):
                if ta == tester:
                    continue
                try:
                    bus.send(can.Message(arbitration_id=0x18DA0000 | (ta << 8) | tester, data=tp, is_extended_id=True))
                except can.CanError:
                    pass
                time.sleep(0.002)               # no saturar el bus (≈1 % de su capacidad)
        time.sleep(wait)
    finally:
        notifier.remove_listener(lst)
    return list(found.values())


class UdsScanner:
    def __init__(self, bus: can.BusABC, notifier: can.Notifier, timeout: float = 0.4):
        self.bus, self.notifier, self.timeout = bus, notifier, timeout

    def _client(self, target: UdsTarget) -> Client:
        stack = isotp.NotifierBasedCanStack(self.bus, self.notifier, address=target.address, params={
            "tx_data_min_length": 8, "tx_padding": 0xCC, "blocking_send": False})
        cfg = dict(udsoncan.configs.default_client_config)
        cfg.update({"request_timeout": self.timeout * 3, "p2_timeout": self.timeout, "p2_star_timeout": 2,
                    "data_identifiers": {did: _TextCodec() for did in DIDS},
                    "exception_on_negative_response": True, "exception_on_unexpected_response": False})
        return Client(PythonIsoTpConnection(stack), config=cfg)

    def scan_target(self, target: UdsTarget, answered: bool = False) -> dict | None:
        """Prueba UDS; si la centralita no lo habla (o solo contestó al «¿estás ahí?»), prueba KWP2000."""
        r = self._scan_uds(target)
        if r is not None and not r.pop("_try_kwp", False):
            return r
        if r is not None or answered:
            k = self._scan_kwp(target)
            if k is not None:
                return k
        return r

    def _scan_kwp(self, target: UdsTarget) -> dict | None:
        from .kwp import KwpClient
        stack = isotp.NotifierBasedCanStack(self.bus, self.notifier, address=target.address, params={
            "tx_data_min_length": 8, "tx_padding": 0xCC, "blocking_send": False})
        stack.start()
        try:
            c = KwpClient(stack, timeout=self.timeout * 2)
            dtcs = c.dtcs()
            info = c.identification()
            if dtcs is None and not info:
                return None
            return {"key": target.key.replace("UDS", "KWP"), "name": target.name, "dtcs": dtcs or [],
                    "info": info, "protocol": "KWP2000"}
        except Exception as e:  # noqa: BLE001
            log.debug("KWP %s: %s", target.key, e)
            return None
        finally:
            stack.stop()

    def _scan_uds(self, target: UdsTarget) -> dict | None:
        try:
            with self._client(target) as client:
                try:
                    resp = client.get_dtc_by_status_mask(0xFF)
                except udsoncan.exceptions.TimeoutException:
                    return None  # nadie contesta en esa dirección
                except udsoncan.exceptions.NegativeResponseException as e:
                    resp = None   # existe pero no da averías con esta petición
                    if getattr(getattr(e, "response", None), "code", None) == 0x11:
                        return {"_try_kwp": True, "key": target.key, "name": target.name, "dtcs": [], "info": {}}
                dtcs = [] if resp is None else [(d.id, d.status.get_byte_as_int()) for d in resp.service_data.dtcs]
                info = {}
                for did, key in DIDS.items():
                    try:
                        info[key] = client.read_data_by_identifier_first(did)
                    except Exception:  # noqa: BLE001  DID no soportado
                        continue
                return {"key": target.key, "name": target.name, "dtcs": dtcs, "info": info, "protocol": "UDS"}
        except Exception as e:  # noqa: BLE001
            log.debug("UDS %s: %s", target.key, e)
            return None

    def targets_for(self, state, tester: int = 0xF9) -> list[UdsTarget]:
        """Direcciones a probar: las que contestan al "¿quién está?", las típicas y las que ya
        hablan J1939 en el bus (muchas centralitas modernas atienden UDS en su misma dirección)."""
        found = discover(self.bus, self.notifier, tester)
        self.answered = {t.key for t in found}
        out: dict[str, UdsTarget] = {t.key: t for t in found}
        for t in default_targets(tester):
            out.setdefault(t.key, t)
        for sa in [k for k in list(state.ecus) if isinstance(k, int) and k not in (tester, 0xFE, 0xFF)]:
            key = f"UDS 29b 0x{sa:02X}"
            out.setdefault(key, UdsTarget(key, ADDRESS_NAMES_29.get(sa, f"Centralita 0x{sa:02X}"), isotp.Address(
                isotp.AddressingMode.NormalFixed_29bits, source_address=tester, target_address=sa)))
        return list(out.values())

    def scan(self, state, targets: list[UdsTarget] | None = None) -> int:
        """Escanea y vuelca el resultado en el MachineState. Devuelve nº de centralitas UDS."""
        found = 0
        targets = targets if targets is not None else self.targets_for(state)
        answered = getattr(self, "answered", set())
        for t in targets:
            r = self.scan_target(t, answered=t.key in answered)
            if not r:
                continue
            found += 1
            info, proto, key = r["info"], r.get("protocol", "UDS"), r.get("key", t.key)
            sw = [v for k, v in info.items() if k in ("ecu_software", "software_version", "application_software",
                                                      "software_number", "vehicle_manufacturer_ecu_software") and v]
            name = f"{t.name}" + (f" · {info['system_name']}" if info.get("system_name") else "")
            state.add_ecu(key, name, proto, software=sw, vin=info.get("vin"),
                          ecu_id={"part_number": info.get("part_number") or info.get("spare_part_number", ""),
                                  "serial": info.get("ecu_serial", ""), "manufacturer": info.get("supplier", "")},
                          ident={DID_LABELS.get(k, k): v for k, v in info.items() if v})
            if proto == "KWP2000":
                from .kwp import enrich_kwp
                engine = "motor" in name.lower() or "engine" in name.lower()
                state.set_dtcs(key, [enrich_kwp(c, s, name, state.labour_rate, engine) for c, s in r["dtcs"]])
            else:
                state.set_dtcs(key, [enrich_uds(i, s, name, state.labour_rate) for i, s in r["dtcs"]])
        return found
