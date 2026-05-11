# -*- coding: utf-8 -*-
"""
Script autosuficiente para extraer/descargar la edición impresa de El Nuevo Diario
desde https://elnuevodiario.com.do/edicionimpresa/

Uso:
    python elnuevodiario_pdf_downloader.py
    python elnuevodiario_pdf_downloader.py --url https://elnuevodiario.com.do/edicionimpresa/ 
    --output-dir data/raw 
    --headless

Requisitos:
    pip install selenium requests beautifulsoup4

Notas:
- Necesitas Chrome instalado.
- Selenium Manager suele encargarse del driver automáticamente en Selenium 4.6+.
"""

from __future__ import annotations
from urllib.parse import unquote

import argparse
import json
import logging
import os
import random
import re
import sys
import time
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from selenium import webdriver
from selenium.common.exceptions import WebDriverException, TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


DEFAULT_URL = "https://elnuevodiario.com.do/edicionimpresa/"
DEFAULT_TIMEOUT = 90

BTN_SELECTORS = [
    '[data-testid="download-button"][aria-disabled="false"]',
    '[data-testid="download-button"]',
    'button[aria-label*="Download" i]',
    'button[data-tooltip*="Download" i]',
    'a[aria-label*="Download" i]',
    'a[download]',
]

PDF_LINK_SELECTORS = [
    'a[href$=".pdf"]',
    'a[href*=".pdf"]',
    'a[download][href]',
]

IFRAME_SEL = 'iframe[src*="issuu.com/embed.html"], iframe[src*="e.issuu.com/embed.html"]'

RE_ORIGINAL_FILE = re.compile(r'https?://[^/]*document\.issuu\.com/.*/original\.file\?', re.I)
RE_PDF_URL = re.compile(r'https?://[^\s"\'<>]+\.pdf(?:\?.*)?$', re.I)
RE_ISSUU_JSON_EP = re.compile(r'/api/content-service/public\.reader\.download', re.I)

log = logging.getLogger("elnuevodiario_downloader")


@dataclass
class Browser:
    download_dir: str
    headless: bool = True
    timeout: int = 40

    def __enter__(self):
        Path(self.download_dir).mkdir(parents=True, exist_ok=True)

        opts = Options()
        if self.headless:
            opts.add_argument("--headless=new")

        opts.add_argument("--disable-gpu")
        opts.add_argument("--window-size=1400,1000")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--lang=es-419")
        opts.add_argument("--disable-blink-features=AutomationControlled")

        prefs = {
            "download.default_directory": str(Path(self.download_dir).resolve()),
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "plugins.always_open_pdf_externally": True,
        }
        opts.add_experimental_option("prefs", prefs)

        # Necesario para poder leer Network.* desde performance logs.
        opts.set_capability("goog:loggingPrefs", {"performance": "ALL", "browser": "ALL"})

        self.driver = webdriver.Chrome(options=opts)
        self.wait = WebDriverWait(self.driver, self.timeout)

        try:
            self.driver.execute_cdp_cmd("Network.enable", {})
            self.driver.execute_cdp_cmd(
                "Page.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": str(Path(self.download_dir).resolve())},
            )
        except Exception:
            pass

        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.driver.quit()
        except Exception:
            pass


def ensure_dir(path: str) -> None:
    Path(path).mkdir(parents=True, exist_ok=True)


def get_with_retries(driver, url: str, attempts: int = 3, base: float = 1.0) -> None:
    last_err = None
    for i in range(attempts):
        try:
            driver.get(url)
            return
        except WebDriverException as e:
            last_err = e
            sleep_s = base * (2 ** i) + random.uniform(0, 0.5)
            log.warning("GET falló. Reintento %s/%s en %.1fs → %s", i + 1, attempts, sleep_s, url)
            time.sleep(sleep_s)
    raise last_err


def flush_perf_logs(driver) -> None:
    try:
        driver.get_log("performance")
    except Exception:
        pass


def cookies_to_session(driver, sess: requests.Session) -> None:
    for c in driver.get_cookies():
        try:
            sess.cookies.set(c["name"], c["value"], domain=c.get("domain"), path=c.get("path"))
        except Exception:
            pass


