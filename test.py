"""
descargar_el_caribe.py
======================
Descarga la edicion mas reciente del periodico El Caribe como PDF.

Estrategia:
  1. Lee el HTML de elcaribe.com.do/periodico/ y extrae el docname del embed
  2. Abre el embed de Issuu con Selenium (Chrome)
  3. Hace clic en el boton de descarga nativo del visor
  4. Espera que Chrome guarde el PDF y lo mueve a la carpeta destino

Si el boton descarga falla (requiere login):
  5. Toma screenshots de cada pagina y arma el PDF con Pillow

Requisitos:
  pip install requests beautifulsoup4 pillow selenium webdriver-manager
"""

import os
import re
import sys
import glob
import time
import shutil
import logging
import subprocess
import requests

from io import BytesIO
from datetime import datetime
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup
from PIL import Image

# ──────────────────────────────────────────────
# Configuracion
# ──────────────────────────────────────────────
PERIODICO_URL = "https://www.elcaribe.com.do/periodico/"
OUTPUT_DIR    = r"C:\Users\wille\Desktop\scrapping\scrapping\resultados"
FINAL_NAME    = f"el_caribe_{datetime.now().strftime('%Y-%m-%d')}.pdf"
FINAL_PATH    = os.path.join(OUTPUT_DIR, FINAL_NAME)

# Chrome guardara la descarga aqui temporalmente    hhhh
TEMP_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "_elcaribe_tmp")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.elcaribe.com.do/",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("el_caribe")


# ══════════════════════════════════════════════
# PASO 1 — Extraer docname del HTML
# ══════════════════════════════════════════════

def get_latest_docname() -> tuple[str, str]:
    """
    Lee el HTML de elcaribe.com.do/periodico/ y extrae
    docname y username del primer embed de Issuu.

    Retorna (docname, username), ej: ("elcaribe_02_mayo_2026", "elcaribe")
    """
    log.info("Leyendo %s ...", PERIODICO_URL)
    res = requests.get(PERIODICO_URL, headers=HEADERS, timeout=20)
    res.raise_for_status()

    # El noscript siempre contiene la URL completa sin lazy-load
    # src="https://e.issuu.com/embed.html?...&d=elcaribe_02_mayo_2026&...&u=elcaribe"
    patron = r'e\.issuu\.com/embed\.html\?[^"\']*d=([^&"\']+)[^"\']*u=([^&"\']+)'
    m = re.search(patron, res.text)

    if not m:
        raise RuntimeError("No se encontro embed de Issuu en la pagina.")

    docname  = m.group(1)
    username = m.group(2).rstrip("/")
    log.info("Encontrado: docname=%s  username=%s", docname, username)
    return docname, username


# ══════════════════════════════════════════════
# HELPERS SELENIUM
# ══════════════════════════════════════════════

def _kill_chromedrivers():
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "chromedriver.exe"],
            capture_output=True, timeout=5
        )
        time.sleep(1)
    except Exception:
        pass


def _create_driver(download_dir: str, headless: bool = False):
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from webdriver_manager.chrome import ChromeDriverManager

    os.makedirs(download_dir, exist_ok=True)

    prefs = {
        "download.default_directory":        download_dir,
        "download.prompt_for_download":       False,
        "download.directory_upgrade":         True,
        "plugins.always_open_pdf_externally": True,  # descarga el PDF, no lo abre
        "safebrowsing.enabled":               False,
    }

    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
    opts.add_argument("--start-maximized")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--remote-allow-origins=*")   # fix WinError 10061
    opts.add_argument("--disable-extensions")
    opts.add_argument(f"--user-agent={HEADERS['User-Agent']}")
    opts.add_experimental_option("prefs", prefs)
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)

    for attempt in range(3):
        try:
            svc = Service(ChromeDriverManager().install())
            return webdriver.Chrome(service=svc, options=opts)
        except Exception as exc:
            log.warning("Intento %d/3 fallido al iniciar Chrome: %s", attempt + 1, exc)
            _kill_chromedrivers()
            time.sleep(3)

    raise RuntimeError(
        "No se pudo iniciar ChromeDriver.\n"
        "Asegurate de que Chrome este instalado y que el antivirus\n"
        "no bloquee chromedriver.exe"
    )


# ══════════════════════════════════════════════
# PASO 2A — Clic en boton descarga del embed
# ══════════════════════════════════════════════

