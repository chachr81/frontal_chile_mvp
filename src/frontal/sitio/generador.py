"""Generador del sitio estático del visor (versión publicable en GitHub Pages).

GitHub Pages solo sirve archivos estáticos, por lo que no puede ejecutar la aplicación
Streamlit. Este módulo reutiliza los MISMOS indicadores (procesamiento.indicadores) y los
MISMOS gráficos seaborn (app.graficos) para producir una carpeta con un index.html y las
imágenes de los gráficos. Así la pantalla comparativa del MVP puede publicarse sin servidor.

Cubre las mismas historias que el visor Streamlit:
    HU-01 ranking de regiones, HU-02 período y fuente, HU-03 presión mínima,
    HU-04 estados vacíos, HU-05 caudal y nivel de ríos por región.

Limitación conocida: el sitio es una instantánea. El período se calcula al construirlo
(ventana por defecto) y no admite cambiar los días desde el navegador; para eso existe el
visor Streamlit.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

# Backend sin ventana: necesario en servidores y en la ejecución automática de GitHub.
matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402  (se importa tras fijar el backend)
import pandas as pd  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from frontal.app.graficos import (  # noqa: E402
    grafico_hidrologia,
    grafico_presion,
    grafico_ranking,
)
from frontal.config import VENTANA_DIAS_DEFECTO  # noqa: E402
from frontal.procesamiento.cargador import cargar_observaciones  # noqa: E402
from frontal.procesamiento.indicadores import (  # noqa: E402
    hidrologia_region,
    periodo,
    presion_minima_regiones,
    ranking_regiones,
    resumen_cobertura,
)

# Estilos del sitio. Diseño responsivo (escritorio y móvil) y con foco visible para el
# uso con teclado, según la definición de terminado (criterio 4).
_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
       line-height: 1.5; margin: 0; color: #1b1f23; background: #ffffff; }
main, header, footer { max-width: 60rem; margin: 0 auto; padding: 0 1rem; }
h1 { font-size: 1.6rem; margin: 1.2rem 0 0.4rem; }
h2 { font-size: 1.25rem; margin: 2rem 0 0.6rem; border-bottom: 2px solid #d0d7de;
     padding-bottom: 0.2rem; }
.aviso { border: 2px solid #9a6700; background: #fff8c5; padding: 0.7rem 1rem;
         margin: 1rem 0; font-weight: 600; }
.vacio { border: 1px dashed #57606a; background: #f6f8fa; padding: 0.7rem 1rem; }
.periodo { font-size: 1.05rem; margin: 0.5rem 0; }
.fuente { font-size: 0.9rem; color: #424a53; }
figure { margin: 1rem 0; }
figure img { width: 100%; height: auto; border: 1px solid #d0d7de; }
figcaption { font-size: 0.85rem; color: #424a53; }
table { border-collapse: collapse; width: 100%; font-size: 0.9rem; margin: 0.6rem 0; }
caption { text-align: left; font-weight: 600; padding: 0.3rem 0; }
th, td { border: 1px solid #d0d7de; padding: 0.35rem 0.5rem; text-align: left; }
th { background: #f6f8fa; }
.tabla-scroll { overflow-x: auto; }
label { font-weight: 600; margin-right: 0.5rem; }
select { font-size: 1rem; padding: 0.3rem; }
a:focus-visible, select:focus-visible { outline: 3px solid #0969da; outline-offset: 2px; }
.saltar { position: absolute; left: -999px; }
.saltar:focus { left: 0.5rem; top: 0.5rem; background: #ffffff; padding: 0.4rem; z-index: 10; }
footer { margin: 2rem auto; font-size: 0.85rem; color: #424a53; }
@media (max-width: 40rem) { h1 { font-size: 1.3rem; } th, td { padding: 0.25rem; } }
"""

# Script mínimo para elegir la región de la sección hidrológica (HU-05). Sin JavaScript
# todas las regiones quedan visibles, de modo que el sitio sigue siendo utilizable.
_JS = """
(function () {
  var selector = document.getElementById("selector-region");
  if (!selector) { return; }
  var paneles = document.querySelectorAll("[data-region]");
  function mostrar() {
    for (var i = 0; i < paneles.length; i++) {
      paneles[i].hidden = (paneles[i].getAttribute("data-region") !== selector.value);
    }
  }
  selector.addEventListener("change", mostrar);
  mostrar();
})();
"""


