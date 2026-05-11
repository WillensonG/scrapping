# -*- coding: utf-8 -*-
"""
Envía los JSON normalizados diarios a OpenAI para extraer subastas inmobiliarias.

Entrada principal:
    data/packages/daily_normalized/YYYY-MM-DD/*.normalized.json

Salidas principales:
    data/packages/ai_requests/YYYY-MM-DD/request.json
    data/packages/ai_requests/YYYY-MM-DD/prompt_final.txt
    data/packages/ai_results/YYYY-MM-DD/ai_response_raw.json
    data/packages/ai_results/YYYY-MM-DD/subastas_extraidas.json
    data/packages/ai_results/YYYY-MM-DD/manifest.json

Uso básico:
    set OPENAI_API_KEY=tu_api_key
    python ai_analysis/solicitar_analisis_openai.py --date 2026-05-11

Modo sin llamar a OpenAI, solo construye la solicitud:
    python ai_analysis/solicitar_analisis_openai.py --date 2026-05-11 --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

try:
    from openai import OpenAI
except ImportError:  # pragma: no cover
    OpenAI = None  # type: ignore[assignment]


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_ROOT = BASE_DIR / "data" / "packages" / "daily_normalized"
DEFAULT_REQUEST_ROOT = BASE_DIR / "data" / "packages" / "ai_requests"
DEFAULT_RESULT_ROOT = BASE_DIR / "data" / "packages" / "ai_results"
DEFAULT_PROMPT_FILE = BASE_DIR / "ai_analysis" / "prompts" / "subastas_inmuebles_prompt.txt"


# JSON Schema ligero para validar localmente la forma general.
# La fidelidad de campos detallados la controla principalmente el prompt.
RESULT_SCHEMA_HINT = {
    "type": "array",
    "description": "Lista de subastas judiciales inmobiliarias extraídas. Si no hay avisos, debe ser [].",
}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today_iso() -> str:
    return date.today().isoformat()


def output_key_for_dates(dates: list[str]) -> str:
    unique = sorted(set(dates))
    return unique[0] if len(unique) == 1 else f"{unique[0]}__{unique[-1]}"


def collect_daily_jsons(dates: list[str], input_root: Path) -> list[dict[str, Any]]:
    """Carga los JSON completos del paquete diario normalizado."""
    documents: list[dict[str, Any]] = []

    for target_date in dates:
        date_dir = input_root / target_date
        if not date_dir.exists():
            raise FileNotFoundError(
                f"No existe el paquete diario para la fecha {target_date}: {date_dir}"
            )

        files = sorted(
            p for p in date_dir.glob("*.json")
            if p.name.lower() != "manifest.json"
        )

        if not files:
            raise FileNotFoundError(
                f"No encontré JSON normalizados en: {date_dir}"
            )

        for path in files:
            data = read_json(path)
            documents.append({
                "date": target_date,
                "filename": path.name,
                "relative_path": str(path.relative_to(BASE_DIR)),
                "content": data,
            })

    return documents


def build_input_payload(dates: list[str], documents: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "tipo_entrada": "json_normalizado_periodicos",
        "fechas_solicitadas": dates,
        "cantidad_archivos": len(documents),
        "archivos": documents,
    }


def build_prompt(prompt_template: str, payload: dict[str, Any]) -> str:
    payload_text = json.dumps(payload, ensure_ascii=False, indent=2)

    if "{{TEXTO_NORMALIZADO}}" not in prompt_template:
        # Permite usar prompts futuros sin placeholder explícito.
        return prompt_template.rstrip() + "\n\nTEXTO/JSON NORMALIZADO A ANALIZAR:\n" + payload_text

    return prompt_template.replace("{{TEXTO_NORMALIZADO}}", payload_text)


def extract_output_text(response: Any) -> str:
    """Extrae texto del objeto Response del SDK moderno."""
    output_text = getattr(response, "output_text", None)
    if output_text:
        return output_text

    # Fallback defensivo por si cambia la estructura del SDK.
    try:
        data = response.model_dump()
    except Exception:
        data = response

    texts: list[str] = []
    for item in data.get("output", []) if isinstance(data, dict) else []:
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"} and content.get("text"):
                texts.append(content["text"])
    return "\n".join(texts).strip()


def response_to_jsonable(response: Any, output_text: str) -> dict[str, Any]:
    try:
        dumped = response.model_dump()
    except Exception:
        dumped = {"repr": repr(response)}

    return {
        "captured_at": now_iso(),
        "output_text": output_text,
        "response": dumped,
    }


def parse_json_array_from_model(text: str) -> list[dict[str, Any]]:
    """Convierte la respuesta del modelo en una lista JSON.

    El prompt exige un array. Aun así, se soporta también {"subastas": [...]} por si
    el modelo o una configuración futura devuelve un wrapper.
    """
    cleaned = text.strip()

    # Quitar fences accidentales si el modelo los incluye.
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Recuperación conservadora: buscar el primer array JSON dentro del texto.
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start == -1 or end == -1 or end <= start:
            raise
        parsed = json.loads(cleaned[start:end + 1])

    if isinstance(parsed, list):
        return parsed

    if isinstance(parsed, dict):
        value = parsed.get("subastas") or parsed.get("items") or parsed.get("resultados")
        if isinstance(value, list):
            return value

    raise ValueError("La respuesta de la IA no es un array JSON ni contiene una lista reconocible.")


def call_openai(
    prompt: str,
    model: str,
    max_output_tokens: int,
    temperature: float | None,
) -> Any:
    if OpenAI is None:
        raise RuntimeError(
            "No está instalado el paquete 'openai'. Instálalo con: pip install openai"
        )

    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError(
            "Falta OPENAI_API_KEY en el entorno. Ejemplo Windows PowerShell: "
            "$env:OPENAI_API_KEY='tu_api_key'"
        )

    client = OpenAI()

    params: dict[str, Any] = {
        "model": model,
        "input": [
            {
                "role": "user",
                "content": prompt,
            }
        ],
        "max_output_tokens": max_output_tokens,
    }

    if temperature is not None:
        params["temperature"] = temperature

    return client.responses.create(**params)


def run(args: argparse.Namespace) -> int:
    dates = args.date or [today_iso()]
    out_key = output_key_for_dates(dates)

    input_root = Path(args.input_root).resolve()
    request_root = Path(args.request_root).resolve()
    result_root = Path(args.result_root).resolve()
    prompt_file = Path(args.prompt_file).resolve()

    prompt_template = read_text(prompt_file)
    documents = collect_daily_jsons(dates, input_root)
    payload = build_input_payload(dates, documents)
    prompt = build_prompt(prompt_template, payload)

    request_dir = request_root / out_key
    result_dir = result_root / out_key

    request_manifest = {
        "stage": "ai_request",
        "created_at": now_iso(),
        "dates": dates,
        "model": args.model,
        "input_root": str(input_root),
        "prompt_file": str(prompt_file),
        "json_mode": "json_completo_sin_transformar_a_txt",
        "schema_hint": RESULT_SCHEMA_HINT,
        "files": [
            {
                "date": doc["date"],
                "filename": doc["filename"],
                "relative_path": doc["relative_path"],
            }
            for doc in documents
        ],
    }

    write_json(request_dir / "request.json", {
        "manifest": request_manifest,
        "payload": payload,
    })
    write_text(request_dir / "prompt_final.txt", prompt)
    write_json(request_dir / "manifest.json", request_manifest)

    print(f"[OK] Solicitud preparada: {request_dir}")
    print(f"[OK] Archivos JSON incluidos: {len(documents)}")

    if args.dry_run:
        print("[DRY-RUN] No se llamó a OpenAI. Se generó request.json y prompt_final.txt.")
        return 0

    response = call_openai(
        prompt=prompt,
        model=args.model,
        max_output_tokens=args.max_output_tokens,
        temperature=args.temperature,
    )

    output_text = extract_output_text(response)
    write_json(result_dir / "ai_response_raw.json", response_to_jsonable(response, output_text))
    write_text(result_dir / "ai_response_text.txt", output_text)

    try:
        subastas = parse_json_array_from_model(output_text)
        write_json(result_dir / "subastas_extraidas.json", subastas)
        errors: list[dict[str, Any]] = []
        status = "ok"
    except Exception as exc:
        subastas = []
        errors = [{"error": str(exc), "output_preview": output_text[:2000]}]
        write_json(result_dir / "subastas_extraidas.json", [])
        write_json(result_dir / "errores_validacion.json", errors)
        status = "json_parse_error"

    result_manifest = {
        "stage": "ai_results",
        "created_at": now_iso(),
        "status": status,
        "dates": dates,
        "model": args.model,
        "request_dir": str(request_dir.relative_to(BASE_DIR)) if request_dir.is_relative_to(BASE_DIR) else str(request_dir),
        "result_dir": str(result_dir.relative_to(BASE_DIR)) if result_dir.is_relative_to(BASE_DIR) else str(result_dir),
        "records_extracted": len(subastas),
        "errors": errors,
    }
    write_json(result_dir / "manifest.json", result_manifest)

    if status == "ok":
        print(f"[OK] Resultado guardado: {result_dir / 'subastas_extraidas.json'}")
        print(f"[OK] Registros extraídos: {len(subastas)}")
        return 0

    print(f"[ERROR] La IA respondió, pero no se pudo parsear como JSON válido. Revisa: {result_dir}")
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Solicita a OpenAI la extracción de subastas inmobiliarias desde JSON normalizados diarios."
    )
    parser.add_argument(
        "--date",
        action="append",
        help="Fecha a analizar en formato YYYY-MM-DD. Puede repetirse varias veces. Default: hoy.",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        help="Modelo OpenAI a usar. También puede definirse con OPENAI_MODEL. Default: gpt-4o-mini.",
    )
    parser.add_argument(
        "--input-root",
        default=str(DEFAULT_INPUT_ROOT),
        help="Raíz de paquetes diarios normalizados.",
    )
    parser.add_argument(
        "--request-root",
        default=str(DEFAULT_REQUEST_ROOT),
        help="Raíz donde se guardarán las solicitudes IA.",
    )
    parser.add_argument(
        "--result-root",
        default=str(DEFAULT_RESULT_ROOT),
        help="Raíz donde se guardarán los resultados IA.",
    )
    parser.add_argument(
        "--prompt-file",
        default=str(DEFAULT_PROMPT_FILE),
        help="Archivo de prompt con placeholder {{TEXTO_NORMALIZADO}}.",
    )
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=12000,
        help="Máximo de tokens de salida para la respuesta.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.0,
        help="Temperatura del modelo. 0.0 favorece extracción consistente.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo prepara request.json/prompt_final.txt; no llama a OpenAI.",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        raise SystemExit(run(args))
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
