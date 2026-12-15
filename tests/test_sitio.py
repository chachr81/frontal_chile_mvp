"""Pruebas del generador del sitio estático (GitHub Pages)."""
from frontal.config import COLUMNAS
from frontal.sitio.generador import _slug, construir_sitio


def test_slug_quita_tildes_y_simbolos():
    assert _slug("Libertador General Bernardo O'Higgins") == "libertador-general-bernardo-o-higgins"
    assert _slug("Ñuble") == "nuble"
    assert _slug("!!!") == "sin-nombre"


def test_sitio_con_datos_sinteticos(ruta_prueba, tmp_path):
    salida = tmp_path / "site"
    index = construir_sitio(ruta_prueba, salida, dias=7)
    texto = index.read_text(encoding="utf-8")
    # Advertencia permanente, período (HU-02) y las tres secciones del MVP.
    assert "DATOS SINTÉTICOS" in texto
    assert "Período:" in texto
    assert "Ranking de regiones" in texto
    assert "Presión mínima" in texto
    assert "Caudal y nivel" in texto
    # Los gráficos seaborn se escribieron como imágenes referenciadas por la página.
    assert (salida / "img" / "ranking.png").exists()
    assert (salida / "img" / "presion.png").exists()
    assert (salida / "img" / "hidro_biobio.png").exists()
    assert 'lang="es"' in texto


def test_sitio_sin_archivo_muestra_estado_vacio(tmp_path):
    index = construir_sitio(tmp_path / "no_existe.csv", tmp_path / "site")
    texto = index.read_text(encoding="utf-8")
    assert "Sin datos" in texto
    assert "DATOS SINTÉTICOS" not in texto  # Sin datos no se inventa nada.


def test_sitio_escapa_nombres_de_estacion(ruta_prueba, tmp_path):
    import pandas as pd

    df = pd.read_csv(ruta_prueba, dtype={"cod_estacion": str})
    # Un nombre con HTML no debe poder inyectarse en la página.
    df.loc[df["estacion"] == "Estación V1", "estacion"] = "<script>alert(1)</script>"
    df[COLUMNAS].to_csv(ruta_prueba, index=False)
    texto = construir_sitio(ruta_prueba, tmp_path / "site", dias=7).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in texto
