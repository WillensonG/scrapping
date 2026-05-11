# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any


DEFAULT_INPUT_DIR = Path("data/normalized")
DEFAULT_OUTPUT_DIR = Path("data/packages/daily_normalized")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def today_iso() -> str:
    return date.today().isoformat()


def is_normalized_doc(data: Any) -> bool:
    """
    Verifica que el archivo tenga la estructura producida por normalizar.py.
    No modifica nada.
    """
    return (
        isinstance(data, dict)
        and "source" in data
        and "date" in data
        and "original_file" in data
        and "chunks" in data
        and isinstance(data.get("chunks"), list)
    )


def collect_today_normalized_files(input_dir: Path, target_date: str) -> list[Path]:
    """
    Busca archivos normalizados cuya clave interna 'date' coincida con target_date.

    Importante:
    - No filtra por keywords.
    - No recorta texto.
    - No transforma la estructura.
    - No depende únicamente del nombre del archivo.
    """
    if not input_dir.exists():
        raise FileNotFoundError(f"No existe la carpeta de normalizados: {input_dir}")

    files: list[Path] = []

    # Soporta dos formas válidas:
    # 1) data/normalized/*.json
    # 2) data/normalized/YYYY-MM-DD/*.json
    #
    # En ambos casos la fecha oficial se valida usando la clave interna
    # "date" del JSON normalizado. El nombre de carpeta solo ayuda a ubicar
    # los archivos más rápido cuando existe.
    candidate_paths: list[Path] = []

    dated_dir = input_dir / target_date
    if dated_dir.exists():
        candidate_paths.extend(sorted(dated_dir.glob("*.json")))

    candidate_paths.extend(sorted(input_dir.glob("*.json")))

    # Evita duplicados si algún archivo aparece por más de una vía.
    seen: set[Path] = set()

    for path in candidate_paths:
        path = path.resolve()
        if path in seen:
            continue
        seen.add(path)

        if path.name.startswith("_"):
            continue

        try:
            data = read_json(path)
        except Exception:
            continue

        if not is_normalized_doc(data):
            continue

        if str(data.get("date") or "").strip() == target_date:
            files.append(path)

    return files


def copy_integral_jsons(files: list[Path], package_dir: Path) -> list[dict[str, Any]]:
    """
    Copia los JSON normalizados íntegros a la carpeta diaria.
    No reescribe el JSON ni cambia su contenido.
    """
    package_dir.mkdir(parents=True, exist_ok=True)

    copied: list[dict[str, Any]] = []

    for src in files:
        dst = package_dir / src.name
        shutil.copy2(src, dst)

        data = read_json(src)

        copied.append({
            "source": data.get("source"),
            "date": data.get("date"),
            "original_file": data.get("original_file"),
            "normalized_file": src.name,
            "package_file": str(dst),
            "total_pages": data.get("total_pages"),
            "pages_with_text": data.get("pages_with_text"),
            "empty_pages": data.get("empty_pages"),
            "total_chars": data.get("total_chars"),
            "chunks": len(data.get("chunks", [])),
        })

    return copied


def create_daily_package(
    input_dir: Path,
    output_dir: Path,
    target_date: str,
    overwrite_manifest: bool = True,
) -> dict[str, Any]:
    files = collect_today_normalized_files(input_dir, target_date)

    package_dir = output_dir / target_date
    copied = copy_integral_jsons(files, package_dir)

    manifest = {
        "date": target_date,
        "package_dir": str(package_dir),
        "total_files": len(copied),
        "files": copied,
    }

    manifest_path = package_dir / "manifest.json"

    if overwrite_manifest or not manifest_path.exists():
        write_json(manifest_path, manifest)

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Separa íntegramente los JSON normalizados de una fecha en data/packages/daily_normalized/YYYY-MM-DD."
    )

    parser.add_argument(
        "--date",
        default=today_iso(),
        help="Fecha objetivo en formato YYYY-MM-DD. Default: fecha actual del sistema.",
    )

    parser.add_argument(
        "--input-dir",
        default=str(DEFAULT_INPUT_DIR),
        help="Carpeta donde están los .normalized.json. Default: data/normalized",
    )

    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Carpeta base donde se creará data/packages/daily_normalized/YYYY-MM-DD. Default: data/packages/daily_normalized",
    )

    args = parser.parse_args()

    manifest = create_daily_package(
        input_dir=Path(args.input_dir),
        output_dir=Path(args.output_dir),
        target_date=args.date,
    )

    print("\nPaquete diario creado:")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))

    if manifest["total_files"] == 0:
        print("\nAviso: no se encontraron JSON normalizados para esa fecha.")


if __name__ == "__main__":
    main()