def _slug(texto: str) -> str:
    """Convierte un nombre en un identificador seguro para archivos y anclas HTML.

    Quita tildes y reemplaza todo lo que no sea letra o número por guiones, de modo que
    un nombre de región con espacios o apóstrofes no produzca rutas inválidas.
    """
    sin_tildes = unicodedata.normalize("NFKD", texto)
    sin_tildes = "".join(c for c in sin_tildes if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", sin_tildes.lower()).strip("-") or "sin-nombre"


def _esc(valor: object) -> str:
    """Escapa un valor para insertarlo en HTML (los nombres de estación vienen de datos)."""
    return html.escape(str(valor), quote=True)


def _guardar_figura(fig: Figure, ruta: Path) -> None:
    """Guarda una figura como PNG y la cierra para no acumular memoria."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(ruta, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _estado_vacio(mensaje: str) -> str:
    """HU-04: bloque explícito de 'sin datos', para no interpretar un blanco como cero."""
    return f'<p class="vacio" role="status">Sin datos: {_esc(mensaje)}</p>'


def _tabla(df: pd.DataFrame, columnas: dict[str, str], titulo: str, decimales: int = 1) -> str:
    """Construye una tabla HTML accesible (con caption y encabezados de columna).

    Args:
        df: tabla con los datos.
        columnas: mapa columna del DataFrame -> encabezado visible.
        titulo: texto del caption, que describe la tabla a lectores de pantalla.
        decimales: decimales para los valores numéricos.
    """
    encabezado = "".join(f'<th scope="col">{_esc(h)}</th>' for h in columnas.values())
    filas = []
    for _, fila in df.iterrows():
        celdas = []
        for col in columnas:
            valor = fila[col]
            # Los números se redondean; el resto se muestra tal cual (escapado).
            texto = f"{valor:.{decimales}f}" if isinstance(valor, float) else str(valor)
            celdas.append(f"<td>{_esc(texto)}</td>")
        filas.append("<tr>" + "".join(celdas) + "</tr>")
    return (
        '<div class="tabla-scroll"><table>'
        f"<caption>{_esc(titulo)}</caption>"
        f"<thead><tr>{encabezado}</tr></thead>"
        f'<tbody>{"".join(filas)}</tbody></table></div>'
    )


def _encabezado(df: pd.DataFrame, meta: dict, dias: int) -> str:
    """HU-02: período calculado desde el último día con datos y fuente de los datos."""
    cobertura = resumen_cobertura(df)
    p = periodo(df, dias)
    if p is None:
        bloque_periodo = _estado_vacio("no hay observaciones de precipitación para calcular el período.")
    else:
        bloque_periodo = (
            f'<p class="periodo"><strong>Período:</strong> {p[0]:%d-%m-%Y} a {p[1]:%d-%m-%Y} '
            f"({dias} días, hasta el último día con datos).</p>"
        )
    fuentes = ", ".join(cobertura["fuentes"]) or "sin fuente cargada"
    cita = meta.get("cita", "Cite a la institución que publica cada dato.")
    descarga = meta.get("actualizado_utc", "fecha de descarga no registrada")
    pie = (
        f'<p class="fuente">Fuente: {_esc(fuentes)} ({cobertura["n_estaciones"]} estaciones). '
        f"{_esc(cita)} Última actualización de los datos: {_esc(descarga)}. "
        "Datos provisorios, sujetos a modificación.</p>"
    )
    return bloque_periodo + pie


def _seccion_ranking(df: pd.DataFrame, dias: int, carpeta_img: Path) -> str:
    """HU-01: gráfico y tabla del ranking de regiones por precipitación acumulada."""
    ranking = ranking_regiones(df, dias)
    if ranking.empty:
        return _estado_vacio("ninguna región tiene estaciones con cobertura suficiente en el período.")
    _guardar_figura(grafico_ranking(ranking), carpeta_img / "ranking.png")
    primera = ranking.iloc[0]
    alt = (
        "Barras horizontales con la precipitación media acumulada por región, de mayor a menor. "
        f"La región con más precipitación es {primera['region']} con {primera['precip_media_mm']:.1f} mm."
    )
    tabla = _tabla(
        ranking,
        {
            "region": "Región",
            "precip_media_mm": "Media (mm)",
            "precip_max_mm": "Máximo (mm)",
            "estacion_max": "Estación con el máximo",
            "n_estaciones": "N.º de estaciones",
        },
        "Ranking de regiones por precipitación acumulada",
    )
    return (
        f'<figure><img src="img/ranking.png" alt="{_esc(alt)}">'
        "<figcaption>Precipitación media de las estaciones de cada región en el período.</figcaption>"
        f"</figure>{tabla}"
    )


def _seccion_presion(df: pd.DataFrame, dias: int, carpeta_img: Path) -> str:
    """HU-03: gráfico y tabla de la presión mínima por región."""
    presion = presion_minima_regiones(df, dias)
    if presion.empty:
        return _estado_vacio("no hay observaciones de presión en el período.")
    _guardar_figura(grafico_presion(presion), carpeta_img / "presion.png")
    primera = presion.iloc[0]
    alt = (
        "Puntos con la presión mínima observada por región. "
        f"La presión más baja es {primera['presion_min_hpa']:.1f} hPa en {primera['region']}."
    )
    tabla = _tabla(
        presion,
        {
            "region": "Región",
            "presion_min_hpa": "Presión mínima (hPa)",
            "estacion": "Estación",
            "fecha": "Fecha",
        },
        "Presión mínima por región",
    )
    return (
        f'<figure><img src="img/presion.png" alt="{_esc(alt)}">'
        "<figcaption>Presión mínima de las lecturas diarias guardadas, no el mínimo "
        "instantáneo del día.</figcaption></figure>"
        f"{tabla}"
    )


def _seccion_hidrologia(df: pd.DataFrame, dias: int, carpeta_img: Path) -> str:
    """HU-05: caudal y nivel de los ríos, con un panel por región y un selector."""
    regiones = sorted(df["region"].dropna().unique().tolist())
    if not regiones:
        return _estado_vacio("no hay regiones con datos para consultar.")
    opciones = "".join(f'<option value="{_slug(r)}">{_esc(r)}</option>' for r in regiones)
    selector = (
        '<p><label for="selector-region">Región</label>'
        f'<select id="selector-region">{opciones}</select></p>'
    )
    paneles = []
    for region in regiones:
        slug = _slug(region)
        serie = hidrologia_region(df, region, dias)
        if serie.empty:
            # Una serie vacía no equivale a caudal cero (HU-04).
            contenido = _estado_vacio(
                f"la región {region} no tiene caudal ni nivel en el período; "
                "una serie vacía no equivale a caudal cero."
            )
        else:
            _guardar_figura(grafico_hidrologia(serie), carpeta_img / f"hidro_{slug}.png")
            alt = f"Series diarias de caudal y nivel de los ríos de la región {region} en el período."
            contenido = (
                f'<figure><img src="img/hidro_{slug}.png" alt="{_esc(alt)}">'
                "<figcaption>Una línea por estación fluviométrica.</figcaption></figure>"
            )
        paneles.append(f'<div data-region="{slug}">{contenido}</div>')
    return selector + "".join(paneles)


def construir_sitio(
    ruta_datos: Path | str | None = None,
    destino: Path | str = "site",
    dias: int = VENTANA_DIAS_DEFECTO,
) -> Path:
    """Construye el sitio estático y devuelve la ruta de su index.html.

    Args:
        ruta_datos: observaciones.csv a usar; por defecto el de data/processed. Los
            metadatos se leen del mismo directorio (ver procesamiento.cargador).
        destino: carpeta de salida (se crea si no existe).
        dias: días del período; por defecto la ventana del MVP.

    Raises:
        ValueError: si el archivo de datos existe pero está mal formado.
    """
    destino = Path(destino)
    carpeta_img = destino / "img"
    carpeta_img.mkdir(parents=True, exist_ok=True)

    df, meta = cargar_observaciones(ruta_datos)

    # Advertencia permanente cuando los datos son sintéticos (nunca son evidencia).
    aviso = ""
    if meta.get("sintetico"):
        aviso = (
            '<p class="aviso" role="alert">DATOS SINTÉTICOS DE PRUEBA: no corresponden a '
            "observaciones reales y no deben usarse para análisis ni como evidencia.</p>"
        )

    generado = datetime.now(timezone.utc).strftime("%d-%m-%Y %H:%M UTC")
    cuerpo = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Frontal Chile: impacto observado de un sistema frontal</title>
<style>{_CSS}</style>
</head>
<body>
<a class="saltar" href="#contenido">Saltar al contenido</a>
<header>
<h1>Frontal Chile: impacto observado de un sistema frontal</h1>
<p>Compare regiones con datos observados de estaciones públicas.</p>
{aviso}
</header>
<main id="contenido">
{_encabezado(df, meta, dias)}
<h2>1. Ranking de regiones por precipitación acumulada</h2>
{_seccion_ranking(df, dias, carpeta_img)}
<h2>2. Presión mínima por región</h2>
{_seccion_presion(df, dias, carpeta_img)}
<h2>3. Caudal y nivel de ríos de la región</h2>
{_seccion_hidrologia(df, dias, carpeta_img)}
</main>
<footer>
<p>Proyecto de Innovación Tecnológica, Universidad Mayor. Equipo 2. Sitio generado el {generado}.
Es una instantánea: el período se calculó al construir el sitio.</p>
<p>La licencia del código no cubre los datos: cada fuente (DMC, DGA) tiene sus propios términos.</p>
</footer>
<script>{_JS}</script>
</body>
</html>
"""
    index = destino / "index.html"
    index.write_text(cuerpo, encoding="utf-8")
    return index
