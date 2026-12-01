"""Stack de autenticación: plan Essentials, grupo demo y trigger V2_0."""
import pytest

pytest.importorskip("aws_cdk")
from aws_cdk import App, Environment, assertions  # noqa: E402

from pf_corrosion_infra.stacks.auth_stack import CorriaAuthStack  # noqa: E402


@pytest.fixture(scope="module")
def plantilla():
    stack = CorriaAuthStack(App(), "A", env=Environment(account="111111111111", region="us-east-1"))
    return assertions.Template.from_stack(stack)


def test_pool_en_essentials_con_trigger_v2(plantilla):
    pools = plantilla.find_resources("AWS::Cognito::UserPool")
    assert len(pools) == 1
    props = next(iter(pools.values()))["Properties"]
    assert props["UserPoolTier"] == "ESSENTIALS"
    cfg = props["LambdaConfig"]["PreTokenGenerationConfig"]
    assert cfg["LambdaVersion"] == "V2_0"
    assert "DemoTokenFunction" in str(cfg["LambdaArn"])


def test_el_pool_se_conserva_y_no_se_reemplaza(plantilla):
    pool = next(iter(plantilla.find_resources("AWS::Cognito::UserPool").values()))
    assert pool["DeletionPolicy"] == "Retain" and pool["UpdateReplacePolicy"] == "Retain"
    assert "UserPoolName" in pool["Properties"] and pool["Properties"]["UserPoolName"] == "pf-corrosion-users"


def test_grupo_demo_con_precedencia_4(plantilla):
    plantilla.has_resource_properties("AWS::Cognito::UserPoolGroup", {"GroupName": "demo", "Precedence": 4})


def test_cognito_puede_invocar_el_trigger(plantilla):
    plantilla.has_resource_properties("AWS::Lambda::Permission", {"Principal": "cognito-idp.amazonaws.com"})
