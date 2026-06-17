from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import fitz  # PyMuPDF
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
INPUT_DIR = BASE_DIR / "data" / "raw" / "pdf"
OUTPUT_DIR = BASE_DIR / "data" / "extracted" / "text"

load_dotenv(BASE_DIR / ".env")

OCR_PROMPT = (
    "Transcribe todo el texto visible en esta imagen de periódico dominicano. "
    "Incluye titulares, párrafos, avisos legales, números y cualquier texto, "
    "exactamente como aparece en la página. "
    "No omitas nada. Devuelve únicamente el texto, sin explicaciones ni comentarios."
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extrae texto de PDFs descargados.")
    parser.add_argument("--date", default=None, help="Procesa solo la fecha YYYY-MM-DD.")
    parser.add_argument(
        "--ocr",
        action="store_true",
        help="Aplica OCR con Gemini Vision en páginas sin texto extraíble.",
    )
    parser.add_argument(
        "--ocr-model",
        default="gemini-2.5-flash-lite",
        help="Modelo Gemini para OCR. Default: gemini-2.5-flash-lite.",
    )
    parser.add_argument(
        "--ocr-min-chars",
        type=int,
        default=30,
        help="Mínimo de caracteres para considerar que una página ya tiene texto. Default: 30.",
    )
    return parser.parse_args()


def get_gemini_client():
    from google import genai
    from google.genai import types

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise EnvironmentError("Falta GEMINI_API_KEY o GOOGLE_API_KEY para usar --ocr.")
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=60000))


def ocr_con_gemini(page: fitz.Page, client, model: str) -> str:
    from google.genai import types

    mat = fitz.Matrix(2.5, 2.5)
    pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
    img_bytes = pix.tobytes("png")

    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
            OCR_PROMPT,
        ],
        config=types.GenerateContentConfig(temperature=0.0),
    )
    return response.text or ""


def detectar_fecha_por_ruta(pdf_path: Path) -> str:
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
    texto = texto.replace("￾", "")
    texto = re.sub(r"-\n", "", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    texto = re.sub(r"[ \t]+", " ", texto)
    return texto.strip()


def extraer_pdf(
    pdf_path: Path,
    ocr_client=None,
    ocr_model: str = "gemini-2.5-flash-lite",
    ocr_min_chars: int = 30,
) -> dict:
    doc = fitz.open(pdf_path)

    resultado = {
        "archivo": pdf_path.name,
        "ruta_origen": str(pdf_path),
        "fecha_detectada": detectar_fecha_por_ruta(pdf_path),
        "paginas": [],
        "total_paginas": len(doc),
        "texto_total": "",
        "advertencias": [],
    }

    textos = []
    paginas_ocr = 0

    for i, page in enumerate(doc, start=1):
        texto = limpiar_texto(page.get_text("text"))
        ocr_usado = False

        if len(texto) < ocr_min_chars and ocr_client is not None:
            print(f"  [OCR] Página {i}: sin texto suficiente ({len(texto)} chars), aplicando Gemini Vision...")
            try:
                texto_ocr = ocr_con_gemini(page, ocr_client, ocr_model)
                texto = limpiar_texto(texto_ocr)
                ocr_usado = True
                paginas_ocr += 1
                print(f"  [OCR] Página {i}: extraídos {len(texto)} chars via Gemini Vision.")
            except Exception as exc:
                resultado["advertencias"].append(
                    f"Página {i}: OCR con Gemini falló — {exc}"
                )
                print(f"  [OCR ERROR] Página {i}: {exc}")

        if not texto:
            resultado["advertencias"].append(
                f"Página {i}: no se pudo extraer texto. Posiblemente es imagen o escaneo."
            )

        resultado["paginas"].append({
            "pagina": i,
            "texto": texto,
            "ocr_usado": ocr_usado,
        })

        if texto:
            textos.append(f"\n\n--- PÁGINA {i} ---\n\n{texto}")

    resultado["texto_total"] = limpiar_texto("\n".join(textos))
    if paginas_ocr:
        resultado["paginas_ocr"] = paginas_ocr

    return resultado


def guardar_resultados(resultado: dict) -> None:
    nombre_base = Path(resultado["archivo"]).stem
    fecha = resultado.get("fecha_detectada") or "sin_fecha"
    output_dir = OUTPUT_DIR / fecha
    output_dir.mkdir(parents=True, exist_ok=True)

    txt_path = output_dir / f"{nombre_base}.txt"
    json_path = output_dir / f"{nombre_base}.json"

    txt_path.write_text(resultado["texto_total"], encoding="utf-8")
    json_path.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")


def get_pdfs(date_str: str | None) -> list[Path]:
    if date_str:
        dated_dir = INPUT_DIR / date_str
        if dated_dir.exists():
            return sorted(dated_dir.glob("*.pdf"))
        print(f"[WARN] No existe la carpeta: {dated_dir}. Buscando recursivamente...")
        return [p for p in sorted(INPUT_DIR.rglob("*.pdf")) if detectar_fecha_por_ruta(p) == date_str]
    return sorted(INPUT_DIR.rglob("*.pdf"))


def main() -> None:
    args = parse_args()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    pdfs = get_pdfs(args.date)
    if not pdfs:
        print(f"No se encontraron PDFs en: {INPUT_DIR.resolve()}")
        return

    ocr_client = None
    if args.ocr:
        print(f"[OCR] Modo OCR activado (modelo: {args.ocr_model}, mínimo chars: {args.ocr_min_chars})")
        ocr_client = get_gemini_client()

    for pdf in pdfs:
        print(f"Procesando: {pdf.name}")
        resultado = extraer_pdf(
            pdf,
            ocr_client=ocr_client,
            ocr_model=args.ocr_model,
            ocr_min_chars=args.ocr_min_chars,
        )
        guardar_resultados(resultado)

        paginas_ocr = resultado.get("paginas_ocr", 0)
        advertencias = resultado["advertencias"]

        if advertencias:
            print(f"  Advertencias: {len(advertencias)}")
        if paginas_ocr:
            print(f"  Páginas procesadas con OCR: {paginas_ocr}")
        if not advertencias and not paginas_ocr:
            print("  OK")

    print(f"\nTextos guardados en: {OUTPUT_DIR.resolve()}")


if __name__ == "__main__":
    main()
