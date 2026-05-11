# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def cmd(script: str, *args: str) -> list[str]:
    return [script, *args]


STAGES = {
    "acquisition": [
        cmd("acquisition/Diario_libre.py", "--output-dir", "data/raw/pdf/{date}"),
        cmd("acquisition/elnuevodiario.py", "--output-dir", "data/raw/pdf/{date}"),
        cmd("acquisition/descargar_el_caribe_v2.py", "--output-dir", "data/raw/pdf/{date}", "--date", "{date}"),
    ],
    "extraction": [
        cmd("preparation/extraer_texto.py", "--date", "{date}"),
    ],
    "normalization": [
        cmd("preparation/normalizar.py", "--date", "{date}"),
    ],
    "daily-package": [
        cmd("preparation/separar_normalizados_diarios.py", "--date", "{date}"),
    ],

    # IA
    # Gemini es el flujo principal actual.
    "ai-gemini": [
        cmd("ai_analysis/solicitar_analisis_gemini.py", "--date", "{date}"),
    ],
    # OpenAI queda disponible como alternativa.
    "ai-openai": [
        cmd("ai_analysis/solicitar_analisis_openai.py", "--date", "{date}"),
    ],

    # Consolidación histórica
    "consolidate": [
        cmd("export/consolidar_subastas_global.py", "--date", "{date}"),
    ],

    # Excel diario: solo los resultados de la fecha indicada.
    "excel-daily": [
        cmd(
            "export/excel_subasta.py",
            "data/packages/ai_results/{date}/subastas_extraidas.json",
            "data/exports/excel/daily/{date}/subastas_{date}.xlsx",
        ),
    ],

    # Excel global: se regenera desde data/master/subastas_global.json.
    "excel-global": [
        cmd(
            "export/excel_subasta.py",
            "data/master/subastas_global.json",
            "data/exports/excel/global/subastas_global.xlsx",
        ),
    ],
}

# Aliases útiles
STAGES["prep"] = (
    STAGES["extraction"]
    + STAGES["normalization"]
    + STAGES["daily-package"]
)

# Alias histórico: antes ai-request apuntaba a OpenAI. Ahora apunta al flujo principal Gemini.
STAGES["ai-request"] = STAGES["ai-gemini"]

STAGES["export"] = STAGES["consolidate"] + STAGES["excel-daily"] + STAGES["excel-global"]

STAGES["all"] = (
    STAGES["acquisition"]
    + STAGES["prep"]
    + STAGES["ai-gemini"]
    + STAGES["export"]
)


def ejecutar_script(command: list[str], target_date: str) -> bool:
    command = [part.format(date=target_date) for part in command]
    script_path = BASE_DIR / command[0]

    if not script_path.exists():
        print(f"[ERROR] No existe el archivo: {script_path}")
        return False

    print("=" * 70)
    print("Ejecutando:", " ".join(command))
    print("=" * 70)

    result = subprocess.run(
        [sys.executable, str(script_path), *command[1:]],
        cwd=BASE_DIR,
    )

    if result.returncode != 0:
        print(f"[ERROR] {' '.join(command)} terminó con código {result.returncode}")
        return False

    print(f"[OK] {' '.join(command)} ejecutado correctamente")
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Pipeline de subastas inmobiliarias desde periódicos."
    )
    parser.add_argument(
        "--date",
        default=date.today().isoformat(),
        help="Fecha objetivo YYYY-MM-DD. Default: hoy.",
    )
    parser.add_argument(
        "--stage",
        choices=sorted(STAGES.keys()),
        default="all",
        help="Etapa a ejecutar.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    target_date = args.date

    for command in STAGES[args.stage]:
        ok = ejecutar_script(command, target_date)
        if not ok:
            print("Se detuvo la ejecución por un error.")
            raise SystemExit(1)

    print("Proceso finalizado.")


if __name__ == "__main__":
    main()
