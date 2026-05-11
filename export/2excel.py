import json
import openpyxl
from openpyxl.styles import (
    Font, PatternFill, Alignment, Border, Side, GradientFill
)
from openpyxl.utils import get_column_letter
import sys
import os

# ── Colores institucionales ──────────────────────────────────────────
AZUL_OSCURO  = "1F3864"
AZUL_MEDIO   = "2E5FA3"
AZUL_CLARO   = "D6E4F0"
GRIS_CLARO   = "F2F2F2"
AMARILLO     = "FFF2CC"
VERDE_CLARO  = "E2EFDA"
NARANJA_CLAR = "FCE4D6"
BLANCO       = "FFFFFF"
BORDE_COLOR  = "A0A0A0"

def color_fill(hex_color):
    return PatternFill("solid", start_color=hex_color, fgColor=hex_color)

def thin_border():
    s = Side(style="thin", color=BORDE_COLOR)
    return Border(left=s, right=s, top=s, bottom=s)

def header_font(size=10, bold=True, color=BLANCO):
    return Font(name="Arial", size=size, bold=bold, color=color)

def cell_font(size=9, bold=False, color="000000"):
    return Font(name="Arial", size=size, bold=bold, color=color)

def wrap_align(h="left", v="top"):
    return Alignment(horizontal=h, vertical=v, wrap_text=True)

def safe(val):
    if val is None:
        return ""
    if isinstance(val, list):
        return "; ".join(str(v) for v in val if v)
    return str(val)

def load_data(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)

# ════════════════════════════════════════════════════════════════════
# HOJA 1 – RESUMEN EJECUTIVO
# ════════════════════════════════════════════════════════════════════
def build_resumen(ws, data):
    ws.title = "📋 Resumen Ejecutivo"

    # Título principal
    ws.merge_cells("A1:L1")
    c = ws["A1"]
    c.value = "SUBASTAS INMOBILIARIAS – RESUMEN EJECUTIVO"
    c.font = Font(name="Arial", size=14, bold=True, color=BLANCO)
    c.fill = color_fill(AZUL_OSCURO)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    # Subtítulo
    ws.merge_cells("A2:L2")
    c = ws["A2"]
    c.value = "Fuente: El Nuevo Diario – 08/05/2026"
    c.font = Font(name="Arial", size=9, italic=True, color="FFFFFF")
    c.fill = color_fill(AZUL_MEDIO)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 16

    # Encabezados columnas
    headers = [
        ("N°",            4),
        ("Tipo Aviso",    18),
        ("Acreedor",      28),
        ("Deudor",        28),
        ("Inmueble",      30),
        ("Municipio",     16),
        ("Provincia",     16),
        ("Fecha Subasta", 18),
        ("Hora",          10),
        ("1ª Puja",       16),
        ("Tribunal",      35),
        ("Confianza",      9),
    ]
    col_keys = [h[0] for h in headers]

    row_h = 4
    ws.row_dimensions[row_h].height = 22
    for col, (label, width) in enumerate(headers, 1):
        c = ws.cell(row=row_h, column=col, value=label)
        c.font = header_font(10)
        c.fill = color_fill(AZUL_MEDIO)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = thin_border()
        ws.column_dimensions[get_column_letter(col)].width = width

    # Datos
    for idx, r in enumerate(data, 1):
        row = row_h + idx
        ws.row_dimensions[row].height = 45

        tipo_raw = safe(r.get("tipo_aviso", ""))
        tipo_map = {
            "venta_publica_subasta": "Venta Pública Subasta",
            "audiencia_pregones":    "Audiencia de Pregones",
            "ejecucion_hipotecaria": "Ejecución Hipotecaria",
        }
        tipo_label = tipo_map.get(tipo_raw, tipo_raw)

        sb = r.get("subasta", {})
        inmueble = r.get("inmueble", {})
        ubicacion = inmueble.get("ubicacion", {})
        acreedor = r.get("acreedor_persiguiente", {})
        deudor   = r.get("deudor_embargado", {})
        proceso  = r.get("proceso", {})
        ctrl     = r.get("control", {})

        vals = [
            idx,
            tipo_label,
            safe(acreedor.get("nombre")),
            safe(deudor.get("nombre")),
            safe(inmueble.get("descripcion_original")),
            safe(ubicacion.get("municipio")),
            safe(ubicacion.get("provincia")),
            safe(sb.get("fecha")),
            safe(sb.get("hora")),
            safe(sb.get("monto_primera_puja")),
            safe(proceso.get("tribunal")),
            safe(ctrl.get("confianza_extraccion")),
        ]

        # Alternancia de colores
        bg = BLANCO if idx % 2 == 1 else GRIS_CLARO

        for col, val in enumerate(vals, 1):
            c = ws.cell(row=row, column=col, value=val)
            c.font = cell_font(9)
            c.fill = color_fill(bg)
            c.border = thin_border()
            c.alignment = wrap_align("center" if col in (1, 12) else "left")

    # Auto-filtro
    ws.auto_filter.ref = f"A{row_h}:L{row_h + len(data)}"
    ws.freeze_panes = f"A{row_h + 1}"


