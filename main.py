import subprocess
import sys
from pathlib import Path


BASE_DIR = Path(__file__).parent

SCRIPTS = [
    "Diario_libre.py",
    "elnuevodiario.py",
    "descargar_el_caribe_v2.py",
    "extraer_texto.py",
    "normalizar.py",
]


def ejecutar_script(script_name: str):
    script_path = BASE_DIR / script_name

    if not script_path.exists():
        print(f"[ERROR] No existe el archivo: {script_path}")
        return False

    print("=" * 60)
    print(f"Ejecutando: {script_name}")
    print("=" * 60)

    result = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=BASE_DIR
    )

    if result.returncode != 0:
        print(f"[ERROR] {script_name} terminó con código {result.returncode}")
        return False

    print(f"[OK] {script_name} ejecutado correctamente")
    return True


def main():
    for script in SCRIPTS:
        ok = ejecutar_script(script)

        if not ok:
            print("Se detuvo la ejecución por un error.")
            break

    print("Proceso finalizado.")


if __name__ == "__main__":
    main()