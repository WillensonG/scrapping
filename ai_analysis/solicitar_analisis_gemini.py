# ai_analysis/solicitar_analisis_gemini.py

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv()


BASE_DIR = Path(__file__).resolve().parents[1]

DAILY_NORMALIZED_DIR = BASE_DIR / "data" / "packages" / "daily_normalized"
AI_REQUESTS_DIR = BASE_DIR / "data" / "packages" / "ai_requests"
AI_RESULTS_DIR = BASE_DIR / "data" / "packages" / "ai_results"

DEFAULT_PROMPT_FILE = BASE_DIR / "ai_analysis" / "prompts" / "subastas_inmuebles_prompt.txt"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Solicita a Gemini el análisis de subastas inmobiliarias "
            "desde JSON normalizados por fecha."
        )
    )

    parser.add_argument(
        "--date",
        required=True,
        help="Fecha del paquete diario en formato YYYY-MM-DD. Ejemplo: 2026-05-11",
    )

    parser.add_argument(
        "--model",
        default="gemini-2.5-flash",
        help="Modelo de Gemini a utilizar. Ejemplo: gemini-2.5-flash, gemini-2.5-pro.",
    )

    parser.add_argument(
        "--prompt-file",
        default=str(DEFAULT_PROMPT_FILE),
        help=(
            "Ruta del archivo .txt que contiene el prompt. "
            "Debe incluir el marcador {{TEXTO_NORMALIZADO}}."
        ),
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Genera request.json y prompt_final.txt sin llamar a Gemini.",
    )

    parser.add_argument(
        "--limit-files",
        type=int,
        default=None,
        help="Limita la cantidad de JSON normalizados enviados a Gemini.",
    )

    return parser.parse_args()


def load_prompt_template(prompt_file: str) -> str:
    path = Path(prompt_file)

    if not path.is_absolute():
        path = BASE_DIR / path

    if not path.exists():
        raise FileNotFoundError(f"No existe el archivo de prompt: {path}")

    prompt = path.read_text(encoding="utf-8")

    if "{{TEXTO_NORMALIZADO}}" not in prompt:
        raise ValueError(
            "El prompt debe contener el marcador {{TEXTO_NORMALIZADO}} "
            "para insertar los JSON normalizados."
        )

    return prompt