# ════════════════════════════════════════════════════════════════════
# HOJA 2 – DETALLE COMPLETO
# ════════════════════════════════════════════════════════════════════
CAMPOS_DETALLE = [
    # (encabezado, extractor)
    ("N°",                  lambda i, r: i),
    ("Resumen Operativo",   lambda i, r: safe(r.get("resumen_operativo"))),
    ("Tipo Aviso",          lambda i, r: safe(r.get("tipo_aviso"))),
    ("Periódico",           lambda i, r: safe(r.get("fuente", {}).get("periodico"))),
    ("Fecha Periódico",     lambda i, r: safe(r.get("fuente", {}).get("fecha_periodico"))),
    ("Página",              lambda i, r: safe(r.get("fuente", {}).get("pagina"))),
    # Subasta
    ("Fecha Subasta",       lambda i, r: safe(r.get("subasta", {}).get("fecha"))),
    ("Hora Subasta",        lambda i, r: safe(r.get("subasta", {}).get("hora"))),
    ("Lugar Subasta",       lambda i, r: safe(r.get("subasta", {}).get("lugar"))),
    ("1ª Puja",             lambda i, r: safe(r.get("subasta", {}).get("monto_primera_puja"))),
    ("Moneda",              lambda i, r: safe(r.get("subasta", {}).get("moneda"))),
    # Proceso
    ("Tribunal",            lambda i, r: safe(r.get("proceso", {}).get("tribunal"))),
    ("Sala",                lambda i, r: safe(r.get("proceso", {}).get("sala"))),
    ("Distrito Judicial",   lambda i, r: safe(r.get("proceso", {}).get("distrito_judicial"))),
    ("N° Acto Embargo",     lambda i, r: safe(r.get("proceso", {}).get("numero_acto_embargo"))),
    ("Fecha Embargo",       lambda i, r: safe(r.get("proceso", {}).get("fecha_embargo"))),
    ("N° Mandamiento Pago", lambda i, r: safe(r.get("proceso", {}).get("numero_acto_mandamiento_pago"))),
    ("Fecha Mand. Pago",    lambda i, r: safe(r.get("proceso", {}).get("fecha_mandamiento_pago"))),
    ("Fecha Inscripción",   lambda i, r: safe(r.get("proceso", {}).get("fecha_inscripcion_embargo"))),
    ("Registro Títulos",    lambda i, r: safe(r.get("proceso", {}).get("registro_titulos"))),
    ("Base Legal",          lambda i, r: safe(r.get("proceso", {}).get("base_legal"))),
    ("Pliego Mencionado",   lambda i, r: "Sí" if r.get("proceso", {}).get("pliego_condiciones", {}).get("mencionado") else "No"),
    # Inmueble
    ("Tipo Inmueble",       lambda i, r: safe(r.get("inmueble", {}).get("tipo"))),
    ("Matrícula",           lambda i, r: safe(r.get("inmueble", {}).get("matricula"))),
    ("Certificado Título",  lambda i, r: safe(r.get("inmueble", {}).get("certificado_titulo"))),
    ("Designación Catastral",lambda i, r: safe(r.get("inmueble", {}).get("designacion_catastral"))),
    ("Parcela",             lambda i, r: safe(r.get("inmueble", {}).get("parcela"))),
    ("Solar",               lambda i, r: safe(r.get("inmueble", {}).get("solar"))),
    ("Manzana",             lambda i, r: safe(r.get("inmueble", {}).get("manzana"))),
    ("Distrito Catastral",  lambda i, r: safe(r.get("inmueble", {}).get("distrito_catastral"))),
    ("Extensión",           lambda i, r: safe(r.get("inmueble", {}).get("extension"))),
    ("Unidad Superficie",   lambda i, r: safe(r.get("inmueble", {}).get("unidad_superficie"))),
    ("Mejoras",             lambda i, r: safe(r.get("inmueble", {}).get("mejoras"))),
    ("Lindero Norte",       lambda i, r: safe(r.get("inmueble", {}).get("linderos", {}).get("norte"))),
    ("Lindero Sur",         lambda i, r: safe(r.get("inmueble", {}).get("linderos", {}).get("sur"))),
    ("Lindero Este",        lambda i, r: safe(r.get("inmueble", {}).get("linderos", {}).get("este"))),
    ("Lindero Oeste",       lambda i, r: safe(r.get("inmueble", {}).get("linderos", {}).get("oeste"))),
    ("Dirección",           lambda i, r: safe(r.get("inmueble", {}).get("ubicacion", {}).get("direccion"))),
    ("Sector",              lambda i, r: safe(r.get("inmueble", {}).get("ubicacion", {}).get("sector"))),
    ("Paraje",              lambda i, r: safe(r.get("inmueble", {}).get("ubicacion", {}).get("paraje"))),
    ("Municipio",           lambda i, r: safe(r.get("inmueble", {}).get("ubicacion", {}).get("municipio"))),
    ("Provincia",           lambda i, r: safe(r.get("inmueble", {}).get("ubicacion", {}).get("provincia"))),
    # Partes
    ("Acreedor Persiguiente",      lambda i, r: safe(r.get("acreedor_persiguiente", {}).get("nombre"))),
    ("Tipo Persona Acreedor",      lambda i, r: safe(r.get("acreedor_persiguiente", {}).get("tipo_persona"))),
    ("Cédula/RNC Acreedor",        lambda i, r: safe(r.get("acreedor_persiguiente", {}).get("cedula_o_rnc"))),
    ("Domicilio Acreedor",         lambda i, r: safe(r.get("acreedor_persiguiente", {}).get("domicilio"))),
    ("Deudor Embargado",           lambda i, r: safe(r.get("deudor_embargado", {}).get("nombre"))),
    ("Tipo Persona Deudor",        lambda i, r: safe(r.get("deudor_embargado", {}).get("tipo_persona"))),
    ("Cédula/RNC Deudor",          lambda i, r: safe(r.get("deudor_embargado", {}).get("cedula_o_rnc"))),
    ("Domicilio Deudor",           lambda i, r: safe(r.get("deudor_embargado", {}).get("domicilio"))),
    ("Abogados Persiguientes",     lambda i, r: safe(r.get("abogados_persiguientes"))),
    ("Alguaciles",                 lambda i, r: safe(r.get("alguaciles"))),
    # Registral
    ("Matrículas (todas)",         lambda i, r: safe(r.get("identificadores_registrales", {}).get("matriculas"))),
    ("Designaciones Catastrales",  lambda i, r: safe(r.get("identificadores_registrales", {}).get("designaciones_catastrales"))),
    ("Certificados Título (lista)",lambda i, r: safe(r.get("identificadores_registrales", {}).get("certificados_titulo"))),
    # Control
    ("Confianza Extracción",       lambda i, r: safe(r.get("control", {}).get("confianza_extraccion"))),
    ("Nivel Relevancia",           lambda i, r: safe(r.get("control", {}).get("nivel_relevancia"))),
    ("Campos Faltantes",           lambda i, r: safe(r.get("control", {}).get("campos_criticos_faltantes"))),
    ("Errores OCR",                lambda i, r: safe(r.get("control", {}).get("posibles_errores_ocr"))),
    ("Observaciones",              lambda i, r: safe(r.get("control", {}).get("observaciones"))),
]

