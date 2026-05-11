# export/consolidar_subastas_global.py
# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parents[1]

DEFAULT_AI_RESULTS_DIR = BASE_DIR / "data" / "packages" / "ai_results"
DEFAULT_MASTER_FILE = BASE_DIR / "data" / "master" / "subastas_global.json"
DEFAULT_BACKUP_DIR = BASE_DIR / "data" / "master" / "backups"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Consolida las subastas extraídas por IA de un día en un JSON global "
            "histórico, evitando duplicados."
        )
    )

    parser.add_argument(
        "--date",
        required=True,
        help="Fecha del resultado IA diario en formato YYYY-MM-DD. Ejemplo: 2026-05-11",
    )

    parser.add_argument(
        "--input",
        default=None,
        help=(
            "Ruta opcional del JSON diario. Si no se indica, usa "
            "data/packages/ai_results/YYYY-MM-DD/subastas_extraidas.json"
        ),
    )

    parser.add_argument(
        "--master",
        default=str(DEFAULT_MASTER_FILE),
        help="Ruta del JSON global acumulado.",
    )

    parser.add_argument(
        "--backup-dir",
        default=str(DEFAULT_BACKUP_DIR),
        help="Carpeta donde guardar backups del JSON global anterior.",
    )

    parser.add_argument(
        "--no-update-existing",
        action="store_true",
        help=(
            "Si se activa, los registros ya existentes no se actualizan. "
            "Por defecto, si el id_registro coincide, se reemplaza por la versión diaria más reciente."
        ),
    )

    return parser.parse_args()


def resolve_path(path_value: str | None) -> Path | None:
    if path_value is None:
        return None

    path = Path(path_value)
    if not path.is_absolute():
        path = BASE_DIR / path

    return path


def load_json_array(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"No existe el archivo: {path}")

    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if data is None:
        return []

    if isinstance(data, dict):
        data = [data]

    if not isinstance(data, list):
        raise ValueError(f"El archivo debe contener un array JSON: {path}")

    normalized: list[dict[str, Any]] = []

    for index, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"El registro #{index} de {path} no es un objeto JSON.")
        normalized.append(item)

    return normalized


def save_json_array(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_nested(data: dict[str, Any], dotted_path: str, default: Any = None) -> Any:
    current: Any = data

    for key in dotted_path.split("."):
        if not isinstance(current, dict):
            return default
        current = current.get(key)
        if current is None:
            return default

    return current


def clean_for_id(value: Any) -> str:
    if value is None:
        return ""

    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)

    text = str(value).strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def first_non_empty(*values: Any) -> Any:
    for value in values:
        if value not in (None, "", [], {}):
            return value
    return ""


def build_identity_source(record: dict[str, Any]) -> str:
    """
    Construye una firma estable de deduplicación con los datos jurídicos más
    importantes. No depende del orden de ejecución ni del índice de la lista.
    """
    fuente_periodico = get_nested(record, "fuente.periodico")
    fecha_periodico = get_nested(record, "fuente.fecha_periodico")
    pagina = get_nested(record, "fuente.pagina")

    fecha_subasta = get_nested(record, "subasta.fecha")
    monto = first_non_empty(
        get_nested(record, "subasta.monto_primera_puja"),
        get_nested(record, "subasta.monto_primera_puja_texto"),
    )

    matricula = first_non_empty(
        get_nested(record, "inmueble.matricula"),
        get_nested(record, "identificadores_registrales.matriculas"),
    )

    designacion = first_non_empty(
        get_nested(record, "inmueble.designacion_catastral"),
        get_nested(record, "identificadores_registrales.designaciones_catastrales"),
    )

    certificado = first_non_empty(
        get_nested(record, "inmueble.certificado_titulo"),
        get_nested(record, "identificadores_registrales.certificados_titulo"),
    )

    ubicacion = "|".join(
        clean_for_id(x)
        for x in [
            get_nested(record, "inmueble.ubicacion.provincia"),
            get_nested(record, "inmueble.ubicacion.municipio"),
            get_nested(record, "inmueble.ubicacion.sector"),
            get_nested(record, "inmueble.ubicacion.direccion"),
        ]
    )

    deudor = get_nested(record, "deudor_embargado.nombre")
    acreedor = get_nested(record, "acreedor_persiguiente.nombre")

    parts = [
        fuente_periodico,
        fecha_periodico,
        pagina,
        fecha_subasta,
        monto,
        matricula,
        designacion,
        certificado,
        ubicacion,
        deudor,
        acreedor,
    ]

    return "|".join(clean_for_id(part) for part in parts)


