"""Rol `demo`: solo lectura aplicado en el servidor en cada Lambda de la API."""
import importlib.util
import json
from pathlib import Path

import pytest

import fakes
from test_borrados_robustos import CognitoFalso, TablaUsuarios, _cargar

SRC = Path(__file__).resolve().parents[2] / "pf_corrosion_infra" / "lambda_src"

# (carpeta, metodo, recurso): cada ruta de escritura de api_stack.py
RUTAS_ESCRITURA = (
    [("api_usuarios", m, r) for m, r in [
        ("POST", "/usuarios"), ("PUT", "/usuarios/me"), ("PUT", "/usuarios/{id_usuario}"),
        ("DELETE", "/usuarios/{id_usuario}"), ("DELETE", "/usuarios/{id_usuario}/eliminar"),
        ("POST", "/colaborador"), ("POST", "/empresas"), ("PUT", "/empresas/{id_empresa}"),
        ("DELETE", "/empresas/{id_empresa}"), ("PUT", "/empresas/{id_empresa}/logo"),
        ("DELETE", "/empresas/{id_empresa}/logo"), ("POST", "/empresas/{id_empresa}/logo/upload-url"),
    ]]
    + [("api_puntos", m, r) for m, r in [
        ("POST", "/bloques"), ("PUT", "/bloques/{id_bloque}"), ("DELETE", "/bloques/{id_bloque}"),
        ("PUT", "/bloques/{id_bloque}/portada"), ("DELETE", "/bloques/{id_bloque}/portada"),
        ("POST", "/bloques/{id_bloque}/portada/upload-url"),
    ]]
    + [("api_mediciones", m, r) for m, r in [
        ("POST", "/mediciones/lote/eliminar"), ("POST", "/mediciones/lote/mover"),
        ("POST", "/mediciones/lote/renombrar"), ("DELETE", "/mediciones/{id_punto}"),
        ("PATCH", "/mediciones/{id_punto}"),
    ]]
    + [("inference", m, r) for m, r in [
        ("POST", "/mediciones/{id_punto}/reanalizar"), ("POST", "/medicion"),
        ("POST", "/medicion/upload-url"),
    ]]
)
CARPETAS = ("api_usuarios", "api_puntos", "api_mediciones", "inference")
GRUPOS_DEMO = ["demo", "[demo]", "admin,demo", "[admin demo]", "demo admin"]


