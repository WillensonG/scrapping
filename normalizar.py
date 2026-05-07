# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


INPUT_DIR = Path("textos_extraidos")
OUTPUT_DIR = Path("normalizados")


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
    texto = re.sub(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])-\s*\n\s*([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])", r"\1\2", texto)

    # Une cortes artificiales por soft hyphen ya removido: pro\nyecto -> proyecto en casos frecuentes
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

        chunk_id = f"{fuente.lower().replace(' ', '_')}_{fecha or 'sin_fecha'}_p{int(num_pagina):03d}"

        chunks.append({
            "chunk_id": chunk_id,
            "source": fuente,
            "date": fecha,
            "original_file": archivo,
            "page": num_pagina,
            "empty_page": empty,
            "needs_ocr": empty,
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


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    json_files = sorted(INPUT_DIR.glob("*.json"))

    if not json_files:
        print(f"No encontré JSON en: {INPUT_DIR.resolve()}")
        return

    resumen = []

    for path in json_files:
        normalizado = procesar_archivo(path)

        base = Path(normalizado["original_file"]).stem
        out_path = OUTPUT_DIR / f"{base}.normalized.json"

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

        print(f"[OK] {path.name} -> {out_path.name}")

    resumen_path = OUTPUT_DIR / "_resumen_normalizacion.json"
    resumen_path.write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\nResumen guardado en:")
    print(resumen_path.resolve())


if __name__ == "__main__":
    main()