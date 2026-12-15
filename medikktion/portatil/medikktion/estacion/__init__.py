"""Estación de lectura: la ventana del portátil.

    python -m medikktion estacion          (o doble clic en Medikktion.bat)

Levanta un servidor solo para este ordenador (127.0.0.1) y abre una ventana de
Edge en modo aplicación (sin barra de direcciones). Toda la lógica es la misma
que la del programa de consola: aquí solo se arranca, se para y se mira.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import can

from .. import __main__ as cli
from .. import analysis, enchufes, hidraulica, lectores, simulator

log = logging.getLogger("medikktion.estacion")
STATIC = Path(__file__).parent / "static"
FONTS = Path(__file__).resolve().parents[1] / "fonts"
PORT = 8750


class _Tape(io.TextIOBase):
    """Recoge lo que el programa escribe en consola para mostrarlo en la ventana."""

    def __init__(self, lines: deque, status: dict):
        self.lines, self.status, self._buf = lines, status, ""

    def write(self, s: str) -> int:
        self._buf += s
        while True:
            i_n, i_r = self._buf.find("\n"), self._buf.find("\r")
            idx = min(x for x in (i_n, i_r) if x >= 0) if (i_n >= 0 or i_r >= 0) else -1
            if idx < 0:
                break
            chunk, sep, self._buf = self._buf[:idx], self._buf[idx], self._buf[idx + 1:]
            chunk = chunk.strip()
            if not chunk:
                continue
            if sep == "\r":
                self.status["line"] = chunk           # línea de estado que se sobrescribe
            else:
                self.lines.append({"t": datetime.now().strftime("%H:%M:%S"), "text": chunk})
        return len(s)


class Controller:
    def __init__(self, folder: Path):
        self.folder = folder
        self.lines: deque = deque(maxlen=300)
        self.status: dict = {}
        self.thread: threading.Thread | None = None
        self.stop_ev = threading.Event()
        self.hooks: dict = {}
        self.mode: str | None = None
        self.started: float | None = None
        self.error: str | None = None
        self.last_result: dict | None = None
        self.last_seen = time.time()  # última vez que la ventana preguntó
        enchufes.FOTOS = folder / "enchufes"   # fotos de enchufes: datos del usuario, junto a las lecturas
        self.probes: dict[str, int] = {}  # velocidad encontrada por la prueba de conexión, por lector
        self.probe_busy = False

    # ------------------------------------------------------------------ info
    def config(self) -> dict:
        cfg = cli.load_config(str(self.folder / "config.json"))
        return cfg

    def adapters(self) -> list[dict]:
        if sys.platform != "win32":
            return []
        try:
            from ..rp1210 import list_adapters
            return list_adapters()
        except Exception:  # noqa: BLE001
            return []

    def set_company(self, p: dict) -> dict:
        """Nombre y teléfono de la empresa para los informes (se guardan en config.json)."""
        path = self.folder / "config.json"
        cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        emp = cfg.get("empresa") or {}
        for k in ("nombre", "telefono", "web"):
            if k in p:
                emp[k] = str(p[k] or "").strip()[:80]
        cfg["empresa"] = emp
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "empresa": emp}

    def simple_readers(self) -> list[dict]:
        try:
            return lectores.list_lectores()
        except Exception:  # noqa: BLE001
            return []

    def probe(self, p: dict) -> dict:
        """Prueba de conexión (semáforo) en modo escucha: no envía nada a la máquina."""
        if self.thread and self.thread.is_alive():
            return {"ok": False, "error": "Pare la lectura antes de probar la conexión."}
        if self.probe_busy:
            return {"ok": False, "error": "Ya se está probando."}
        lector = p.get("lector") or ""
        try:
            tipo, canal = lectores.parse_id(lector)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        if tipo == "rp1210":
            return {"ok": False, "error": "Los lectores RP1210 buscan la velocidad solos al empezar la lectura."}
        self.probe_busy = True
        try:
            r = lectores.probe(tipo, canal, int(p.get("bitrate") or 0) or None)
        finally:
            self.probe_busy = False
        if r["ok"]:
            self.probes[lector] = r["bitrate"]
        return {"ok": True, **r}

    def logbook(self, limit: int = 200) -> list[dict]:
        out = []
        folder = self.folder / "sesiones"
        if not folder.exists():
            return out
        for f in sorted(folder.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:limit]:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            m = d.get("machine", {})
            out.append({
                "id": f.stem, "when": d.get("updated_at", "")[:16].replace("T", " "),
                "brand": (m.get("brand_name") or "").split(" (")[0], "model": m.get("model") or "",
                "serial": m.get("serial") or "", "location": d.get("location") or "", "visit": d.get("visit") or "",
                "active": d.get("summary", {}).get("active_dtcs", 0),
                "health": (d.get("health") or {}).get("score"),
                "tamper": d.get("tamper", {}).get("verdict"),
                "pdf": (folder / f"{f.stem}.pdf").exists(),
                "simulated": d.get("simulated", False),
            })
        return out

    def delete(self, ids: list[str]) -> dict:
        """Borra lecturas del portátil (datos + PDF) y de la app (Firestore). No se puede borrar la que está en curso."""
        folder = self.folder / "sesiones"
        running = None
        if self.thread and self.thread.is_alive():
            running = (self.hooks.get("meta") or {}).get("session_id") or self.hooks.get("session_id")
        ids = [Path(str(i)).name for i in ids if i and Path(str(i)).name != running]
        if not ids:
            return {"ok": False, "error": "No se puede borrar la lectura que está en curso."}
        for sid in ids:
            for f in (folder / f"{sid}.json", folder / f"{sid}.pdf", folder / f"{sid}-en.pdf",
                      folder / "pendientes" / f"{sid}.json"):
                with contextlib.suppress(OSError):
                    f.unlink()
        cfg = self.config()
        cred = cfg.get("firebase_credentials")
        if cred:
            cred_path = Path(cred) if Path(cred).is_absolute() else self.folder / cred

            def cloud():
                try:
                    from ..sinks import delete_remote
                    n = delete_remote(str(cred_path), ids)
                    self.lines.append({"t": datetime.now().strftime("%H:%M:%S"),
                                       "text": f"Borradas {n} lectura(s) también de la app."})
                except Exception as e:  # noqa: BLE001
                    self.lines.append({"t": datetime.now().strftime("%H:%M:%S"),
                                       "text": f"Borrado en el portátil; en la app no se pudo ({e})."})
            threading.Thread(target=cloud, daemon=True).start()
        return {"ok": True, "deleted": len(ids)}

    def send_saved(self, ids: list[str], to: list[str], lang: str = "es") -> dict:
        """Envía por correo lecturas ya terminadas. Con varias, delante va el resumen de la visita."""
        to = [t.strip() for t in to if t and "@" in t]
        if not to:
            return {"ok": False, "error": "Escriba el email del cliente."}
        cfg = self.config()
        if not (cfg.get("smtp") or {}).get("password"):
            return {"ok": False, "error": "El correo no está configurado (asistente, opción 6)."}
        folder = self.folder / "sesiones"
        snaps = []
        for sid in [Path(str(i)).name for i in ids if i]:
            f = folder / f"{sid}.json"
            if f.exists():
                snaps.append((sid, json.loads(f.read_text(encoding="utf-8"))))
        if not snaps:
            return {"ok": False, "error": "No se encuentran esas lecturas."}
        en = (lang or "").startswith("en")

        def work():
            stamp = datetime.now().strftime("%H:%M:%S")
            try:
                from .. import report
                from ..mailer import report_body, report_subject, send_files
                files = []
                emp = {"email": (cfg.get("smtp") or {}).get("from") or (cfg.get("smtp") or {}).get("user"),
                       **(cfg.get("empresa") or {})}
                for sid, d in snaps:
                    d["empresa"] = {**(d.get("empresa") or {}), **{k: v for k, v in emp.items() if v}}
                    pdf = folder / f"{sid}{'-en' if en else ''}.pdf"
                    if True:  # siempre de nuevo: así salen los datos de empresa actuales
                        report.build_pdf(d, pdf, lang="en" if en else "es")
                    files.append(pdf)
                if len(snaps) > 1:
                    from ..report_visita import build_visit_pdf
                    visit = next((d.get("visit") for _, d in snaps if d.get("visit")), "") or \
                        next((d.get("location") for _, d in snaps if d.get("location")), "")
                    name = "".join(c if c.isalnum() else "-" for c in (visit or "visita")).strip("-")[:40] or "visita"
                    vpdf = folder / f"resumen-{name}-{datetime.now():%Y%m%d}{'-en' if en else ''}.pdf"
                    build_visit_pdf([d for _, d in snaps], vpdf, visit, lang="en" if en else "es")
                    files.insert(0, vpdf)
                    subject = (f"{'Visit' if en else 'Visita'} {visit}: "
                               f"{len(snaps)} {'machines' if en else 'máquinas'}")
                    body = ("Attached: the visit summary and one report per machine." if en else
                            report_body([d for _, d in snaps], visit))
                else:
                    d = snaps[0][1]
                    subject = report_subject(d)
                    body = "Attached: the machine report." if en else report_body([d])
                send_files(cfg["smtp"], to, subject, body, files)
                self.lines.append({"t": stamp, "text": f"Enviado a {', '.join(to)} ({len(files)} PDF)."})
            except Exception as e:  # noqa: BLE001
                self.lines.append({"t": stamp, "text": f"ERROR: no se pudo enviar ({e})."})
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def recordings(self) -> list[dict]:
        folder = self.folder / "sesiones" / "grabaciones"
        if not folder.exists():
            return []
        return [{"name": f.name, "mb": round(f.stat().st_size / 1048576, 2),
                 "when": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M")}
                for f in sorted(folder.glob("*.blf"), key=lambda x: x.stat().st_mtime, reverse=True)]

    def disk(self) -> dict:
        folder = self.folder / "sesiones"
        total = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) if folder.exists() else 0
        pend = len(list((folder / "pendientes").glob("*.json"))) if (folder / "pendientes").exists() else 0
        return {"mb": round(total / 1048576, 1), "pending": pend}

    def state(self) -> dict:
        cfg = self.config()
        running = bool(self.thread and self.thread.is_alive())
        snap = None
        if running and "snapshot" in self.hooks:
            try:
                snap = self.hooks["snapshot"]()
            except Exception:  # noqa: BLE001
                snap = None
        conn = None
        if running and self.hooks.get("connection"):
            try:
                conn = self.hooks["connection"]()
            except Exception:  # noqa: BLE001
                conn = None
        return {
            "now": datetime.now().isoformat(timespec="seconds"),
            "operator": cfg.get("operator") or "Daniel",
            "show_prices_default": cfg.get("mostrar_precios", True) is not False,
            "firebase": bool(cfg.get("firebase_credentials")),
            "gmail": bool(cfg.get("smtp", {}).get("password")),
            "recipients": cfg.get("default_recipients", []),
            "empresa": cfg.get("empresa") or {},
            "platform": sys.platform,
            "adapters": self.adapters(),
            "readers": self.simple_readers(),
            "classes": {k: v[0] for k, v in analysis.MACHINE_CLASSES.items()},
            "scenarios": {k: v["descripcion"] for k, v in simulator.SCENARIOS.items()},
            "running": running, "mode": self.mode if running else None,
            "started": self.started if running else None,
            "status_line": self.status.get("line", "") if running else "",
            "snapshot": _slim(snap) if snap else None,
            "connection": conn,
            "error": self.error,
            "last": _slim(self.last_result) if (self.last_result and not running) else None,
            "log": list(self.lines)[-60:],
            "disk": self.disk(),
            "logbook": self.logbook(),
            "recordings": self.recordings(),
        }

    # ---------------------------------------------------------------- acciones
    def start(self, p: dict) -> dict:
        if self.thread and self.thread.is_alive():
            return {"ok": False, "error": "Ya hay una lectura en curso."}
        self.stop_ev = threading.Event()
        self.hooks, self.error, self.status, self.last_result = {}, None, {}, None
        mode = p.get("modo", "maquina")
        args = argparse.Namespace(
            config=None, clase=p.get("clase") or "generica", segundos=0, intervalo=2.0, visita=p.get("visita") or "",
            carpeta=str(self.folder / "sesiones"), operador="", ubicacion=p.get("ubicacion", ""),
            email=None, local=False, dbc=None, sin_uds=bool(p.get("sin_uds")), grabar=bool(p.get("grabar")),
            dispositivo=int(p.get("dispositivo") or 1), protocolo=p.get("protocolo") or "CAN",
            bitrate=int(p.get("bitrate") or 0), j1587=True,
            marca=p.get("marca") or None, modelo=p.get("modelo") or None, serie_placa=p.get("serie_placa") or None,
            anio=p.get("anio") or None, horas_cuadro=p.get("horas_cuadro") or None, km_cuadro=p.get("km_cuadro") or None,
            km_viaje=float(p.get("km_viaje") or 0), precio=p.get("precio") or None,
            sin_precios=p.get("precios") is False, solo_escuchar=bool(p.get("solo_escuchar")),
            escenario=p.get("escenario") or "cat320", velocidad=float(p.get("velocidad") or 1),
        )
        self.mode, self.started = mode, time.time()
        self.thread = threading.Thread(target=self._worker, args=(mode, p, args), daemon=True)
        self.thread.start()
        return {"ok": True}

    def _worker(self, mode: str, p: dict, args):
        tape = _Tape(self.lines, self.status)
        cfg = self.config()
        buses = []
        try:
            with contextlib.redirect_stdout(tape):
                if mode == "demo":
                    sc = simulator.SCENARIOS[args.escenario]
                    if args.clase == "generica":
                        args.clase = sc["machine_class"]
                    cli.apply_demo_plate(args, sc)
                    print(f"SIMULADOR: {sc['descripcion']}")
                    mb, tb = can.Bus(interface="virtual", channel="est"), can.Bus(interface="virtual", channel="est")
                    buses += [mb, tb]
                    sim = simulator.SimulatedMachine(mb, args.escenario)
                    sim.start()
                    diag = simulator.start_diagnostic_ecus(sc, "est")
                    try:
                        self.last_result = cli.run(tb, cfg, args, sim=sim, stop=self.stop_ev, hooks=self.hooks)
                    finally:
                        simulator.stop_diagnostic_ecus(diag)
                        sim.stop()
                elif mode == "reproducir":
                    from ..recorder import replay
                    path = self.folder / "sesiones" / "grabaciones" / Path(p.get("archivo", "")).name
                    args.ubicacion = args.ubicacion or f"Reproducción de {path.name}"
                    print(f"REPRODUCIENDO {path.name}")
                    mb, tb = can.Bus(interface="virtual", channel="rep"), can.Bus(interface="virtual", channel="rep")
                    buses += [mb, tb]
                    stop_rep = threading.Event()
                    th = threading.Thread(target=lambda: (replay(path, mb, args.velocidad, stop_rep),
                                                          time.sleep(3), self.stop_ev.set()), daemon=True)
                    th.start()
                    try:
                        self.last_result = cli.run(tb, cfg, args, sim="replay", stop=self.stop_ev, hooks=self.hooks)
                    finally:
                        stop_rep.set()
                elif mode == "coche":
                    import obd
                    if args.clase == "generica":
                        args.clase = "coche"
                    conn = obd.OBD(p.get("puerto")) if p.get("puerto") else obd.OBD()
                    if not conn.is_connected():
                        raise RuntimeError("No hay conexión con el ELM327. Revise el puerto y que el contacto esté dado.")
                    self.last_result = cli.run(None, cfg, args, car=conn, stop=self.stop_ev, hooks=self.hooks)
                else:
                    lector = p.get("lector") or ""
                    if not lector:
                        raise RuntimeError("Elija el lector.")
                    tipo, canal = lectores.parse_id(lector) if ":" in lector else ("rp1210", lector)
                    if tipo != "rp1210":
                        br = args.bitrate or self.probes.get(lector)
                        if not br:
                            print("Buscando la velocidad de la máquina en modo escucha (no se envía nada)...")
                            pr = lectores.probe(tipo, canal)
                            if not pr["ok"]:
                                fallo = next((x["texto"] for x in pr["pasos"] if x["estado"] == "fallo"), "")
                                raise RuntimeError(f"{fallo} Pulse «Probar conexión» para ver qué revisar.")
                            br = pr["bitrate"]
                            self.probes[lector] = br
                        bus = lectores.open_bus(tipo, canal, br, listen_only=args.solo_escuchar)
                        buses.append(bus)
                        print(f"Lector {canal} conectado a {br // 1000} kbit/s"
                              f"{' (solo escuchar)' if args.solo_escuchar else ''}")
                        self.last_result = cli.run(bus, cfg, args, stop=self.stop_ev, hooks=self.hooks)
                        print("Lectura terminada.")
                        return
                    from ..rp1210 import RP1210Bus
                    lector = canal
                    bus = RP1210Bus(lector, device_id=args.dispositivo, protocol=args.protocolo, bitrate=args.bitrate)
                    buses.append(bus)
                    print(f"Lector {lector} conectado ({args.protocolo})")
                    self.last_result = cli.run(bus, cfg, args, j1587_api=lector, stop=self.stop_ev, hooks=self.hooks)
                print("Lectura terminada.")
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            self.lines.append({"t": datetime.now().strftime("%H:%M:%S"), "text": f"ERROR: {e}"})
            log.exception("Lectura fallida")
        finally:
            for b in buses:
                with contextlib.suppress(Exception):
                    b.shutdown()

    def stop(self) -> dict:
        self.stop_ev.set()
        return {"ok": True}

    def record(self, active: bool) -> dict:
        if "record" not in self.hooks:
            return {"ok": False, "error": "No hay lectura en curso."}
        threading.Thread(target=self.hooks["record"], args=(active,), daemon=True).start()
        return {"ok": True}

    def report(self, to: list[str], lang: str = "es") -> dict:
        if "report" not in self.hooks:
            return {"ok": False, "error": "No hay lectura en curso."}
        threading.Thread(target=self.hooks["report"], args=(to, lang), daemon=True).start()
        return {"ok": True}

    def prices(self, show: bool) -> dict:
        if "prices" not in self.hooks:
            return {"ok": False, "error": "No hay lectura en curso."}
        self.hooks["prices"](show)
        return {"ok": True}

    def pump(self, p: dict) -> dict:
        if "pump" not in self.hooks:
            return {"ok": False, "error": "Empiece una lectura antes de la prueba de bombas."}
        try:
            return {"ok": True, **(self.hooks["pump"](p.get("accion", ""), p) or {})}
        except ValueError as e:
            return {"ok": False, "error": str(e)}

    def check(self) -> dict:
        from ..setup_wizard import check
        buf = io.StringIO()
        cwd = os.getcwd()
        try:
            os.chdir(self.folder)
            with contextlib.redirect_stdout(buf):
                code = check(Path("."))
        finally:
            os.chdir(cwd)
        return {"ok": code == 0, "lines": buf.getvalue().splitlines()}

    def open_path(self, what: str, name: str = "") -> dict:
        base = self.folder / "sesiones"
        target = base / "grabaciones" if what == "grabaciones" else base
        if name:
            target = base / Path(name).name
        if not target.exists():
            return {"ok": False, "error": "No existe todavía."}
        if sys.platform == "win32":
            os.startfile(str(target))  # noqa: S606  (abre carpeta o PDF con el programa de Windows)
        else:
            webbrowser.open(target.as_uri())
        return {"ok": True}


def _slim(snap: dict | None) -> dict | None:
    """Lo que la ventana necesita (sin tendencias completas ni textos largos)."""
    if not snap:
        return None
    return {
        "session_id": snap.get("session_id"), "machine": snap.get("machine", {}),
        "summary": snap.get("summary", {}), "health": snap.get("health", {}),
        "tamper": {k: snap.get("tamper", {}).get(k) for k in ("verdict", "label", "score", "reported_hours",
                                                            "estimated_real_hours", "evidence")},
        "mods": snap.get("modifications", {}).get("findings", []), "usage": snap.get("usage", {}),
        "purchase": snap.get("purchase", {}), "compra": snap.get("compra"), "pricing": snap.get("pricing", {}),
        "show_prices": snap.get("show_prices", True),
        "lamps": snap.get("lamps", {}), "protocols": snap.get("protocols", []),
        "live": snap.get("live", {}), "recording": snap.get("recording"),
        "dtcs": [{k: d.get(k) for k in ("code", "name", "fmi_text", "severity", "active", "source_name", "cost_min_eur",
                                       "cost_max_eur", "difficulty", "kind", "freeze")} for d in snap.get("dtcs", [])][:24],
        "ecus": [{k: e.get(k) for k in ("address_hex", "name", "protocol", "engine_hours", "active_dtcs")}
                 for e in snap.get("ecus", [])],
        "location": snap.get("location"),
        "pump_test": snap.get("pump_test"), "pressures": snap.get("pressures", {}),
        "pump_specs": {k: {"alivio": v["alivio"], "pilotaje": v["pilotaje"], "nota": v["nota"]}
                       for k, v in hidraulica.SPECS.items()},
        "machine_class": snap.get("machine", {}).get("machine_class"),
    }


def make_handler(ctl: Controller):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # silencio en consola
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path, ctype: str):
            if not path.exists():
                self.send_error(404)
                return
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path == "/api/estado":
                ctl.last_seen = time.time()
                return self._json(ctl.state())
            if path.startswith("/enchufes/"):
                return self._file(enchufes.FOTOS / Path(path).name, "image/jpeg")
            if path.startswith("/fonts/"):
                return self._file(FONTS / Path(path).name, "font/ttf")
            name = "index.html" if path in ("/", "") else Path(path).name
            ctype = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                     ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml",
                     ".png": "image/png", ".ico": "image/x-icon"}.get(Path(name).suffix, "application/octet-stream")
            return self._file(STATIC / name, ctype)

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            try:
                p = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                p = {}
            path = self.path.split("?")[0]
            routes = {
                "/api/iniciar": lambda: ctl.start(p),
                "/api/parar": ctl.stop,
                "/api/grabar": lambda: ctl.record(bool(p.get("activo"))),
                "/api/informe": lambda: ctl.report(p.get("destinatarios") or [], p.get("idioma") or "es"),
                "/api/comprobar": ctl.check,
                "/api/bombas": lambda: ctl.pump(p),
                "/api/precios": lambda: ctl.prices(bool(p.get("mostrar"))),
                "/api/abrir": lambda: ctl.open_path(p.get("que", "sesiones"), p.get("nombre", "")),
                "/api/borrar": lambda: ctl.delete(p.get("ids") or []),
                "/api/probar": lambda: ctl.probe(p),
                "/api/empresa": lambda: ctl.set_company(p),
                "/api/enchufe": lambda: {"ok": True, **enchufes.info(p.get("marca", ""), p.get("modelo", ""),
                                                                     p.get("clase", ""))},
                "/api/enchufe/foto": lambda: {"ok": True, **enchufes.save_photo(
                    p.get("marca", ""), p.get("modelo", ""), p.get("imagen", ""), p.get("nota", ""), p.get("tipo", ""))},
                "/api/enviar": lambda: ctl.send_saved(p.get("ids") or [], p.get("destinatarios") or [],
                                                      p.get("idioma") or "es"),
            }
            if path not in routes:
                return self._json({"ok": False, "error": "ruta desconocida"}, 404)
            try:
                return self._json(routes[path]())
            except Exception as e:  # noqa: BLE001
                return self._json({"ok": False, "error": str(e)}, 500)
    return H


def open_window(url: str) -> None:
    """Ventana sin barra de direcciones (Edge/Chrome en modo app); si no, el navegador normal."""
    if sys.platform == "win32":
        for exe in (shutil.which("msedge"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", shutil.which("chrome")):
            if exe and Path(exe).exists():
                subprocess.Popen([exe, f"--app={url}", "--window-size=1360,860"])
                return
    webbrowser.open(url)


def serve(folder: str | Path = ".", port: int = PORT, open_ui: bool = True, idle_exit: float = 45) -> None:
    for name in ("stdout", "stderr"):  # con pythonw no hay consola
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    folder = Path(folder).resolve()
    url = f"http://127.0.0.1:{port}/"
    ctl = Controller(folder)
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(ctl))
    except OSError:
        # ya está abierta: solo se muestra la ventana
        if open_ui:
            open_window(url)
        return
    print(f"Estación de lectura en {url}")
    if open_ui:
        threading.Timer(0.6, open_window, args=(url,)).start()

    def watchdog():
        # al cerrar la ventana, el programa se cierra solo (salvo con una lectura en marcha)
        while True:
            time.sleep(5)
            busy = ctl.thread is not None and ctl.thread.is_alive()
            if idle_exit and not busy and time.time() - ctl.last_seen > idle_exit:
                srv.shutdown()
                return
    threading.Thread(target=watchdog, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ctl.stop()
        srv.server_close()
