# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse, parse_qs

import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


HOME = "https://epaper.diariolibre.com/epaper/"
TIMEOUT = 30

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("diariolibre_epaper")


def clean_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    name = re.sub(r"\s+", " ", name)
    return name


def parse_params(url: str):
    qs = parse_qs(urlparse(url).query)
    return (
        qs.get("publication", [""])[0],
        qs.get("date", [""])[0],
        qs.get("tpuid", [""])[0],
    )


def create_driver(download_dir: str, headless: bool = True):
    Path(download_dir).mkdir(parents=True, exist_ok=True)

    opts = Options()

    if headless:
        opts.add_argument("--headless=new")

    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1400,1000")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--lang=es-419")

    prefs = {
        "download.default_directory": str(Path(download_dir).resolve()),
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "plugins.always_open_pdf_externally": True,
    }

    opts.add_experimental_option("prefs", prefs)

    return webdriver.Chrome(options=opts)


def session_from_driver(driver) -> requests.Session:
    s = requests.Session()

    try:
        ua = driver.execute_script("return navigator.userAgent;")
    except Exception:
        ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/142.0.0.0 Safari/537.36"
        )

    s.headers.update({
        "User-Agent": ua,
        "Accept": "application/pdf,*/*;q=0.8",
        "Accept-Language": "es-419,es;q=0.9,en;q=0.8",
        "Referer": driver.current_url,
    })

    for c in driver.get_cookies():
        try:
            s.cookies.set(
                c["name"],
                c["value"],
                domain=c.get("domain"),
                path=c.get("path", "/"),
            )
        except Exception:
            pass

    return s


def download_file(sess: requests.Session, url: str, out_path: str, attempts: int = 5) -> str:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    tmp_path = out_path + ".part"

    for attempt in range(1, attempts + 1):
        try:
            if attempt > 1:
                wait = min(30, 2 ** attempt)
                log.warning("Reintentando descarga %s/%s en %ss...", attempt, attempts, wait)
                time.sleep(wait)

            with sess.get(url, stream=True, timeout=120, allow_redirects=True) as r:
                if r.status_code in (429, 500, 502, 503, 504):
                    log.warning("Servidor respondió %s %s", r.status_code, r.reason)
                    continue

                r.raise_for_status()

                total = 0
                with open(tmp_path, "wb") as f:
                    for chunk in r.iter_content(256 * 1024):
                        if chunk:
                            f.write(chunk)
                            total += len(chunk)

                if total < 10_000:
                    raise RuntimeError(f"Archivo demasiado pequeño: {total} bytes")

                os.replace(tmp_path, out_path)
                return out_path

        except Exception as e:
            log.warning("Error descargando en intento %s/%s: %s", attempt, attempts, e)

    raise RuntimeError(f"No se pudo descargar: {url}")


def find_editions(driver, wait):
    driver.get(HOME)

    wait.until(EC.presence_of_element_located((
        By.CSS_SELECTOR,
        ".magazine-publications-outstanding-covers .cover a[href*='viewer.aspx']",
    )))

    cards = driver.find_elements(
        By.CSS_SELECTOR,
        ".magazine-publications-outstanding-covers .cover",
    )

    editions = []

    for cover in cards:
        try:
            a = cover.find_element(By.CSS_SELECTOR, "a[href*='viewer.aspx']")
            href = a.get_attribute("href") or ""

            try:
                title = cover.find_element(By.CSS_SELECTOR, ".publication-description").text.strip()
            except Exception:
                title = "Diario Libre"

            if not href:
                continue

            pub, _, _ = parse_params(href)

            if "publicidad" in title.lower() or pub.lower().startswith("publicidad"):
                log.info("[skip] %s", title)
                continue

            editions.append((href, title))

        except Exception:
            continue

    return editions


def download_edition(driver, wait, href: str, title: str, output_dir: str) -> str:
    log.info("[>] %s -> %s", title, href)

    driver.get(href)

    wait.until(EC.element_to_be_clickable((
        By.CSS_SELECTOR,
        ".magazine-toolbar .magazine-toolbar-pdf .icon-file-pdf",
    ))).click()

    wait.until(EC.visibility_of_element_located((
        By.CSS_SELECTOR,
        ".magazine-pdf-wrapper .magazine-pdf",
    )))

    link_el = wait.until(EC.presence_of_element_located((
        By.CSS_SELECTOR,
        ".magazine-pdf-wrapper .magazine-pdf a.complete-download-buttom[data-pagenum='complete']",
    )))

    pdf_url = urljoin(driver.current_url, link_el.get_attribute("href"))

    pub, date, _ = parse_params(driver.current_url)
    filename = clean_filename(f"{title}-{pub or 'edicion'}-{date or 'sFecha'}") + ".pdf"
    out_path = os.path.join(output_dir, filename)

    sess = session_from_driver(driver)
    saved = download_file(sess, pdf_url, out_path)

    log.info("[ok] %s", saved)
    return saved


def run(output_dir: str, headless: bool = True, only_first: bool = False):
    driver = create_driver(output_dir, headless=headless)
    wait = WebDriverWait(driver, TIMEOUT)

    saved_paths = []

    try:
        editions = find_editions(driver, wait)

        if not editions:
            log.error("No se detectaron ediciones válidas.")
            return []

        if only_first:
            editions = editions[:1]

        for href, title in editions:
            saved = download_edition(driver, wait, href, title, output_dir)
            saved_paths.append(saved)
            time.sleep(1)

    finally:
        driver.quit()

    return saved_paths


def parse_args():
    parser = argparse.ArgumentParser(
        description="Descarga PDFs completos desde Diario Libre epaper."
    )

    parser.add_argument(
        "-o",
        "--output-dir",
        default="data/raw/pdf/" + datetime.now().strftime("%Y-%m-%d"),
        help="Carpeta donde se guardarán los PDFs.",
    )

    parser.add_argument(
        "--headless",
        action="store_true",
        default=True,
        help="Ejecutar Chrome en modo headless.",
    )

    parser.add_argument(
        "--no-headless",
        dest="headless",
        action="store_false",
        help="Mostrar Chrome para depurar.",
    )

    parser.add_argument(
        "--only-first",
        action="store_true",
        help="Descargar solo la primera edición detectada.",
    )

    return parser.parse_args()


def main():
    args = parse_args()

    try:
        saved = run(
            output_dir=args.output_dir,
            headless=args.headless,
            only_first=args.only_first,
        )

        if not saved:
            return 2

        print("\nPDFs descargados:")
        for path in saved:
            print(path)

        return 0

    except KeyboardInterrupt:
        log.warning("Cancelado por el usuario.")
        return 130

    except Exception as e:
        log.exception("Error inesperado: %s", e)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())