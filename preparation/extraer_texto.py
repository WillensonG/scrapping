from pathlib import Path
import fitz  # PyMuPDF
import json
import re


INPUT_DIR = Path("data/raw/pdf")
OUTPUT_DIR = Path("data/extracted/text")


def detectar_fecha_por_ruta(pdf_path: Path) -> str:
    # Si el PDF está dentro de data/raw/pdf/YYYY-MM-DD/, respeta esa fecha.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pdf_path.parent.name):
        return pdf_path.parent.name

    patrones = [
        r"(\d{4})[-_](\d{2})[-_](\d{2})",
        r"(\d{2})[-_](\d{2})[-_](\d{4})",
    ]
    for p in patrones:
        m = re.search(p, pdf_path.name)
        if not m:
            continue
        a, b, c = m.groups()
        return f"{a}-{b}-{c}" if len(a) == 4 else f"{c}-{b}-{a}"

    return "sin_fecha"


def limpiar_texto(texto: str) -> str:
    texto = texto.replace("\uFFFE", "")
    texto = re.sub(r"-\n", "", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    texto = re.sub(r"[ \t]+", " ", texto)
    return texto.strip()


def extraer_pdf(pdf_path: Path) -> dict:
    doc = fitz.open(pdf_path)

    resultado = {
        "archivo": pdf_path.name,
        "ruta_origen": str(pdf_path),
        "fecha_detectada": detectar_fecha_por_ruta(pdf_path),
        "paginas": [],
        "total_paginas": len(doc),
        "texto_total": "",
        "advertencias": []
    }

    textos = []

    for i, page in enumerate(doc, start=1):
        texto = page.get_text("text")
        texto = limpiar_texto(texto)

        if not texto:
            resultado["advertencias"].append(
                f"Página {i}: no se pudo extraer texto. Posiblemente es imagen o escaneo."
            )

        resultado["paginas"].append({
            "pagina": i,
            "texto": texto
        })

        if texto:
            textos.append(f"\n\n--- PÁGINA {i} ---\n\n{texto}")

    resultado["texto_total"] = limpiar_texto("\n".join(textos))
    return resultado


def guardar_resultados(resultado: dict):
    nombre_base = Path(resultado["archivo"]).stem
    fecha = resultado.get("fecha_detectada") or "sin_fecha"
    output_dir = OUTPUT_DIR / fecha
    output_dir.mkdir(parents=True, exist_ok=True)

    txt_path = output_dir / f"{nombre_base}.txt"
    json_path = output_dir / f"{nombre_base}.json"

    txt_path.write_text(resultado["texto_total"], encoding="utf-8")
    json_path.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    pdfs = sorted(INPUT_DIR.rglob("*.pdf"))

    if not pdfs:
        print(f"No se encontraron PDFs en: {INPUT_DIR.resolve()}")
        return

    for pdf in pdfs:
        print(f"Procesando: {pdf.name}")
        resultado = extraer_pdf(pdf)
        guardar_resultados(resultado)

        if resultado["advertencias"]:
            print(f"  Advertencias: {len(resultado['advertencias'])}")
        else:
            print("  OK")

    print(f"\nTextos guardados en: {OUTPUT_DIR.resolve()}")


if __name__ == "__main__":
    main()
