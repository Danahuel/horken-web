"""KWP2000 (ISO 14230-3) sobre CAN / ISO-TP: centralitas de máquina antiguas.

Muchos controladores de máquina de 2000-2015 (hidráulica, control de trituradora,
cuadros) no hablan UDS sino su antecesor KWP2000. Aquí solo se LEE:

  * 0x18 ReadDiagnosticTroubleCodesByStatus: averías con su estado.
  * 0x1A ReadEcuIdentification: referencias, software, nº de serie, bastidor.
  * 0x3E TesterPresent: "¿estás ahí?".

Nada más sale al bus: el candado de ``seguridad`` bloquea cualquier otro servicio.
"""
from __future__ import annotations

import logging
import time

import isotp

from . import kb

log = logging.getLogger("medikktion.kwp")

# Opciones de 0x1A (ISO 14230-3, tabla de identificación). Cada fabricante rellena las que quiere.
IDENT_OPTIONS = {
    0x86: "ecu_identification", 0x87: "spare_part_number", 0x88: "vehicle_manufacturer_ecu_software",
    0x89: "vehicle_manufacturer_ecu_software_version", 0x8A: "supplier", 0x8B: "manufacture_date",
    0x8C: "ecu_serial", 0x90: "vin", 0x91: "hardware_number", 0x92: "supplier_hardware_number",
    0x94: "software_number", 0x95: "software_version", 0x97: "system_name", 0x99: "programming_date",
}

# Estado de la avería (byte de estado KWP2000, bits 6-5 = almacenamiento, bit 7 = testigo)
STORAGE = {0: "sin detectar", 1: "almacenada (ya no está)", 2: "intermitente / madurando", 3: "presente"}


def _text(payload: bytes) -> str:
    """ASCII si se puede leer; si no, hexadecimal (muchos fabricantes guardan códigos binarios)."""
    p = payload.strip(b"\x00\xff ")
    if not p:
        return ""
    printable = sum(32 <= c < 127 for c in p) / len(p)
    return p.decode("ascii", errors="replace") if printable > 0.85 else p.hex(" ").upper()


class KwpClient:
    """Petición/respuesta KWP2000 sobre una pila ISO-TP ya creada."""

    def __init__(self, stack: isotp.NotifierBasedCanStack, timeout: float = 0.5):
        self.stack, self.timeout = stack, timeout

    def request(self, payload: bytes) -> bytes | None:
        """Respuesta positiva, o None si no contesta o responde negativo."""
        while self.stack.available():
            self.stack.recv()                          # restos de una petición anterior
        self.stack.send(payload)
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            r = self.stack.recv(block=True, timeout=0.05)
            if not r:
                continue
            r = bytes(r)
            if r[0] == 0x7F and len(r) >= 3 and r[1] == payload[0]:
                if r[2] == 0x78:                       # "espera, estoy en ello"
                    deadline = time.time() + 3
                    continue
                return None
            if r[0] == payload[0] + 0x40:
                return r
        return None

    def dtcs(self) -> list[tuple[int, int]] | None:
        """[(código de 16 bits, estado)] o None si el servicio no existe en esta centralita."""
        r = self.request(bytes([0x18, 0x02, 0xFF, 0x00]))   # todas las averías, todos los grupos
        if r is None or len(r) < 2:
            return None
        n, body = r[1], r[2:]
        return [(int.from_bytes(body[i:i + 2], "big"), body[i + 2]) for i in range(0, min(n * 3, len(body) - 2), 3)]

    def identification(self) -> dict[str, str]:
        out = {}
        for opt, key in IDENT_OPTIONS.items():
            r = self.request(bytes([0x1A, opt]))
            if r and len(r) > 2:
                t = _text(r[2:])
                if t:
                    out[key] = t
        return out


def format_code(code: int) -> str:
    """0x1234 → 'P1234 (0x1234)': forma SAE y el número en bruto que sale en el manual."""
    letter = "PCBU"[code >> 14]
    return f"{letter}{(code >> 12) & 3}{code & 0xFFF:03X}"


def enrich_kwp(code: int, status: int, source_name: str, pricing=kb.LABOUR_RATE_EUR_H, engine: bool = False) -> dict:
    """``engine``: solo en una centralita de motor tiene sentido leer el código como uno SAE (P0xxx);
    en un controlador de máquina el mismo número significa otra cosa según el fabricante."""
    storage = (status >> 5) & 3
    mil = bool(status & 0x80)
    present = storage == 3
    sae = format_code(code)
    try:
        from obd.codes import DTC
        desc = DTC.get(sae)
    except ImportError:
        desc = None
    known = engine and bool(desc) and sae[1] in "02"   # P0xxx / P2xxx genéricos, solo en motores
    severity = 4 if (present and mil) else 3 if present else 2 if storage == 2 else 1
    return {
        "code": f"{sae} · 0x{code:04X}" if engine else f"0x{code:04X}", "spn": None, "fmi": None, "protocol": "KWP2000",
        "active": present, "occurrences": 1 if storage else 0, "mil": mil,
        "kind": None if present else ("pending" if storage == 2 else "history"),
        "status_text": STORAGE[storage] + (", testigo" if mil else ""),
        "source_name": source_name,
        "name": desc if known else f"Código del fabricante 0x{code:04X}",
        "name_language": "en" if known else "es",
        "system": "Controlador de máquina", "fmi_text": STORAGE[storage].capitalize(),
        "fault_type": "condicion", "severity": severity, "critical": False, "warning": None,
        "causes": [] if known else ["Código propio del fabricante: el significado está en el manual de taller de la máquina"],
        "steps": ["Buscar el código (0x%04X) en el manual de taller de la máquina" % code,
                  "Revisar el componente que indique el manual y su conector",
                  "Comprobar en el cuadro de la máquina si el aviso sigue presente tras una prueba de trabajo"],
        "parts": [], "difficulty": 3,
        **kb.as_pricing(pricing).fault([], 1.5, sae),
        "known": known, "proprietary": not known, "brand_note": "",
    }
