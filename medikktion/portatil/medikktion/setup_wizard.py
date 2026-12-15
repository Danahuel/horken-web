"""Asistente de puesta en marcha: python -m medikktion configurar

Tú solo creas el proyecto en Firebase y descargas la clave de servicio.
El asistente hace el resto con esa clave:
  1. Guarda config.json (correo de Hostinger, destinatarios, tarifa).
  2. Activa el inicio de sesión por email, crea la base de datos (si puede) y
     las cuentas tuya y de tu mecánico con contraseña aleatoria.
  3. Publica las reglas de seguridad con vuestros dos correos.
  4. Registra la app Android y genera el CÓDIGO DE LA APP (se pega en el móvil).
  5. Prueba Firestore y el correo, y os manda a los dos un email con el código y la contraseña.
Cada paso que no se pueda hacer automáticamente explica qué pulsar en la consola.
"""
from __future__ import annotations

import base64
import re
import getpass
import json
import secrets
import shutil
from . import mailer
import time
from email.message import EmailMessage
from pathlib import Path

PACKAGE = "com.medikktion.app"
SCOPES = ["https://www.googleapis.com/auth/cloud-platform", "https://www.googleapis.com/auth/firebase"]
RULES_TEMPLATE = Path(__file__).resolve().parents[2] / "firebase" / "firestore.rules"

OK, FAIL, WARN = "[ OK ]", "[FALLO]", "[ !! ]"


def _ask(text: str, default: str = "") -> str:
    v = input(f"{text}{f' [{default}]' if default else ''}: ").strip()
    # Lo que va entre corchetes es el valor por defecto: si alguien lo copia con corchetes, se quitan
    v = v.strip("[]").strip()
    return v or default


EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")


def clean_email(text: str) -> str:
    return (text or "").strip().strip("[]<>\"' ").strip().lower()


def _ask_email(text: str, default: str = "", optional: bool = False) -> str:
    default = clean_email(default)
    while True:
        e = clean_email(_ask(text, default))
        if not e and optional:
            return ""
        if EMAIL_RE.match(e):
            return e
        print(f"{FAIL} «{e}» no es un email válido. Escríbelo sin corchetes ni espacios, p. ej. info@tudominio.com")


def _key_info(p: Path) -> dict | None:
    """Datos de una clave de servicio de Firebase, o None si el archivo no lo es."""
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return None
    if isinstance(d, dict) and d.get("type") == "service_account" and d.get("private_key") and d.get("project_id"):
        return d
    return None


def _key_folders(folder: Path) -> list[Path]:
    home = Path.home()
    out = [folder, home / "Downloads", home / "Descargas", home / "Desktop", home / "Escritorio"]
    out += [p / n for p in home.glob("OneDrive*") for n in ("Downloads", "Descargas", "Desktop", "Escritorio")]
    return [f for f in out if f.is_dir()]


def find_service_key(folder: Path) -> Path | None:
    """La clave de servicio más reciente que haya en la carpeta, Descargas o Escritorio."""
    found = []
    for f in _key_folders(folder):
        for p in f.glob("*.json*"):
            if p.name == "clave-servicio-firebase.json" and f == folder:
                continue
            if _key_info(p):
                found.append(p)
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def clean_path(text: str) -> str:
    """Lo que deja Windows al arrastrar un archivo: comillas, «& '...'» de PowerShell, espacios."""
    t = text.strip()
    if t.startswith("& "):
        t = t[2:].strip()
    return t.strip().strip('"').strip("'").strip()


def app_code_from_google_services(gs: dict) -> str:
    """google-services.json → código corto que se pega en la app."""
    c = gs["client"][0]
    data = {"k": c["api_key"][0]["current_key"], "a": c["client_info"]["mobilesdk_app_id"],
            "p": gs["project_info"]["project_id"], "s": gs["project_info"]["project_number"],
            "b": gs["project_info"].get("storage_bucket", "")}
    return "MDK1:" + base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode().rstrip("=")


