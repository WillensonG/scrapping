# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parents[1]

DEFAULT_INPUT_DIR = BASE_DIR / "data" / "extracted" / "text"
DEFAULT_OUTPUT_DIR = BASE_DIR / "data" / "normalized"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normaliza los JSON de texto extraído y los guarda por fecha."
    )

    parser.add_argument(
        "--date",
        default=None,
        help="Procesa solo una fecha en formato YYYY-MM-DD. Ejemplo: 2026-05-11",
    )

    parser.add_argument(
        "--input-dir",
        default=str(DEFAULT_INPUT_DIR),
        help="Carpeta base de entrada. Por defecto: data/extracted/text",
    )

    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Carpeta base de salida. Por defecto: data/normalized",
    )

    return parser.parse_args()


def resolve_path(path_str: str) -> Path:
    path = Path(path_str)
    if path.is_absolute():
        return path
    return BASE_DIR / path


def detectar_fuente(nombre_archivo: str) -> str:
    n = nombre_archivo.lower()

    if "diario libre" in n or "diariolibre" in n:
        return "Diario Libre"

    if "caribe" in n:
        return "El Caribe"

    if "nuevo diario" in n or "elnuevodiario" in n:
        return "El Nuevo Diario"

    return "Desconocido"


def detectar_fecha(nombre_archivo: str) -> str | None:
    patrones = [
        r"(\d{4})[-_](\d{2})[-_](\d{2})",
        r"(\d{2})[-_](\d{2})[-_](\d{4})",
        r"(\d{2})_(\d{2})_(\d{4})",
    ]

    for p in patrones:
        m = re.search(p, nombre_archivo)
        if not m:
            continue

        a, b, c = m.groups()

        if len(a) == 4:
            return f"{a}-{b}-{c}"

        return f"{c}-{b}-{a}"

    return None


def limpiar_texto(texto: str) -> str:
    if not texto:
        return ""

    # Caracteres raros frecuentes en PDFs
    texto = texto.replace("\u00ad", "")   # soft hyphen
    texto = texto.replace("\ufb01", "fi")
    texto = texto.replace("\ufb02", "fl")
    texto = texto.replace("\uFFFE", "")

    # Une palabras partidas por salto de línea: pro-\nyecto -> proyecto
    texto = re.sub(
        r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])-\s*\n\s*([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])",
        r"\1\2",
        texto,
    )

    # Une cortes artificiales por salto de línea en casos frecuentes
    texto = re.sub(r"([a-záéíóúüñ])\n([a-záéíóúüñ])", r"\1 \2", texto)

    # Normaliza espacios
    texto = re.sub(r"[ \t]+", " ", texto)

    # Normaliza saltos de línea excesivos
    texto = re.sub(r"\n{3,}", "\n\n", texto)

    # Limpia líneas vacías con espacios
    lineas = [line.strip() for line in texto.splitlines()]
    texto = "\n".join(lineas)

    return texto.strip()


def quitar_ruido_basico(texto: str, fuente: str) -> str:
    lineas = texto.splitlines()
    limpias = []

    for line in lineas:
        l = line.strip()
        low = l.lower()

        if not l:
            limpias.append("")
            continue

        # Headers comunes
        if "www.elcaribe.com.do" in low:
            continue
        if "elnuevodiario.com.do" in low:
            continue
        if "diariolibre.com" in low:
            continue

        # Redes / cabeceras repetidas
        if "@elnuevodiariord" in low:
            continue

        # Líneas demasiado ornamentales
        if l in {"PUBLICIDAD", "PAÍS", "PANORAMA", "NACIONALES", "NOTICIAS"}:
            continue

        limpias.append(l)

    texto = "\n".join(limpias)
    texto = re.sub(r"\n{3,}", "\n\n", texto)

    return texto.strip()