def download_via_embed_button(docname: str, username: str) -> str | None:
    """
    Abre el embed de Issuu, hace clic en el boton de descarga
    y espera que el PDF aparezca en TEMP_DIR.
    Retorna la ruta del PDF descargado, o None si fallo.
    """
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.action_chains import ActionChains

    # URL del embed (igual que la del noscript del HTML)
    embed_url = (
        f"https://e.issuu.com/embed.html"
        f"?backgroundColor=%230c97dc"
        f"&d={docname}"
        f"&hideIssuuLogo=true"
        f"&u={username}"
    )

    log.info("Abriendo embed: %s", embed_url)

    # Limpiar descargas anteriores
    for f in glob.glob(os.path.join(TEMP_DIR, "*.pdf")):
        os.remove(f)

    _kill_chromedrivers()
    driver = _create_driver(TEMP_DIR, headless=False)
    wait   = WebDriverWait(driver, 40)

    try:
        driver.get(embed_url)

        # Esperar a que el visor renderice el documento
        log.info("Esperando que cargue el visor...")
        try:
            wait.until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, "canvas, [class*='page'], [class*='reader']")
            ))
        except Exception:
            pass  # si timeout, intentar igual
        time.sleep(4)

        # ── Buscar boton de descarga ─────────────────────────────
        # En el visor Issuu la barra inferior tiene: paginas | zoom | descarga | buscar | compartir | fullscreen
        selectores = [
            # Por aria-label (lo mas fiable)
            "button[aria-label='Download']",
            "button[aria-label='Descargar']",
            "button[aria-label='download']",
            # Por data-testid
            "[data-testid='reader-download-button']",
            "[data-testid='download-button']",
            # Por clase
            "button.reader-download-button",
            ".issuu-toolbar__download",
            # Icono SVG de descarga dentro de un boton
            "button svg[class*='download']",
            # Enlace directo a PDF
            "a[href*='.pdf'][download]",
            "a[download]",
        ]

        btn = None
        for sel in selectores:
            try:
                elementos = driver.find_elements(By.CSS_SELECTOR, sel)
                for el in elementos:
                    if el.is_displayed():
                        btn = el
                        log.info("Boton encontrado: selector='%s'", sel)
                        break
                if btn:
                    break
            except Exception:
                pass

        # Buscar por XPath si CSS fallo
        if not btn:
            xpaths = [
                "//*[contains(@aria-label,'ownload')]",
                "//*[contains(@title,'ownload')]",
                "//button[contains(@class,'download')]",
                "//a[contains(@href,'.pdf')]",
            ]
            for xp in xpaths:
                try:
                    elementos = driver.find_elements(By.XPATH, xp)
                    for el in elementos:
                        if el.is_displayed():
                            btn = el
                            log.info("Boton encontrado: xpath='%s'", xp)
                            break
                    if btn:
                        break
                except Exception:
                    pass

        if not btn:
            # Guardar screenshot para diagnostico
            os.makedirs(TEMP_DIR, exist_ok=True)
            screenshot_path = os.path.join(TEMP_DIR, "debug_embed.png")
            driver.save_screenshot(screenshot_path)
            log.warning("No se encontro boton de descarga.")
            log.warning("Screenshot guardado en: %s", screenshot_path)
            log.warning("El documento probablemente requiere login en Issuu para descargar.")
            return None

        # ── Hacer clic ───────────────────────────────────────────
        log.info("Haciendo clic en boton de descarga...")
        try:
            ActionChains(driver).move_to_element(btn).pause(0.5).click().perform()
        except Exception:
            driver.execute_script("arguments[0].click();", btn)

        time.sleep(2)

        # Manejar posible popup/dialog de confirmacion
        for popup_sel in [
            "[data-testid='confirm-download']",
            "button[aria-label='Download PDF']",
            "a[href*='.pdf']",
        ]:
            try:
                popup = driver.find_element(By.CSS_SELECTOR, popup_sel)
                if popup.is_displayed():
                    popup.click()
                    log.info("Popup de confirmacion cerrado.")
                    break
            except Exception:
                pass

        # ── Esperar descarga ─────────────────────────────────────
        log.info("Esperando descarga del PDF...")
        deadline = time.time() + 120
        while time.time() < deadline:
            pdfs = [
                f for f in glob.glob(os.path.join(TEMP_DIR, "*.pdf"))
                if not f.endswith(".crdownload")
            ]
            if pdfs:
                time.sleep(2)  # esperar que termine de escribir
                log.info("PDF descargado: %s", pdfs[0])
                return pdfs[0]

            # Mostrar progreso
            crdown = glob.glob(os.path.join(TEMP_DIR, "*.crdownload"))
            if crdown:
                try:
                    size_kb = os.path.getsize(crdown[0]) / 1024
                    print(f"\r  Descargando... {size_kb:.0f} KB", end="", flush=True)
                except Exception:
                    pass

            time.sleep(1)

        print()
        log.warning("Timeout: el PDF no aparecio en %s segundos.", 120)
        return None

    finally:
        time.sleep(2)
        try:
            driver.quit()
        except Exception:
            pass


# ══════════════════════════════════════════════
# PASO 2B — Fallback: screenshots pagina a pagina
# ══════════════════════════════════════════════