def load_daily_jsons(date_str: str) -> list[dict[str, Any]]:
    package_dir = DAILY_NORMALIZED_DIR / date_str

    if not package_dir.exists():
        raise FileNotFoundError(f"No existe la carpeta diaria: {package_dir}")

    json_files = sorted(
        file
        for file in package_dir.glob("*.json")
        if file.name.lower() != "manifest.json"
    )

    if not json_files:
        raise FileNotFoundError(
            f"No se encontraron JSON normalizados en: {package_dir}"
        )

    documents: list[dict[str, Any]] = []

    for file in json_files:
        try:
            content = json.loads(file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON inválido en {file}: {exc}") from exc

        documents.append(
            {
                "file_name": file.name,
                "relative_path": str(file.relative_to(BASE_DIR)),
                "content": content,
            }
        )

    return documents


def build_prompt(
    documents: list[dict[str, Any]],
    prompt_template: str,
) -> str:
    payload = {
        "documentos_normalizados": documents,
    }

    normalized_text = json.dumps(payload, ensure_ascii=False, indent=2)

    return prompt_template.replace("{{TEXTO_NORMALIZADO}}", normalized_text)


def ensure_dirs(date_str: str) -> tuple[Path, Path]:
    request_dir = AI_REQUESTS_DIR / date_str
    result_dir = AI_RESULTS_DIR / date_str

    request_dir.mkdir(parents=True, exist_ok=True)
    result_dir.mkdir(parents=True, exist_ok=True)

    return request_dir, result_dir


def save_request_files(
    date_str: str,
    model: str,
    prompt_file: str,
    documents: list[dict[str, Any]],
    prompt: str,
    request_dir: Path,
) -> None:
    request_payload = {
        "provider": "gemini",
        "model": model,
        "date": date_str,
        "prompt_file": prompt_file,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "input_files": [
            {
                "file_name": doc["file_name"],
                "relative_path": doc["relative_path"],
            }
            for doc in documents
        ],
        "prompt": prompt,
    }

    (request_dir / "request.json").write_text(
        json.dumps(request_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    (request_dir / "prompt_final.txt").write_text(
        prompt,
        encoding="utf-8",
    )

    manifest = {
        "provider": "gemini",
        "model": model,
        "date": date_str,
        "prompt_file": prompt_file,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "input_count": len(documents),
        "input_files": [doc["file_name"] for doc in documents],
        "request_file": str((request_dir / "request.json").relative_to(BASE_DIR)),
        "prompt_final_file": str(
            (request_dir / "prompt_final.txt").relative_to(BASE_DIR)
        ),
    }

    (request_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def extract_json_from_response(text: str) -> Any:
    """
    Gemini debería devolver JSON puro porque usamos response_mime_type='application/json'.

    Aun así, esta función incluye un fallback:
    - Primero intenta parsear la respuesta completa.
    - Si falla, intenta extraer desde el primer '[' hasta el último ']'.
    """
    text = text.strip()

    if not text:
        raise ValueError("Gemini devolvió una respuesta vacía.")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    start = text.find("[")
    end = text.rfind("]")

    if start == -1 or end == -1 or end <= start:
        raise ValueError("La respuesta de Gemini no contiene un array JSON válido.")

    candidate = text[start : end + 1]

    return json.loads(candidate)


def run_gemini_analysis(model: str, prompt: str) -> tuple[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")

    if not api_key:
        raise EnvironmentError(
            "Falta GEMINI_API_KEY o GOOGLE_API_KEY en las variables de entorno."
        )

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=120000),
    )

    print("[INFO] Enviando solicitud a Gemini...")
    print(f"[INFO] Modelo: {model}")
    print(f"[INFO] Tamaño aproximado del prompt: {len(prompt):,} caracteres")

    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )

    print("[OK] Gemini respondió. Procesando JSON...")

    response_text = response.text or ""

    parsed_json = extract_json_from_response(response_text)

    return response_text, parsed_json


def save_result_files(
    date_str: str,
    model: str,
    result_dir: Path,
    response_text: str,
    parsed_json: Any,
) -> None:
    raw_payload = {
        "provider": "gemini",
        "model": model,
        "date": date_str,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "response_text": response_text,
    }

    (result_dir / "ai_response_raw.json").write_text(
        json.dumps(raw_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    (result_dir / "ai_response_text.txt").write_text(
        response_text,
        encoding="utf-8",
    )

    (result_dir / "subastas_extraidas.json").write_text(
        json.dumps(parsed_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    manifest = {
        "provider": "gemini",
        "model": model,
        "date": date_str,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "output_file": str(
            (result_dir / "subastas_extraidas.json").relative_to(BASE_DIR)
        ),
        "raw_response_file": str(
            (result_dir / "ai_response_raw.json").relative_to(BASE_DIR)
        ),
        "text_response_file": str(
            (result_dir / "ai_response_text.txt").relative_to(BASE_DIR)
        ),
        "records_count": len(parsed_json) if isinstance(parsed_json, list) else None,
    }

    (result_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    args = parse_args()

    documents = load_daily_jsons(args.date)

    if args.limit_files is not None:
        documents = documents[: args.limit_files]

    prompt_template = load_prompt_template(args.prompt_file)
    prompt = build_prompt(documents, prompt_template)

    request_dir, result_dir = ensure_dirs(args.date)

    save_request_files(
        date_str=args.date,
        model=args.model,
        prompt_file=args.prompt_file,
        documents=documents,
        prompt=prompt,
        request_dir=request_dir,
    )

    print(f"[OK] Solicitud Gemini generada en: {request_dir}")
    print(f"[INFO] Archivos JSON enviados: {len(documents)}")

    if args.dry_run:
        print("[DRY-RUN] No se llamó a Gemini.")
        return

    response_text, parsed_json = run_gemini_analysis(
        model=args.model,
        prompt=prompt,
    )

    save_result_files(
        date_str=args.date,
        model=args.model,
        result_dir=result_dir,
        response_text=response_text,
        parsed_json=parsed_json,
    )

    print(f"[OK] Resultado Gemini guardado en: {result_dir}")
    print(f"[OK] JSON final: {result_dir / 'subastas_extraidas.json'}")


if __name__ == "__main__":
    main()