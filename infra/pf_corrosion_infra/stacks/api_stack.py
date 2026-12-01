"""CorriaApiStack: API Gateway REST API (Cognito User Pools authorizer, Lambda proxy integration).

CORS uses API Gateway's default preflight support; every Lambda already answers with
`Access-Control-Allow-Origin: *`, so the preflight config mirrors that wildcard.
"""
from aws_cdk import (
    Stack,
    aws_apigateway as apigateway,
    aws_lambda as _lambda,
    aws_cognito as cognito,
)
from constructs import Construct


class CorriaApiStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        user_pool: cognito.UserPool,
        api_usuarios_fn: _lambda.Function,
        api_puntos_fn: _lambda.Function,
        api_mediciones_fn: _lambda.Function,
        inference_fn: _lambda.Function,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.api = apigateway.RestApi(
            self,
            "CorriaApi",
            rest_api_name="pf-corrosion-api",
            default_cors_preflight_options=apigateway.CorsOptions(
                allow_origins=apigateway.Cors.ALL_ORIGINS,
                allow_methods=apigateway.Cors.ALL_METHODS,
                allow_headers=["Content-Type", "Authorization"],
            ),
        )

        # Errors produced by API Gateway itself (401 from the Cognito authorizer on an expired session,
        # 429 throttling, 504 after the 29 s integration timeout) never reach a Lambda, so they carry no
        # CORS headers by default. The browser then hides the status and the app can only show a generic
        # "cannot connect" message. These responses add the same headers the Lambdas send.
        for tipo, nombre in (
            (apigateway.ResponseType.DEFAULT_4_XX, "Default4xxCors"),
            (apigateway.ResponseType.DEFAULT_5_XX, "Default5xxCors"),
        ):
            self.api.add_gateway_response(
                nombre,
                type=tipo,
                response_headers={
                    "Access-Control-Allow-Origin": "'*'",
                    "Access-Control-Allow-Headers": "'Content-Type,Authorization'",
                },
            )

        authorizer = apigateway.CognitoUserPoolsAuthorizer(
            self,
            "CorriaCognitoAuthorizer",
            authorizer_name="pf-corrosion-cognito-auth",
            cognito_user_pools=[user_pool],
            identity_source="method.request.header.Authorization",
        )

        usuarios_integration = apigateway.LambdaIntegration(api_usuarios_fn)
        puntos_integration = apigateway.LambdaIntegration(api_puntos_fn)
        mediciones_integration = apigateway.LambdaIntegration(api_mediciones_fn)
        inference_integration = apigateway.LambdaIntegration(inference_fn)

        # ── /usuarios ──
        usuarios = self.api.root.add_resource("usuarios")
        usuarios.add_method("GET", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        usuarios.add_method("POST", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        usuarios_me = usuarios.add_resource("me")
        usuarios_me.add_method("GET", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        usuarios_me.add_method("PUT", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        usuarios_id = usuarios.add_resource("{id_usuario}")
        usuarios_id.add_method("PUT", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        usuarios_id.add_method("DELETE", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        usuarios_id_eliminar = usuarios_id.add_resource("eliminar")
        usuarios_id_eliminar.add_method("DELETE", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # ── /colaborador ──
        colaborador = self.api.root.add_resource("colaborador")
        colaborador.add_method("POST", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # ── /empresas: company management, super_admin only (checked in the handler, same api-usuarios Lambda) ──
        empresas = self.api.root.add_resource("empresas")
        empresas.add_method("GET", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        empresas.add_method("POST", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        empresas_id = empresas.add_resource("{id_empresa}")
        empresas_id.add_method("PUT", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        # Delete an empty zone (super_admin only; 409 if it has points or users).
        empresas_id.add_method("DELETE", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # Company logo: presigned S3 POST (upload-url), then PUT sets the key and DELETE removes it. RBAC in the
        # handler (super_admin any company; admin and tecnico their own; cliente 403).
        empresas_logo = empresas_id.add_resource("logo")
        for metodo in ("PUT", "DELETE"):
            empresas_logo.add_method(metodo, usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        empresas_logo.add_resource("upload-url").add_method("POST", usuarios_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # ── /bloques: folders inside a company (same api-puntos Lambda; RBAC by role/company in the handler) ──
        bloques = self.api.root.add_resource("bloques")
        bloques.add_method("GET", puntos_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        bloques.add_method("POST", puntos_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        bloques_id = bloques.add_resource("{id_bloque}")
        bloques_id.add_method("PUT", puntos_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        bloques_id.add_method("DELETE", puntos_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # Point cover photo: same flow as the logo (upload-url, PUT, DELETE).
        bloques_portada = bloques_id.add_resource("portada")
        for metodo in ("PUT", "DELETE"):
            bloques_portada.add_method(metodo, puntos_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        bloques_portada.add_resource("upload-url").add_method("POST", puntos_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # ── /mediciones ──
        mediciones = self.api.root.add_resource("mediciones")

        mediciones_recientes = mediciones.add_resource("recientes")
        mediciones_recientes.add_method("GET", mediciones_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # Per-local-day aggregates (yearly dashboard bar, point day boxes).
        mediciones_resumen = mediciones.add_resource("resumen-diario")
        mediciones_resumen.add_method("GET", mediciones_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # Global system indicators (computed server-side; RBAC in the handler).
        indicadores = self.api.root.add_resource("indicadores")
        indicadores.add_method("GET", mediciones_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # Batch actions (max 100 per request; RBAC in the handler).
        mediciones_lote = mediciones.add_resource("lote")
        for accion in ("eliminar", "mover", "renombrar"):
            mediciones_lote.add_resource(accion).add_method("POST", mediciones_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        mediciones_id = mediciones.add_resource("{id_punto}")
        mediciones_id.add_method("GET", mediciones_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        mediciones_id.add_method("DELETE", mediciones_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
        mediciones_id.add_method("PATCH", mediciones_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # Re-run the analysis of a stored measurement (temporary tool, super_admin only: checked in the
        # handler). Goes to the INFERENCE Lambda (it has the models); ?id_medicion=MED-... as in DELETE/PATCH.
        mediciones_id.add_resource("reanalizar").add_method("POST", inference_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # ── /medicion (inference) ──
        medicion = self.api.root.add_resource("medicion")
        medicion.add_method("POST", inference_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)

        # Presigned S3 POST for large photos (the web uploads straight to the bucket, then calls POST /medicion
        # with `imagen_key`): the 6 MB Lambda / 10 MB API Gateway body limits do not apply to that upload.
        medicion_upload_url = medicion.add_resource("upload-url")
        medicion_upload_url.add_method("POST", inference_integration, authorization_type=apigateway.AuthorizationType.COGNITO, authorizer=authorizer)