def filename_from_cd(cd_header: Optional[str]) -> Optional[str]:
    if not cd_header:
        return None
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^\";]+)"?', cd_header, re.I)
    return m.group(1) if m else None


def safe_filename(name: str, default: str = "edition.pdf") -> str:
    name = (name or default).strip()
    name = re.sub(r'[\\/:*?"<>|]+', "_", name)
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name


def suggest_name_from_url(url: str, default: str = "edition.pdf") -> str:
    try:
        n = os.path.basename(urlparse(url).path)
        return safe_filename(n or default, default)
    except Exception:
        return default


def smart_referer_for(url: str, current_url: str) -> str:
    try:
        u = urlparse(url)
        if "s3.amazonaws.com" in (u.netloc or "").lower() and "document.issuu.com" in (u.path or "").lower():
            return "https://e.issuu.com/"
    except Exception:
        pass
    return current_url


def find_latest_edition_url(index_url: str, timeout: int = 30) -> Optional[str]:
    """
    Busca la primera URL de edición dentro de /edicionimpresa/.
    Primero intenta con requests/BeautifulSoup; si falla, Selenium puede continuar con la propia URL.
    """
    try:
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept-Language": "es-419,es;q=0.9,en;q=0.7",
        }
        r = requests.get(index_url, headers=headers, timeout=timeout)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")

        candidates: list[str] = []

        for a in soup.select("a[href]"):
            href = a.get("href") or ""
            full = urljoin(index_url, href)
            low = full.lower()

            # En esta página las tarjetas suelen apuntar a URLs internas de edición impresa.
            if "elnuevodiario.com.do" in urlparse(full).netloc.lower():
                if any(token in low for token in ["/impreso", "/edicion-impresa", "/edicionimpresa"]):
                    if full.rstrip("/") != index_url.rstrip("/"):
                        candidates.append(full)

        # Evitar duplicados conservando orden.
        seen = set()
        unique = []
        for c in candidates:
            if c not in seen:
                unique.append(c)
                seen.add(c)

        if unique:
            log.info("Edición candidata detectada: %s", unique[0])
            return unique[0]

    except Exception as e:
        log.warning("No se pudo resolver edición con requests: %s", e)

    return None


def open_first_card_if_needed(driver, wait, index_url: str) -> None:
    """
    Si estamos en la página índice, abre la primera tarjeta/imagen clicable de edición impresa.
    """
    current = driver.current_url.rstrip("/")
    if current != index_url.rstrip("/"):
        return

    selectors = [
        "main a[href]",
        "article a[href]",
        ".post a[href]",
        ".entry a[href]",
        "a[href]",
    ]

    for sel in selectors:
        try:
            links = driver.find_elements(By.CSS_SELECTOR, sel)
            for a in links:
                href = a.get_attribute("href") or ""
                if not href:
                    continue
                low = href.lower()
                if href.rstrip("/") == index_url.rstrip("/"):
                    continue
                if "elnuevodiario.com.do" not in urlparse(href).netloc.lower():
                    continue
                if any(token in low for token in ["/impreso", "/edicion-impresa", "/edicionimpresa"]):
                    log.info("Abriendo primera edición desde índice: %s", href)
                    get_with_retries(driver, href)
                    wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))
                    return
        except Exception:
            continue


def open_issuu_embed_from_container(driver, wait, container_url: str) -> bool:
    try:
        iframe = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, IFRAME_SEL)))
        raw_src = iframe.get_attribute("src") or ""
        if not raw_src:
            return False
        embed_url = urljoin(container_url, raw_src)
        log.info("Saltando a embed Issuu: %s", embed_url)
        get_with_retries(driver, embed_url)
        wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))
        return True
    except Exception as e:
        log.debug("No se pudo saltar al embed: %s", e)
        return False


def try_click_download(driver, wait) -> bool:
    for sel in BTN_SELECTORS:
        try:
            el = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, sel)))
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
            try:
                wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, sel)))
                el.click()
            except Exception:
                driver.execute_script("arguments[0].click();", el)
            return True
        except Exception:
            continue
    return False


