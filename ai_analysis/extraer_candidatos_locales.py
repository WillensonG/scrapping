# ai_analysis/extraer_candidatos_locales.py

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
import time


BASE_DIR = Path(__file__).resolve().parents[1]
DAILY_NORMALIZED_DIR = BASE_DIR / "data" / "packages" / "daily_normalized"
LOCAL_CANDIDATES_DIR = BASE_DIR / "data" / "packages" / "local_candidates"


# Límite práctico para evitar 504 en Gemini Flash.
# Si vuelve a fallar, baja a 50000 o 45000.
DEFAULT_MAX_GROUP_CHARS = 60000


# Señales fuertes: una sola de estas normalmente justifica enviar la página a IA.
STRONG_KEYWORDS: dict[str, int] = {
    "AVISO DE VENTA EN PUBLICA SUBASTA": 15,
    "AVISO VENTA EN PUBLICA SUBASTA": 15,
    "VENTA EN PUBLICA SUBASTA": 14,
    "PUBLICA SUBASTA": 10,
    "INMUEBLE EMBARGADO": 12,
    "EMBARGO INMOBILIARIO": 12,
    "AUDIENCIA PUBLICA DE PREGONES": 12,
    "AUDIENCIA DE PREGONES": 12,
    "MEJOR POSTOR": 8,
    "ULTIMO SUBASTADOR": 8,
    "PLIEGO DE CONDICIONES": 8,
    "PLIEGO DE CARGAS": 8,
    "CARGAS, CLAUSULAS Y CONDICIONES": 8,
}

# Señales débiles: ayudan a subir el score, pero solas no deberían activar tanto.
WEAK_KEYWORDS: dict[str, int] = {
    "MATRICULA": 3,
    "DESIGNACION CATASTRAL": 4,
    "CERTIFICADO DE TITULO": 3,
    "REGISTRO DE TITULOS": 4,
    "PRIMERA PUJA": 5,
    "PRECIO DE LA PRIMERA PUJA": 5,
    "MANDAMIENTO DE PAGO": 4,
    "PROCESO VERBAL DE EMBARGO": 5,
    "EMBARGO": 3,
    "INMUEBLE": 3,
    "ABOGADO DEL PERSIGUIENTE": 4,
    "ABOGADOS DEL PERSIGUIENTE": 4,
}

# Señales negativas: no excluyen automáticamente, pero ayudan a auditar falsos positivos.
NEGATIVE_KEYWORDS: dict[str, int] = {
    "PERDIDA DE CERTIFICADO": -5,
    "DUPLICADO DE CERTIFICADO": -5,
    "PERDIDA DE PLACA": -8,
    "VEHICULO": -6,
    "MOTOCICLETA": -6,
    "PASOLA": -6,
    "CAMION": -6,
    "SANEAMIENTO": -4,
}


