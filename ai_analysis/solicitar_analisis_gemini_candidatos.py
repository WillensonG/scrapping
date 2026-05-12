# ai_analysis/solicitar_analisis_gemini_candidatos.py

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
load_dotenv()


BASE_DIR = Path(__file__).resolve().parents[1]
LOCAL_CANDIDATES_DIR = BASE_DIR / "data" / "packages" / "local_candidates"
AI_REQUESTS_DIR = BASE_DIR / "data" / "packages" / "ai_requests"
AI_RESULTS_DIR = BASE_DIR / "data" / "packages" / "ai_results"
DEFAULT_PROMPT_FILE = BASE_DIR / "ai_analysis" / "prompts" / "subastas_inmuebles_prompt.txt"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Solicita a Gemini análisis de subastas usando solo grupos candidatos locales."
    )
    parser.add_argument("--date", required=True, help="Fecha YYYY-MM-DD.")
    parser.add_argument("--model", default="gemini-2.5-flash-lite", help="Modelo Gemini.")
    parser.add_argument(
        "--prompt-file",
        default=str(DEFAULT_PROMPT_FILE),
        help="Prompt .txt con marcador {{TEXTO_NORMALIZADO}}.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Genera requests sin llamar a Gemini.")
    parser.add_argument(
        "--limit-groups",
        type=int,
        default=None,
        help="Limita la cantidad de grupos enviados, útil para pruebas.",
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
        raise ValueError("El prompt debe contener {{TEXTO_NORMALIZADO}}.")
    return prompt


def load_groups(date_str: str) -> list[dict[str, Any]]:
    groups_path = LOCAL_CANDIDATES_DIR / date_str / "groups.json"
    if not groups_path.exists():
        raise FileNotFoundError(
            f"No existe {groups_path}. Ejecuta primero: python main.py --stage local-candidates --date {date_str}"
        )
    groups = json.loads(groups_path.read_text(encoding="utf-8"))
    if not isinstance(groups, list):
        raise ValueError(f"groups.json debe contener una lista: {groups_path}")
    return groups


def build_group_prompt(group: dict[str, Any], prompt_template: str) -> str:
    payload = {
        "modo_analisis": "fragmentos_candidatos_por_paginas",
        "instrucciones_adicionales": [
            "El texto fue prefiltrado localmente por palabras clave.",
            "Puede contener falsos positivos; aplica estrictamente las reglas de inclusión/exclusión.",
            "Conserva fuente, fecha, página y fragmento original.",
            "Si hay varios inmuebles reales en el grupo, devuelve una fila por inmueble.",
            "Si no hay avisos válidos de subasta inmobiliaria, devuelve [].",
        ],
        "grupo_candidato": group,
    }
    normalized_text = json.dumps(payload, ensure_ascii=False, indent=2)
    return prompt_template.replace("{{TEXTO_NORMALIZADO}}", normalized_text)


def ensure_dirs(date_str: str) -> tuple[Path, Path, Path, Path]:
    request_dir = AI_REQUESTS_DIR / date_str / "candidate_groups"
    result_dir = AI_RESULTS_DIR / date_str
    partials_dir = result_dir / "partials"
    raw_dir = result_dir / "raw_candidate_responses"
    request_dir.mkdir(parents=True, exist_ok=True)
    partials_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    return request_dir, result_dir, partials_dir, raw_dir


def get_client():
    from google import genai
    from google.genai import types

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise EnvironmentError("Falta GEMINI_API_KEY o GOOGLE_API_KEY en variables de entorno.")
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=120000))