# Grupos de secciones para colorear encabezados
GRUPOS = {
    "Fuente":        (range(1,  7),  "1F5C8B"),
    "Subasta":       (range(6, 12),  "185A4E"),
    "Proceso":       (range(11, 22), "4A235A"),
    "Inmueble":      (range(22, 42), "7B3F00"),
    "Partes":        (range(41, 51), "1A5276"),
    "Registral":     (range(50, 54), "145A32"),
    "Control":       (range(53, 59), "6E2F0A"),
}

# Colores de encabezado por posición (índice de columna 1-based)
HEADER_COLORS = {}
section_colors = [
    (range(1,  2),  "1F3864"),   # N°
    (range(2,  3),  "2C3E50"),   # Resumen
    (range(3,  7),  "1A5276"),   # Fuente
    (range(7, 12),  "145A32"),   # Subasta
    (range(12, 22), "4A235A"),   # Proceso
    (range(22, 42), "7B3F00"),   # Inmueble
    (range(42, 51), "1F5C8B"),   # Acreedor/Deudor
    (range(51, 54), "185A4E"),   # Registral
    (range(54, 59), "6E2F0A"),   # Control
]
for rng, col in section_colors:
    for c in rng:
        HEADER_COLORS[c] = col


def build_detalle(ws, data):
    ws.title = "🔍 Detalle Completo"
    headers = [h for h, _ in CAMPOS_DETALLE]
    n_cols = len(headers)

    # Título
    ws.merge_cells(f"A1:{get_column_letter(n_cols)}1")
    c = ws["A1"]
    c.value = "DETALLE COMPLETO DE SUBASTAS INMOBILIARIAS"
    c.font = Font(name="Arial", size=13, bold=True, color=BLANCO)
    c.fill = color_fill(AZUL_OSCURO)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # Encabezados
    row_h = 2
    ws.row_dimensions[row_h].height = 38
    for col, label in enumerate(headers, 1):
        c = ws.cell(row=row_h, column=col, value=label)
        hex_col = HEADER_COLORS.get(col, AZUL_MEDIO)
        c.font = Font(name="Arial", size=8, bold=True, color=BLANCO)
        c.fill = color_fill(hex_col)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = thin_border()

    # Anchos de columna estimados
    col_widths = {
        1: 4, 2: 55, 3: 20, 4: 16, 5: 14, 6: 6,
        7: 22, 8: 18, 9: 55, 10: 18, 11: 8,
        12: 40, 13: 14, 14: 16, 15: 16, 16: 16, 17: 16, 18: 16, 19: 16, 20: 24, 21: 25, 22: 10,
        23: 14, 24: 18, 25: 18, 26: 24, 27: 10, 28: 10, 29: 10, 30: 14, 31: 10, 32: 12, 33: 30,
        34: 20, 35: 20, 36: 20, 37: 20, 38: 28, 39: 16, 40: 12, 41: 16, 42: 16,
        43: 32, 44: 18, 45: 18, 46: 30, 47: 32, 48: 18, 49: 18, 50: 30,
        51: 30, 52: 30,
        53: 30, 54: 30, 55: 30,
        56: 10, 57: 12, 58: 28, 59: 35, 60: 40,
    }
    for col in range(1, n_cols + 1):
        ws.column_dimensions[get_column_letter(col)].width = col_widths.get(col, 18)

    # Datos
    for idx, r in enumerate(data, 1):
        row = row_h + idx
        ws.row_dimensions[row].height = 55
        bg = BLANCO if idx % 2 == 1 else GRIS_CLARO

        for col, (_, extractor) in enumerate(CAMPOS_DETALLE, 1):
            val = extractor(idx, r)
            c = ws.cell(row=row, column=col, value=val)
            c.font = cell_font(8)
            c.fill = color_fill(bg)
            c.border = thin_border()
            c.alignment = wrap_align("center" if col == 1 else "left")

    ws.auto_filter.ref = f"A{row_h}:{get_column_letter(n_cols)}{row_h + len(data)}"
    ws.freeze_panes = f"B{row_h + 1}"