def normalize_for_search(text: str) -> str:
    """Mayúsculas sin acentos para hacer matching robusto."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.upper()
    text = re.sub(r"\s+", " ", text)
    return text


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Detecta localmente páginas candidatas de subastas inmobiliarias antes de enviar a IA."
    )
    parser.add_argument("--date", required=True, help="Fecha YYYY-MM-DD del paquete diario.")
    parser.add_argument(
        "--window",
        type=int,
        default=1,
        help="Cantidad de páginas de contexto antes/después de cada página candidata. Default: 1.",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=8,
        help="Score mínimo para marcar una página como candidata. Default: 8.",
    )
    parser.add_argument(
        "--max-group-chars",
        type=int,
        default=DEFAULT_MAX_GROUP_CHARS,
        help=f"Máximo aproximado de caracteres por grupo. Default: {DEFAULT_MAX_GROUP_CHARS}.",
    )
    return parser.parse_args()


def load_daily_documents(date_str: str) -> list[tuple[Path, dict[str, Any]]]:
    package_dir = DAILY_NORMALIZED_DIR / date_str
    if not package_dir.exists():
        raise FileNotFoundError(f"No existe la carpeta diaria: {package_dir}")

    files = sorted(
        p
        for p in package_dir.glob("*.json")
        if p.name.lower() not in {"manifest.json", "_resumen_normalizacion.json"}
    )

    if not files:
        raise FileNotFoundError(f"No hay JSON normalizados en: {package_dir}")

    docs: list[tuple[Path, dict[str, Any]]] = []

    for path in files:
        try:
            docs.append((path, json.loads(path.read_text(encoding="utf-8"))))
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON inválido en {path}: {exc}") from exc

    return docs


def get_chunks(doc: dict[str, Any]) -> list[dict[str, Any]]:
    chunks = doc.get("chunks")

    if isinstance(chunks, list):
        return chunks

    pages = doc.get("pages")

    if isinstance(pages, list):
        normalized: list[dict[str, Any]] = []

        for p in pages:
            if isinstance(p, dict):
                text = p.get("text") or ""
                page = p.get("page") or p.get("page_number")

                normalized.append(
                    {
                        "chunk_id": p.get("chunk_id") or f"page_{page}",
                        "source": doc.get("source"),
                        "date": doc.get("date"),
                        "original_file": doc.get("original_file"),
                        "page": page,
                        "empty_page": not bool(text),
                        "needs_ocr": p.get("needs_ocr", False),
                        "char_count": len(text),
                        "text": text,
                    }
                )

        return normalized

    return []


def score_text(text: str) -> tuple[int, list[str], list[str]]:
    searchable = normalize_for_search(text)
    score = 0
    matched: list[str] = []
    negative: list[str] = []

    for kw, weight in STRONG_KEYWORDS.items():
        if kw in searchable:
            score += weight
            matched.append(kw)

    for kw, weight in WEAK_KEYWORDS.items():
        if kw in searchable:
            score += weight
            matched.append(kw)

    for kw, weight in NEGATIVE_KEYWORDS.items():
        if kw in searchable:
            score += weight
            negative.append(kw)

    return score, matched, negative


def detect_candidates(path: Path, doc: dict[str, Any], threshold: int) -> list[dict[str, Any]]:
    source = doc.get("source")
    date = doc.get("date")
    original_file = doc.get("original_file") or path.name
    candidates: list[dict[str, Any]] = []

    for chunk in get_chunks(doc):
        text = chunk.get("text") or ""
        page = chunk.get("page")

        if not text.strip() or page is None:
            continue

        score, matched, negative = score_text(text)
        has_strong = any(kw in matched for kw in STRONG_KEYWORDS)

        if score >= threshold or has_strong:
            candidates.append(
                {
                    "source": chunk.get("source") or source,
                    "date": chunk.get("date") or date,
                    "original_file": chunk.get("original_file") or original_file,
                    "normalized_file": path.name,
                    "relative_path": str(path.relative_to(BASE_DIR)),
                    "page": int(page),
                    "chunk_id": chunk.get("chunk_id"),
                    "score": score,
                    "matched_keywords": matched,
                    "negative_keywords": negative,
                    "char_count": len(text),
                    "text_preview": text[:500],
                }
            )

    return candidates


def merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []

    intervals = sorted(intervals)
    merged = [intervals[0]]

    for start, end in intervals[1:]:
        last_start, last_end = merged[-1]

        if start <= last_end + 1:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))

    return merged


def split_large_group_pages(
    pages: list[int],
    page_to_chunk: dict[int, dict[str, Any]],
    max_group_chars: int,
) -> list[list[int]]:
    """
    Primer intento de división: divide por páginas.

    Nota:
    Si una sola página es muy grande, esta función no puede partirla.
    Para eso existe split_oversized_groups_by_text(), que corre después.
    """
    groups: list[list[int]] = []
    current: list[int] = []
    current_chars = 0

    for page in pages:
        text = page_to_chunk.get(page, {}).get("text") or ""
        page_chars = len(text)

        if current and current_chars + page_chars > max_group_chars:
            groups.append(current)
            current = []
            current_chars = 0

        current.append(page)
        current_chars += page_chars

    if current:
        groups.append(current)

    return groups


def split_text_safely(text: str, max_chars: int) -> list[str]:
    """
    Divide texto largo en partes menores a max_chars.

    Intenta cortar por párrafos/líneas, y si un bloque es enorme,
    hace corte duro.
    """
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    current: list[str] = []
    current_len = 0

    blocks = re.split(r"(\n\s*\n)", text)

    for block in blocks:
        if not block:
            continue

        block_len = len(block)

        if block_len > max_chars:
            if current:
                parts.append("".join(current).strip())
                current = []
                current_len = 0

            for i in range(0, block_len, max_chars):
                chunk = block[i : i + max_chars].strip()
                if chunk:
                    parts.append(chunk)

            continue

        if current and current_len + block_len > max_chars:
            parts.append("".join(current).strip())
            current = [block]
            current_len = block_len
        else:
            current.append(block)
            current_len += block_len

    if current:
        parts.append("".join(current).strip())

    return [p for p in parts if p.strip()]


def split_group_text_by_page_markers(text: str, max_chars: int) -> list[str]:
    """
    Divide un grupo por marcadores internos de página:
    ===== PÁGINA X =====

    Si una página sola supera max_chars, la divide internamente.
    """
    if len(text) <= max_chars:
        return [text]

    pattern = re.compile(r"(?=^===== PÁGINA\s+\d+\s+=====)", re.MULTILINE)
    page_sections = [s.strip() for s in pattern.split(text) if s.strip()]

    if len(page_sections) <= 1:
        return split_text_safely(text, max_chars)

    parts: list[str] = []
    current: list[str] = []
    current_len = 0

    for section in page_sections:
        section_len = len(section)

        if section_len > max_chars:
            if current:
                parts.append("\n\n".join(current).strip())
                current = []
                current_len = 0

            section_parts = split_text_safely(section, max_chars)
            parts.extend(section_parts)
            continue

        if current and current_len + section_len > max_chars:
            parts.append("\n\n".join(current).strip())
            current = [section]
            current_len = section_len
        else:
            current.append(section)
            current_len += section_len

    if current:
        parts.append("\n\n".join(current).strip())

    return [p for p in parts if p.strip()]


def extract_pages_from_text(text: str) -> list[int]:
    pages = re.findall(r"===== PÁGINA\s+(\d+)\s+=====", text)
    return [int(p) for p in pages]


def split_oversized_groups_by_text(
    groups: list[dict[str, Any]],
    max_group_chars: int,
) -> list[dict[str, Any]]:
    """
    Segunda defensa: si después de agrupar por páginas algún grupo sigue
    siendo demasiado grande, lo divide por texto.

    Esto evita mandar grupos de 80k+ chars a Gemini.
    """
    final_groups: list[dict[str, Any]] = []

    for group in groups:
        text = group.get("text") or ""
        text_len = len(text)

        if text_len <= max_group_chars:
            final_groups.append(group)
            continue

        parts = split_group_text_by_page_markers(text, max_group_chars)

        if len(parts) <= 1:
            final_groups.append(group)
            continue

        print(
            f"[INFO] Grupo dividido por tamaño: {group.get('group_id')} "
            f"({text_len:,} chars) -> {len(parts)} subgrupos"
        )

        for idx, part in enumerate(parts, start=1):
            new_group = dict(group)
            part_pages = extract_pages_from_text(part)

            new_group["group_id"] = f"{group.get('group_id')}_part{idx:02d}"
            new_group["original_group_id"] = group.get("group_id")
            new_group["split_reason"] = f"over_{max_group_chars}_chars"
            new_group["text"] = part
            new_group["char_count"] = len(part)

            if part_pages:
                new_group["pages"] = part_pages
                new_group["matched_pages"] = [
                    p for p in group.get("matched_pages", []) if p in part_pages
                ]

                new_group["candidate_reasons"] = [
                    reason
                    for reason in group.get("candidate_reasons", [])
                    if int(reason.get("page", -1)) in part_pages
                ]
            else:
                # Si no se pueden detectar páginas, conservamos metadata original.
                new_group["pages"] = group.get("pages", [])
                new_group["matched_pages"] = group.get("matched_pages", [])
                new_group["candidate_reasons"] = group.get("candidate_reasons", [])

            final_groups.append(new_group)

    return final_groups


def build_groups(
    docs: list[tuple[Path, dict[str, Any]]],
    candidates: list[dict[str, Any]],
    window: int,
    max_group_chars: int,
) -> list[dict[str, Any]]:
    candidates_by_file: dict[str, list[dict[str, Any]]] = {}

    for c in candidates:
        candidates_by_file.setdefault(c["normalized_file"], []).append(c)

    groups: list[dict[str, Any]] = []
    group_counter = 1

    for path, doc in docs:
        file_candidates = candidates_by_file.get(path.name, [])

        if not file_candidates:
            continue

        chunks = get_chunks(doc)
        page_to_chunk: dict[int, dict[str, Any]] = {}

        for chunk in chunks:
            page = chunk.get("page")

            if page is not None:
                page_to_chunk[int(page)] = chunk

        if not page_to_chunk:
            continue

        min_page = min(page_to_chunk)
        max_page = max(page_to_chunk)

        raw_intervals: list[tuple[int, int]] = []

        for c in file_candidates:
            page = int(c["page"])
            raw_intervals.append(
                (
                    max(min_page, page - window),
                    min(max_page, page + window),
                )
            )

        intervals = merge_intervals(raw_intervals)

        for start, end in intervals:
            pages = [p for p in range(start, end + 1) if p in page_to_chunk]
            page_groups = split_large_group_pages(pages, page_to_chunk, max_group_chars)

            for split_pages in page_groups:
                matched_pages = sorted(
                    {
                        int(c["page"])
                        for c in file_candidates
                        if int(c["page"]) in split_pages
                    }
                )

                group_chunks = [page_to_chunk[p] for p in split_pages]

                text_parts = []

                for ch in group_chunks:
                    page = ch.get("page")
                    text = ch.get("text") or ""
                    text_parts.append(f"\n===== PÁGINA {page} =====\n{text}")

                source = doc.get("source") or (
                    group_chunks[0].get("source") if group_chunks else None
                )
                date = doc.get("date") or (
                    group_chunks[0].get("date") if group_chunks else None
                )
                original_file = doc.get("original_file") or path.name

                group_id = (
                    f"g{group_counter:03d}_"
                    f"{slugify(str(source))}_"
                    f"{date}_"
                    f"{split_pages[0]}_{split_pages[-1]}"
                )
                group_counter += 1

                group_text = "\n".join(text_parts).strip()

                groups.append(
                    {
                        "group_id": group_id,
                        "source": source,
                        "date": date,
                        "original_file": original_file,
                        "normalized_file": path.name,
                        "relative_path": str(path.relative_to(BASE_DIR)),
                        "pages": split_pages,
                        "matched_pages": matched_pages,
                        "window": window,
                        "char_count": len(group_text),
                        "candidate_reasons": [
                            {
                                "page": c["page"],
                                "score": c["score"],
                                "matched_keywords": c["matched_keywords"],
                                "negative_keywords": c["negative_keywords"],
                            }
                            for c in file_candidates
                            if int(c["page"]) in split_pages
                        ],
                        "text": group_text,
                    }
                )

    groups = split_oversized_groups_by_text(
        groups=groups,
        max_group_chars=max_group_chars,
    )

    return groups


def slugify(value: str) -> str:
    value = normalize_for_search(value).lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_") or "doc"


def save_outputs(
    date_str: str,
    candidates: list[dict[str, Any]],
    groups: list[dict[str, Any]],
    args: argparse.Namespace,
) -> Path:
    output_dir = LOCAL_CANDIDATES_DIR / date_str
    output_dir.mkdir(parents=True, exist_ok=True)

    (output_dir / "candidates.json").write_text(
        json.dumps(candidates, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    (output_dir / "groups.json").write_text(
        json.dumps(groups, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    resumen = [
        {
            "group_id": g["group_id"],
            "original_group_id": g.get("original_group_id"),
            "split_reason": g.get("split_reason"),
            "source": g["source"],
            "original_file": g["original_file"],
            "pages": g["pages"],
            "matched_pages": g["matched_pages"],
            "char_count": g["char_count"],
            "candidate_reasons": g["candidate_reasons"],
        }
        for g in groups
    ]

    (output_dir / "groups_summary.json").write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    manifest = {
        "stage": "local-candidates",
        "date": date_str,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "window": args.window,
        "threshold": args.threshold,
        "max_group_chars": args.max_group_chars,
        "candidates_count": len(candidates),
        "groups_count": len(groups),
        "output_dir": str(output_dir.relative_to(BASE_DIR)),
        "files": {
            "candidates": str((output_dir / "candidates.json").relative_to(BASE_DIR)),
            "groups": str((output_dir / "groups.json").relative_to(BASE_DIR)),
            "groups_summary": str((output_dir / "groups_summary.json").relative_to(BASE_DIR)),
        },
    }

    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return output_dir


def main() -> None:
    args = parse_args()
    docs = load_daily_documents(args.date)

    all_candidates: list[dict[str, Any]] = []

    for path, doc in docs:
        all_candidates.extend(
            detect_candidates(
                path=path,
                doc=doc,
                threshold=args.threshold,
            )
        )

    groups = build_groups(
        docs=docs,
        candidates=all_candidates,
        window=args.window,
        max_group_chars=args.max_group_chars,
    )

    output_dir = save_outputs(args.date, all_candidates, groups, args)

    print("[OK] Candidatos locales generados.")
    print(f"[INFO] Documentos diarios: {len(docs)}")
    print(f"[INFO] Páginas candidatas: {len(all_candidates)}")
    print(f"[INFO] Grupos para IA: {len(groups)}")
    print(f"[INFO] Máximo chars por grupo: {args.max_group_chars}")
    print(f"[OK] Carpeta: {output_dir}")

    if groups:
        print("[INFO] Grupos:")

        for g in groups:
            split_info = ""
            if g.get("original_group_id"):
                split_info = f" | split de {g.get('original_group_id')}"

            print(
                f"  - {g['group_id']} | {g['source']} | "
                f"páginas {g['pages']} | chars={g['char_count']:,}{split_info}"
            )


if __name__ == "__main__":
    main()