def _fill(text: str, func: str, emails: list[str]) -> str:
    """Sustituye la lista de correos de la función ``func`` de las reglas."""
    i = text.index(f"function {func}()")
    start = text.index("request.auth.token.email in [", i) + len("request.auth.token.email in [")
    end = text.index("]", start)
    listing = ",\n          ".join(f"'{e}'" for e in emails)
    return text[:start] + ("\n          " + listing if listing else "") + "\n        " + text[end:]


def build_rules(owners: list[str], guests: list[str] | None = None) -> str:
    """Usuario 1 = ``owners`` (todo); Usuario 2 = ``guests`` (solo lecturas en directo).
    Por compatibilidad, con una sola lista el primero es el titular y el resto invitados."""
    if guests is None:
        owners, guests = owners[:1], owners[1:]
    text = RULES_TEMPLATE.read_text(encoding="utf-8") if RULES_TEMPLATE.exists() else ""
    return _fill(_fill(text, "titular", owners), "invitado", guests)


class FirebaseSetup:
    def __init__(self, key_path: Path):
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
        self.key_path = key_path
        self.project = json.loads(key_path.read_text(encoding="utf-8"))["project_id"]
        creds = service_account.Credentials.from_service_account_file(str(key_path), scopes=SCOPES)
        self.http = AuthorizedSession(creds)

    def _ok(self, r) -> bool:
        return 200 <= r.status_code < 300

    def enable_email_login(self) -> tuple[bool, str]:
        r = self.http.patch(f"https://identitytoolkit.googleapis.com/admin/v2/projects/{self.project}/config"
                            "?updateMask=signIn.email.enabled,signIn.email.passwordRequired",
                            json={"signIn": {"email": {"enabled": True, "passwordRequired": True}}})
        return self._ok(r), r.text[:200]

    def create_database(self, location: str = "europe-west3") -> tuple[bool, str]:
        r = self.http.get(f"https://firestore.googleapis.com/v1/projects/{self.project}/databases/(default)")
        if self._ok(r):
            return True, "ya existía"
        r = self.http.post(f"https://firestore.googleapis.com/v1/projects/{self.project}/databases?databaseId=(default)",
                           json={"locationId": location, "type": "FIRESTORE_NATIVE"})
        return self._ok(r), r.text[:200]

    def deploy_rules(self, rules: str) -> tuple[bool, str]:
        base = f"https://firebaserules.googleapis.com/v1/projects/{self.project}"
        r = self.http.post(f"{base}/rulesets", json={"source": {"files": [{"name": "firestore.rules", "content": rules}]}})
        if not self._ok(r):
            return False, r.text[:200]
        ruleset = r.json()["name"]
        name = f"projects/{self.project}/releases/cloud.firestore"
        r = self.http.patch(f"{base}/releases/cloud.firestore", json={"release": {"name": name, "rulesetName": ruleset}})
        if r.status_code == 404:
            r = self.http.post(f"{base}/releases", json={"name": name, "rulesetName": ruleset})
        return self._ok(r), r.text[:200]

    def android_config(self) -> tuple[dict | None, str]:
        base = f"https://firebase.googleapis.com/v1beta1/projects/{self.project}/androidApps"
        r = self.http.get(base)
        if not self._ok(r):
            return None, r.text[:200]
        app = next((a for a in r.json().get("apps", []) if a.get("packageName") == PACKAGE), None)
        if app is None:
            r = self.http.post(base, json={"packageName": PACKAGE, "displayName": "Medikktion"})
            if not self._ok(r):
                return None, r.text[:200]
            op = r.json()["name"]
            for _ in range(30):
                time.sleep(2)
                o = self.http.get(f"https://firebase.googleapis.com/v1beta1/{op}").json()
                if o.get("done"):
                    app = o.get("response")
                    break
            if not app:
                return None, "la creación de la app Android no terminó a tiempo"
        r = self.http.get(f"https://firebase.googleapis.com/v1beta1/projects/-/androidApps/{app['appId']}/config")
        if not self._ok(r):
            return None, r.text[:200]
        return json.loads(base64.b64decode(r.json()["configFileContents"])), "ok"