# ════════════════════════════════════════════════════════════════════
# HOJA 3 – IDENTIFICADORES REGISTRALES
# ════════════════════════════════════════════════════════════════════
def build_registral(ws, data):
    ws.title = "📌 Registral"

    headers = [
        ("N°", 4), ("Matrícula Principal", 22), ("Designación Catastral", 26),
        ("Certificado Título", 22), ("Todas las Matrículas", 40),
        ("Todas las Desig. Catastrales", 42), ("Registro de Títulos", 30),
        ("Tipo Inmueble", 16), ("Extensión m²", 12),
        ("Municipio", 16), ("Provincia", 16),
    ]

    ws.merge_cells(f"A1:{get_column_letter(len(headers))}1")
    c = ws["A1"]
    c.value = "IDENTIFICADORES REGISTRALES"
    c.font = Font(name="Arial", size=12, bold=True, color=BLANCO)
    c.fill = color_fill("145A32")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    row_h = 2
    ws.row_dimensions[row_h].height = 30
    for col, (label, width) in enumerate(headers, 1):
        c = ws.cell(row=row_h, column=col, value=label)
        c.font = Font(name="Arial", size=9, bold=True, color=BLANCO)
        c.fill = color_fill("1E8449")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = thin_border()
        ws.column_dimensions[get_column_letter(col)].width = width

    for idx, r in enumerate(data, 1):
        row = row_h + idx
        ws.row_dimensions[row].height = 38
        bg = VERDE_CLARO if idx % 2 == 1 else BLANCO

        inmueble = r.get("inmueble", {})
        regis = r.get("identificadores_registrales", {})
        ubicacion = inmueble.get("ubicacion", {})

        vals = [
            idx,
            safe(inmueble.get("matricula")),
            safe(inmueble.get("designacion_catastral")),
            safe(inmueble.get("certificado_titulo")),
            safe(regis.get("matriculas")),
            safe(regis.get("designaciones_catastrales")),
            safe(regis.get("registro_titulos") or r.get("proceso", {}).get("registro_titulos")),
            safe(inmueble.get("tipo")),
            safe(inmueble.get("extension")),
            safe(ubicacion.get("municipio")),
            safe(ubicacion.get("provincia")),
        ]
        for col, val in enumerate(vals, 1):
            c = ws.cell(row=row, column=col, value=val)
            c.font = cell_font(9)
            c.fill = color_fill(bg)
            c.border = thin_border()
            c.alignment = wrap_align("center" if col in (1, 9) else "left")

    ws.auto_filter.ref = f"A{row_h}:{get_column_letter(len(headers))}{row_h + len(data)}"
    ws.freeze_panes = f"B{row_h + 1}"


