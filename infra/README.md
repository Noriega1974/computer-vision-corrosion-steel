# pf-corrosion-infra

AWS CDK (Python) infrastructure for **pf-corrosion** — steel corrosion
detection via YOLO segmentation. This project replicates and corrects the
existing "CorrIA" backend, moving it from a borrowed AWS account into the
user's own account ("Barney").

**Status: code only, NOT deployed.** `cdk deploy` has not been run against
any AWS account. See "Deploying" below for the explicit go-ahead this
requires.

## Architecture — 4 stacks

```
CorriaAuthStack     Cognito User Pool (email login, groups: admin/tecnico/cliente)
CorriaStorageStack  DynamoDB tables + S3 images bucket
CorriaComputeStack  4 Lambda functions + EventBridge cleanup rule
CorriaApiStack      API Gateway REST API (Cognito authorizer) + routes
```

Dependency order: `Storage` + `Auth` → `Compute` → `Api`.

## What changed vs. the source system, and why

- **`api-reportes` eliminated.** All 4 `/reportes*` routes and the Lambda
  itself are gone — the reports feature was decided out of scope for this
  migration.

- **`puntos` + `mediciones` fused into one DynamoDB table**
  (`pf-corrosion-puntos-mediciones`). Partition key `id_punto`; sort key
  `sk` — `METADATA` for the point record, `MED#{timestamp}` for each
  medición. This removes the need for two round trips (or a second table)
  to answer "give me a point and its history." Three GSIs were migrated
  as-is from the source tables (`ClaveLogicaIndex`, `nivel-timestamp-index`,
  `tipo-timestamp-index`), plus a new `usuario-timestamp-index`
  (`usuario_id` / `timestamp`) for reverse lookup — "what has this user
  created or measured" — populated from `creado_por_id` on point records
  and `tomado_por_id` on medición records.

- **`empresa` field removed.** It was dead weight (single-tenant system,
  always "Corpacero") — dropped from `usuarios`, from `puntos`
  (`clave_logica` is now `f"{sede}-{ciudad}"` instead of
  `f"{empresa}-{sede}-{ciudad}"`), and from denormalized fields on
  medición records.

- **`GET /puntos/buscar` removed** — unused filter-by-empresa/ciudad scan
  endpoint, no longer meaningful once `empresa` is gone.

- **CRITICAL SECURITY FIX — inference Lambda IAM scope.** In the source
  account, `corria-inference`'s execution role had full read/write on
  **all three** tables (`corria-puntos`, `corria-mediciones`,
  `corria-usuarios`) plus a leftover `USER_POOL_ID` env var — verified via
  `aws lambda get-function-configuration` against the source account, and
  the handler code never references `usuarios` or Cognito at all. In this
  project, `pf-corrosion-inference`'s role is scoped to **only** the fused
  puntos+mediciones table and the images S3 bucket. No usuarios table
  access, no `USER_POOL_ID` env var.

- **Identity capture added to inference.** The source inference Lambda had
  zero extraction of the caller's identity from the Cognito JWT. It now
  extracts `sub` via a `_claims()` helper (same pattern as
  `api-usuarios`) and writes it as `creado_por_id` (new points) and
  `tomado_por_id` (mediciones).

## AWS account / profile

- Profile: `pf-corrosion`
- Account ID: `234329974788`
- Region: `us-east-1`

## Deploying

**Not run yet.** Once the user gives explicit go-ahead:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# One-time per account/region, only needed before the first deploy:
npx aws-cdk bootstrap --profile pf-corrosion aws://234329974788/us-east-1

npx aws-cdk synth   --profile pf-corrosion   # local template generation, safe
npx aws-cdk deploy --all --profile pf-corrosion
```

### Before deploying: the inference Lambda's runtime dependency layer

`pf-corrosion-inference` needs `onnxruntime`, `numpy`, and `Pillow` on the
Lambda runtime. These were shipped via a separate Lambda Layer in the
source system (`corria-inference-deps`, verified: onnxruntime==1.16.3,
numpy==1.26.4, Pillow==10.4.0 — see
`pf_corrosion_infra/lambda_src/inference/layer/requirements.txt`).

This directory is gitignored (~130MB of third-party wheels — don't commit
binaries). Populate it locally before every deploy:

```bash
cd pf_corrosion_infra/lambda_src/inference/layer
pip install -r requirements.txt -t python \
  --platform manylinux2014_x86_64 --implementation cp \
  --python-version 3.11 --only-binary=:all:
