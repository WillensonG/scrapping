"""
descargar_nuevo_diario.py
=========================
Descarga automaticamente la edicion del dia de hoy del periodico
El Nuevo Diario desde Issuu.

Metodo descubierto analizando el HTML real de Issuu:
  - La pagina SSR de Issuu embebe el JSON con revisionId y publicationId
  - Las imagenes estan en: image.isu.pub/{revisionId}-{publicationId}/jpg/page_N.jpg
  - Se puede acceder SIN autenticacion ni Selenium

Flujo:
  1. Construye la URL del documento de hoy
  2. Descarga el HTML de la pagina de Issuu (SSR, no necesita JS)
  3. Extrae revisionId, publicationId y pageCount del JSON embebido
  4. Descarga cada pagina como imagen del CDN
  5. Ensambla el PDF y lo guarda en la carpeta destino

Requisitos:
  pip install requests pillow
"""

import os
import re
import sys
import time
import logging
import requests

from io import BytesIO
from datetime import datetime, timedelta
from PIL import Image

# ──────────────────────────────────────────────
# Configuracion
# ──────────────────────────────────────────────
ISSUU_USERNAME = "elnuevodiario"
OUTPUT_DIR     = r"C:\Users\wille\Desktop\scrapping\scrapping\resultados"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-DO,es;q=0.9,en;q=0.8",
    "Referer": "https://issuu.com/",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("nuevo_diario")


# ══════════════════════════════════════════════
# PASO 1 — Obtener metadata del documento de hoy
# ══════════════════════════════════════════════

def get_document_metadata() -> dict:
    """
    Busca la edicion mas reciente (hoy o hasta 7 dias atras).
    Descarga el HTML de la pagina SSR de Issuu y extrae:
      - revisionId     : "260504022234"
      - publicationId  : "cdd1376716c9e9511d1b43eba39f214c"
      - pageCount      : 16
      - docname        : "el_nuevo_diario_04-05-2026"
      - fecha          : datetime

    URL imagen: image.isu.pub/{revisionId}-{publicationId}/jpg/page_N.jpg
    """
    hoy = datetime.now()
    log.info("Buscando edicion de El Nuevo Diario...")
    log.info("Fecha actual: %s", hoy.strftime("%d/%m/%Y"))

    for dias_atras in range(0, 8):
        fecha   = hoy - timedelta(days=dias_atras)
        docname = f"el_nuevo_diario_{fecha.strftime('%d-%m-%Y')}"
        url     = f"https://issuu.com/{ISSUU_USERNAME}/docs/{docname}"

        log.info("Probando: %s", url)

        try:
            res = requests.get(url, headers=HEADERS, timeout=20)

            # 404 = no existe esa edicion
            if res.status_code == 404:
                log.info("  -> No existe para %s", fecha.strftime("%d/%m/%Y"))
                time.sleep(0.3)
                continue

            if res.status_code != 200:
                log.warning("  -> HTTP %d", res.status_code)
                time.sleep(0.5)
                continue

            # Extraer datos del JSON embebido en el HTML (Next.js SSR)
            html = res.text
            meta = _extract_metadata_from_html(html, docname, fecha)

            if meta:
                return meta

            log.warning("  -> Pagina existe pero no se pudieron extraer metadatos")

        except requests.RequestException as exc:
            log.warning("  -> Error de red: %s", exc)

        time.sleep(0.5)

    raise RuntimeError(
        "No se encontro ninguna edicion en los ultimos 7 dias.\n"
        f"Verifica manualmente: https://issuu.com/{ISSUU_USERNAME}"
    )


def _extract_metadata_from_html(html: str, docname: str, fecha: datetime) -> dict | None:
    """
    Extrae revisionId, publicationId y pageCount del HTML SSR de Issuu.

    El HTML contiene un script con:
      "revisionId":"260504022234"
      "publicationId":"cdd1376716c9e9511d1b43eba39f214c"
      "pageCount":16

    Y tambien en la meta OG:
      image.isu.pub/260504022234-cdd1376716c9e9511d1b43eba39f214c/jpg/page_1_social_preview.jpg
    """

    # Metodo 1: extraer del JSON embebido directamente
    rev_match  = re.search(r'"revisionId"\s*:\s*"([^"]+)"', html)
    pub_match  = re.search(r'"publicationId"\s*:\s*"([^"]+)"', html)
    page_match = re.search(r'"pageCount"\s*:\s*(\d+)', html)

    if rev_match and pub_match and page_match:
        meta = {
            "revisionId":    rev_match.group(1),
            "publicationId": pub_match.group(1),
            "pageCount":     int(page_match.group(1)),
            "docname":       docname,
            "fecha":         fecha,
        }
        log.info("  ✓ Encontrado:")
        log.info("    docname      : %s", meta["docname"])
        log.info("    revisionId   : %s", meta["revisionId"])
        log.info("    publicationId: %s", meta["publicationId"])
        log.info("    pageCount    : %d", meta["pageCount"])
        return meta

    # Metodo 2: extraer del og:image que usa el mismo patron
    # https://image.isu.pub/260504022234-cdd1376716c9e9511d1b43eba39f214c/jpg/page_1_social_preview.jpg
    og_match = re.search(
        r'image\.isu\.pub/([0-9]+)-([a-f0-9]+)/jpg/page_1',
        html
    )
    if og_match:
        revision_id    = og_match.group(1)
        publication_id = og_match.group(2)

        # Intentar obtener pageCount
        page_count = 0
        if page_match:
            page_count = int(page_match.group(1))

        # Si no tenemos pageCount, detectarlo probando imagenes
        if page_count == 0:
            log.info("  pageCount no encontrado, detectando...")
            page_count = _detect_page_count(revision_id, publication_id)

        meta = {
            "revisionId":    revision_id,
            "publicationId": publication_id,
            "pageCount":     page_count,
            "docname":       docname,
            "fecha":         fecha,
        }
        log.info("  ✓ Encontrado via og:image:")
        log.info("    revisionId   : %s", meta["revisionId"])
        log.info("    publicationId: %s", meta["publicationId"])
        log.info("    pageCount    : %d", meta["pageCount"])
        return meta

    return None