def build_record_id(record: dict[str, Any]) -> str:
    existing = record.get("id_registro")

    if isinstance(existing, str) and existing.strip():
        return existing.strip()

    identity_source = build_identity_source(record)
    digest = hashlib.sha1(identity_source.encode("utf-8")).hexdigest()[:16]

    fecha = clean_for_id(get_nested(record, "fuente.fecha_periodico")) or "sin_fecha"
    periodico = clean_for_id(get_nested(record, "fuente.periodico")) or "sin_periodico"
    periodico = re.sub(r"[^a-z0-9]+", "_", periodico).strip("_")

    return f"{fecha}__{periodico}__{digest}"


def enrich_record(record: dict[str, Any], source_date: str, source_file: Path) -> dict[str, Any]:
    enriched = copy.deepcopy(record)
    record_id = build_record_id(enriched)

    enriched["id_registro"] = record_id

    control = enriched.setdefault("control", {})
    if isinstance(control, dict):
        control.setdefault("fecha_consolidacion", datetime.now().isoformat(timespec="seconds"))
        control.setdefault("fecha_paquete_origen", source_date)
        control.setdefault("archivo_origen_ia", str(source_file.relative_to(BASE_DIR)))

    return enriched


def backup_master(master_path: Path, backup_dir: Path) -> Path | None:
    if not master_path.exists():
        return None

    backup_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{master_path.stem}_{timestamp}{master_path.suffix}"

    shutil.copy2(master_path, backup_path)

    return backup_path


def consolidate(
    date_str: str,
    input_path: Path,
    master_path: Path,
    backup_dir: Path,
    update_existing: bool = True,
) -> dict[str, Any]:
    daily_records = load_json_array(input_path)

    if master_path.exists():
        master_records = load_json_array(master_path)
    else:
        master_records = []

    enriched_daily = [
        enrich_record(record, source_date=date_str, source_file=input_path)
        for record in daily_records
    ]

    backup_path = backup_master(master_path, backup_dir)

    by_id: dict[str, dict[str, Any]] = {}

    for record in master_records:
        record_id = build_record_id(record)
        record = copy.deepcopy(record)
        record["id_registro"] = record_id
        by_id[record_id] = record

    inserted = 0
    updated = 0
    skipped = 0

    for record in enriched_daily:
        record_id = record["id_registro"]

        if record_id in by_id:
            if update_existing:
                by_id[record_id] = record
                updated += 1
            else:
                skipped += 1
        else:
            by_id[record_id] = record
            inserted += 1

    consolidated_records = list(by_id.values())

    consolidated_records.sort(
        key=lambda item: (
            clean_for_id(get_nested(item, "fuente.fecha_periodico")),
            clean_for_id(get_nested(item, "fuente.periodico")),
            clean_for_id(get_nested(item, "fuente.pagina")),
            clean_for_id(get_nested(item, "subasta.fecha")),
            clean_for_id(item.get("id_registro")),
        )
    )

    save_json_array(master_path, consolidated_records)

    manifest = {
        "date": date_str,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "input_file": str(input_path.relative_to(BASE_DIR)),
        "master_file": str(master_path.relative_to(BASE_DIR)),
        "backup_file": str(backup_path.relative_to(BASE_DIR)) if backup_path else None,
        "daily_records": len(daily_records),
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "total_global_records": len(consolidated_records),
    }

    manifest_path = master_path.parent / "subastas_global_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return manifest


def main() -> None:
    args = parse_args()

    input_path = resolve_path(args.input)

    if input_path is None:
        input_path = DEFAULT_AI_RESULTS_DIR / args.date / "subastas_extraidas.json"

    master_path = resolve_path(args.master)
    backup_dir = resolve_path(args.backup_dir)

    assert master_path is not None
    assert backup_dir is not None

    manifest = consolidate(
        date_str=args.date,
        input_path=input_path,
        master_path=master_path,
        backup_dir=backup_dir,
        update_existing=not args.no_update_existing,
    )

    print("[OK] Consolidación finalizada.")
    print(f"[INFO] Registros diarios: {manifest['daily_records']}")
    print(f"[INFO] Insertados: {manifest['inserted']}")
    print(f"[INFO] Actualizados: {manifest['updated']}")
    print(f"[INFO] Omitidos: {manifest['skipped']}")
    print(f"[INFO] Total global: {manifest['total_global_records']}")
    print(f"[OK] JSON global: {master_path}")


if __name__ == "__main__":
    main()
