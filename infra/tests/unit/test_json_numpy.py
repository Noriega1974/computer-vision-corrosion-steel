"""The inference JSON encoder accepts NumPy values under NumPy 1 and NumPy 2."""
import json
from decimal import Decimal

import numpy as np


def test_encoder_handles_numpy_scalars_arrays_and_decimals():
    import handler

    datos = {"f32": np.float32(0.5), "i64": np.int64(3), "arr": np.array([1.5, 2.0], dtype=np.float32),
             "dec": Decimal("1.25"), "py": 0.75}
    assert json.loads(json.dumps(datos, cls=handler.DecimalEncoder)) == {
        "f32": 0.5, "i64": 3, "arr": [1.5, 2.0], "dec": 1.25, "py": 0.75}
