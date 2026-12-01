"""scripts/crear_demo.py con dobles en memoria: sin red ni AWS."""
import copy
import importlib.util
import io
import json
from decimal import Decimal
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

import fakes

RAIZ = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("crear_demo", RAIZ / "scripts" / "crear_demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)

D = demo.det.DEFAULT_CONFIG
CUENTA = "111111111111"
BUCKET = "b-img"
POOL = "pool-1"
PASS = "Secreto123"


def _err(codigo, op):
    return ClientError({"Error": {"Code": codigo, "Message": "x"}}, op)


class Tabla:
    def __init__(self, items, clave):
        self.items, self.clave, self.escrituras = list(items), clave, []

    def scan(self, **_):
        return {"Items": [copy.deepcopy(i) for i in self.items]}

    def query(self, KeyConditionExpression, **_):
        valor = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [copy.deepcopy(i) for i in self.items if i.get("id_punto") == valor]}

    def put_item(self, Item, ConditionExpression=None):
        fakes._rechazar_floats(Item)
        if ConditionExpression and any(i.get("id_punto") == Item["id_punto"] and i.get("sk") == Item["sk"] for i in self.items):
            raise _err("ConditionalCheckFailedException", "PutItem")
        self.items.append(copy.deepcopy(Item))
        self.escrituras.append(Item)

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues):
        campos = {":k": "portada_key", ":sub": "cognito_sub"}
        for i in self.items:
            if all(i.get(k) == v for k, v in Key.items()):
                for marcador, valor in ExpressionAttributeValues.items():
                    i[campos[marcador]] = valor
        self.escrituras.append(("update", Key))


class Ddb:
    def __init__(self, tablas):
        self.tablas = tablas

    def Table(self, nombre):  # noqa: N802
        return self.tablas[nombre]

    def escrituras(self):
        return sum(len(t.escrituras) for t in self.tablas.values())


class S3(fakes.FakeS3):
    def __init__(self):
        super().__init__()
        self.escrituras = 0

    def put_object(self, **kw):
        self.escrituras += 1
        super().put_object(**kw)

    def copy_object(self, **kw):
        self.escrituras += 1
        super().copy_object(**kw)


class Cognito:
    def __init__(self, existe=False, falla_grupo=False):
        self.usuario = {"UserAttributes": [{"Name": "sub", "Value": "sub-demo"}]} if existe else None
        self.falla_grupo = falla_grupo
        self.llamadas = []
        self.sub_nuevo = "sub-demo"

    def admin_get_user(self, UserPoolId, Username):
        self.llamadas.append(("get", Username))
        if not self.usuario:
            raise _err("UserNotFoundException", "AdminGetUser")
        return self.usuario

    def admin_create_user(self, **kw):
        self.llamadas.append(("create", kw))
        self.usuario = {"UserAttributes": [{"Name": "sub", "Value": self.sub_nuevo}]}
        return {"User": {"Attributes": self.usuario["UserAttributes"]}}

    def admin_set_user_password(self, **kw):
        self.llamadas.append(("password", kw))

    def admin_add_user_to_group(self, **kw):
        self.llamadas.append(("group", kw))
        if self.falla_grupo:
            raise RuntimeError("grupo")

    def admin_delete_user(self, **kw):
        self.llamadas.append(("delete", kw))
        self.usuario = None

    def ops(self):
        return [o for o, _ in self.llamadas]


def _med(i, codigo, **extra):
    ts = f"2026-10-0{i}T10:00:00+00:00"
    base = f"empresas/EMP-1/BLQ-J/MED-{codigo}-{i}"
    return {"id_punto": "BLQ-J", "sk": f"MED#{ts}", "timestamp": ts, "id_medicion": f"MED-{codigo}-{i}",
            "tipo_registro": "medicion", "nombre": f"{codigo}_dia{i}_IMG", "nivel_corrosion": 2,
            "area_corroida_pct": "1.5", "s3_key_imagen": f"{base}.jpg", "s3_key_thumbnail": f"{base}_thumb.jpg",
            "s3_key_resultado": f"{base}.json", "empresa_id": "EMP-1", "bloque_id": "BLQ-J", "bloque_nombre": "Bloque J",
            "idem_key": f"uploads/{codigo}{i}.jpg", "latitud_real": Decimal("4.5"), "longitud_real": Decimal("-74.1"),
            "creado_por_nombre": "Persona Real", "tomado_por_nombre": "Otra Persona",
            "tomado_por_id": "sub-real", "usuario_id": "sub-real", "mascaras": [[Decimal("1"), Decimal("2")]], **extra}


