# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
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
    opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})

    driver = webdriver.Chrome(options=opts)
    try:
        driver.execute_cdp_cmd("Network.enable", {})
    except Exception:
        pass
    return driver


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


def _flush_perf_logs(driver) -> None:
    try:
        driver.get_log("performance")
    except Exception:
        pass


def _extract_pdf_url_from_logs(driver) -> str | None:
    """Escanea los performance logs de Chrome para capturar la URL real del PDF."""
    try:
        logs = driver.get_log("performance")
    except Exception:
        return None

    for entry in logs:
        try:
            msg = json.loads(entry["message"])
            method = msg.get("message", {}).get("method", "")
            if method not in ("Network.requestWillBeSent", "Network.responseReceived"):
                continue
            params = msg.get("message", {}).get("params", {})
            url = (
                params.get("request", {}).get("url")
                or params.get("response", {}).get("url")
                or ""
            )
            if not url:
                continue
            url_lower = url.lower()
            # Busca URLs de PDF o de descarga del dominio de Diario Libre.
            if "diariolibre" in url_lower and (
                ".pdf" in url_lower or "download" in url_lower or "pagenum=complete" in url_lower
            ):
                log.info("[network] PDF URL detectada: %s", url)
                return url
        except Exception:
            continue

    return None


def _click_pdf_icon(driver, wait) -> None:
    """Hace clic en el ícono PDF usando clic normal y JS como fallback."""
    selectors = [
        ".magazine-toolbar .magazine-toolbar-pdf .icon-file-pdf",
        ".magazine-toolbar-pdf",
        "[class*='pdf'] [class*='icon']",
        "a[title*='PDF'], a[title*='pdf'], button[title*='PDF']",
    ]

    icon = None
    for sel in selectors:
        try:
            icon = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, sel)))
            break
        except Exception:
            continue

    if icon is None:
        raise RuntimeError("No se encontró el ícono PDF en la barra de herramientas.")

    icon.click()
    time.sleep(2)

    # Fallback con JS si el clic normal no disparó nada.
    if not _extract_pdf_url_from_logs(driver):
        log.warning("[retry] Clic normal no generó petición PDF; reintentando con JS click...")
        driver.execute_script("arguments[0].click();", icon)
        time.sleep(3)


def _find_pdf_link_in_dom(driver) -> str | None:
    """Busca enlace de descarga PDF en el DOM con múltiples selectores como fallback."""
    selectors = [
        ".magazine-pdf-wrapper .magazine-pdf a[data-pagenum='complete']",
        ".magazine-pdf-wrapper a[href*='.pdf']",
        "a.complete-download-buttom[data-pagenum='complete']",
        "a[data-pagenum='complete']",
        ".download-pdf a",
        "a[href*='pagenum=complete']",
        "a[href*='download'][href*='complete']",
    ]
    for sel in selectors:
        try:
            els = driver.find_elements(By.CSS_SELECTOR, sel)
            for el in els:
                href = el.get_attribute("href") or ""
                if href:
                    log.info("[dom] PDF link encontrado con selector '%s'", sel)
                    return href
        except Exception:
            continue
    return None


def download_edition(driver, wait, href: str, title: str, output_dir: str, max_attempts: int = 2) -> str:
    log.info("[>] %s -> %s", title, href)

    for attempt in range(1, max_attempts + 1):
        try:
            driver.get(href)
            time.sleep(2)
            _flush_perf_logs(driver)

            _click_pdf_icon(driver, wait)

            # Estrategia 1: URL capturada desde los logs de red (más fiable).
            pdf_url = _extract_pdf_url_from_logs(driver)

            # Estrategia 2: buscar en el DOM el enlace de descarga.
            if not pdf_url:
                time.sleep(2)
                pdf_url = _find_pdf_link_in_dom(driver)

            # Estrategia 3: construir la URL desde parámetros conocidos del viewer.
            if not pdf_url:
                pub, date, tpuid = parse_params(driver.current_url)
                if pub and date:
                    pdf_url = (
                        "https://epaper.diariolibre.com/epaper/download.aspx"
                        f"?publication={pub}&date={date}&pagenum=complete"
                    )
                    if tpuid:
                        pdf_url += f"&tpuid={tpuid}"
                    log.warning("[fallback] Usando URL construida desde parámetros: %s", pdf_url)

            if not pdf_url:
                raise RuntimeError("No se pudo obtener la URL del PDF por ningún método.")

            pub, date, _ = parse_params(driver.current_url)
            filename = clean_filename(f"{title}-{pub or 'edicion'}-{date or 'sFecha'}") + ".pdf"
            out_path = os.path.join(output_dir, filename)

            sess = session_from_driver(driver)
            saved = download_file(sess, pdf_url, out_path)

            log.info("[ok] %s", saved)
            return saved

        except Exception as exc:
            if attempt < max_attempts:
                log.warning("[intento %s/%s] %s — reintentando en 5s...", attempt, max_attempts, exc)
                time.sleep(5)
            else:
                try:
                    screenshot_path = os.path.join(output_dir, f"error_{clean_filename(title)}.png")
                    driver.save_screenshot(screenshot_path)
                    log.error("[screenshot guardado] %s", screenshot_path)
                except Exception:
                    pass
                raise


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