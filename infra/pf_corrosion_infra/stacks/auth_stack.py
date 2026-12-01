"""CorriaAuthStack: Cognito User Pool (email as username, password policy) with five groups:
super_admin (precedence 0), admin, tecnico, cliente, demo (read-only).

No Cognito custom attribute for `empresa_id`: the DynamoDB `usuarios` table is the single source of
truth, resolved from `cognito_sub` via the `cognito-sub-index` GSI (api_usuarios `_usuario_actual`).
Duplicating it would create two sources that can drift, and custom attributes are irreversible once
created on a real User Pool.
"""
import os

from aws_cdk import (
    Stack,
    RemovalPolicy,
    Duration,
    aws_cognito as cognito,
    aws_lambda as _lambda,
)
from constructs import Construct

LAMBDA_SRC = os.path.join(os.path.dirname(__file__), "..", "lambda_src")


class CorriaAuthStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.user_pool = cognito.UserPool(
            self,
            "CorriaUserPool",
            user_pool_name="pf-corrosion-users",
            self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(email=True, username=False),
            sign_in_case_sensitive=False,
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            password_policy=cognito.PasswordPolicy(
                min_length=8,
                require_lowercase=True,
                require_uppercase=True,
                require_digits=True,
                require_symbols=False,
                temp_password_validity=Duration.days(7),
            ),
            mfa=cognito.Mfa.OFF,
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            # Pre Token Generation V2_0 needs Essentials or Plus (the pool is already on Essentials).
            feature_plan=cognito.FeaturePlan.ESSENTIALS,
            removal_policy=RemovalPolicy.RETAIN,
        )

        # Removes the self-service scope from the access token of `demo` users (see demo_token/handler.py).
        # Lives in this stack so the pool trigger adds no cross-stack dependency.
        self.demo_token_fn = _lambda.Function(
            self,
            "DemoTokenFunction",
            function_name="pf-corrosion-demo-token",
            runtime=_lambda.Runtime.PYTHON_3_11,
            handler="handler.lambda_handler",
            code=_lambda.Code.from_asset(os.path.join(LAMBDA_SRC, "demo_token"), exclude=["__pycache__"]),
            memory_size=128,
            timeout=Duration.seconds(5),
        )
        self.user_pool.add_trigger(
            cognito.UserPoolOperation.PRE_TOKEN_GENERATION_CONFIG,
            self.demo_token_fn,
            cognito.LambdaVersion.V2_0,
        )

        self.user_pool_client = self.user_pool.add_client(
            "CorriaWebClient",
            user_pool_client_name="pf-corrosion-web-client",
            auth_flows=cognito.AuthFlow(user_password=True, user_srp=True),
            generate_secret=False,
        )

        # Groups implement the multi-company RBAC model. `super_admin` is the only role that spans every
        # company; precedence 0 makes it win over any other group a user may carry.
        cognito.CfnUserPoolGroup(
            self,
            "SuperAdminGroup",
            user_pool_id=self.user_pool.user_pool_id,
            group_name="super_admin",
            description="Acceso total a todas las empresas",
            precedence=0,
        )
        cognito.CfnUserPoolGroup(
            self,
            "AdminGroup",
            user_pool_id=self.user_pool.user_pool_id,
            group_name="admin",
            description="Administradores con acceso total a su propia empresa",
            precedence=1,
        )
        cognito.CfnUserPoolGroup(
            self,
            "TecnicoGroup",
            user_pool_id=self.user_pool.user_pool_id,
            group_name="tecnico",
            description="Técnicos que realizan mediciones en campo",
            precedence=2,
        )
        cognito.CfnUserPoolGroup(
            self,
            "ClienteGroup",
            user_pool_id=self.user_pool.user_pool_id,
            group_name="cliente",
            description="Clientes con acceso de solo lectura",
            precedence=3,
        )
        # Read-only visitor account. Enforced in every API handler (JWT group and `usuarios` row), never only in the UI.
        cognito.CfnUserPoolGroup(
            self,
            "DemoGroup",
            user_pool_id=self.user_pool.user_pool_id,
            group_name="demo",
            description="Cuenta de demostración de solo lectura",
            precedence=4,
        )
