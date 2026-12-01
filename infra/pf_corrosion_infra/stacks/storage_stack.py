"""CorriaStorageStack: DynamoDB tables and S3 buckets.

- `usuarios`: GSIs `empresa-index` (list a company's users without a scan) and `cognito-sub-index`
  (`id_usuario` is not the JWT `sub`, so resolving the caller needs this index).
- `empresas`: PK `id_empresa`; multi-tenant company records.
- `bloques`: PK `id_bloque` + GSI `empresa_id-index`; a block is a folder inside a company.
- Fused points+measurements table: PK `id_punto`, SK `sk` ("MED#{timestamp}" for measurements; an
  old "METADATA" point record may exist). GSIs: ClaveLogicaIndex, nivel-timestamp-index,
  tipo-timestamp-index and usuario-timestamp-index (HASH usuario_id, RANGE timestamp).
- Images bucket: `empresas/{empresa_id}/{bloque_id}/...` and `uploads/`.
- `models_bucket`: private, versioned, for the ONNX models (`unet/`, `yolo/`, `placa/`). The U-Net
  (~98 MB) does not fit in the Lambda (the dependency layer takes ~131 MB of the 250 MB unzipped
  limit), so inference downloads it at cold start (lambda_src/inference/model_store.py,
  docs/runbook_unet.md). Separate from the images bucket on purpose: different lifecycle, no CORS,
  no presigned URLs, and api-mediciones can read the whole images bucket, which must never include
  model weights.
"""
from aws_cdk import (
    Stack,
    RemovalPolicy,
    Duration,
    aws_dynamodb as dynamodb,
    aws_s3 as s3,
)
from constructs import Construct


class CorriaStorageStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # ── usuarios table ──
        self.usuarios_table = dynamodb.Table(
            self,
            "UsuariosTable",
            table_name="pf-corrosion-usuarios",
            partition_key=dynamodb.Attribute(name="id_usuario", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )
        self.usuarios_table.add_global_secondary_index(
            index_name="email-index",
            partition_key=dynamodb.Attribute(name="email", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )
        # List a company's users without a scan.
        self.usuarios_table.add_global_secondary_index(
            index_name="empresa-index",
            partition_key=dynamodb.Attribute(name="empresa_id", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )
        # Resolve the user item from the JWT `sub` (id_usuario != cognito_sub, see the module docstring).
        self.usuarios_table.add_global_secondary_index(
            index_name="cognito-sub-index",
            partition_key=dynamodb.Attribute(name="cognito_sub", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # ── empresas table ──
        self.empresas_table = dynamodb.Table(
            self,
            "EmpresasTable",
            table_name="pf-corrosion-empresas",
            partition_key=dynamodb.Attribute(name="id_empresa", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )

        # ── bloques table ──
        # One level: company -> block, no nesting. A block is a "folder" inside a company.
        self.bloques_table = dynamodb.Table(
            self,
            "BloquesTable",
            table_name="pf-corrosion-bloques",
            partition_key=dynamodb.Attribute(name="id_bloque", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )
        # List a company's blocks without a scan (GET /bloques for company-scoped roles).
        self.bloques_table.add_global_secondary_index(
            index_name="empresa_id-index",
            partition_key=dynamodb.Attribute(name="empresa_id", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # ── fused points + measurements table ──
        self.puntos_mediciones_table = dynamodb.Table(
            self,
            "PuntosMedicionesTable",
            table_name="pf-corrosion-puntos-mediciones",
            partition_key=dynamodb.Attribute(name="id_punto", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )

        # ClaveLogicaIndex
        self.puntos_mediciones_table.add_global_secondary_index(
            index_name="ClaveLogicaIndex",
            partition_key=dynamodb.Attribute(name="clave_logica", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # nivel-timestamp-index
        self.puntos_mediciones_table.add_global_secondary_index(
            index_name="nivel-timestamp-index",
            partition_key=dynamodb.Attribute(name="nivel_corrosion", type=dynamodb.AttributeType.NUMBER),
            sort_key=dynamodb.Attribute(name="timestamp", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # tipo-timestamp-index
        self.puntos_mediciones_table.add_global_secondary_index(
            index_name="tipo-timestamp-index",
            partition_key=dynamodb.Attribute(name="tipo_registro", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="timestamp", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # Reverse lookup by user.
        self.puntos_mediciones_table.add_global_secondary_index(
            index_name="usuario-timestamp-index",
            partition_key=dynamodb.Attribute(name="usuario_id", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="timestamp", type=dynamodb.AttributeType.STRING),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        # ── images bucket ──
        # Full public access block, AES256 default encryption, CORS restricted to known frontend origins.
        self.images_bucket = s3.Bucket(
            self,
            "ImagesBucket",
            bucket_name=f"corria-images-{Stack.of(self).account}",
            block_public_access=s3.BlockPublicAccess(
                block_public_acls=True,
                ignore_public_acls=True,
                block_public_policy=True,
                restrict_public_buckets=True,
            ),
            encryption=s3.BucketEncryption.S3_MANAGED,
            removal_policy=RemovalPolicy.RETAIN,
            # Direct web uploads (presigned POST, `uploads/` prefix): inference deletes them when done; this
            # expires the ones left if the user uploads a photo but never calls POST /medicion.
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="expirar-subidas-temporales",
                    prefix="uploads/",
                    expiration=Duration.days(1),
                    abort_incomplete_multipart_upload_after=Duration.days(1),
                )
            ],
            # POST is the method the browser uses for the presigned POST of large photos.
            cors=[
                s3.CorsRule(
                    allowed_methods=[s3.HttpMethods.GET, s3.HttpMethods.PUT, s3.HttpMethods.POST],
                    allowed_origins=[
                        "http://localhost:5173",
                        # Production frontend origin: without it any `fetch(url_imagen)` from the app fails on CORS, which
                        # breaks image downloads (they read the bytes via fetch, not just <img>).
                        "https://computer-vision-corrosion-steel.vercel.app",
                        "https://computer-vision-corrosion-steel-noriega1974s-projects.vercel.app",
                    ],
                    allowed_headers=["*"],
                    max_age=3600,
                )
            ],
        )

        # ── models bucket (ONNX) ──
        # Versioned so an overwritten/deleted model can be recovered, and SSL-only. Nothing in the app writes
        # here: the ONNX is uploaded by hand (runbook) and the inference Lambda only reads it.
        self.models_bucket = s3.Bucket(
            self,
            "ModelsBucket",
            bucket_name=f"pf-corrosion-models-{Stack.of(self).account}",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            versioned=True,
            removal_policy=RemovalPolicy.RETAIN,
        )