# ════════════════════════════════════════════════════════════════════
# HOJA 4 – PARTES Y ABOGADOS
# ════════════════════════════════════════════════════════════════════
def build_partes(ws, data):
    ws.title = "👥 Partes y Abogados"

    headers = [
        ("N°", 4),
        ("Acreedor / Persiguiente", 35), ("Tipo", 14), ("Cédula/RNC Acreedor", 20), ("Domicilio Acreedor", 35),
        ("Deudor / Embargado", 35), ("Tipo", 14), ("Cédula/RNC Deudor", 20), ("Domicilio Deudor", 35),
        ("Abogados Persiguientes", 30), ("Alguaciles", 28),
    ]

    ws.merge_cells(f"A1:{get_column_letter(len(headers))}1")
    c = ws["A1"]
    c.value = "PARTES PROCESALES Y AUXILIARES DE JUSTICIA"
    c.font = Font(name="Arial", size=12, bold=True, color=BLANCO)
    c.fill = color_fill("1A5276")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    # Sub-encabezados de grupo
    ws.merge_cells("B2:E2")
    ws["B2"].value = "ACREEDOR PERSIGUIENTE"
    ws["B2"].font = Font(name="Arial", size=9, bold=True, color=BLANCO)
    ws["B2"].fill = color_fill("2471A3")
    ws["B2"].alignment = Alignment(horizontal="center")

    ws.merge_cells("F2:I2")
    ws["F2"].value = "DEUDOR EMBARGADO"
    ws["F2"].font = Font(name="Arial", size=9, bold=True, color=BLANCO)
    ws["F2"].fill = color_fill("943126")
    ws["F2"].alignment = Alignment(horizontal="center")

    row_h = 3
    ws.row_dimensions[row_h].height = 30
    header_bg = ["1F3864", "2471A3", "2471A3", "2471A3", "2471A3",
                 "943126", "943126", "943126", "943126", "117A65", "117A65"]
    for col, (label, width) in enumerate(headers, 1):
        c = ws.cell(row=row_h, column=col, value=label)
        c.font = Font(name="Arial", size=9, bold=True, color=BLANCO)
        c.fill = color_fill(header_bg[col - 1])
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = thin_border()
        ws.column_dimensions[get_column_letter(col)].width = width

    for idx, r in enumerate(data, 1):
        row = row_h + idx
        ws.row_dimensions[row].height = 50
        bg = AZUL_CLARO if idx % 2 == 1 else BLANCO
        acr = r.get("acreedor_persiguiente", {})
        deu = r.get("deudor_embargado", {})

        vals = [
            idx,
            safe(acr.get("nombre")), safe(acr.get("tipo_persona")),
            safe(acr.get("cedula_o_rnc")), safe(acr.get("domicilio")),
            safe(deu.get("nombre")), safe(deu.get("tipo_persona")),
            safe(deu.get("cedula_o_rnc")), safe(deu.get("domicilio")),
            safe(r.get("abogados_persiguientes")),
            safe(r.get("alguaciles")),
        ]
        for col, val in enumerate(vals, 1):
            c = ws.cell(row=row, column=col, value=val)
            c.font = cell_font(9)
            c.fill = color_fill(bg)
            c.border = thin_border()
            c.alignment = wrap_align("center" if col == 1 else "left")

    ws.auto_filter.ref = f"A{row_h}:{get_column_letter(len(headers))}{row_h + len(data)}"
    ws.freeze_panes = f"B{row_h + 1}"


# ════════════════════════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════════════════════════
def main(input_path, output_path):
    data = load_data(input_path)
    wb = openpyxl.Workbook()

    ws1 = wb.active
    build_resumen(ws1, data)

    ws2 = wb.create_sheet()
    build_detalle(ws2, data)

    ws3 = wb.create_sheet()
    build_registral(ws3, data)

    ws4 = wb.create_sheet()
    build_partes(ws4, data)

    wb.save(output_path)
    print(f"✅ Excel generado: {output_path}  ({len(data)} registros)")


if __name__ == "__main__":
    input_json  = sys.argv[1] if len(sys.argv) > 1 else "/subastas_extraidas.json"
    output_xlsx = sys.argv[2] if len(sys.argv) > 2 else "/subastas_extraidas.xlsx"
    main(input_json, output_xlsx)