def _escenario(demo_existe=False):
    meds = [_med(1, "C3-A6"), _med(2, "C3-A6"), _med(1, "C3-B2"),
            {"id_punto": "BLQ-J", "sk": "MED#2026-10-09", "id_medicion": "MED-SUELTA", "nombre": "",
             "notas": "Punto J", "empresa_id": "EMP-1"},
            {"id_punto": "IDEM#uploads/x.jpg", "sk": "IDEM", "id_medicion": "MED-C3-A6-1", "estado": "listo"}]
    s3 = S3()
    for m in meds:
        for campo in ("s3_key_imagen", "s3_key_thumbnail"):
            if m.get(campo):
                s3.objetos[(BUCKET, m[campo])] = b"IMG" + m[campo].encode()
        if m.get("s3_key_resultado"):
            s3.objetos[(BUCKET, m["s3_key_resultado"])] = json.dumps({
                "id_punto": "BLQ-J", "id_medicion": m["id_medicion"], "latitud_real": 4.5, "longitud_real": -74.1,
                "creado_por_nombre": "Persona Real", "s3_key_imagen": m["s3_key_imagen"],
                "s3_key_thumbnail": m["s3_key_thumbnail"], "s3_key_resultado": m["s3_key_resultado"]}).encode()
    s3.objetos[(BUCKET, "empresas/EMP-1/BLQ-J/portada/p.jpg")] = b"PORTADA"
    empresas = [{"id_empresa": "EMP-1", "nombre": "Real", "departamento": "Meta", "ciudad": "Villavo", "activa": True,
                 "zonas": [{"puntos": [{"lat": Decimal("4.1"), "lng": Decimal("-73.1")}] * 3}]}]
    if demo_existe:
        empresas.append({"id_empresa": "EMP-DEMO", "nombre": "Demo", "activa": True})
    bloques = [
        {"id_bloque": "BLQ-J", "empresa_id": "EMP-1", "nombre": "Bloque J", "tipo_estructura": "Lamina",
         "coordenadas": {"lat": Decimal("4.1"), "lng": Decimal("-73.1")}, "ciudad": "Villavo", "departamento": "Meta",
         "portada_key": "empresas/EMP-1/BLQ-J/portada/p.jpg"},
        {"id_bloque": "BLQ-OTRO", "empresa_id": "EMP-1", "nombre": "Otro"},
    ]
    ddb = Ddb({D["tabla_empresas"]: Tabla(empresas, "id_empresa"), D["tabla_bloques"]: Tabla(bloques, "id_bloque"),
               D["tabla_mediciones"]: Tabla(meds, "id_punto"), D["tabla_usuarios"]: Tabla([], "id_usuario")})
    return ddb, s3


class Args:
    def __init__(self, **kw):
        self.bloque_origen, self.laminas = "bloque j", ["C3-A6", "C3-B2"]
        self.demo_email, self.demo_password, self.empresa_nombre = "demo@example.com", PASS, "Demo"
        self.__dict__.update(kw)


CFG = {**D, "bucket_name": BUCKET, "user_pool_id": POOL}


def _plan(ddb, s3, cog, **kw):
    return demo.planificar(ddb, s3, cog, CFG, Args(**kw))


def _copias(ddb):
    return [m for m in ddb.Table(D["tabla_mediciones"]).items if m.get("origen_id_medicion")]


# ── Plan (read-only) ──

def test_plan_cuenta_por_lamina_y_no_escribe(capsys):
    ddb, s3 = _escenario()
    plan = _plan(ddb, s3, Cognito())
    texto = demo.formatear_plan(plan, Args(), False)
    assert "SIMULACIÓN" in texto and "Lámina C3-A6" in texto and "2 por copiar" in texto
    assert "Mediciones sin prefijo de lámina (no se copian): 1" in texto
    assert ddb.escrituras() == 0 and s3.escrituras == 0
    assert sum(len(l["pendientes"]) for l in plan["laminas"]) == 3 and plan["laminas"][0]["objetos"] == 6


