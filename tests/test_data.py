import pandas as pd
import pytest

from winery_direct_sales_viability.features import preparar_features


@pytest.fixture
def gold():
    return pd.DataFrame({
        "fecha": ["2022-01-01", "2022-01-02", "2022-01-03"],
        "total": ["100", "0", "300"],
        "es_festivo": [0, 0, 1],
    })


def test_indices_y_cierres(gold, tmp_path):
    ruta = tmp_path / "gold.csv"
    gold.to_csv(ruta, index=False)
    datos = preparar_features(ruta)
    assert datos.loc["2022-01-01", "indice"] == pytest.approx(50)
    assert pd.isna(datos.loc["2022-01-02", "indice"])
    assert datos.loc["2022-01-03", "indice"] == pytest.approx(150)
    assert list(datos.columns) == ["indice", "es_festivo"]


@pytest.mark.parametrize(
    ("columna", "valor", "mensaje"),
    [
        ("fecha", "2022-01-01", "duplicadas"),
        ("fecha", "fecha inválida", "inválidas"),
        ("fecha", "2022-01-05", "sin huecos"),
        ("total", "no numérico", "totales"),
        ("total", "-10", "negativos"),
        ("es_festivo", "2", "festivos"),
    ],
)
def test_rechaza_gold_invalido(gold, tmp_path, columna, valor, mensaje):
    gold[columna] = gold[columna].astype(str)
    gold.loc[1, columna] = valor
    ruta = tmp_path / "gold.csv"
    gold.to_csv(ruta, index=False)
    with pytest.raises(ValueError, match=mensaje):
        preparar_features(ruta)
