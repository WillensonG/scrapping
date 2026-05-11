# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_INPUT_DIR = Path("data/normalized")
DEFAULT_MASTER_PATH = Path("data/master/master_normalizados.json")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_key(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().lower()


def build_document_id(doc: dict[str, Any]) -> str:
    """
    ID estable del periodico normalizado.

    Usa:
    - source
    - date
    - original_file

    Esto evita duplicar el mismo periodico si se vuelve a correr el pipeline.
    """
    base = "|".join([
        normalize_key(doc.get("source")),
        normalize_key(doc.get("date")),
        normalize_key(doc.get("original_file")),
    ])

    return sha256_text(base)[:20]


def build_chunk_id(doc: dict[str, Any], chunk: dict[str, Any]) -> str:
    """
    ID estable del chunk/pagina.

    Si normalizar.py ya trae chunk_id, lo respetamos.
    Si no, lo construimos con documento + pagina + hash del texto.
    """
    existing = chunk.get("chunk_id")
    if existing:
        return str(existing).strip()

    base = "|".join([
        build_document_id(doc),
        normalize_key(chunk.get("page")),
        sha256_text(chunk.get("text", ""))[:16],
    ])

    return sha256_text(base)[:24]


def content_hash_for_doc(doc: dict[str, Any]) -> str:
    chunks = doc.get("chunks", [])
    joined = "\n\n".join(str(c.get("text", "")) for c in chunks)
    return sha256_text(joined)


def content_hash_for_chunk(chunk: dict[str, Any]) -> str:
    return sha256_text(str(chunk.get("text", "")))


def load_master(master_path: Path) -> dict[str, Any]:
    if not master_path.exists():
        return {
            "schema_version": "1.0",
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "total_documents": 0,
            "total_chunks": 0,
            "documents": [],
        }

    return read_json(master_path)


def backup_master(master_path: Path) -> None:
    if not master_path.exists():
        return

    backup_dir = master_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{master_path.stem}_{stamp}.json"

    shutil.copy2(master_path, backup_path)


def prepare_document(doc: dict[str, Any], source_path: Path) -> dict[str, Any]:
    """
    Convierte el output de normalizar.py en una entrada estable para el master.
    """
    document_id = build_document_id(doc)
    doc_hash = content_hash_for_doc(doc)

    prepared_chunks = []

    for chunk in doc.get("chunks", []):
        chunk_id = build_chunk_id(doc, chunk)
        prepared_chunk = {
            "chunk_id": chunk_id,
            "document_id": document_id,
            "source": doc.get("source"),
            "date": doc.get("date"),
            "original_file": doc.get("original_file"),
            "page": chunk.get("page"),
            "empty_page": bool(chunk.get("empty_page", False)),
            "needs_ocr": bool(chunk.get("needs_ocr", False)),
            "char_count": chunk.get("char_count", len(str(chunk.get("text", "")))),
            "content_hash": content_hash_for_chunk(chunk),
            "text": chunk.get("text", ""),
        }
        prepared_chunks.append(prepared_chunk)

    return {
        "document_id": document_id,
        "source": doc.get("source"),
        "date": doc.get("date"),
        "original_file": doc.get("original_file"),
        "source_normalized_file": str(source_path),
        "content_hash": doc_hash,
        "total_pages": doc.get("total_pages"),
        "pages_with_text": doc.get("pages_with_text"),
        "empty_pages": doc.get("empty_pages"),
        "total_chars": doc.get("total_chars"),
        "first_seen_at": now_iso(),
        "last_seen_at": now_iso(),
        "updated_at": now_iso(),
        "chunks": prepared_chunks,
    }


def upsert_document(master: dict[str, Any], new_doc: dict[str, Any]) -> str:
    """
    Inserta o actualiza un documento.

    Retorna:
    - inserted
    - unchanged
    - updated
    """
    documents = master.setdefault("documents", [])

    existing_index = None
    for idx, doc in enumerate(documents):
        if doc.get("document_id") == new_doc.get("document_id"):
            existing_index = idx
            break

    if existing_index is None:
        documents.append(new_doc)
        return "inserted"

    existing = documents[existing_index]

    if existing.get("content_hash") == new_doc.get("content_hash"):
        existing["last_seen_at"] = now_iso()
        existing["source_normalized_file"] = new_doc.get("source_normalized_file")
        documents[existing_index] = existing
        return "unchanged"

    new_doc["first_seen_at"] = existing.get("first_seen_at", now_iso())
    new_doc["last_seen_at"] = now_iso()
    new_doc["updated_at"] = now_iso()

    documents[existing_index] = new_doc
    return "updated"


def refresh_master_stats(master: dict[str, Any]) -> None:
    documents = master.get("documents", [])
    master["updated_at"] = now_iso()
    master["total_documents"] = len(documents)
    master["total_chunks"] = sum(len(doc.get("chunks", [])) for doc in documents)


def collect_normalized_files(input_dir: Path) -> list[Path]:
    """
    Busca archivos generados por normalizar.py.

    Ignora:
    - _resumen_normalizacion.json
    - master files
    - backups
    """
    if not input_dir.exists():
        return []

    files = []

    for path in sorted(input_dir.glob("*.json")):
        name = path.name.lower()

        if name.startswith("_resumen"):
            continue

        if "master" in name:
            continue

        if name.endswith(".normalized.json"):
            files.append(path)
            continue

        try:
            data = read_json(path)
            if isinstance(data, dict) and "chunks" in data and "source" in data:
                files.append(path)
        except Exception:
            pass

    return files


def update_master(input_dir: Path, master_path: Path, make_backup: bool = True) -> dict[str, Any]:
    master = load_master(master_path)

    if make_backup:
        backup_master(master_path)

    files = collect_normalized_files(input_dir)

    stats = {
        "input_dir": str(input_dir),
        "master_path": str(master_path),
        "files_found": len(files),
        "inserted": 0,
        "updated": 0,
        "unchanged": 0,
        "errors": [],
    }

    for path in files:
        try:
            raw_doc = read_json(path)
            prepared = prepare_document(raw_doc, path)
            result = upsert_document(master, prepared)

            if result == "inserted":
                stats["inserted"] += 1
            elif result == "updated":
                stats["updated"] += 1
            else:
                stats["unchanged"] += 1

            print(f"[{result.upper()}] {path.name}")

        except Exception as exc:
            error = {
                "file": str(path),
                "error": repr(exc),
            }
            stats["errors"].append(error)
            print(f"[ERROR] {path.name}: {exc}")

    refresh_master_stats(master)
    write_json(master_path, master)

    stats["total_documents_master"] = master["total_documents"]
    stats["total_chunks_master"] = master["total_chunks"]

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Agrega outputs de normalizar.py a un JSON maestro sin duplicar documentos."
    )

    parser.add_argument(
        "--input-dir",
        default=str(DEFAULT_INPUT_DIR),
        help="Carpeta donde estan los .normalized.json. Default: data/normalized",
    )

    parser.add_argument(
        "--master",
        default=str(DEFAULT_MASTER_PATH),
        help="Ruta del JSON maestro. Default: data/master/master_normalizados.json",
    )

    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="No crear backup del master antes de actualizar.",
    )

    args = parser.parse_args()

    stats = update_master(
        input_dir=Path(args.input_dir),
        master_path=Path(args.master),
        make_backup=not args.no_backup,
    )

    print("\nResumen:")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