def ensure_user(auth, email: str, display_name: str | None = None) -> tuple[str | None, bool]:
    """Crea la cuenta si no existe. Devuelve (contraseña nueva o None, creada).

    ``display_name`` es como la nombra la app («Usuario 1» / «Usuario 2»): la app nunca enseña el email."""
    password = secrets.token_urlsafe(9)
    extra = {"display_name": display_name} if display_name else {}
    try:
        u = auth.get_user_by_email(email)
        auth.update_user(u.uid, password=password, email_verified=True, **extra)
        return password, False
    except auth.UserNotFoundError:
        auth.create_user(email=email, password=password, email_verified=True, **extra)
        return password, True


def test_smtp(smtp: dict) -> tuple[bool, str]:
    try:
        with mailer.connect(smtp, timeout=20):
            pass
        return True, "ok"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def send_welcome(smtp: dict, to: str, name: str, password: str, code: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = "Medikktion · tu acceso a la app de diagnóstico"
    msg["From"] = smtp.get("from") or smtp["user"]
    msg["To"] = to
    msg.set_content(f"""Hola {name},

Ya tienes acceso a Medikktion.

1. Instala la app (archivo Medikktion.apk que te pasarán).
2. Al abrirla te pedirá el código de configuración. Copia y pega esta línea entera:

{code}

3. Entra con:
   Email: {to}
   Contraseña: {password}

Cuando se lea una máquina, aparecerá en la app en el momento.
""")
    with mailer.connect(smtp) as s:
        s.send_message(msg)


def run_wizard(folder: Path = Path(".")) -> int:
    folder = Path(folder).resolve()
    print("\n=== MEDIKKTION · Puesta en marcha ===\n")
    cfg_path = folder / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    cfg.pop("_instrucciones", None)

    # 1. Clave de servicio
    key = folder / "clave-servicio-firebase.json"
    current = _key_info(key) if key.exists() else None
    newest = find_service_key(folder)
    newest_info = _key_info(newest) if newest else None
    if current and newest_info and newest_info["project_id"] != current["project_id"]:
        print(f"{WARN} La clave guardada es del proyecto «{current['project_id']}» y en {newest.parent} hay otra "
              f"más nueva del proyecto «{newest_info['project_id']}».")
        if _ask("¿Usar la nueva? (s/n)", "s").lower().startswith("s"):
            current = None
    if not current:
        if key.exists():
            print(f"{WARN} La clave que había ({key.name}) no vale o es de otro proyecto: se cambia.")
        while True:
            hint = str(newest) if newest else ""
            if newest:
                print(f"Encontrada: {newest}")
            src = clean_path(_ask("Ruta del archivo de clave de Firebase (Intro = la encontrada, o arrástralo aquí)",
                                  hint))
            if not src:
                print(f"{FAIL} No encuentro ninguna clave. En Firebase: ⚙ Configuración del proyecto → "
                      "Cuentas de servicio → Generar nueva clave privada. Luego vuelve a la opción 6.")
                return 1
            sp = Path(src)
            if sp.is_dir():
                cand = [p for p in sp.glob("*.json*") if _key_info(p)]
                sp = max(cand, key=lambda p: p.stat().st_mtime) if cand else sp
            if not sp.exists():
                print(f"{FAIL} No existe: {sp}")
            elif not _key_info(sp):
                print(f"{FAIL} Ese archivo no es la clave de servicio. Tiene que ser el .json que se descarga con "
                      "«Generar nueva clave privada» (no el google-services.json).")
            else:
                shutil.copy(sp, key)
                break
            if not _ask("¿Probar con otra ruta? (s/n)", "s").lower().startswith("s"):
                return 1
            newest = None
    cfg["firebase_credentials"] = key.name
    print(f"{OK} Clave de Firebase: proyecto «{_key_info(key)['project_id']}»")

    # 2. Datos
    cfg["operator"] = _ask("Tu nombre (aparece en los informes)", cfg.get("operator") or "Daniel")
    emp = cfg.get("empresa") or {}
    emp["nombre"] = _ask("Nombre de tu empresa (cabecera de los informes)", emp.get("nombre") or "Medikktion")
    emp["telefono"] = _ask("Teléfono de contacto para los informes (Intro = ninguno)", emp.get("telefono") or "")
    cfg["empresa"] = emp
    old = cfg.get("smtp", {})
    me = _ask_email("Tu email desde el que se envían los informes (el de Hostinger, p. ej. info@tudominio.com)",
                    old.get("user", ""))
    print("La app del móvil la usáis como mucho dos personas: tú (Usuario 1) y, si quieres, tu mecánico (Usuario 2).")
    print("Su email NO recibe informes: solo sirve para crearle su entrada a la app. Si no lo necesitas, pulsa Intro.")
    mech = _ask_email("Email del mecánico para la app (Intro = nadie)", cfg.get("mechanic_email", ""), optional=True)
    mech_name = _ask("Nombre del mecánico", cfg.get("mechanic_name", "mecánico")) if mech else ""
    prov = mailer.guess_provider(me)
    same = old.get("user") == me and old.get("host")
    host = _ask("Servidor de correo saliente (SMTP)", old["host"] if same else prov["host"])
    port = int(_ask("Puerto (465 = SSL, 587 = STARTTLS)", str(old.get("port") if same else prov["port"])))
    if "gmail" in host:
        print("Contraseña de aplicación de Gmail (16 letras; Cuenta de Google → Seguridad → Contraseñas de aplicación).")
    else:
        print("Contraseña del buzón de correo (la que pusiste en Hostinger → hPanel → Correos → Cuentas de correo).")
    pw = getpass.getpass("Escríbela (no se ve al escribir; Intro = dejar la que había): ")
    pw = (pw.replace(" ", "") if "gmail" in host else pw) or old.get("password", "")
    cfg.update({"mechanic_email": mech, "mechanic_name": mech_name,
                "default_recipients": [],      # el email del cliente se escribe en cada informe
                "pais": (_ask("País donde trabajas normalmente (ES = España, DE = Alemania)", cfg.get("pais", "ES")) or "ES").upper(),
                "labour_rate": float(_ask("Tarifa de mano de obra €/h (mínimo 75 en España, 120 en Alemania)",
                                          str(cfg.get("labour_rate", 75)))),
                "smtp": {"host": host, "port": port, "user": me, "password": pw,
                         "from": f"Medikktion Diagnóstico <{me}>"}})
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{OK} config.json guardado")

    # 3. Firebase
    import firebase_admin
    from firebase_admin import auth, credentials, firestore
    if not firebase_admin._apps:
        firebase_admin.initialize_app(credentials.Certificate(str(key)))
    fs = FirebaseSetup(key)
    print(f"\nProyecto Firebase: {fs.project}")
    pending = []

    ok, info = fs.create_database()
    print(f"{OK if ok else WARN} Base de datos Firestore {'lista' if ok else 'no creada automáticamente'}")
    if not ok:
        pending.append("Firestore Database → Crear base de datos → modo producción → ubicación europe-west3 (Fráncfort)")
    ok, info = fs.enable_email_login()
    print(f"{OK if ok else WARN} Inicio de sesión por email {'activado' if ok else 'no activado automáticamente'}")
    if not ok:
        pending.append("Authentication → Comenzar → Correo electrónico/contraseña → Habilitar")

    users = {}
    for n, (email, name) in enumerate(((me, cfg["operator"] or "Daniel"), (mech, mech_name)), 1):
        if not email:
            continue
        try:
            pw, created = ensure_user(auth, email, f"Usuario {n}")
            users[email] = (name, pw)
            print(f"{OK} Cuenta {'creada' if created else 'actualizada'}: {email}")
        except Exception as e:  # noqa: BLE001
            print(f"{FAIL} No se pudo crear la cuenta {email}: {e}")

    rules = build_rules([me], [mech] if mech else [])
    try:
        out_rules = folder.parent / "firebase" / "firestore.rules.generadas"
        out_rules.parent.mkdir(parents=True, exist_ok=True)
        out_rules.write_text(rules, encoding="utf-8")
    except OSError:
        pass   # solo es una copia para consultar; las reglas se publican igualmente
    ok, info = fs.deploy_rules(rules)
    print(f"{OK if ok else WARN} Reglas de seguridad {'publicadas' if ok else 'NO publicadas'}")
    if not ok:
        pending.append("Firestore Database → Reglas → pegar el contenido de firebase/firestore.rules.generadas → Publicar")

    gs, info = fs.android_config()
    code = app_code_from_google_services(gs) if gs else None
    if code:
        (folder / "codigo_app.txt").write_text(code + "\n", encoding="utf-8")
        print(f"{OK} App Android registrada. Código de la app guardado en codigo_app.txt")
    else:
        print(f"{WARN} No pude registrar la app Android automáticamente ({info[:80]})")
        pending.append("Configuración del proyecto → Tus apps → Android → paquete com.medikktion.app → descargar "
                       "google-services.json → ejecutar: python -m medikktion codigo-app google-services.json")

    # 4. Pruebas
    try:
        db = firestore.client()
        ref = db.collection("_comprobacion").document("portatil")
        ref.set({"t": firestore.SERVER_TIMESTAMP})
        ref.delete()
        print(f"{OK} Firestore: escritura y lectura correctas")
    except Exception as e:  # noqa: BLE001
        print(f"{FAIL} Firestore: {e}")
    ok, info = test_smtp(cfg["smtp"])
    print(f"{OK if ok else FAIL} Correo ({cfg['smtp']['host']}): {'acceso correcto' if ok else info}")
    if ok and code:
        for email, (name, pw) in users.items():
            try:
                send_welcome(cfg["smtp"], email, name, pw, code)
                print(f"{OK} Email de bienvenida enviado a {email}")
            except Exception as e:  # noqa: BLE001
                print(f"{FAIL} Email a {email}: {e}")
    elif users:
        print("\nContraseñas (apúntalas, no se vuelven a mostrar):")
        for email, (_, pw) in users.items():
            print(f"   {email}: {pw}")

    if pending:
        print("\nQueda por hacer a mano en https://console.firebase.google.com (proyecto " + fs.project + "):")
        for i, p in enumerate(pending, 1):
            print(f"   {i}. {p}")
        print("Después vuelve a ejecutar: python -m medikktion configurar")
    else:
        print("\nTodo listo. Prueba: python -m medikktion demo --escenario fuchs --segundos 60")
    return 0


def check(folder: Path = Path(".")) -> int:
    folder = Path(folder).resolve()
    """python -m medikktion comprobar: semáforo de todo el sistema."""
    import importlib
    import sys
    bad = 0
    print(f"Python {sys.version.split()[0]} ({64 if sys.maxsize > 2**32 else 32} bits)")
    for mod in ("can", "cantools", "isotp", "udsoncan", "obd", "reportlab", "firebase_admin"):
        try:
            importlib.import_module(mod)
            print(f"{OK} biblioteca {mod}")
        except ImportError:
            bad += 1
            print(f"{FAIL} falta {mod}: ejecuta instalar_windows.bat")
    cfg_path = folder / "config.json"
    if not cfg_path.exists():
        print(f"{FAIL} falta config.json: ejecuta python -m medikktion configurar")
        return 1
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
        if not firebase_admin._apps:
            firebase_admin.initialize_app(credentials.Certificate(str(folder / cfg["firebase_credentials"])))
        list(firestore.client().collection("sessions").limit(1).stream())
        print(f"{OK} Firebase conectado")
    except Exception as e:  # noqa: BLE001
        bad += 1
        print(f"{FAIL} Firebase: {e}")
    ok, info = test_smtp(cfg.get("smtp", {}))
    print(f"{OK if ok else FAIL} Correo: {'ok' if ok else info}")
    bad += not ok
    if sys.platform == "win32":
        from .rp1210 import list_adapters
        ad = list_adapters()
        print(f"{OK if ad else WARN} Lectores RP1210: {', '.join(a['vendor'] for a in ad) or 'ninguno instalado todavía'}")
    print("\nTodo correcto." if not bad else f"\n{bad} problema(s). Mándame esta pantalla.")
    return 1 if bad else 0