def extract_json_from_response(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        raise ValueError("Gemini devolvió una respuesta vacía.")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("La respuesta de Gemini no contiene un array JSON válido.")
        return json.loads(text[start : end + 1])


def call_gemini(client: Any, model: str, prompt: str) -> tuple[str, Any]:
    from google.genai import types

    print(f"[INFO] Enviando grupo a Gemini | chars={len(prompt):,}")
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    text = response.text or ""
    return text, extract_json_from_response(text)


def stable_key(record: dict[str, Any]) -> str:
    fuente = record.get("fuente") or {}
    subasta = record.get("subasta") or {}
    inmueble = record.get("inmueble") or {}
    ids = record.get("identificadores_registrales") or {}

    matricula = inmueble.get("matricula") or "|".join(ids.get("matriculas") or [])
    designacion = inmueble.get("designacion_catastral") or "|".join(ids.get("designaciones_catastrales") or [])
    certificado = inmueble.get("certificado_titulo") or "|".join(ids.get("certificados_titulo") or [])

    base = "|".join(
        str(x or "").strip().lower()
        for x in [
            fuente.get("periodico"),
            fuente.get("fecha_periodico"),
            fuente.get("pagina"),
            subasta.get("fecha"),
            subasta.get("monto_primera_puja"),
            matricula,
            designacion,
            certificado,
            inmueble.get("descripcion_original"),
        ]
    )
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def merge_records(partials: list[Any]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for partial in partials:
        if not isinstance(partial, list):
            continue
        for item in partial:
            if not isinstance(item, dict):
                continue
            key = stable_key(item)
            merged[key] = item
    return list(merged.values())


def save_empty_result(date_str: str, model: str, result_dir: Path) -> None:
    (result_dir / "subastas_extraidas.json").write_text("[]\n", encoding="utf-8")
    manifest = {
        "provider": "gemini",
        "mode": "candidate_groups",
        "model": model,
        "date": date_str,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "groups_count": 0,
        "records_count": 0,
        "note": "No había grupos candidatos; no se llamó a Gemini.",
    }
    (result_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    args = parse_args()
    prompt_template = load_prompt_template(args.prompt_file)
    groups = load_groups(args.date)
    if args.limit_groups is not None:
        groups = groups[: args.limit_groups]

    request_dir, result_dir, partials_dir, raw_dir = ensure_dirs(args.date)

    if not groups:
        save_empty_result(args.date, args.model, result_dir)
        print("[OK] No hay grupos candidatos. Se guardó subastas_extraidas.json vacío.")
        return

    client = None if args.dry_run else get_client()
    partial_results: list[Any] = []
    raw_manifest: list[dict[str, Any]] = []

    for index, group in enumerate(groups, start=1):
        group_id = group.get("group_id") or f"grupo_{index:03d}"
        prompt = build_group_prompt(group, prompt_template)

        request_payload = {
            "provider": "gemini",
            "mode": "candidate_groups",
            "model": args.model,
            "date": args.date,
            "prompt_file": args.prompt_file,
            "group_id": group_id,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "pages": group.get("pages"),
            "matched_pages": group.get("matched_pages"),
            "source": group.get("source"),
            "original_file": group.get("original_file"),
            "prompt": prompt,
        }
        request_path = request_dir / f"{index:03d}_{group_id}_request.json"
        request_path.write_text(json.dumps(request_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (request_dir / f"{index:03d}_{group_id}_prompt.txt").write_text(prompt, encoding="utf-8")

        print(f"[INFO] Grupo {index}/{len(groups)}: {group_id} | {group.get('source')} | páginas {group.get('pages')}")

        if args.dry_run:
            raw_manifest.append({"group_id": group_id, "status": "dry-run", "request_file": str(request_path.relative_to(BASE_DIR))})
            continue

        assert client is not None
        try:
            response_text, parsed = call_gemini(client, args.model, prompt)
            partial_results.append(parsed)

            raw_path = raw_dir / f"{index:03d}_{group_id}_raw.json"
            partial_path = partials_dir / f"{index:03d}_{group_id}.json"
            raw_path.write_text(
                json.dumps(
                    {
                        "provider": "gemini",
                        "model": args.model,
                        "date": args.date,
                        "group_id": group_id,
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                        "response_text": response_text,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            partial_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
            raw_manifest.append(
                {
                    "group_id": group_id,
                    "status": "ok",
                    "records_count": len(parsed) if isinstance(parsed, list) else None,
                    "request_file": str(request_path.relative_to(BASE_DIR)),
                    "raw_file": str(raw_path.relative_to(BASE_DIR)),
                    "partial_file": str(partial_path.relative_to(BASE_DIR)),
                }
            )
        except Exception as exc:  # noqa: BLE001 - se registra y continúa con otros grupos
            error_path = raw_dir / f"{index:03d}_{group_id}_error.json"
            error_path.write_text(
                json.dumps(
                    {
                        "group_id": group_id,
                        "error": str(exc),
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            raw_manifest.append(
                {
                    "group_id": group_id,
                    "status": "error",
                    "error": str(exc),
                    "request_file": str(request_path.relative_to(BASE_DIR)),
                    "error_file": str(error_path.relative_to(BASE_DIR)),
                }
            )
            print(f"[ERROR] Falló el grupo {group_id}: {exc}")

    if args.dry_run:
        manifest = {
            "provider": "gemini",
            "mode": "candidate_groups",
            "model": args.model,
            "date": args.date,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "dry_run": True,
            "groups_count": len(groups),
            "groups": raw_manifest,
        }
        (result_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[DRY-RUN] Solicitudes de grupos generadas en: {request_dir}")
        return

    merged = merge_records(partial_results)
    (result_dir / "subastas_extraidas.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    manifest = {
        "provider": "gemini",
        "mode": "candidate_groups",
        "model": args.model,
        "date": args.date,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "groups_count": len(groups),
        "records_count": len(merged),
        "groups": raw_manifest,
        "output_file": str((result_dir / "subastas_extraidas.json").relative_to(BASE_DIR)),
    }
    (result_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("[OK] Análisis Gemini por candidatos finalizado.")
    print(f"[INFO] Grupos analizados: {len(groups)}")
    print(f"[INFO] Registros finales: {len(merged)}")
    print(f"[OK] JSON final: {result_dir / 'subastas_extraidas.json'}")


if __name__ == "__main__":
    main()
