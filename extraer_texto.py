from pathlib import Path
import fitz  # PyMuPDF
import json
import re


INPUT_DIR = Path("resultados")
OUTPUT_DIR = Path("textos_extraidos")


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

    txt_path = OUTPUT_DIR / f"{nombre_base}.txt"
    json_path = OUTPUT_DIR / f"{nombre_base}.json"

    txt_path.write_text(resultado["texto_total"], encoding="utf-8")
    json_path.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def main():
    OUTPUT_DIR.mkdir(exist_ok=True)

    pdfs = sorted(INPUT_DIR.glob("*.pdf"))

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