def _detect_page_count(revision_id: str, publication_id: str, max_pages: int = 120) -> int:
    """
    Detecta cuantas paginas tiene el documento haciendo HEAD requests.
    """
    session = requests.Session()
    session.headers.update(HEADERS)
    count = 0

    for n in range(1, max_pages + 1):
        url = f"https://image.isu.pub/{revision_id}-{publication_id}/jpg/page_{n}.jpg"
        try:
            r = session.head(url, timeout=8, allow_redirects=True)
            if r.status_code == 200:
                count = n
            else:
                break
        except Exception:
            break
        time.sleep(0.1)

    return count


# ══════════════════════════════════════════════
# PASO 2 — Construir URLs de imagen
# ══════════════════════════════════════════════

def build_image_urls(meta: dict) -> list[str]:
    """
    Construye la lista de URLs de imagen usando el patron real del CDN de Issuu:
    https://image.isu.pub/{revisionId}-{publicationId}/jpg/page_N.jpg
    """
    revision_id    = meta["revisionId"]
    publication_id = meta["publicationId"]
    page_count     = meta["pageCount"]

    base = f"https://image.isu.pub/{revision_id}-{publication_id}/jpg/page_{{n}}.jpg"

    urls = [base.format(n=n) for n in range(1, page_count + 1)]
    log.info("URLs construidas: %d paginas", len(urls))
    log.info("Ejemplo URL p1: %s", urls[0] if urls else "N/A")
    return urls


# ══════════════════════════════════════════════
# PASO 3 — Descargar imagenes
# ══════════════════════════════════════════════

def download_images(urls: list[str]) -> list:
    """
    Descarga todas las imagenes del CDN y retorna lista de PIL.Image.
    """
    images  = []
    session = requests.Session()
    session.headers.update(HEADERS)
    total   = len(urls)

    log.info("Iniciando descarga de %d paginas...", total)

    for i, url in enumerate(urls, 1):
        print(f"\r  [{i:3d}/{total}] Descargando...", end="", flush=True)
        try:
            r = session.get(url, timeout=30)
            r.raise_for_status()
            img = Image.open(BytesIO(r.content)).convert("RGB")
            images.append(img)
        except Exception as exc:
            log.warning("\n  Error pagina %d: %s", i, exc)
        time.sleep(0.15)

    print()  # nueva linea al terminar
    log.info("Paginas descargadas: %d/%d", len(images), total)
    return images


# ══════════════════════════════════════════════
# PASO 4 — Guardar PDF
# ══════════════════════════════════════════════

def save_pdf(images: list, meta: dict):
    if not images:
        raise RuntimeError("No hay imagenes para guardar el PDF.")

    fecha    = meta["fecha"]
    filename = f"el_nuevo_diario_{fecha.strftime('%Y-%m-%d')}.pdf"
    filepath = os.path.join(OUTPUT_DIR, filename)

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    log.info("Ensamblando PDF (%d paginas)...", len(images))
    images[0].save(
        filepath,
        format="PDF",
        save_all=True,
        append_images=images[1:],
        resolution=150,
    )

    size_mb = os.path.getsize(filepath) / 1_048_576

    log.info("=" * 55)
    log.info("  DESCARGA COMPLETADA")
    log.info("  Edicion  : %s", fecha.strftime("%d/%m/%Y"))
    log.info("  Paginas  : %d", len(images))
    log.info("  Tamano   : %.1f MB", size_mb)
    log.info("  Archivo  : %s", filepath)
    log.info("=" * 55)


# ══════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════

def main():
    log.info("=" * 55)
    log.info("  El Nuevo Diario — descarga automatica")
    log.info("  Fecha actual : %s", datetime.now().strftime("%d/%m/%Y %H:%M"))
    log.info("  Destino      : %s", OUTPUT_DIR)
    log.info("=" * 55)

    # 1. Obtener metadata del documento de hoy
    meta = get_document_metadata()

    # 2. Construir URLs de imagen
    urls = build_image_urls(meta)

    if not urls:
        log.error("No se generaron URLs de imagen.")
        sys.exit(1)

    # 3. Descargar imagenes
    images = download_images(urls)

    if not images:
        log.error("No se descargo ninguna imagen.")
        sys.exit(1)

    # 4. Guardar PDF
    save_pdf(images, meta)


if __name__ == "__main__":
    main()