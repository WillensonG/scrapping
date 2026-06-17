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
        cmd(
            "acquisition/descargar_el_caribe_v2.py",
            "--output-dir",
            "data/raw/pdf/{date}",
            "--date",
            "{date}",
        ),
    ],
    "extraction": [
        cmd("preparation/extraer_texto.py", "--date", "{date}", "--ocr"),
    ],
    "normalization": [
        cmd("preparation/normalizar.py", "--date", "{date}"),
    ],
    "daily-package": [
        cmd("preparation/separar_normalizados_diarios.py", "--date", "{date}"),
    ],

    # Detección local de páginas candidatas antes de llamar a IA.
    "local-candidates": [
        cmd("ai_analysis/extraer_candidatos_locales.py", "--date", "{date}"),
    ],

    # IA
    # Flujo anterior: envía todos los JSON normalizados completos en una sola llamada.
    # Se mantiene disponible para comparación, pero no es el flujo recomendado.
    "ai-gemini-full": [
        cmd("ai_analysis/solicitar_analisis_gemini.py", "--date", "{date}"),
    ],

    # Flujo principal recomendado: analiza solo páginas candidatas con ventana de contexto.
    "ai-gemini-candidates": [
        cmd("ai_analysis/solicitar_analisis_gemini_candidatos.py", "--date", "{date}"),
    ],

    # OpenAI queda disponible como alternativa.
    "ai-openai": [
        cmd("ai_analysis/solicitar_analisis_openai.py", "--date", "{date}"),
    ],

    # Consolidación histórica.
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

# Aliases útiles.
STAGES["prep"] = (
    STAGES["extraction"]
    + STAGES["normalization"]
    + STAGES["daily-package"]
)

# Alias histórico: antes ai-request apuntaba a Gemini completo.
# Ahora apunta al flujo recomendado por candidatos locales.
STAGES["ai-gemini"] = STAGES["local-candidates"] + STAGES["ai-gemini-candidates"]
STAGES["ai-request"] = STAGES["ai-gemini"]

STAGES["export"] = STAGES["consolidate"] + STAGES["excel-daily"] + STAGES["excel-global"]

STAGES["all"] = (
    STAGES["acquisition"]
    + STAGES["prep"]
    + STAGES["ai-gemini"]
    + STAGES["export"]
)

# Orden lineal del pipeline principal.
# Este orden se usa con --from-stage para ejecutar desde una etapa hasta el final.
PIPELINE_ORDER = [
    "acquisition",
    "extraction",
    "normalization",
    "daily-package",
    "local-candidates",
    "ai-gemini-candidates",
    "consolidate",
    "excel-daily",
    "excel-global",
]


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


def commands_from_stage(from_stage: str) -> list[list[str]]:
    """
    Construye la lista de comandos desde una etapa del pipeline principal hasta el final.

    Ejemplo:
      --from-stage normalization

    Ejecuta:
      normalization -> daily-package -> local-candidates -> ai-gemini-candidates
      -> consolidate -> excel-daily -> excel-global
    """
    start_index = PIPELINE_ORDER.index(from_stage)
    selected_stages = PIPELINE_ORDER[start_index:]

    commands: list[list[str]] = []
    for stage in selected_stages:
        commands.extend(STAGES[stage])

    return commands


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
        help="Etapa o alias a ejecutar. Default: all.",
    )
    parser.add_argument(
        "--from-stage",
        choices=PIPELINE_ORDER,
        default=None,
        help=(
            "Ejecuta el pipeline principal desde esta etapa hasta el final. "
            "Si se usa, tiene prioridad sobre --stage."
        ),
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    target_date = args.date

    if args.from_stage:
        commands = commands_from_stage(args.from_stage)
        print(f"[INFO] Ejecutando desde etapa: {args.from_stage}")
        print(f"[INFO] Fecha objetivo: {target_date}")
    else:
        commands = STAGES[args.stage]
        print(f"[INFO] Ejecutando stage: {args.stage}")
        print(f"[INFO] Fecha objetivo: {target_date}")

    for command in commands:
        ok = ejecutar_script(command, target_date)
        if not ok:
            print("Se detuvo la ejecución por un error.")
            raise SystemExit(1)

    print("Proceso finalizado.")


if __name__ == "__main__":
    main()
