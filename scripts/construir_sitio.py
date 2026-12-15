"""Construye el sitio estático del visor para publicarlo en GitHub Pages.

Uso:
    python scripts/construir_sitio.py                      # usa data/processed, salida en site/
    python scripts/construir_sitio.py --datos ruta.csv --salida site --dias 7

Si no se indica --datos y data/processed no tiene un observaciones.csv, el sitio se
construye con el estado vacío (HU-04); no se inventan datos. Para una vista previa con
datos SINTÉTICOS use --sintetico, que los genera en una carpeta temporal y deja la
advertencia permanente en la página.
"""
import argparse
import tempfile
from pathlib import Path

from frontal.config import ARCHIVO_OBSERVACIONES, VENTANA_DIAS_DEFECTO
from frontal.datos_prueba import escribir_datos_prueba
from frontal.sitio.generador import construir_sitio


def main() -> None:
    """Lee los argumentos, elige la fuente de datos y construye el sitio."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--datos", type=Path, default=None, help="observaciones.csv a usar")
    parser.add_argument("--salida", type=Path, default=Path("site"), help="carpeta de salida")
    parser.add_argument("--dias", type=int, default=VENTANA_DIAS_DEFECTO, help="días del período")
    parser.add_argument(
        "--sintetico",
        action="store_true",
        help="usar datos SINTÉTICOS (solo si no hay datos reales); la página lo advierte",
    )
    args = parser.parse_args()

    ruta = args.datos
    if ruta is None and args.sintetico and not ARCHIVO_OBSERVACIONES.exists():
        # Se escriben en una carpeta temporal: nunca en data/processed.
        ruta = escribir_datos_prueba(tempfile.mkdtemp(prefix="frontal_sintetico_"))
        print("Aviso: se usan datos SINTÉTICOS de prueba.")

    index = construir_sitio(ruta, args.salida, args.dias)
    print("Sitio construido en:", index)


if __name__ == "__main__":
    main()
