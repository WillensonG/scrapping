# -*- coding: utf-8 -*-
"""
descargar_el_caribe.py
======================

Descarga la edición más reciente del periódico El Caribe como PDF.

Versión ajustada:
- Autosuficiente.
- No usa rutas tipo C:\\Users\\...
- Guarda en data/raw/pdf/YYYY-MM-DD/.
- Usa Chrome normal, pero minimizado/off-screen, porque Issuu puede fallar en headless.
- No depende de webdriver-manager; Selenium Manager se encarga del driver.
- Captura la URL real de descarga de Issuu y descarga el PDF con requests.

Requisitos:
    pip install requests beautifulsoup4 selenium

Uso:
    python descargar_el_caribe.py
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests
from bs4 import BeautifulSoup

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


# ──────────────────────────────────────────────
# Configuración portable
# ──────────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = Path("data/raw/pdf") / datetime.now().strftime("%Y-%m-%d")
TEMP_DIR = BASE_DIR / "_tmp_elcaribe"

PERIODICO_URL = "https://www.elcaribe.com.do/periodico/"
FINAL_NAME = f"el_caribe_{datetime.now().strftime('%Y-%m-%d')}.pdf"
FINAL_PATH = OUTPUT_DIR / FINAL_NAME

# IMPORTANTE:
# False = Chrome normal, pero minimizado/off-screen.
# Issuu suele funcionar mejor así que en headless.
HEADLESS = False

TIMEOUT = 120

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.elcaribe.com.do/",
}

RE_ORIGINAL_FILE = re.compile(
    r"https?://[^/]*document\.issuu\.com/.*/original\.file\?[^\"'<> ]*",
    re.I,
)

RE_PDF_URL = re.compile(
    r"https?://[^\s\"'<>]+\.pdf(?:\?[^\"'<> ]*)?",
    re.I,
)

RE_ISSUU_DOWNLOAD = re.compile(
    r"/api/content-service/public\.reader\.download",
    re.I,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)

log = logging.getLogger("el_caribe")


# ══════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════

def ensure_dirs() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)


def clean_temp_dir() -> None:
    ensure_dirs()
    for pattern in ("*.pdf", "*.crdownload", "*.part", "*.png"):
        for file in TEMP_DIR.glob(pattern):
            try:
                file.unlink()
            except Exception:
                pass


def safe_filename(name: str, default: str = "periodico.pdf") -> str:
    name = unquote(name or default).strip()
    name = re.sub(r'[\\/:*?"<>|]+', "_", name)
    name = re.sub(r"\s+", " ", name).strip()

    if not name.lower().endswith(".pdf"):
        name += ".pdf"

    return name


def filename_from_cd(cd_header: str | None) -> str | None:
    if not cd_header:
        return None

    m = re.search(r"filename\*=UTF-8''([^;]+)", cd_header, re.I)
    if m:
        return safe_filename(m.group(1))

    m = re.search(r'filename="?([^";]+)"?', cd_header, re.I)
    if m:
        return safe_filename(m.group(1))

    return None


def filename_from_url(url: str, default: str = "periodico.pdf") -> str:
    try:
        name = os.path.basename(urlparse(url).path)
        return safe_filename(name or default)
    except Exception:
        return default


# ══════════════════════════════════════════════
# Paso 1 — Extraer docname del HTML
# ══════════════════════════════════════════════

def get_latest_docname() -> tuple[str, str]:
    log.info("Leyendo %s ...", PERIODICO_URL)

    res = requests.get(PERIODICO_URL, headers=HEADERS, timeout=30)
    res.raise_for_status()

    html = res.text

    # Ejemplo:
    # https://e.issuu.com/embed.html?...&d=elcaribe_06_mayo_2026&...&u=elcaribe
    pattern = r'e\.issuu\.com/embed\.html\?[^"\']*d=([^&"\']+)[^"\']*u=([^&"\']+)'
    match = re.search(pattern, html)

    if not match:
        soup = BeautifulSoup(html, "html.parser")
        for iframe in soup.select("iframe[src*='issuu.com/embed.html']"):
            src = iframe.get("src", "")
            d = re.search(r"[?&]d=([^&]+)", src)
            u = re.search(r"[?&]u=([^&]+)", src)
            if d and u:
                docname = unquote(d.group(1))
                username = unquote(u.group(1)).rstrip("/")
                log.info("Encontrado: docname=%s | username=%s", docname, username)
                return docname, username

        raise RuntimeError("No se encontró embed de Issuu en la página.")

    docname = unquote(match.group(1))
    username = unquote(match.group(2)).rstrip("/")

    log.info("Encontrado: docname=%s | username=%s", docname, username)
    return docname, username


# ══════════════════════════════════════════════
# Selenium
# ══════════════════════════════════════════════

def create_driver(download_dir: Path, headless: bool = HEADLESS):
    download_dir.mkdir(parents=True, exist_ok=True)

    opts = Options()

    if headless:
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1400,1000")
    else:
        # Chrome se abre normal para que Issuu funcione, pero fuera de pantalla.
        # En Windows puede aparecer brevemente en la barra, pero no debería molestar.
        opts.add_argument("--window-position=-32000,-32000")
        opts.add_argument("--window-size=1400,1000")
        opts.add_argument("--start-minimized")

    opts.add_argument("--disable-gpu")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-extensions")
    opts.add_argument("--lang=es-419")
    opts.add_argument("--remote-allow-origins=*")
    opts.add_argument(f"--user-agent={HEADERS['User-Agent']}")

    prefs = {
        "download.default_directory": str(download_dir.resolve()),
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "plugins.always_open_pdf_externally": True,
        "safebrowsing.enabled": True,
    }

    opts.add_experimental_option("prefs", prefs)
    opts.set_capability("goog:loggingPrefs", {"performance": "ALL", "browser": "ALL"})

    driver = webdriver.Chrome(options=opts)

    try:
        driver.execute_cdp_cmd("Network.enable", {})
        # Permitimos descarga en navegador también como backup.
        driver.execute_cdp_cmd(
            "Page.setDownloadBehavior",
            {
                "behavior": "allow",
                "downloadPath": str(download_dir.resolve()),
            },
        )
    except Exception:
        pass

    if not headless:
        try:
            driver.minimize_window()
        except Exception:
            pass

    return driver


def flush_perf_logs(driver) -> None:
    try:
        driver.get_log("performance")
    except Exception:
        pass


def cookies_to_session(driver, session: requests.Session) -> None:
    for c in driver.get_cookies():
        try:
            session.cookies.set(
                c["name"],
                c["value"],
                domain=c.get("domain"),
                path=c.get("path"),
            )
        except Exception:
            pass


# ══════════════════════════════════════════════
# Paso 2 — Detectar URL real
# ══════════════════════════════════════════════

def build_embed_url(docname: str, username: str) -> str:
    return (
        "https://e.issuu.com/embed.html"
        "?backgroundColor=%230c97dc"
        f"&d={docname}"
        "&hideIssuuLogo=true"
        f"&u={username}"
    )


def try_click_download(driver) -> bool:
    selectors = [
        "button[aria-label='Download']",
        "button[aria-label='Descargar']",
        "button[aria-label*='Download']",
        "button[aria-label*='Descargar']",
        "[data-testid='reader-download-button']",
        "[data-testid='download-button']",
        "button.reader-download-button",
        ".issuu-toolbar__download",
        "a[href*='.pdf']",
        "a[download]",
    ]

    for sel in selectors:
        try:
            elements = driver.find_elements(By.CSS_SELECTOR, sel)
            for el in elements:
                if el.is_displayed():
                    driver.execute_script(
                        "arguments[0].scrollIntoView({block:'center'});",
                        el,
                    )
                    time.sleep(0.4)

                    try:
                        el.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", el)

                    log.info("Botón/enlace de descarga pulsado: %s", sel)
                    return True

        except Exception:
            pass

    xpaths = [
        "//*[contains(@aria-label,'ownload')]",
        "//*[contains(@aria-label,'escargar')]",
        "//*[contains(@title,'ownload')]",
        "//*[contains(@title,'escargar')]",
        "//button[contains(@class,'download')]",
        "//a[contains(@href,'.pdf')]",
    ]

    for xp in xpaths:
        try:
            elements = driver.find_elements(By.XPATH, xp)
            for el in elements:
                if el.is_displayed():
                    try:
                        el.click()
                    except Exception:
                        driver.execute_script("arguments[0].click();", el)

                    log.info("Botón/enlace de descarga pulsado XPath: %s", xp)
                    return True

        except Exception:
            pass

    return False


def click_possible_confirmations(driver) -> None:
    selectors = [
        "button[aria-label='Download PDF']",
        "button[aria-label='Download']",
        "button[aria-label='Descargar']",
        "[data-testid='confirm-download']",
        "a[href*='.pdf']",
        "a[download]",
    ]

    for _ in range(4):
        clicked_any = False

        for sel in selectors:
            try:
                elements = driver.find_elements(By.CSS_SELECTOR, sel)
                for el in elements:
                    if el.is_displayed():
                        href = el.get_attribute("href") or ""
                        if href:
                            log.info("Confirmación/enlace visible href=%s", href)

                        try:
                            el.click()
                        except Exception:
                            driver.execute_script("arguments[0].click();", el)

                        log.info("Click extra de confirmación: %s", sel)
                        clicked_any = True
                        time.sleep(1.5)
                        break

                if clicked_any:
                    break

            except Exception:
                pass

        if not clicked_any:
            break


def extract_urls_from_perf_logs(driver) -> tuple[str | None, list[str]]:
    """
    Devuelve:
    - URL prioritaria si encuentra original.file o PDF.
    - lista de URLs vistas para diagnóstico.
    """
    found = None
    diagnostic_urls = []
    seen_response_ids = set()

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

            if url:
                diagnostic_urls.append(url)

            m = RE_ORIGINAL_FILE.search(url)
            if m:
                return m.group(0), diagnostic_urls

            m = RE_PDF_URL.search(url)
            if m:
                found = m.group(0)

        elif method == "Network.responseReceived":
            request_id = params.get("requestId")
            resp = params.get("response", {}) or {}
            url = resp.get("url", "")
            mime = (resp.get("mimeType") or "").lower()

            if url:
                diagnostic_urls.append(url)

            m = RE_ORIGINAL_FILE.search(url)
            if m:
                return m.group(0), diagnostic_urls

            m = RE_PDF_URL.search(url)
            if m:
                found = m.group(0)

            if request_id and request_id not in seen_response_ids:
                seen_response_ids.add(request_id)

                # No nos limitamos solo a JSON; a veces Issuu marca raro el mime.
                if (
                    "json" in mime
                    or RE_ISSUU_DOWNLOAD.search(url)
                    or "download" in url.lower()
                    or "issuu" in url.lower()
                ):
                    try:
                        body = driver.execute_cdp_cmd(
                            "Network.getResponseBody",
                            {"requestId": request_id},
                        ).get("body", "")

                        m = RE_ORIGINAL_FILE.search(body)
                        if m:
                            return m.group(0), diagnostic_urls

                        m = RE_PDF_URL.search(body)
                        if m:
                            found = m.group(0)

                    except Exception:
                        pass

    return found, diagnostic_urls


def wait_for_browser_download(timeout: int = 60) -> Path | None:
    deadline = time.time() + timeout

    while time.time() < deadline:
        pdfs = list(TEMP_DIR.glob("*.pdf"))
        partials = list(TEMP_DIR.glob("*.crdownload")) + list(TEMP_DIR.glob("*.part"))

        if pdfs and not partials:
            latest = max(pdfs, key=lambda p: p.stat().st_mtime)
            time.sleep(1)
            return latest

        time.sleep(1)

    return None


def detect_download_url_or_browser_file(docname: str, username: str) -> tuple[str | None, Path | None]:
    embed_url = build_embed_url(docname, username)
    log.info("Abriendo embed: %s", embed_url)

    driver = create_driver(TEMP_DIR, headless=HEADLESS)
    wait = WebDriverWait(driver, 45)

    try:
        driver.get(embed_url)

        log.info("Esperando que cargue el visor...")
        try:
            wait.until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "canvas, [class*='page'], [class*='reader'], body")
                )
            )
        except TimeoutException:
            log.warning("Timeout esperando visor. Se intentará continuar.")

        time.sleep(5)

        flush_perf_logs(driver)

        clicked = try_click_download(driver)
        log.info("Click en descarga: %s", clicked)

        time.sleep(2)

        # Si se abrió nueva pestaña o ventana, inspeccionarla.
        try:
            handles = driver.window_handles
            if len(handles) > 1:
                driver.switch_to.window(handles[-1])
                log.info("Se abrió nueva pestaña: %s", driver.current_url)
        except Exception:
            pass

        click_possible_confirmations(driver)

        deadline = time.time() + TIMEOUT
        diagnostic_urls_total = []

        while time.time() < deadline:
            url, diagnostic_urls = extract_urls_from_perf_logs(driver)
            diagnostic_urls_total.extend(diagnostic_urls)

            if url:
                return url, None

            browser_file = wait_for_browser_download(timeout=2)
            if browser_file:
                return None, browser_file

            time.sleep(0.5)

        # Diagnóstico: guardar URLs de interés si falla.
        debug_path = TEMP_DIR / "debug_network_urls.txt"
        interesting = []
        seen = set()

        for u in diagnostic_urls_total:
            ulow = u.lower()
            if ("issuu" in ulow or "document" in ulow or "download" in ulow or ".pdf" in ulow) and u not in seen:
                interesting.append(u)
                seen.add(u)

        debug_path.write_text("\n".join(interesting), encoding="utf-8")
        log.warning("No se detectó URL. Diagnóstico guardado en: %s", debug_path)

        try:
            screenshot = TEMP_DIR / "debug_issuu.png"
            driver.save_screenshot(str(screenshot))
            log.warning("Screenshot guardado en: %s", screenshot)
        except Exception:
            pass

        return None, None

    finally:
        try:
            driver.quit()
        except Exception:
            pass


# ══════════════════════════════════════════════
# Paso 3 — Descargar/mover PDF
# ══════════════════════════════════════════════

def download_pdf_with_requests(url: str, output_path: Path = FINAL_PATH) -> Path:
    ensure_dirs()

    session = requests.Session()
    session.headers.update({
        **HEADERS,
        "Accept": "application/pdf,text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })

    log.info("Descargando PDF con requests...")
    log.info("URL: %s", url)

    with session.get(url, stream=True, timeout=180, allow_redirects=True) as r:
        r.raise_for_status()

        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = output_path.with_suffix(".pdf.part")

        with open(tmp_path, "wb") as f:
            for chunk in r.iter_content(128 * 1024):
                if chunk:
                    f.write(chunk)

        os.replace(tmp_path, output_path)

    return output_path


def move_browser_pdf(src: Path, output_path: Path = FINAL_PATH) -> Path:
    ensure_dirs()

    output_path.parent.mkdir(parents=True, exist_ok=True)

    if output_path.exists():
        output_path.unlink()

    src.replace(output_path)
    return output_path


# ══════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════

def main() -> int:
    ensure_dirs()
    clean_temp_dir()

    log.info("=" * 55)
    log.info("Descargador El Caribe — %s", datetime.now().strftime("%Y-%m-%d"))
    log.info("Destino: %s", FINAL_PATH)
    log.info("Chrome headless: %s", HEADLESS)
    log.info("Nota: Chrome se usa normal pero minimizado/off-screen.")
    log.info("=" * 55)

    try:
        docname, username = get_latest_docname()

        download_url, browser_file = detect_download_url_or_browser_file(docname, username)

        if download_url:
            pdf_path = download_pdf_with_requests(download_url, FINAL_PATH)
        elif browser_file:
            log.info("Chrome descargó el PDF directamente: %s", browser_file)
            pdf_path = move_browser_pdf(browser_file, FINAL_PATH)
        else:
            log.error("No se pudo detectar URL ni archivo descargado.")
            return 1

        size_mb = pdf_path.stat().st_size / 1_048_576

        log.info("=" * 55)
        log.info("DESCARGA COMPLETADA")
        log.info("Tamaño : %.1f MB", size_mb)
        log.info("Archivo: %s", pdf_path)
        log.info("=" * 55)

        return 0

    except KeyboardInterrupt:
        log.warning("Cancelado por el usuario.")
        return 130

    except Exception as exc:
        log.exception("Error: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
