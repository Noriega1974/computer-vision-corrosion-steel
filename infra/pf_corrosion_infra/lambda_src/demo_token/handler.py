"""Cognito Pre Token Generation trigger (event version V2_0) for the read-only `demo` account.

For users in the `demo` group it removes the `aws.cognito.signin.user.admin` scope from the access
token, so the token cannot call Cognito self-service APIs (ChangePassword, UpdateUserAttributes,
...) directly. The web app talks to the API with the id token, which is unaffected. Every other
user gets the event back unchanged.

An exception here blocks every login of the pool, so the handler never raises.
"""
import logging

logger = logging.getLogger()
logger.setLevel(logging.INFO)

GRUPO_DEMO = "demo"
SCOPE_AUTOSERVICIO = "aws.cognito.signin.user.admin"


def _es_demo(event: dict) -> bool:
    grupos = event["request"]["groupConfiguration"]["groupsToOverride"]
    return GRUPO_DEMO in (grupos or [])


def lambda_handler(event, context):
    try:
        if not _es_demo(event):
            return event
        # Cognito sends these keys with null values, so setdefault() is not enough.
        respuesta = event.get("response") or {}
        event["response"] = respuesta
        detalles = respuesta.get("claimsAndScopeOverrideDetails") or {}
        respuesta["claimsAndScopeOverrideDetails"] = detalles
        acceso = detalles.get("accessTokenGeneration") or {}
        detalles["accessTokenGeneration"] = acceso
        suprimir = acceso.get("scopesToSuppress") or []
        acceso["scopesToSuppress"] = suprimir
        if SCOPE_AUTOSERVICIO not in suprimir:
            suprimir.append(SCOPE_AUTOSERVICIO)
    except Exception:
        logger.exception("demo_token: evento no procesado, se devuelve sin cambios")
    return event