def download_via_screenshots(docname: str, username: str) -> list:
    """
    Abre el embed de Issuu y toma un screenshot por cada pagina.
    Retorna lista de PIL.Image.
    """
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.keys import Keys

    embed_url = (
        f"https://e.issuu.com/embed.html"
        f"?backgroundColor=%230c97dc"
        f"&d={docname}"
        f"&hideIssuuLogo=true"
        f"&u={username}"
        f"&pageLayout=singlePage"  # mostrar de una pagina a la vez
    )

    log.info("Fallback screenshots: %s", embed_url)

    _kill_chromedrivers()
    driver = _create_driver(TEMP_DIR, headless=False)
    wait   = WebDriverWait(driver, 40)
    images = []

    try:
        driver.get(embed_url)

        log.info("Esperando que cargue el visor...")
        try:
            wait.until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, "canvas, [class*='page'], [class*='reader']")
            ))
        except Exception:
            pass
        time.sleep(5)

        last_png   = None
        page_num   = 1
        no_change  = 0

        while True:
            log.info("Screenshot pagina %d...", page_num)
            png = driver.get_screenshot_as_png()

            # Detectar si realmente cambio la pagina
            if png == last_png:
                no_change += 1
                if no_change >= 2:
                    log.info("La pagina no cambio. Fin del documento.")
                    break
            else:
                no_change = 0
                img = Image.open(BytesIO(png)).convert("RGB")

                # Recortar el area del visor (quitar barras de Chrome)
                # Asumiendo 1400x900, el visor ocupa casi todo
                w, h = img.size
                # Recortar barra superior de Chrome (~80px) y barra inferior del visor
                img_cropped = img.crop((0, 80, w, h - 50))
                images.append(img_cropped)

            last_png = png

            # Intentar navegar a la siguiente pagina
            avanzado = False

            # Metodo 1: boton siguiente
            for sel in [
                "button[aria-label='Next page']",
                "button[aria-label='Siguiente página']",
                "[data-testid='next-page']",
                ".reader-nav-next",
                "button[title='Next']",
            ]:
                try:
                    btn = driver.find_element(By.CSS_SELECTOR, sel)
                    if btn.is_displayed() and btn.is_enabled():
                        btn.click()
                        time.sleep(3)
                        avanzado = True
                        break
                except Exception:
                    pass

            # Metodo 2: flecha derecha del teclado
            if not avanzado:
                try:
                    body = driver.find_element(By.TAG_NAME, "body")
                    body.send_keys(Keys.ARROW_RIGHT)
                    time.sleep(3)
                    avanzado = True
                except Exception:
                    pass

            if not avanzado:
                log.info("No se pudo avanzar de pagina. Fin.")
                break

            page_num += 1

            # Limite de seguridad
            if page_num > 100:
                log.warning("Limite de 100 paginas alcanzado.")
                break

    finally:
        try:
            driver.quit()
        except Exception:
            pass

    log.info("Total screenshots: %d", len(images))
    return images


# ══════════════════════════════════════════════
# GUARDAR PDF
# ══════════════════════════════════════════════

def save_pdf_from_images(images: list, path: str = FINAL_PATH):
    if not images:
        raise RuntimeError("Sin imagenes para guardar.")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    log.info("Ensamblando PDF con %d paginas...", len(images))
    images[0].save(
        path, format="PDF", save_all=True,
        append_images=images[1:], resolution=150
    )
    _log_exito(path, len(images))


def move_to_output(src: str):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    shutil.move(src, FINAL_PATH)
    size = os.path.getsize(FINAL_PATH) / 1_048_576
    _log_exito(FINAL_PATH, None, size)


def _log_exito(path: str, paginas=None, size_mb: float = None):
    if size_mb is None and os.path.exists(path):
        size_mb = os.path.getsize(path) / 1_048_576
    log.info("=" * 55)
    log.info("  DESCARGA COMPLETADA")
    if paginas:
        log.info("  Paginas : %d", paginas)
    log.info("  Tamano  : %.1f MB", size_mb or 0)
    log.info("  Archivo : %s", path)
    log.info("=" * 55)


# ══════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════

def main():
    log.info("=" * 55)
    log.info("  Descargador El Caribe  —  %s", datetime.now().strftime("%Y-%m-%d"))
    log.info("  Destino: %s", FINAL_PATH)
    log.info("=" * 55)

    # 1. Obtener docname del HTML
    docname, username = get_latest_docname()

    # 2. Intentar descarga via boton nativo del embed
    log.info("--- Estrategia 1: boton de descarga del embed ---")
    pdf_path = download_via_embed_button(docname, username)

    if pdf_path and os.path.exists(pdf_path):
        move_to_output(pdf_path)
        return

    # 3. Fallback: screenshots pagina a pagina
    log.info("--- Estrategia 2: screenshots pagina a pagina ---")
    images = download_via_screenshots(docname, username)

    if not images:
        log.error("No se pudo descargar el periodico por ningun metodo.")
        sys.exit(1)

    save_pdf_from_images(images)


if __name__ == "__main__":
    main()