@pytest.mark.parametrize("ref", ["no existe", "Bloque"])
def test_bloque_origen_inexistente_falla(ref):
    ddb, s3 = _escenario()
    with pytest.raises(RuntimeError, match="exactamente uno"):
        _plan(ddb, s3, Cognito(), bloque_origen=ref)


def test_bloque_origen_ambiguo_falla():
    ddb, s3 = _escenario()
    ddb.Table(D["tabla_bloques"]).items.append({"id_bloque": "BLQ-J2", "empresa_id": "EMP-2", "nombre": "BLOQUE J"})
    with pytest.raises(RuntimeError, match="exactamente uno"):
        _plan(ddb, s3, Cognito())


def test_bloque_origen_por_id():
    ddb, s3 = _escenario()
    assert _plan(ddb, s3, Cognito(), bloque_origen="BLQ-J")["origen"]["id_bloque"] == "BLQ-J"


def test_lamina_sin_mediciones_falla():
    ddb, s3 = _escenario()
    with pytest.raises(RuntimeError, match="C3-Z9"):
        _plan(ddb, s3, Cognito(), laminas=["C3-Z9"])


def test_usuario_existente_con_otro_rol_no_se_toca():
    ddb, s3 = _escenario()
    ddb.Table(D["tabla_usuarios"]).items.append({"id_usuario": "U", "email": "demo@example.com", "rol": "admin"})
    with pytest.raises(RuntimeError, match="no se toca"):
        _plan(ddb, s3, Cognito())


# ── Apply ──

def _aplicar(ddb, s3, cog, **kw):
    args = Args(**kw)
    return demo.aplicar_plan(ddb, s3, cog, CFG, demo.planificar(ddb, s3, cog, CFG, args), args)


def test_aplicar_copia_y_reescribe():
    ddb, s3 = _escenario()
    cog = Cognito()
    hecho = _aplicar(ddb, s3, cog)
    assert hecho == {"bloques": 2, "mediciones": 3, "omitidas": 0}
    empresa = next(e for e in ddb.Table(D["tabla_empresas"]).items if e["nombre"] == "Demo")
    assert empresa["activa"] is True and demo.zonas_validas(empresa["zonas"])
    assert (BUCKET, f"empresas/{empresa['id_empresa']}/") in s3.objetos
    bloques = [b for b in ddb.Table(D["tabla_bloques"]).items if b["empresa_id"] == empresa["id_empresa"]]
    assert sorted(b["nombre"] for b in bloques) == ["Lámina C3-A6", "Lámina C3-B2"]
    assert all(b["tipo_estructura"] == "Lamina" and b["creado_por_nombre"] == "PixelRust team" and b["portada_key"] for b in bloques)
    copias = _copias(ddb)
    assert len(copias) == 3
    usuario = ddb.Table(D["tabla_usuarios"]).items[0]
    assert usuario["rol"] == "demo" and usuario["empresa_id"] == empresa["id_empresa"] and usuario["cognito_sub"] == "sub-demo"
    for c in copias:
        assert c["id_punto"] == c["bloque_id"] and c["id_punto"] in {b["id_bloque"] for b in bloques}
        assert c["empresa_id"] == empresa["id_empresa"] and c["id_medicion"] not in c["origen_id_medicion"]
        assert "idem_key" not in c and "latitud_real" not in c and "longitud_real" not in c
        assert c["creado_por_nombre"] == c["tomado_por_nombre"] == "PixelRust team"
        assert c["tomado_por_id"] == c["usuario_id"] == "sub-demo"
        assert c["sk"].startswith("MED#2026-10") and c["mascaras"] == [[Decimal("1"), Decimal("2")]]
        for campo in demo.CAMPOS_S3:
            assert c[campo].startswith(f"empresas/{empresa['id_empresa']}/{c['id_punto']}/")
            assert (BUCKET, c[campo]) in s3.objetos
        datos = json.loads(s3.objetos[(BUCKET, c["s3_key_resultado"])])
        assert datos["id_punto"] == c["id_punto"] and datos["id_medicion"] == c["id_medicion"]
        assert all(datos[k] == c[k] for k in demo.CAMPOS_S3)
        assert "latitud_real" not in datos and datos["creado_por_nombre"] == "PixelRust team"
    assert not any(str(m["id_punto"]).startswith("IDEM#") and m.get("origen_id_medicion") for m in ddb.Table(D["tabla_mediciones"]).items)
    assert not any(c["origen_id_medicion"] == "MED-SUELTA" for c in copias)