def crear_chunks_por_pagina(data: dict[str, Any]) -> list[dict[str, Any]]:
    archivo = data.get("archivo", "")
    fuente = detectar_fuente(archivo)
    fecha = detectar_fecha(archivo)

    chunks = []

    for pagina in data.get("paginas", []):
        num_pagina = pagina.get("pagina")
        texto_original = pagina.get("texto", "")

        texto = limpiar_texto(texto_original)
        texto = quitar_ruido_basico(texto, fuente)

        empty = len(texto.strip()) == 0

        try:
            page_number_for_id = int(num_pagina)
        except (TypeError, ValueError):
            page_number_for_id = 0

        chunk_id = (
            f"{fuente.lower().replace(' ', '_')}_"
            f"{fecha or 'sin_fecha'}_p{page_number_for_id:03d}"
        )

        ocr_usado = pagina.get("ocr_usado", False)

        chunks.append({
            "chunk_id": chunk_id,
            "source": fuente,
            "date": fecha,
            "original_file": archivo,
            "page": num_pagina,
            "empty_page": empty,
            "needs_ocr": empty and not ocr_usado,
            "ocr_used": ocr_usado,
            "char_count": len(texto),
            "text": texto,
        })

    return chunks


def procesar_archivo(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))

    archivo = data.get("archivo", path.name)
    fuente = detectar_fuente(archivo)
    fecha = detectar_fecha(archivo)

    chunks = crear_chunks_por_pagina(data)

    paginas_con_texto = sum(1 for c in chunks if not c["empty_page"])
    paginas_vacias = sum(1 for c in chunks if c["empty_page"])
    total_chars = sum(c["char_count"] for c in chunks)

    return {
        "source": fuente,
        "date": fecha,
        "original_file": archivo,
        "total_pages": len(chunks),
        "pages_with_text": paginas_con_texto,
        "empty_pages": paginas_vacias,
        "total_chars": total_chars,
        "chunks": chunks,
    }


def get_json_files(input_dir: Path, date_str: str | None) -> list[Path]:
    """
    Si se pasa --date, primero busca en data/extracted/text/YYYY-MM-DD/.
    Si esa carpeta no existe, hace fallback a búsqueda recursiva y filtra por fecha
    detectada en el nombre del archivo.
    """
    if date_str:
        dated_dir = input_dir / date_str

        if dated_dir.exists():
            return sorted(dated_dir.glob("*.json"))

        print(
            f"[WARN] No existe la carpeta fechada: {dated_dir}. "
            "Buscando recursivamente y filtrando por fecha..."
        )

        candidates = sorted(input_dir.rglob("*.json"))
        return [path for path in candidates if detectar_fecha(path.name) == date_str]

    return sorted(input_dir.rglob("*.json"))


def main() -> None:
    args = parse_args()

    input_dir = resolve_path(args.input_dir)
    output_dir = resolve_path(args.output_dir)

    output_dir.mkdir(parents=True, exist_ok=True)

    json_files = get_json_files(input_dir, args.date)

    if not json_files:
        if args.date:
            print(f"No encontré JSON para la fecha {args.date} en: {input_dir.resolve()}")
        else:
            print(f"No encontré JSON en: {input_dir.resolve()}")
        return

    resumen = []
    procesados = 0
    saltados = 0

    for path in json_files:
        normalizado = procesar_archivo(path)

        fecha_detectada = normalizado.get("date")

        if args.date and fecha_detectada != args.date:
            saltados += 1
            print(
                f"[SKIP] {path.name} tiene fecha {fecha_detectada}; "
                f"se esperaba {args.date}"
            )
            continue

        base = Path(normalizado["original_file"]).stem
        fecha_dir = fecha_detectada or args.date or "sin_fecha"
        out_dir = output_dir / fecha_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{base}.normalized.json"

        out_path.write_text(
            json.dumps(normalizado, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        resumen.append({
            "archivo": normalizado["original_file"],
            "fuente": normalizado["source"],
            "fecha": normalizado["date"],
            "paginas": normalizado["total_pages"],
            "con_texto": normalizado["pages_with_text"],
            "vacias": normalizado["empty_pages"],
            "chars": normalizado["total_chars"],
            "salida": str(out_path),
        })

        procesados += 1
        print(f"[OK] {path.name} -> {out_path.relative_to(BASE_DIR)}")

    resumen_dir = output_dir / args.date if args.date else output_dir
    resumen_dir.mkdir(parents=True, exist_ok=True)
    resumen_path = resumen_dir / "_resumen_normalizacion.json"
    resumen_path.write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\nResumen:")
    print(json.dumps({
        "date": args.date,
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "files_found": len(json_files),
        "processed": procesados,
        "skipped": saltados,
        "summary_file": str(resumen_path),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