def sniff_for_issuu_or_pdf(driver, timeout: int = DEFAULT_TIMEOUT) -> Optional[str]:
    end = time.time() + timeout
    last_pdf_candidate = None
    seen = set()

    while time.time() < end:
        try:
            logs = driver.get_log("performance")
        except Exception:
            logs = []

        for entry in logs:
            try:
                msg = json.loads(entry["message"])["message"]
            except Exception:
                continue

            method = msg.get("method", "")
            params = msg.get("params", {}) or {}

            if method == "Network.requestWillBeSent":
                req = params.get("request", {}) or {}
                url = req.get("url", "")
                if not url:
                    continue

                if RE_ORIGINAL_FILE.search(url):
                    return url
                if RE_PDF_URL.search(url):
                    last_pdf_candidate = url

            elif method == "Network.responseReceived":
                rid = params.get("requestId")
                if not rid or rid in seen:
                    continue
                seen.add(rid)

                resp = params.get("response", {}) or {}
                url = resp.get("url", "")
                mime = (resp.get("mimeType") or "").lower()

                if RE_ORIGINAL_FILE.search(url):
                    return url
                if RE_PDF_URL.search(url):
                    last_pdf_candidate = url

                if "json" in mime and RE_ISSUU_JSON_EP.search(url):
                    try:
                        body = driver.execute_cdp_cmd("Network.getResponseBody", {"requestId": rid}).get("body", "")
                        m = re.search(r'https?://[^"]+document\.issuu\.com/.*/original\.file\?[^"\']+', body, re.I)
                        if m:
                            return m.group(0)
                    except Exception:
                        pass

        time.sleep(0.2)

    return last_pdf_candidate


def detect_pdf_url(driver, wait, source_url: str, timeout: int) -> Optional[str]:
    # 1) Si hay PDF directo en DOM.
    for sel in PDF_LINK_SELECTORS:
        try:
            a = driver.find_element(By.CSS_SELECTOR, sel)
            href = a.get_attribute("href") or ""
            if RE_PDF_URL.search(href):
                log.info("PDF directo detectado en DOM: %s", href)
                return href
        except Exception:
            pass

    # 2) Si hay iframe Issuu, navegar al embed.
    if "issuu.com/embed.html" not in driver.current_url:
        jumped = open_issuu_embed_from_container(driver, wait, source_url)
        log.info("Saltó a embed: %s | current_url=%s", jumped, driver.current_url)

    # 3) En modo requests, negar descarga de Chrome para evitar duplicados.
    try:
        driver.execute_cdp_cmd("Page.setDownloadBehavior", {"behavior": "deny"})
    except Exception:
        pass

    # 4) Click + sniffing.
    flush_perf_logs(driver)
    clicked = try_click_download(driver, wait)
    log.info("Click en botón Download: %s", clicked)

    detected = sniff_for_issuu_or_pdf(driver, timeout=timeout)
    log.info("URL detectada por sniffer: %s", detected)
    return detected