```

This produces a `python/` subdirectory (~131MB) that CDK zips into the
layer asset on the next `cdk synth`/`cdk deploy`.

**Do not modify or rebuild this folder once it has been deployed**: CDK
hashes its contents (including any `__pycache__`), so any change makes
`cdk diff` REPLACE the layer. It must stay identical to the deployed layer
version.

**Models (definitive setup):** no model is packaged in the Lambda. Both the
U-Net (production) and YOLO (only to time it on the same infrastructure) are
ONNX files in the models bucket `pf-corrosion-models-<account>` (`unet/` and
`yolo/` prefixes), downloaded to `/tmp` once per cold start. The model is
chosen by CDK context (`-c model_type=unet|yolo -c model_key=...`, default:
U-Net `unet/unet_final_1024.onnx`) and the Lambda is 3008 MB for both. The
area is computed over the full photo and levels follow ISO 10289
(0 / <0.05 / <10 / <25 / >=25 %). See `docs/runbook_unet.md` (deploy, swap,
timing study) and `scripts/` (ONNX export, local handler, parity check).

**Gotcha found and fixed while building the layer**: the inference
function's `Code.from_asset()` originally zipped its whole source
directory, which — once the layer's `python/` subfolder existed on disk —
would have bundled the same ~131MB of wheels a second time into the
function's own code. Function (144MB) + layer (131MB) combined would have
exceeded Lambda's 250MB unzipped deployment-package limit. Fixed with
`exclude=["layer", "__pycache__"]` on that asset in `compute_stack.py`;
function code is now a few hundred KB (handlers only) as intended. If you ever
restructure this Lambda's source layout, re-verify combined unzipped size
stays under 250MB.

## Demo account

A read-only visitor account for the public demo.

- **Role `demo`** (Cognito group, precedence 4). Every API handler rejects any non-read request from it with 403,
  detected from the JWT `cognito:groups` claim and from the `usuarios` row, and `PUT /usuarios/me` is included.
  Reads have the same scope as `cliente` (its own company only). No API route can create, promote to or edit into
  `demo`, not even for `super_admin`; only `scripts/crear_demo.py` does.
- **Pre Token Generation trigger** (`lambda_src/demo_token`, event version V2_0, needs the Essentials plan): removes
  the `aws.cognito.signin.user.admin` scope from the access token of demo users so they cannot call Cognito
  self-service APIs (ChangePassword, UpdateUserAttributes) directly. Other users' tokens are untouched.
- **Daily check**: the existing EventBridge job also makes sure the demo user is enabled, in group `demo` and has
  its original verified email, and resets its password when configured. Pass the values at deploy time:
  `cdk deploy -c demo_email=<email> -c demo_password=<password>` (never commit the password; both are optional).
- **Seed script**: `scripts/crear_demo.py` creates a "Demo" company with one block per test plate (anonymized copies
  of the measurements, photos and result files of a source block) and the demo user. Dry run by default; the account
  is verified before reading.

```
python scripts/crear_demo.py --profile <profile> --expected-account <account-id> \
    --bucket <images-bucket> --user-pool-id <pool-id>                       # dry run
python scripts/crear_demo.py ... --demo-password <password> --aplicar       # apply
```

## Project layout

```
app.py                                CDK app entry point, wires all 4 stacks
pf_corrosion_infra/stacks/            one file per stack
pf_corrosion_infra/lambda_src/        one directory per Lambda's handler.py
  api_usuarios/  api_puntos/  api_mediciones/  inference/  demo_token/
docs/runbook_unet.md                  inference runbook (models bucket, YOLO -> U-Net swap, timing)
scripts/                              ONNX exports, local handler runner, parity check, demo seed (crear_demo.py)
tests/unit/                           handler, YOLO/U-Net, model store, polygons and CDK template tests
```
