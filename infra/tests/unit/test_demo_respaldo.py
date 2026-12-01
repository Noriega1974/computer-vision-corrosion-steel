"""Tarea diaria: verificación de la cuenta demo, sin romper la limpieza de colaboradores."""
import json

import pytest
from botocore.exceptions import ClientError

import fakes
from test_borrados_robustos import _cargar

EMAIL = "demo@example.com"


class CognitoDemo:
    class exceptions:  # noqa: N801
        UserNotFoundException = ClientError

    def __init__(self, habilitado=True, grupos=("demo",), atributos=None, falla=None):
        self.habilitado, self.grupos = habilitado, list(grupos)
        self.atributos = atributos if atributos is not None else {"email": EMAIL, "email_verified": "true"}
        self.falla = falla
        self.llamadas = []

    def _reg(self, op, **kw):
        self.llamadas.append((op, kw))
        if self.falla == op:
            raise RuntimeError("boom")

    def admin_get_user(self, **kw):
        self._reg("get", **kw)
        return {"Enabled": self.habilitado, "UserAttributes": [{"Name": k, "Value": v} for k, v in self.atributos.items()]}

    def admin_list_groups_for_user(self, **kw):
        self._reg("grupos", **kw)
        return {"Groups": [{"GroupName": g} for g in self.grupos]}

    def admin_enable_user(self, **kw):
        self._reg("enable", **kw)

    def admin_add_user_to_group(self, **kw):
        self._reg("add_group", **kw)

    def admin_update_user_attributes(self, **kw):
        self._reg("update_attrs", **kw)

    def admin_set_user_password(self, **kw):
        self._reg("password", **kw)

    def ops(self):
        return [o for o, _ in self.llamadas]


class TablaVacia(fakes.FakeTabla):
    def scan(self, **kw):
        return {"Items": []}


@pytest.fixture
def u(monkeypatch):
    mod = _cargar("api_usuarios_respaldo", "api_usuarios", monkeypatch)
    monkeypatch.setattr(mod, "tabla", TablaVacia([{"id_usuario": "D", "email": EMAIL, "cognito_sub": "sub-d"}]))
    monkeypatch.delenv("DEMO_EMAIL", raising=False)
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    return mod


def _cron(u, cognito, monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(u, "cognito", cognito)
    return u.lambda_handler({}, None)


def test_sin_demo_email_no_toca_cognito(u, monkeypatch):
    c = CognitoDemo()
    r = _cron(u, c, monkeypatch)
    assert r["statusCode"] == 200 and c.llamadas == []


def test_cuenta_sana_solo_se_consulta(u, monkeypatch):
    c = CognitoDemo()
    _cron(u, c, monkeypatch, DEMO_EMAIL=EMAIL)
    assert c.ops() == ["get", "grupos"]
    assert c.llamadas[0][1]["Username"] == "sub-d"


def test_repara_deshabilitada_sin_grupo_y_email_alterado(u, monkeypatch):
    c = CognitoDemo(habilitado=False, grupos=(), atributos={"email": "otro@x.co", "email_verified": "false"})
    _cron(u, c, monkeypatch, DEMO_EMAIL=EMAIL)
    assert c.ops() == ["get", "enable", "grupos", "add_group", "update_attrs"]
    assert dict(c.llamadas[3][1])["GroupName"] == "demo"
    attrs = {a["Name"]: a["Value"] for a in c.llamadas[4][1]["UserAttributes"]}
    assert attrs == {"email": EMAIL, "email_verified": "true"}


def test_con_password_la_fija_permanente(u, monkeypatch):
    c = CognitoDemo()
    _cron(u, c, monkeypatch, DEMO_EMAIL=EMAIL, DEMO_PASSWORD="Secreto123")
    kw = c.llamadas[-1][1]
    assert c.ops()[-1] == "password" and kw["Password"] == "Secreto123" and kw["Permanent"] is True


def test_sin_fila_usa_el_email_como_usuario(u, monkeypatch):
    monkeypatch.setattr(u, "tabla", TablaVacia([]))
    c = CognitoDemo()
    _cron(u, c, monkeypatch, DEMO_EMAIL=EMAIL)
    assert c.llamadas[0][1]["Username"] == EMAIL


@pytest.mark.parametrize("op", ["get", "grupos", "enable", "add_group", "update_attrs", "password"])
def test_errores_de_cognito_no_rompen_la_limpieza(u, monkeypatch, op):
    c = CognitoDemo(habilitado=False, grupos=(), atributos={"email": "x@x.co"}, falla=op)
    r = _cron(u, c, monkeypatch, DEMO_EMAIL=EMAIL, DEMO_PASSWORD="Secreto123")
    assert r["statusCode"] == 200
    assert json.loads(r["body"]) == {"deshabilitados": 0}


def test_error_al_buscar_la_fila_no_rompe_la_limpieza(u, monkeypatch):
    def falla(email):
        raise RuntimeError("dynamo")
    monkeypatch.setattr(u, "_buscar_por_email", falla)
    r = _cron(u, CognitoDemo(), monkeypatch, DEMO_EMAIL=EMAIL)
    assert r["statusCode"] == 200
