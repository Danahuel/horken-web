import base64
import json

from medikktion import setup_wizard


def test_app_code_roundtrip():
    gs = {"project_info": {"project_number": "123456789", "project_id": "medikktion-test", "storage_bucket": "b"},
          "client": [{"client_info": {"mobilesdk_app_id": "1:123456789:android:abc"},
                      "api_key": [{"current_key": "AIzaSyTEST"}]}]}
    code = setup_wizard.app_code_from_google_services(gs)
    assert code.startswith("MDK1:")
    raw = code.split(":", 1)[1]
    d = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    assert d == {"k": "AIzaSyTEST", "a": "1:123456789:android:abc", "p": "medikktion-test", "s": "123456789", "b": "b"}


def test_rules_contain_emails():
    r = setup_wizard.build_rules(["a@gmail.com", "b@gmail.com"])
    assert "'a@gmail.com'" in r and "'b@gmail.com'" in r and "TU_CORREO" not in r
    assert r.count("rules_version") == 1 and "match /sessions/{id}" in r


def test_smtp_hostinger_ssl_and_gmail_starttls():
    from unittest import mock

    from medikktion import mailer
    assert mailer.guess_provider("info@midominio.es") == {"host": "smtp.hostinger.com", "port": 465}
    assert mailer.guess_provider("x@gmail.com")["port"] == 587
    with mock.patch("smtplib.SMTP_SSL") as ssl, mock.patch("smtplib.SMTP") as plain:
        mailer.connect({"host": "smtp.hostinger.com", "port": 465, "user": "a@b.es", "password": "x"})
        assert ssl.called and not plain.called
        mailer.connect({"host": "smtp.gmail.com", "port": 587, "user": "a@gmail.com", "password": "x"})
        assert plain.return_value.starttls.called


def test_service_key_found_and_path_cleaned(tmp_path, monkeypatch):
    import json as _json
    from medikktion import setup_wizard as w
    monkeypatch.setattr(w.Path, "home", staticmethod(lambda: tmp_path))
    (tmp_path / "Downloads").mkdir()
    key = tmp_path / "Downloads" / "medikktion-firebase-adminsdk-fbsvc-1a2b.json"
    key.write_text(_json.dumps({"type": "service_account", "project_id": "medikktion", "private_key": "x",
                                "client_email": "firebase-adminsdk-fbsvc@medikktion.iam.gserviceaccount.com"}))
    (tmp_path / "Downloads" / "google-services.json").write_text("{}")
    work = tmp_path / "portatil"
    work.mkdir()
    assert w.find_service_key(work) == key
    assert w.clean_path(f"& '{key}'") == str(key)
    assert w.clean_path(f'"{key}" ') == str(key)


def test_email_brackets_are_removed(monkeypatch):
    from medikktion import setup_wizard as w
    answers = iter(["[medikktion@verdexiatrade.com]", "nada", " App@Verdexiatrade.com "])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    assert w._ask_email("Tu email") == "medikktion@verdexiatrade.com"
    assert w._ask_email("Mecánico", optional=True) == "app@verdexiatrade.com"   # «nada» se rechaza y vuelve a preguntar


def test_rules_owner_and_guest():
    r = setup_wizard.build_rules(["yo@dominio.com"], ["prueba@dominio.com"])
    tit, inv = r.index("function titular()"), r.index("function invitado()")
    assert tit < r.index("'yo@dominio.com'") < inv < r.index("'prueba@dominio.com'")
    assert "CORREO_DEL_MECANICO" not in r and "TU_CORREO" not in r
    solo = setup_wizard.build_rules(["yo@dominio.com"], [])
    assert "CORREO_DEL_MECANICO" not in solo and "email in [\n        ]" in solo