def test_aplicar_no_toca_el_origen():
    ddb, s3 = _escenario()
    antes = copy.deepcopy(ddb.Table(D["tabla_mediciones"]).items[:5])
    objetos = dict(s3.objetos)
    _aplicar(ddb, s3, Cognito())
    assert ddb.Table(D["tabla_mediciones"]).items[:5] == antes
    assert s3.eliminados == [] and all(s3.objetos[k] == v for k, v in objetos.items())
    assert not any(t for n, t in ddb.tablas.items() if n == D["tabla_bloques"] and t.items[0].get("portada_key") != "empresas/EMP-1/BLQ-J/portada/p.jpg")


def test_segunda_ejecucion_no_crea_nada_nuevo():
    ddb, s3 = _escenario()
    cog = Cognito()
    _aplicar(ddb, s3, cog)
    filas = {n: len(t.items) for n, t in ddb.tablas.items()}
    objetos, llamadas = len(s3.objetos), len(cog.llamadas)
    hecho = _aplicar(ddb, s3, cog)
    assert hecho == {"bloques": 0, "mediciones": 0, "omitidas": 3}
    assert {n: len(t.items) for n, t in ddb.tablas.items()} == filas and len(s3.objetos) == objetos
    assert "create" not in cog.ops()[llamadas:]


def test_empresa_demo_existente_se_reutiliza():
    ddb, s3 = _escenario(demo_existe=True)
    _aplicar(ddb, s3, Cognito())
    assert [e["nombre"] for e in ddb.Table(D["tabla_empresas"]).items].count("Demo") == 1
    assert all(b["empresa_id"] == "EMP-DEMO" for b in ddb.Table(D["tabla_bloques"]).items if b["nombre"].startswith("Lámina"))


def test_cognito_se_crea_sin_correo_con_password_y_grupo():
    ddb, s3 = _escenario()
    cog = Cognito()
    _aplicar(ddb, s3, cog)
    crear = dict(cog.llamadas)["create"]
    assert crear["MessageAction"] == "SUPPRESS" and crear["Username"] == "demo@example.com"
    attrs = {a["Name"]: a["Value"] for a in crear["UserAttributes"]}
    assert attrs == {"email": "demo@example.com", "email_verified": "true", "given_name": "Demo"}
    assert dict(cog.llamadas)["password"]["Permanent"] is True and dict(cog.llamadas)["group"]["GroupName"] == "demo"


def test_cognito_se_deshace_si_falla_la_fila():
    ddb, s3 = _escenario()
    cog = Cognito()
    ddb.Table(D["tabla_usuarios"]).put_item = lambda **kw: (_ for _ in ()).throw(RuntimeError("dynamo"))
    with pytest.raises(RuntimeError):
        _aplicar(ddb, s3, cog)
    assert "delete" in cog.ops() and cog.usuario is None


def test_cognito_existente_no_se_borra_si_algo_falla():
    ddb, s3 = _escenario()
    cog = Cognito(existe=True, falla_grupo=True)
    with pytest.raises(RuntimeError):
        _aplicar(ddb, s3, cog)
    assert "delete" not in cog.ops()


def test_fallo_en_una_medicion_borra_sus_copias_parciales():
    ddb, s3 = _escenario()
    t = ddb.Table(D["tabla_mediciones"])
    original = t.put_item
    t.put_item = lambda **kw: (_ for _ in ()).throw(RuntimeError("dynamo")) if kw["Item"].get("origen_id_medicion") else original(**kw)
    antes = len(s3.objetos)
    with pytest.raises(RuntimeError):
        _aplicar(ddb, s3, Cognito())
    copiados = [k for _, k in s3.objetos if k.startswith("empresas/EMP-") and not k.startswith("empresas/EMP-1/") and not k.endswith("/")
                and "/portada/" not in k]
    assert copiados == []