def _modulo(carpeta, monkeypatch):
    for var, valor in {"TABLA_PUNTOS": "t-pm", "TABLA_PUNTOS_MEDICIONES": "t-pm"}.items():
        monkeypatch.setenv(var, valor)
    if carpeta == "api_usuarios":
        return _cargar("demo_api_usuarios", carpeta, monkeypatch)
    spec = importlib.util.spec_from_file_location(f"demo_{carpeta}", SRC / carpeta / "handler.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _evento(metodo, recurso, grupos=None, sub="s-1"):
    claims = {"sub": sub, "email": "x@example.com"}
    if grupos is not None:
        claims["cognito:groups"] = grupos
    return {
        "httpMethod": metodo, "resource": recurso, "body": "{}",
        "pathParameters": {"id_usuario": "U", "id_empresa": "E", "id_bloque": "B", "id_punto": "B"},
        "requestContext": {"authorizer": {"claims": claims}},
    }


def _sin_base(mod, monkeypatch):
    def prohibido(event):
        raise AssertionError("no debe leer usuarios")
    monkeypatch.setattr(mod, "_usuario_actual", prohibido)


@pytest.mark.parametrize("carpeta,metodo,recurso", RUTAS_ESCRITURA)
@pytest.mark.parametrize("grupos", GRUPOS_DEMO)
def test_demo_por_claim_no_escribe_en_ninguna_ruta(monkeypatch, carpeta, metodo, recurso, grupos):
    mod = _modulo(carpeta, monkeypatch)
    _sin_base(mod, monkeypatch)
    r = mod.lambda_handler(_evento(metodo, recurso, grupos), None)
    assert r["statusCode"] == 403
    assert json.loads(r["body"])["error"] == mod.MENSAJE_DEMO_SOLO_LECTURA


@pytest.mark.parametrize("carpeta,metodo,recurso", RUTAS_ESCRITURA)
def test_demo_por_fila_sin_claim_tampoco_escribe(monkeypatch, carpeta, metodo, recurso):
    mod = _modulo(carpeta, monkeypatch)
    monkeypatch.setattr(mod, "_usuario_actual", lambda ev: {"rol": "demo", "empresa_id": "EMP-D", "activo": True})
    r = mod.lambda_handler(_evento(metodo, recurso), None)
    assert r["statusCode"] == 403
    assert json.loads(r["body"])["error"] == mod.MENSAJE_DEMO_SOLO_LECTURA


def test_las_rutas_probadas_son_todas_las_de_escritura_del_stack():
    aws_cdk = pytest.importorskip("aws_cdk")
    from test_api_stack import _stacks
    api, _ = _stacks()
    metodos = api.find_resources("AWS::ApiGateway::Method", {"Properties": {"AuthorizationType": "COGNITO_USER_POOLS"}})
    escritura = [m for m in metodos.values() if m["Properties"]["HttpMethod"] != "GET"]
    assert len(escritura) == len(RUTAS_ESCRITURA)


@pytest.mark.parametrize("carpeta", CARPETAS)
@pytest.mark.parametrize("grupos", ["admin", "[admin]", "super_admin,admin", "cliente", None, "", "demonio", "[no_demo]"])
def test_otros_roles_no_son_demo(monkeypatch, carpeta, grupos):
    mod = _modulo(carpeta, monkeypatch)
    monkeypatch.setattr(mod, "_usuario_actual", lambda ev: {"rol": "admin", "empresa_id": "E"})
    assert mod._rechazo_demo(_evento("POST", "/x", grupos)) is None


@pytest.mark.parametrize("carpeta", CARPETAS[:3])
@pytest.mark.parametrize("metodo", ["GET", "HEAD", "OPTIONS"])
def test_lecturas_pasan_la_guarda(monkeypatch, carpeta, metodo):
    mod = _modulo(carpeta, monkeypatch)
    _sin_base(mod, monkeypatch)
    assert mod._rechazo_demo(_evento(metodo, "/x", "[demo]")) is None


@pytest.mark.parametrize("carpeta", CARPETAS)
def test_eventos_malformados_no_rompen_la_deteccion(monkeypatch, carpeta):
    mod = _modulo(carpeta, monkeypatch)
    for evento in ({"requestContext": None}, {"requestContext": {"authorizer": {"claims": None}}},
                   {"requestContext": {"authorizer": {"claims": {"cognito:groups": ["demo"]}}}}):
        assert isinstance(mod._es_demo_por_claims(evento), bool)


@pytest.fixture
def usuarios(monkeypatch):
    mod = _cargar("demo_usuarios_rutas", "api_usuarios", monkeypatch)
    filas = [
        {"id_usuario": "DEMO", "rol": "demo", "empresa_id": "EMP-D", "email": "demo@example.com", "cognito_sub": "s-d"},
        {"id_usuario": "SUP", "rol": "super_admin", "email": "sup@x.co", "cognito_sub": "s-s"},
        {"id_usuario": "CLI", "rol": "cliente", "empresa_id": "EMP-1", "email": "cli@x.co", "cognito_sub": "s-c"},
    ]
    monkeypatch.setattr(mod, "tabla", TablaUsuarios(filas))
    monkeypatch.setattr(mod, "cognito", CognitoFalso())
    return mod


def test_put_me_de_demo_es_403_y_no_escribe(usuarios):
    ev = _evento("PUT", "/usuarios/me", "demo", sub="s-d")
    ev["body"] = json.dumps({"nombre": "Otro"})
    r = usuarios.lambda_handler(ev, None)
    assert r["statusCode"] == 403
    assert usuarios.tabla.actualizados == []


def test_get_me_de_demo_funciona(usuarios):
    ev = _evento("GET", "/usuarios/me", "demo", sub="s-d")
    ev["requestContext"]["authorizer"]["claims"]["email"] = "demo@example.com"
    r = usuarios.lambda_handler(ev, None)
    assert r["statusCode"] == 200
    assert json.loads(r["body"])["rol"] == "demo"


def test_demo_no_lista_usuarios_ni_empresas(usuarios):
    for recurso in ("/usuarios", "/empresas"):
        r = usuarios.lambda_handler(_evento("GET", recurso, "demo", sub="s-d"), None)
        assert r["statusCode"] == 403


@pytest.mark.parametrize("ruta,metodo,body", [
    ("/usuarios", "POST", {"email": "n@x.co", "nombre": "N", "rol": "demo"}),
    ("/colaborador", "POST", {"nickname": "nn", "password": "Abcdef12", "rol": "demo", "empresa_id": "EMP-1"}),
    ("/usuarios/{id_usuario}", "PUT", {"rol": "demo"}),
])
def test_ni_super_admin_puede_crear_o_ascender_a_demo(usuarios, ruta, metodo, body):
    ev = _evento(metodo, ruta, "super_admin", sub="s-s")
    ev["pathParameters"]["id_usuario"] = "CLI"
    ev["body"] = json.dumps(body)
    r = usuarios.lambda_handler(ev, None)
    assert r["statusCode"] in (400, 403)
    assert usuarios.cognito.llamadas == []
    assert usuarios.tabla.escritos == [] and usuarios.tabla.actualizados == []


def test_ni_super_admin_cambia_el_rol_de_la_cuenta_demo(usuarios):
    ev = _evento("PUT", "/usuarios/{id_usuario}", "super_admin", sub="s-s")
    ev["pathParameters"]["id_usuario"] = "DEMO"
    ev["body"] = json.dumps({"rol": "admin"})
    r = usuarios.lambda_handler(ev, None)
    assert r["statusCode"] == 403
    assert usuarios.tabla.actualizados == []


def test_demo_lee_igual_que_cliente_en_mediciones(monkeypatch):
    mod = _modulo("api_mediciones", monkeypatch)
    item = {"empresa_id": "EMP-D"}
    for rol in ("demo", "cliente"):
        usuario = {"rol": rol, "empresa_id": "EMP-D"}
        assert mod._item_permitido(usuario, item) is True
        assert mod._item_permitido(usuario, {"empresa_id": "OTRA"}) is False
        assert mod._puede_gestionar(usuario) is False
        assert mod._ajenas_para_tecnico(usuario, "s", [{"tomado_por_id": "otro"}]) == []
    assert mod._item_permitido({"rol": "demo"}, item) is False


def test_demo_solo_ve_los_bloques_de_su_empresa(monkeypatch):
    mod = _modulo("api_puntos", monkeypatch)
    pedidos = []
    monkeypatch.setattr(mod, "_bloques_de_empresa", lambda e: pedidos.append(e) or [])
    monkeypatch.setattr(mod, "_usuario_actual", lambda ev: {"rol": "demo", "empresa_id": "EMP-D", "activo": True})
    monkeypatch.setattr(mod, "tabla_empresas", fakes.FakeTabla([{"id_empresa": "EMP-D", "activa": True}], claves=("id_empresa",)))
    ev = _evento("GET", "/bloques", "demo")
    ev["pathParameters"] = None
    ev["queryStringParameters"] = {"empresa_id": "OTRA"}
    r = mod.lambda_handler(ev, None)
    assert r["statusCode"] == 200
    assert pedidos == ["EMP-D"]