def download_with_requests(driver, url: str, output_dir: str) -> str:
    sess = requests.Session()
    ua = driver.execute_script("return navigator.userAgent;") or "Mozilla/5.0"
    referer = smart_referer_for(url, driver.current_url)

    sess.headers.update({
        "User-Agent": ua,
        "Accept": "application/pdf,application/octet-stream,*/*;q=0.8",
        "Accept-Language": "es-419,es;q=0.9,en;q=0.7",
        "Referer": referer,
        "Connection": "keep-alive",
    })

    cookies_to_session(driver, sess)
    ensure_dir(output_dir)

    last_error = None

    for attempt in range(1, 8):
        try:
            wait_s = min(45, (2 ** attempt) + random.uniform(1.0, 4.0))

            if attempt > 1:
                log.warning(
                    "Reintentando descarga %s/7 en %.1fs...",
                    attempt,
                    wait_s
                )
                time.sleep(wait_s)
            else:
                time.sleep(random.uniform(2.0, 5.0))

            with sess.get(url, stream=True, timeout=240, allow_redirects=True) as r:
                if r.status_code in (429, 500, 502, 503, 504):
                    last_error = requests.HTTPError(
                        f"{r.status_code} Server Error: {r.reason}",
                        response=r
                    )
                    log.warning(
                        "Servidor respondió %s %s. Se intentará de nuevo.",
                        r.status_code,
                        r.reason
                    )
                    continue

                r.raise_for_status()

                cd_name = filename_from_cd(r.headers.get("Content-Disposition"))
                url_name = suggest_name_from_url(r.url or url, default="elnuevodiario_edition.pdf")
                raw_name = cd_name or url_name or "elnuevodiario_edition.pdf"
                decoded_name = unquote(raw_name)
                fname = safe_filename(decoded_name, default="elnuevodiario_edition.pdf")

                # Si S3 devuelve "original.file", mejor poner nombre propio.
                if fname.lower() in ("original.file.pdf", "original.file"):
                    fname = "elnuevodiario_edition.pdf"

                out_path = Path(output_dir) / fname
                tmp_path = out_path.with_suffix(out_path.suffix + ".part")

                total = 0
                with open(tmp_path, "wb") as f:
                    for chunk in r.iter_content(256 * 1024):
                        if chunk:
                            f.write(chunk)
                            total += len(chunk)

                if total < 10_000:
                    raise RuntimeError(f"Archivo demasiado pequeño: {total} bytes")

                os.replace(tmp_path, out_path)
                return str(out_path.resolve())

        except requests.RequestException as e:
            last_error = e
            log.warning("Error de red en intento %s/7: %s", attempt, e)

    raise RuntimeError(f"No se pudo descargar después de varios intentos: {last_error}")


def fetch_elnuevodiario_pdf(
    url: str = DEFAULT_URL,
    output_dir: str = "data/raw/pdf/" + datetime.now().strftime("%Y-%m-%d"),
    headless: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
) -> Optional[str]:
    ensure_dir(output_dir)

    edition_url = find_latest_edition_url(url) or url

    with Browser(download_dir=output_dir, headless=headless) as br:
        driver = br.driver
        wait = br.wait

        log.info("Cargando: %s", edition_url)
        get_with_retries(driver, edition_url)
        wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))

        # Si no logramos resolver edición por requests, intentamos abrir la primera tarjeta desde Selenium.
        if edition_url.rstrip("/") == url.rstrip("/"):
            open_first_card_if_needed(driver, wait, url)

        detected = detect_pdf_url(driver, wait, driver.current_url, timeout=timeout)
        if not detected:
            log.error("No se detectó URL descargable de PDF/original.file")
            return None

        out_path = download_with_requests(driver, detected, output_dir)
        log.info("OK → %s", out_path)
        return out_path

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Descarga la edición impresa de El Nuevo Diario desde Issuu.")
    p.add_argument("--url", default=DEFAULT_URL, help="URL índice o URL directa de una edición.")
    p.add_argument("-o", "--output-dir", default="data/raw/pdf/" + datetime.now().strftime("%Y-%m-%d"), help="Carpeta de salida.")
    p.add_argument("--headless", action="store_true", default=True, help="Ejecutar Chrome en headless. Por defecto: activado.")
    p.add_argument("--no-headless", dest="headless", action="store_false", help="Mostrar Chrome para depurar.")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="Tiempo máximo de sniffing de red.")
    p.add_argument("-v", "--verbose", action="store_true", help="Logs detallados.")
    return p.parse_args()

def main() -> int:
    args = parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
    )

    try:
        out = fetch_elnuevodiario_pdf(
            url=args.url,
            output_dir=args.output_dir,
            headless=args.headless,
            timeout=args.timeout,
        )
        if not out:
            return 2

        print(f"\nPDF descargado correctamente:\n{out}")
        return 0

    except TimeoutException as e:
        log.error("Timeout esperando elementos de la página: %s", e)
        return 3
    except KeyboardInterrupt:
        log.warning("Cancelado por el usuario.")
        return 130
    except Exception as e:
        log.exception("Error inesperado: %s", e)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())