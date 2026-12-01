#!/usr/bin/env python3
"""
pf-corrosion-infra — CDK app entry point.

The target account is pinned explicitly, never taken from whatever profile
happens to be active: set the `account` context key (for example in a local,
untracked cdk.context.json) or the PF_CORROSION_ACCOUNT environment variable.
With an explicit account, CDK refuses to deploy with credentials of another
account. Region: us-east-1. See README.md for deployment steps.
"""
import os

import aws_cdk as cdk

from pf_corrosion_infra.stacks.auth_stack import CorriaAuthStack
from pf_corrosion_infra.stacks.storage_stack import CorriaStorageStack
from pf_corrosion_infra.stacks.compute_stack import CorriaComputeStack
from pf_corrosion_infra.stacks.api_stack import CorriaApiStack

app = cdk.App()

account = app.node.try_get_context("account") or os.environ.get("PF_CORROSION_ACCOUNT")
if not account:
    raise SystemExit(
        "Target AWS account not set: pass -c account=<id>, add it to cdk.context.json "
        "or export PF_CORROSION_ACCOUNT."
    )

env = cdk.Environment(account=account, region="us-east-1")

auth_stack = CorriaAuthStack(app, "CorriaAuthStack", env=env)

storage_stack = CorriaStorageStack(app, "CorriaStorageStack", env=env)

compute_stack = CorriaComputeStack(
    app,
    "CorriaComputeStack",
    env=env,
    usuarios_table=storage_stack.usuarios_table,
    empresas_table=storage_stack.empresas_table,
    bloques_table=storage_stack.bloques_table,
    puntos_mediciones_table=storage_stack.puntos_mediciones_table,
    images_bucket=storage_stack.images_bucket,
    models_bucket=storage_stack.models_bucket,
    user_pool=auth_stack.user_pool,
)
compute_stack.add_stack_dependency(storage_stack)
compute_stack.add_stack_dependency(auth_stack)

api_stack = CorriaApiStack(
    app,
    "CorriaApiStack",
    env=env,
    user_pool=auth_stack.user_pool,
    api_usuarios_fn=compute_stack.api_usuarios_fn,
    api_puntos_fn=compute_stack.api_puntos_fn,
    api_mediciones_fn=compute_stack.api_mediciones_fn,
    inference_fn=compute_stack.inference_fn,
)
api_stack.add_stack_dependency(compute_stack)

app.synth()
