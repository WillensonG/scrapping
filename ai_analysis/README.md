# Capa IA

Esta capa toma los JSON completos de `data/packages/daily_normalized/YYYY-MM-DD/`, construye la solicitud a OpenAI y guarda la respuesta para su posterior exportación a Excel.

## Uso

```bash
pip install -r requirements.txt
```

Windows PowerShell:

```powershell
$env:OPENAI_API_KEY="tu_api_key"
python ai_analysis/solicitar_analisis_openai.py --date 2026-05-11
```

Solo preparar la solicitud, sin llamar a OpenAI:

```bash
python ai_analysis/solicitar_analisis_openai.py --date 2026-05-11 --dry-run
```

## Salidas

```txt
data/packages/ai_requests/YYYY-MM-DD/request.json
data/packages/ai_requests/YYYY-MM-DD/prompt_final.txt
data/packages/ai_results/YYYY-MM-DD/ai_response_raw.json
data/packages/ai_results/YYYY-MM-DD/subastas_extraidas.json
```

`daily_normalized` no se modifica. Esa carpeta sigue siendo únicamente el paquete diario de JSON normalizados completos.
