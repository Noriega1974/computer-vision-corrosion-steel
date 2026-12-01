"""Trigger Pre Token Generation V2_0: quita el scope de autoservicio solo a `demo`."""
import copy
import importlib.util
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "pf_corrosion_infra" / "lambda_src" / "demo_token" / "handler.py"
SCOPE = "aws.cognito.signin.user.admin"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("demo_token_handler", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _evento(grupos, response=None):
    return {
        "version": "2",
        "triggerSource": "TokenGeneration_Authentication",
        "request": {"groupConfiguration": {"groupsToOverride": grupos, "iamRolesToOverride": []}},
        "response": {} if response is None else response,
    }


def test_demo_pierde_el_scope(mod):
    r = mod.lambda_handler(_evento(["demo"]), None)
    assert r["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]["scopesToSuppress"] == [SCOPE]


def test_demo_con_otros_grupos_tambien(mod):
    r = mod.lambda_handler(_evento(["cliente", "demo"]), None)
    assert SCOPE in r["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]["scopesToSuppress"]


def test_demo_conserva_lo_que_ya_habia_y_no_duplica(mod):
    previo = {"claimsAndScopeOverrideDetails": {"accessTokenGeneration": {"scopesToSuppress": ["x", SCOPE]},
                                                 "idTokenGeneration": {"claimsToAddOrOverride": {"a": "b"}}}}
    r = mod.lambda_handler(_evento(["demo"], previo), None)
    det = r["response"]["claimsAndScopeOverrideDetails"]
    assert det["accessTokenGeneration"]["scopesToSuppress"] == ["x", SCOPE]
    assert det["idTokenGeneration"] == {"claimsToAddOrOverride": {"a": "b"}}


@pytest.mark.parametrize("grupos", [["admin"], ["super_admin", "cliente"], [], None, ["demonio"]])
def test_otros_usuarios_no_cambian(mod, grupos):
    ev = _evento(grupos)
    original = copy.deepcopy(ev)
    assert mod.lambda_handler(ev, None) == original


@pytest.mark.parametrize("ev", [None, {}, {"request": None}, {"request": {}}, {"request": {"groupConfiguration": None}},
                                {"request": {"groupConfiguration": {"groupsToOverride": 5}}}, "texto", []])
def test_eventos_malformados_nunca_lanzan(mod, ev):
    mod.lambda_handler(ev, None)


def test_respuesta_no_dict_se_corrige_sin_lanzar(mod):
    ev = _evento(["demo"])
    ev["response"] = None
    r = mod.lambda_handler(ev, None)
    assert SCOPE in r["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]["scopesToSuppress"]


def test_demo_with_null_override_details_as_sent_by_cognito(mod):
    # Real V2_0 events carry "claimsAndScopeOverrideDetails": null.
    ev = _evento(["demo"], response={"claimsAndScopeOverrideDetails": None})
    out = mod.lambda_handler(ev, None)
    acceso = out["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]
    assert acceso["scopesToSuppress"] == ["aws.cognito.signin.user.admin"]


def test_demo_with_null_nested_keys(mod):
    ev = _evento(["demo"], response={"claimsAndScopeOverrideDetails": {"accessTokenGeneration": None}})
    out = mod.lambda_handler(ev, None)
    acceso = out["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]
    assert acceso["scopesToSuppress"] == ["aws.cognito.signin.user.admin"]
