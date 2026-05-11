# maintenance/clean_generated.py

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]


# Carpetas generadas por ejecución normal del pipeline.
GENERATED_DIRS = [
    BASE_DIR / "data" / "raw" / "pdf",
    BASE_DIR / "data" / "extracted" / "text",
    BASE_DIR / "data" / "normalized",
    BASE_DIR / "data" / "packages" / "daily_normalized",
    BASE_DIR / "data" / "packages" / "ai_requests",
    BASE_DIR / "data" / "packages" / "ai_results",
    BASE_DIR / "data" / "exports" / "excel",
]


# Archivos generados sueltos que podrían existir.
GENERATED_FILES = [
    BASE_DIR / "data" / "normalized" / "_resumen_normalizacion.json",
]


# Master/histórico final.
# Por defecto NO se borra, porque es tu fuente acumulada.
MASTER_DIRS = [
    BASE_DIR / "data" / "master",
]


TEMP_DIRS = [
    BASE_DIR / "acquisition" / "_tmp_elcaribe",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Limpia archivos generados por el pipeline sin tocar código ni prompts."
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Muestra qué se borraría sin borrar nada.",
    )

    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirma el borrado real.",
    )

    parser.add_argument(
        "--include-master",
        action="store_true",
        help=(
            "También borra data/master/. Úsalo solo si quieres reiniciar "
            "subastas_global.json y otros acumulados."
        ),
    )

    parser.add_argument(
        "--include-temp",
        action="store_true",
        help="También borra carpetas temporales de adquisición.",
    )

    return parser.parse_args()


def remove_path(path: Path, dry_run: bool) -> None:
    if not path.exists():
        print(f"[skip] No existe: {path.relative_to(BASE_DIR)}")
        return

    rel_path = path.relative_to(BASE_DIR)

    if dry_run:
        print(f"[dry-run] Se borraría: {rel_path}")
        return

    if path.is_dir():
        shutil.rmtree(path)
        print(f"[deleted-dir] {rel_path}")
    else:
        path.unlink()
        print(f"[deleted-file] {rel_path}")


def recreate_base_structure(include_master: bool) -> None:
    """
    Recrea carpetas base vacías para que el proyecto no quede sin estructura.
    """
    base_dirs = [
        BASE_DIR / "data",
        BASE_DIR / "data" / "raw",
        BASE_DIR / "data" / "raw" / "pdf",
        BASE_DIR / "data" / "extracted",
        BASE_DIR / "data" / "extracted" / "text",
        BASE_DIR / "data" / "normalized",
        BASE_DIR / "data" / "packages",
        BASE_DIR / "data" / "packages" / "daily_normalized",
        BASE_DIR / "data" / "packages" / "ai_requests",
        BASE_DIR / "data" / "packages" / "ai_results",
        BASE_DIR / "data" / "exports",
        BASE_DIR / "data" / "exports" / "excel",
        BASE_DIR / "data" / "exports" / "excel" / "daily",
        BASE_DIR / "data" / "exports" / "excel" / "global",
    ]

    if include_master:
        base_dirs.append(BASE_DIR / "data" / "master")

    for directory in base_dirs:
        directory.mkdir(parents=True, exist_ok=True)


def main() -> None:
    args = parse_args()

    if not args.dry_run and not args.yes:
        print("[ABORTADO] Por seguridad, usa --dry-run para ver o --yes para borrar.")
        print()
        print("Ejemplo seguro:")
        print("  python maintenance/clean_generated.py --dry-run")
        print()
        print("Borrado real:")
        print("  python maintenance/clean_generated.py --yes")
        return

    dry_run = args.dry_run

    print("=" * 70)
    print("Limpieza de archivos generados")
    print("=" * 70)
    print(f"Proyecto: {BASE_DIR}")
    print(f"Modo: {'DRY-RUN' if dry_run else 'BORRADO REAL'}")
    print(f"Incluir master: {args.include_master}")
    print(f"Incluir temporales: {args.include_temp}")
    print("=" * 70)

    targets: list[Path] = []
    targets.extend(GENERATED_DIRS)
    targets.extend(GENERATED_FILES)

    if args.include_master:
        targets.extend(MASTER_DIRS)

    if args.include_temp:
        targets.extend(TEMP_DIRS)

    for path in targets:
        remove_path(path, dry_run=dry_run)

    if not dry_run:
        recreate_base_structure(include_master=args.include_master)
        print("=" * 70)
        print("[OK] Limpieza completada y estructura base recreada.")
    else:
        print("=" * 70)
        print("[OK] Dry-run completado. No se borró nada.")


if __name__ == "__main__":
    main()