# ── Helpers ──

@pytest.mark.parametrize("password,valida", [("Secreto123", True), ("corta1A", False), ("sinmayus123", False),
                                             ("SINMINUS123", False), ("SinNumeros", False), ("", False)])
def test_validar_password(password, valida):
    assert (demo.validar_password(password) is None) is valida


def test_resultado_no_json_se_copia_igual():
    assert demo.limpiar_resultado(b"no json", "B", "M", {}, "s") == b"no json"


# ── CLI ──

class Sesion:
    ddb = s3 = cog = None
    cuenta = CUENTA

    def __init__(self, **_):
        pass

    def client(self, nombre, **_):
        if nombre == "sts":
            return type("Sts", (), {"get_caller_identity": lambda self: {"Account": Sesion.cuenta}})()
        return Sesion.s3 if nombre == "s3" else Sesion.cog

    def resource(self, *_a, **_k):
        return Sesion.ddb


@pytest.fixture
def sesion(monkeypatch):
    Sesion.cuenta = CUENTA
    Sesion.ddb, Sesion.s3 = _escenario()
    Sesion.cog = Cognito()
    monkeypatch.setattr(demo.boto3, "Session", Sesion)
    return Sesion


ARGS = ["--expected-account", CUENTA, "--bucket", BUCKET, "--user-pool-id", POOL]


def test_cli_simulacion_no_escribe_nada(sesion, capsys):
    assert demo.main(ARGS + ["--laminas", "C3-A6", "C3-B2"]) == 0
    assert "SIMULACIÓN" in capsys.readouterr().out
    assert sesion.ddb.escrituras() == 0 and sesion.s3.escrituras == 0 and sesion.cog.ops() == ["get"]


def test_cli_aplicar_crea(sesion, capsys):
    assert demo.main(ARGS + ["--demo-password", PASS, "--aplicar", "--laminas", "C3-A6", "C3-B2"]) == 0
    assert "3 mediciones copiadas" in capsys.readouterr().out
    assert len(_copias(sesion.ddb)) == 3


def test_cli_aplicar_exige_password_valida(sesion, capsys):
    assert demo.main(ARGS + ["--aplicar"]) == 1
    assert demo.main(ARGS + ["--aplicar", "--demo-password", "débil"]) == 1
    assert sesion.ddb.escrituras() == 0 and sesion.cog.llamadas == []


def test_cli_cuenta_distinta_aborta_antes_de_leer(sesion, capsys):
    sesion.cuenta = "999999999999"
    assert demo.main(ARGS + ["--demo-password", PASS, "--aplicar"]) == 1
    assert "no coincide" in capsys.readouterr().err
    assert sesion.cog.llamadas == [] and sesion.ddb.escrituras() == 0


def test_cli_bloque_ambiguo_sale_con_1(sesion, capsys):
    assert demo.main(ARGS + ["--bloque-origen", "inexistente"]) == 1
    assert "exactamente uno" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["--bucket", "b", "--user-pool-id", "p"], ["--expected-account", CUENTA, "--user-pool-id", "p"],
                                  ["--expected-account", CUENTA, "--bucket", "b"]])
def test_cli_exige_cuenta_bucket_y_pool(sesion, args):
    assert demo.main(args) == 1


def test_cuenta_recreada_actualiza_el_sub_de_la_fila():
    # Cognito user deleted by hand while its row survives: a rerun must rebind the row.
    ddb, s3 = _escenario()
    cog = Cognito()
    _aplicar(ddb, s3, cog)
    cog.usuario, cog.sub_nuevo = None, "sub-nuevo"
    _aplicar(ddb, s3, cog)
    filas = [u for u in ddb.Table(D["tabla_usuarios"]).items if u.get("email") == "demo@example.com"]
    assert len(filas) == 1 and filas[0]["cognito_sub"] == "sub-nuevo"


def test_sub_igual_no_reescribe_la_fila():
    ddb, s3 = _escenario()
    cog = Cognito()
    _aplicar(ddb, s3, cog)
    tabla = ddb.Table(D["tabla_usuarios"])
    antes = len(tabla.escrituras)
    _aplicar(ddb, s3, cog)
    assert len(tabla.escrituras) == antes
