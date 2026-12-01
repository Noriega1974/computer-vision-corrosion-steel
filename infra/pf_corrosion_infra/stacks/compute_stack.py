"""CorriaComputeStack: four Lambda functions with IAM scoped per function to what its handler uses.

- api-usuarios: read/write `usuarios` and `empresas`, narrow Cognito admin-* actions, PutObject
  under `empresas/*` (folder marker) and read/delete only under `empresas/*/logo/*`.
- api-puntos: read/write the merged table and `bloques`; read-only `usuarios` and `empresas`;
  PutObject under `empresas/*` and read/delete only under `empresas/*/*/portada/*`.
- api-mediciones: read/write the merged table; read-only `usuarios`, `empresas`, `bloques`;
  PutObject under `empresas/*` (a move copies the photo, thumbnail and result).
- inference: read/write the merged table; S3 read/write only under `empresas/*` and `uploads/*`;
  read-only `usuarios`, `empresas`, `bloques`; read-only `unet/*`, `yolo/*`, `placa/*` on the
  models bucket. No Cognito actions and no write access to `usuarios`.

Model selection (CDK context, all optional; defaults are the production state, U-Net final):
-c model_type=unet|yolo        MODEL_TYPE env of the inference Lambda
-c model_key=<prefix>/<file>   S3 key in the models bucket; the prefix must match model_type
-c model_sha256=<hex>          optional integrity check after download
-c plate_model_key=<placa/file>  plate separator (on by default); `none` or `off` disables it
-c demo_email=<email>          verify this demo account in the daily job (api-usuarios env DEMO_EMAIL)
-c demo_password=<password>    also reset its password there (DEMO_PASSWORD); never commit it
-c plate_model_sha256=<hex>    defaults to the default separator's sha256; `none` skips the check
Lambda memory is fixed at 3008 MB for both models so latency comparisons are fair.
"""
import os

from aws_cdk import (
    Stack,
    Duration,
    aws_lambda as _lambda,
    aws_events as events,
    aws_events_targets as targets,
    aws_dynamodb as dynamodb,
    aws_cognito as cognito,
    aws_s3 as s3,
    aws_iam as iam,
)
from constructs import Construct

LAMBDA_SRC = os.path.join(os.path.dirname(__file__), "..", "lambda_src")

MODEL_TYPES = ("yolo", "unet")
DEFAULT_MODEL_TYPE = "unet"
DEFAULT_MODEL_KEYS = {
    "unet": "unet/unet_final_1024.onnx",
    "yolo": "yolo/yolo_final_ep80_1024.onnx",
}
# Plate separator (placa_model.py): second ONNX, under its own S3 prefix.
PLATE_MODEL_PREFIX = "placa/"
DEFAULT_PLATE_MODEL_KEY = "placa/separador_placa_v1_512.onnx"
DEFAULT_PLATE_MODEL_SHA256 = "a09b08692ae1ae0e3f3b722ecb40b290b8647356f6d1eeb1d50e83d31d4dadc3"
_DISABLED = ("none", "off", "false", "0", "")
# Lambda CPU scales with memory (~1 vCPU per 1769 MB). The U-Net peaks at ~1.2 GB RSS; 3008 MB gives
# ~1.7 vCPU and ~2x memory headroom. The same value is used for YOLO so latency comparisons are fair.
INFERENCE_MEMORY_MB = 3008
# Decision thresholds (definitive values from the final evaluation).
CONF_MINIMA = "0.25"  # YOLO confidence
UNET_THRESHOLD = "0.5"  # U-Net probability


class CorriaComputeStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        usuarios_table: dynamodb.Table,
        empresas_table: dynamodb.Table,
        bloques_table: dynamodb.Table,
        puntos_mediciones_table: dynamodb.Table,
        images_bucket: s3.Bucket,
        models_bucket: s3.Bucket,
        user_pool: cognito.UserPool,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        region = Stack.of(self).region
        common_env = {"REGION": region}

        # ── Model selection (CDK context, see module docstring) ──
        model_type = str(self.node.try_get_context("model_type") or DEFAULT_MODEL_TYPE).strip().lower()
        if model_type not in MODEL_TYPES:
            raise ValueError(f"context model_type must be one of {MODEL_TYPES}, got {model_type!r}")
        model_key = str(self.node.try_get_context("model_key") or DEFAULT_MODEL_KEYS[model_type])
        if not model_key.startswith(f"{model_type}/"):
            raise ValueError(
                f"context model_key must live under the {model_type}/ prefix for model_type={model_type} "
                "(IAM is scoped to the unet/ and yolo/ prefixes)"
            )
        model_sha256 = str(self.node.try_get_context("model_sha256") or "")

        # Plate separator: enabled by default; `-c plate_model_key=none` turns it off.
        plate_ctx = self.node.try_get_context("plate_model_key")
        plate_key = DEFAULT_PLATE_MODEL_KEY if plate_ctx is None else str(plate_ctx).strip()
        if plate_key.lower() in _DISABLED:
            plate_key = ""
        elif not plate_key.startswith(PLATE_MODEL_PREFIX):
            raise ValueError(
                f"context plate_model_key must live under the {PLATE_MODEL_PREFIX} prefix "
                "(IAM is scoped to the unet/, yolo/ and placa/ prefixes)"
            )
        plate_sha_ctx = self.node.try_get_context("plate_model_sha256")
        plate_sha256 = DEFAULT_PLATE_MODEL_SHA256 if plate_sha_ctx is None else str(plate_sha_ctx).strip()
        if plate_sha256.lower() in _DISABLED:
            plate_sha256 = ""

        # Optional demo account to verify daily; absent context means the env vars are not set.
        demo_email = str(self.node.try_get_context("demo_email") or "").strip()
        demo_password = str(self.node.try_get_context("demo_password") or "")

        # ── api-usuarios ──
        self.api_usuarios_fn = _lambda.Function(
            self,
            "ApiUsuariosFunction",
            function_name="pf-corrosion-api-usuarios",
            runtime=_lambda.Runtime.PYTHON_3_11,
            handler="handler.lambda_handler",
            code=_lambda.Code.from_asset(os.path.join(LAMBDA_SRC, "api_usuarios")),
            memory_size=128,
            timeout=Duration.seconds(30),
            environment={
                **common_env,
                "TABLA_USUARIOS": usuarios_table.table_name,
                "TABLA_EMPRESAS": empresas_table.table_name,
                "TABLA_PUNTOS_MEDICIONES": puntos_mediciones_table.table_name,
                "TABLA_BLOQUES": bloques_table.table_name,
                "USER_POOL_ID": user_pool.user_pool_id,
                "BUCKET_NAME": images_bucket.bucket_name,
                **({"DEMO_EMAIL": demo_email} if demo_email else {}),
                **({"DEMO_PASSWORD": demo_password} if demo_email and demo_password else {}),
            },
        )
        usuarios_table.grant_read_write_data(self.api_usuarios_fn)
        # POST /empresas leaves an empty `empresas/{id_empresa}/` marker in the bucket (logical company folder).
        # PutObject only, only under that prefix: never read or delete.
        images_bucket.grant_put(self.api_usuarios_fn, "empresas/*")
        # Company logo (`empresas/{id}/logo/*`): the upload is a presigned POST (signed by this role, covered by
        # the PutObject above); also reads (presigned GET, HEAD when setting) and deletes the previous logo, only under that prefix.
        images_bucket.grant_read(self.api_usuarios_fn, "empresas/*/logo/*")
        images_bucket.grant_delete(self.api_usuarios_fn, "empresas/*/logo/*")
        # DELETE /empresas/{id} (empty zone): lists the `empresas/` prefix and deletes only markers, i.e. keys
        # ending in "/". The `empresas/*/` pattern does not reach photos (their keys do not end in "/"), and the
        # handler only deletes 0-byte objects and logos and refuses if any other file remains.
        self.api_usuarios_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:ListBucket"],
                resources=[images_bucket.bucket_arn],
                conditions={"StringLike": {"s3:prefix": ["empresas/*"]}},
            )
        )
        self.api_usuarios_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:DeleteObject"],
                resources=[images_bucket.arn_for_objects("empresas/*/")],
            )
        )
        # Read: check that an empresa_id exists when creating a user with an explicit company (super_admin).
        # Write: POST /empresas, restricted to super_admin inside the handler.
        empresas_table.grant_read_write_data(self.api_usuarios_fn)
        # Only checks (via usuario-timestamp-index) whether a user to be deleted permanently has points or
        # measurements, to block the delete instead of leaving orphans; never writes here.
        puntos_mediciones_table.grant_read_data(self.api_usuarios_fn)
        # DELETE /empresas/{id}: counts the zone points (empresa_id-index GSI); read-only.
        bloques_table.grant_read_data(self.api_usuarios_fn)
        # Narrow Cognito admin-* actions the handler uses (create/delete/enable/disable users, set password,
        # group membership); not widened to cognito-idp:*.
        self.api_usuarios_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "cognito-idp:AdminCreateUser",
                    "cognito-idp:AdminDeleteUser",
                    "cognito-idp:AdminEnableUser",
                    "cognito-idp:AdminDisableUser",
                    "cognito-idp:AdminSetUserPassword",
                    "cognito-idp:AdminAddUserToGroup",
                    "cognito-idp:AdminRemoveUserFromGroup",
                    "cognito-idp:AdminUserGlobalSignOut",
                    # Daily demo-account check (see _verificar_cuenta_demo).
                    "cognito-idp:AdminGetUser",
                    "cognito-idp:AdminListGroupsForUser",
                    "cognito-idp:AdminUpdateUserAttributes",
                ],
                resources=[user_pool.user_pool_arn],
            )
        )

        # ── api-puntos ──
        self.api_puntos_fn = _lambda.Function(
            self,
            "ApiPuntosFunction",
            function_name="pf-corrosion-api-puntos",
            runtime=_lambda.Runtime.PYTHON_3_11,
            handler="handler.lambda_handler",
            code=_lambda.Code.from_asset(os.path.join(LAMBDA_SRC, "api_puntos")),
            memory_size=128,
            timeout=Duration.seconds(30),
            environment={
                **common_env,
                "TABLA_PUNTOS": puntos_mediciones_table.table_name,
                "TABLA_USUARIOS": usuarios_table.table_name,
                "TABLA_EMPRESAS": empresas_table.table_name,
                "TABLA_BLOQUES": bloques_table.table_name,
                "BUCKET_NAME": images_bucket.bucket_name,
            },
        )
        puntos_mediciones_table.grant_read_write_data(self.api_puntos_fn)
        # RBAC: read-only (resolve the caller's empresa_id/role via cognito-sub-index); never writes `usuarios`.
        usuarios_table.grant_read_data(self.api_puntos_fn)
        # Only validates that the empresa_id sent by super_admin exists when creating a point; never writes here.
        empresas_table.grant_read_data(self.api_puntos_fn)
        # The /bloques CRUD lives in this same Lambda.
        bloques_table.grant_read_write_data(self.api_puntos_fn)
        # POST /bloques leaves an empty `empresas/{empresa_id}/{id_bloque}/` marker in the bucket. PutObject only under that prefix.
        images_bucket.grant_put(self.api_puntos_fn, "empresas/*")
        # Point cover photo (`empresas/{e}/{b}/portada/*`): presigned POST (signed by this role), presigned GET,
        # HEAD when setting and delete of the previous one, only under that prefix.
        images_bucket.grant_read(self.api_puntos_fn, "empresas/*/*/portada/*")
        images_bucket.grant_delete(self.api_puntos_fn, "empresas/*/*/portada/*")
        # DELETE /bloques/{id} deletes the `empresas/{e}/{b}/` marker. The pattern ends in "/", so it reaches
        # only folder markers, not photos or results (their keys do not end in "/").
        self.api_puntos_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:DeleteObject"],
                resources=[images_bucket.arn_for_objects("empresas/*/*/")],
            )
        )

        # ── api-mediciones ──
        self.api_mediciones_fn = _lambda.Function(
            self,
            "ApiMedicionesFunction",
            function_name="pf-corrosion-api-mediciones",
            runtime=_lambda.Runtime.PYTHON_3_11,
            handler="handler.lambda_handler",
            code=_lambda.Code.from_asset(os.path.join(LAMBDA_SRC, "api_mediciones")),
            memory_size=512,
            timeout=Duration.seconds(30),
            environment={
                **common_env,
                "TABLA_MEDICIONES": puntos_mediciones_table.table_name,
                "TABLA_USUARIOS": usuarios_table.table_name,
                "TABLA_BLOQUES": bloques_table.table_name,
                "TABLA_EMPRESAS": empresas_table.table_name,
                "BUCKET_NAME": images_bucket.bucket_name,
            },
        )
        puntos_mediciones_table.grant_read_write_data(self.api_mediciones_fn)
        # TransactWriteItems (bulk move) is authorized by PutItem/DeleteItem, already covered above.
        # Read-only: validates the destination point of POST /mediciones/lote/mover.
        bloques_table.grant_read_data(self.api_mediciones_fn)
        # RBAC: read-only `usuarios` (resolve the caller); never writes.
        usuarios_table.grant_read_data(self.api_mediciones_fn)
        # Read-only `empresas`, to reject users whose affiliation was deactivated.
        empresas_table.grant_read_data(self.api_mediciones_fn)
        # Least privilege: reads (presigned GET, source of move copies) and deletes objects (DELETE and moves).
        # PutObject only under `empresas/*`: the destination of a move's copies.
        images_bucket.grant_read(self.api_mediciones_fn)
        images_bucket.grant_delete(self.api_mediciones_fn)
        images_bucket.grant_put(self.api_mediciones_fn, "empresas/*")

        # ── inference ──
        # Runtime deps (onnxruntime, numpy, Pillow) ship via a Lambda Layer built from
        # lambda_src/inference/layer (see its requirements.txt and the README for the build step, which needs
        # manylinux wheels and must run before a real deploy).
        inference_deps_layer = _lambda.LayerVersion(
            self,
            "InferenceDepsLayer",
            layer_version_name="pf-corrosion-inference-deps",
            code=_lambda.Code.from_asset(os.path.join(LAMBDA_SRC, "inference", "layer")),
            compatible_runtimes=[_lambda.Runtime.PYTHON_3_11],
            # The deployed CloudFormation template holds "?" where an em dash was once written (a Windows encoding
            # accident). Keep the literal "?" so cdk diff sees no description change, which would REPLACE the layer.
            description="onnxruntime, numpy, Pillow ? see requirements.txt in this asset",
        )

        self.inference_fn = _lambda.Function(
            self,
            "InferenceFunction",
            function_name="pf-corrosion-inference",
            runtime=_lambda.Runtime.PYTHON_3_11,
            handler="handler.lambda_handler",
            code=_lambda.Code.from_asset(
                os.path.join(LAMBDA_SRC, "inference"),
                # "layer" ships separately as InferenceDepsLayer above. Without this exclude the function zip would
                # duplicate its ~130MB of wheels and push function+layer past Lambda's 250MB unzipped hard limit.
                exclude=["layer", "__pycache__"],
            ),
            layers=[inference_deps_layer],
            memory_size=INFERENCE_MEMORY_MB,
            # 30 s = API Gateway's 29 s integration limit, rounded; a cold start (download ~98 MB + session load)
            # still fits. The ONNX is cached in /tmp (512 MB default holds the main model + the 26 MB separator).
            timeout=Duration.seconds(30),
            environment={
                **common_env,
                "TABLA_MEDICIONES": puntos_mediciones_table.table_name,
                "TABLA_USUARIOS": usuarios_table.table_name,
                "TABLA_BLOQUES": bloques_table.table_name,
                "TABLA_EMPRESAS": empresas_table.table_name,
                "BUCKET_NAME": images_bucket.bucket_name,
                # Model selection: the ONNX is downloaded from the models bucket at cold start (nothing is packaged in the zip).
                "MODEL_TYPE": model_type,
                "MODEL_BUCKET": models_bucket.bucket_name,
                "MODEL_KEY": model_key,
                **({"MODEL_SHA256": model_sha256} if model_sha256 else {}),
                # Plate separator (absent: the Lambda runs without it).
                **({"PLATE_MODEL_KEY": plate_key} if plate_key else {}),
                **({"PLATE_MODEL_SHA256": plate_sha256} if plate_key and plate_sha256 else {}),
                "CONF_MINIMA": CONF_MINIMA,
                "UNET_THRESHOLD": UNET_THRESHOLD,
                # Intentionally NO USER_POOL_ID / Cognito admin-* actions. Only a read-only DynamoDB grant on
                # `usuarios` (RBAC: resolve empresa_id/role of the caller uploading a measurement).
            },
        )
        puntos_mediciones_table.grant_read_write_data(self.inference_fn)
        # Least privilege on the image bucket: `empresas/*` (photos, thumbnails and final results) and
        # `uploads/*` (photos the web uploads with the presigned POST of POST /medicion/upload-url: the Lambda
        # signs with its role, so it needs PutObject there, then reads and deletes them). Nothing else.
        images_bucket.grant_read_write(self.inference_fn, "empresas/*")
        images_bucket.grant_read_write(self.inference_fn, "uploads/*")
        usuarios_table.grant_read_data(self.inference_fn)
        # Read-only `empresas`, to reject users whose affiliation was deactivated.
        empresas_table.grant_read_data(self.inference_fn)
        # Read-only: validates the optional bloque_id and freezes bloque_nombre in the measurement; never writes blocks.
        bloques_table.grant_read_data(self.inference_fn)
        # Model download: GetObject only, under unet/, yolo/ and placa/ (no List, no write, no other prefix).
        # Without s3:ListBucket a missing key shows up as AccessDenied instead of NoSuchKey (see the runbook).
        self.inference_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:GetObject"],
                resources=[
                    models_bucket.arn_for_objects("unet/*"),
                    models_bucket.arn_for_objects("yolo/*"),
                    models_bucket.arn_for_objects("placa/*"),
                ],
            )
        )
        # Intentionally NOT granted: write access to usuarios_table, Cognito actions.

        # ── EventBridge cleanup rule (collaborator expiry) ──
        # Invokes api-usuarios with no httpMethod, which routes to _handle_cleanup().
        cleanup_rule = events.Rule(
            self,
            "CleanupColaboradoresRule",
            rule_name="pf-corrosion-cleanup-colaboradores",
            schedule=events.Schedule.rate(Duration.days(1)),
        )
        cleanup_rule.add_target(targets.LambdaFunction(self.api_usuarios_fn))
