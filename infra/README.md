# PixelRust infrastructure

AWS CDK (Python) app for the PixelRust backend. Everything is serverless: no servers, databases to administer or VPC.

## Stacks

```
CorriaAuthStack     Cognito user pool (email sign-in) and five user groups
CorriaStorageStack  DynamoDB tables, images bucket, private models bucket
CorriaComputeStack  Lambda functions (API and inference) and a scheduled cleanup rule
CorriaApiStack      REST API Gateway with a Cognito authorizer and all routes
```

Dependency order: `Storage` and `Auth`, then `Compute`, then `Api`.

## Access model

- **Five Cognito groups:** four operational roles — `super_admin`, `admin`, `tecnico` (technician), `cliente` (client) — plus `demo` for public visitors.
- **Multi-company.** Data belongs to a company (`empresa`). A company has zones, a zone has monitoring points and a point has measurements. Every non-super-admin user is bound to one company and the Lambdas resolve the caller's role and company on each request, so users only see and change their own company's data. Clients can only read inspection data but may update their own profile. The demo role cannot write data or update its profile.
- **Least privilege.** The inference function has no Cognito permissions and no write access to the users table; it can write measurements and photos and read the users, companies and points tables it needs to validate an upload.

## Inference

The inference Lambda receives a photo (uploaded to S3 through a presigned POST), runs the ONNX models with ONNX Runtime, stores the photo and the result, and records the measurement. The corrosion model, the plate-separator model and the optional YOLO comparison model live as ONNX files in a private, versioned models bucket and are downloaded to the function's temporary storage once per cold start. Model choice is configured through CDK context (see the docstring of `compute_stack.py`). The Python dependencies (`onnxruntime`, `numpy`, `Pillow`) ship in a Lambda layer.

See [docs/runbook_unet.md](docs/runbook_unet.md) (in Spanish) for the model deployment and swap procedure.

## Layout

```
app.py                              CDK entry point, wires the four stacks
pf_corrosion_infra/stacks/          one file per stack
pf_corrosion_infra/lambda_src/      one folder per Lambda
  api_usuarios/  api_puntos/  api_mediciones/  inference/
docs/runbook_unet.md                model bucket and deployment runbook
scripts/                            ONNX export, local handler runner, parity check, orphan cleanup
tests/unit/                         Lambda handler, model and CDK template tests
```

## Tests

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests/unit -q
```

The tests stub the AWS clients and use a fake account ID; they need no credentials.

## Deploying to your own AWS account

Deploying creates billable resources. The target account is pinned explicitly so a deploy never lands in whatever account the active profile points to: put it in a local, untracked `cdk.context.json` (`{"account": "<your-account-id>"}`), pass `-c account=<id>`, or export `PF_CORROSION_ACCOUNT`. CDK then refuses to deploy with credentials from a different account. The region is `us-east-1`.

```bash
export AWS_PROFILE=<your-profile>
echo '{"account": "<your-account-id>"}' > cdk.context.json   # untracked

# Build the inference dependency layer (not committed, ~130 MB of wheels)
cd pf_corrosion_infra/lambda_src/inference/layer
pip install -r requirements.txt -t python \
  --platform manylinux2014_x86_64 --implementation cp \
  --python-version 3.11 --only-binary=:all:
cd ../../../..

npx aws-cdk bootstrap            # once per account and region
npx aws-cdk synth                # local template generation
npx aws-cdk deploy --all
```

After the first deploy, upload your ONNX model files to the models bucket (`pf-corrosion-models-<ACCOUNT_ID>`) under the prefixes and names defined in `compute_stack.py`. The trained weights are not published in this repository; the scripts in `scripts/` show how a trained checkpoint is exported to ONNX.

Do not modify the `layer/` folder after deploying: CDK hashes its contents, and any change replaces the layer. The inference function's own asset excludes `layer/` and `__pycache__`; without that exclude the wheels would be packaged twice and the function plus layer would exceed Lambda's 250 MB unzipped limit.

## Demo account

A public, strictly read-only visitor account (`demo` Cognito group, `rol: demo`).

- Every API handler rejects any non-read request from the `demo` role with 403, including `PUT /usuarios/me`. Reads have the same company scope as `cliente`. No API route can create or promote a `demo` user.
- A Pre Token Generation trigger (`lambda_src/demo_token`, event version V2_0, Cognito Essentials plan) removes the `aws.cognito.signin.user.admin` scope from demo access tokens, so the account cannot change its password or attributes directly against Cognito.
- The existing daily job checks that the demo user is enabled, in its group and with its email, and resets its password when deployed with `-c demo_email=<email> -c demo_password=<password>`.
- `scripts/crear_demo.py` seeds a "Demo" company with anonymized copies of the test plates and creates the demo user (dry run by default; the AWS account is verified first).
