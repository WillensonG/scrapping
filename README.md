# Auction Pipeline Reestructurado

Proyecto organizado por capas para descargar periódicos, extraer texto, normalizar JSON y separar el paquete diario completo que luego puede usar otro script para hacer la solicitud a IA.

## Estructura

```txt
acquisition/    -> descarga PDFs
preparation/    -> extrae texto, normaliza y separa JSON diarios completos
ai_analysis/    -> reservado para scripts futuros de solicitud/análisis IA
export/         -> exportación a Excel u otros formatos
data/           -> outputs generados por el pipeline
```

## Carpetas de salida

```txt
data/raw/pdf/YYYY-MM-DD/                 # PDFs descargados
data/extracted/text/YYYY-MM-DD/          # texto extraído de PDFs
data/normalized/YYYY-MM-DD/              # JSON normalizados por periódico
data/master/master_normalizados.json     # índice histórico opcional
data/packages/daily_normalized/YYYY-MM-DD/ # copia íntegra de JSON normalizados del día
data/packages/ai_results/YYYY-MM-DD/     # resultados posteriores de IA, si los generas
data/exports/excel/YYYY-MM-DD/           # Excel final
```

## Punto importante

La carpeta `data/packages/daily_normalized/YYYY-MM-DD/` **no contiene prompts, instrucciones ni candidatos filtrados**. Solo contiene una copia íntegra de los JSON normalizados correspondientes a esa fecha.

El proceso de normalización ocurre únicamente en:

```bash
python preparation/normalizar.py
```

La separación diaria ocurre únicamente en:

```bash
python preparation/separar_normalizados_diarios.py --date 2026-05-11
```

Ese script:

- busca JSON normalizados de la fecha indicada;
- valida la fecha usando la clave interna `date`;
- copia el JSON completo sin modificarlo;
- genera un `manifest.json` de control.

## Ejecutar pipeline

```bash
python main.py
```

El `main.py` llega hasta la separación diaria de JSON normalizados completos. No ejecuta preparación de candidatos ni construcción de prompts para IA.


## Flujo IA + Excel

El resultado diario de la IA se guarda en:

```txt
data/packages/ai_results/YYYY-MM-DD/subastas_extraidas.json
```

Luego se consolida en el histórico global:

```txt
data/master/subastas_global.json
```

Y desde esos JSON se generan dos Excel:

```txt
data/exports/excel/daily/YYYY-MM-DD/subastas_YYYY-MM-DD.xlsx
data/exports/excel/global/subastas_global.xlsx
```

Comandos útiles:

```bash
python main.py --stage ai-gemini --date 2026-05-11
python main.py --stage consolidate --date 2026-05-11
python main.py --stage excel-daily --date 2026-05-11
python main.py --stage excel-global --date 2026-05-11
python main.py --stage export --date 2026-05-11
```

Flujo completo:

```bash
python main.py --stage all --date 2026-05-11
```

Nota: el Excel global no es la fuente principal de datos. La fuente histórica es `data/master/subastas_global.json`, y el Excel global se puede regenerar siempre desde ese JSON.

## Flujo IA recomendado: candidatos locales + Gemini

Para evitar saturar a la IA con periódicos completos, el flujo recomendado ahora usa dos etapas:

```bash
python main.py --stage local-candidates --date 2026-05-11
python main.py --stage ai-gemini-candidates --date 2026-05-11
```

`local-candidates` lee `data/packages/daily_normalized/YYYY-MM-DD/`, detecta páginas candidatas por palabras clave y genera:

```txt
data/packages/local_candidates/YYYY-MM-DD/
├── candidates.json
├── groups.json
├── groups_summary.json
└── manifest.json
```

`ai-gemini-candidates` envía esos grupos pequeños a Gemini y genera:

```txt
data/packages/ai_results/YYYY-MM-DD/
├── partials/
├── raw_candidate_responses/
├── subastas_extraidas.json
└── manifest.json
```

El stage `ai-gemini` ahora ejecuta automáticamente:

```txt
local-candidates → ai-gemini-candidates
```

El flujo completo `all` usa esta estrategia recomendada.

El flujo anterior de Gemini con todos los documentos completos sigue disponible como comparación:

```bash
python main.py --stage ai-gemini-full --date 2026-05-11
```
