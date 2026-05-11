import json
import re
import sys
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.chart import BarChart, Reference


def limpiar_texto(valor):
    if valor is None:
        return ""
    if isinstance(valor, list):
        return "; ".join(str(x) for x in valor if x)
    if isinstance(valor, dict):
        return json.dumps(valor, ensure_ascii=False)
    return str(valor).strip()


def extraer_numero(valor):
    """
    Convierte textos como:
    RD$4,918,749,53
    RD$3,000,000.00
    112,339.00

    a número float cuando sea posible.
    """
    if not valor:
        return None

    texto = str(valor)
    texto = texto.replace("RD$", "").replace("US$", "")
    texto = texto.replace(" ", "")

    texto = re.sub(r"[^0-9,.-]", "", texto)

    if not texto:
        return None

    # Caso dominicano raro: 4,918,749,53 -> 4918749.53
    if texto.count(",") > 1 and "." not in texto:
        partes = texto.split(",")
        texto = "".join(partes[:-1]) + "." + partes[-1]

    # Caso normal: 3,000,000.00
    elif "," in texto and "." in texto:
        texto = texto.replace(",", "")

    # Caso: 582,44 como decimal
    elif "," in texto and "." not in texto:
        partes = texto.split(",")
        if len(partes[-1]) == 2:
            texto = ".".join(partes)
        else:
            texto = texto.replace(",", "")

    try:
        return float(texto)
    except ValueError:
        return None


def obtener(data, ruta, default=""):
    actual = data
    for parte in ruta.split("."):
        if not isinstance(actual, dict):
            return default
        actual = actual.get(parte)
        if actual is None:
            return default
    return actual


def construir_filas(registros):
    filas = []

    for i, item in enumerate(registros, start=1):
        monto_texto = obtener(item, "subasta.monto_primera_puja")
        extension_texto = obtener(item, "inmueble.extension")

        fila = {
            "ID": i,
            "Tipo aviso": limpiar_texto(item.get("tipo_aviso")),
            "Nivel relevancia": limpiar_texto(obtener(item, "control.nivel_relevancia")),
            "Confianza extracción": obtener(item, "control.confianza_extraccion", None),

            "Periódico": limpiar_texto(obtener(item, "fuente.periodico")),
            "Fecha periódico": limpiar_texto(obtener(item, "fuente.fecha_periodico")),
            "Página": limpiar_texto(obtener(item, "fuente.pagina")),

            "Fecha subasta": limpiar_texto(obtener(item, "subasta.fecha")),
            "Hora subasta": limpiar_texto(obtener(item, "subasta.hora")),
            "Lugar subasta": limpiar_texto(obtener(item, "subasta.lugar")),
            "Monto primera puja": extraer_numero(monto_texto),
            "Monto primera puja original": limpiar_texto(monto_texto),
            "Moneda": limpiar_texto(obtener(item, "subasta.moneda")),
            "Tipo audiencia": limpiar_texto(obtener(item, "subasta.tipo_audiencia")),

            "Tribunal": limpiar_texto(obtener(item, "proceso.tribunal")),
            "Sala": limpiar_texto(obtener(item, "proceso.sala")),
            "Distrito judicial": limpiar_texto(obtener(item, "proceso.distrito_judicial")),
            "Registro de títulos": limpiar_texto(obtener(item, "proceso.registro_titulos")),
            "Base legal": limpiar_texto(obtener(item, "proceso.base_legal")),
            "Acto embargo": limpiar_texto(obtener(item, "proceso.numero_acto_embargo")),
            "Fecha embargo": limpiar_texto(obtener(item, "proceso.fecha_embargo")),
            "Acto mandamiento pago": limpiar_texto(obtener(item, "proceso.numero_acto_mandamiento_pago")),
            "Fecha mandamiento pago": limpiar_texto(obtener(item, "proceso.fecha_mandamiento_pago")),
            "Fecha inscripción embargo": limpiar_texto(obtener(item, "proceso.fecha_inscripcion_embargo")),
            "Pliego mencionado": limpiar_texto(obtener(item, "proceso.pliego_condiciones.mencionado")),
            "Fecha depósito pliego": limpiar_texto(obtener(item, "proceso.pliego_condiciones.fecha_deposito")),
            "Lugar depósito pliego": limpiar_texto(obtener(item, "proceso.pliego_condiciones.lugar_deposito")),

            "Tipo inmueble": limpiar_texto(obtener(item, "inmueble.tipo")),
            "Matrícula": limpiar_texto(obtener(item, "inmueble.matricula")),
            "Certificado título": limpiar_texto(obtener(item, "inmueble.certificado_titulo")),
            "Designación catastral": limpiar_texto(obtener(item, "inmueble.designacion_catastral")),
            "Parcela": limpiar_texto(obtener(item, "inmueble.parcela")),
            "Solar": limpiar_texto(obtener(item, "inmueble.solar")),
            "Manzana": limpiar_texto(obtener(item, "inmueble.manzana")),
            "Distrito catastral": limpiar_texto(obtener(item, "inmueble.distrito_catastral")),
            "Extensión": extraer_numero(extension_texto),
            "Extensión original": limpiar_texto(extension_texto),
            "Unidad superficie": limpiar_texto(obtener(item, "inmueble.unidad_superficie")),
            "Mejoras": limpiar_texto(obtener(item, "inmueble.mejoras")),
            "Descripción inmueble": limpiar_texto(obtener(item, "inmueble.descripcion_original")),

            "Dirección": limpiar_texto(obtener(item, "inmueble.ubicacion.direccion")),
            "Sector": limpiar_texto(obtener(item, "inmueble.ubicacion.sector")),
            "Paraje": limpiar_texto(obtener(item, "inmueble.ubicacion.paraje")),
            "Municipio": limpiar_texto(obtener(item, "inmueble.ubicacion.municipio")),
            "Provincia": limpiar_texto(obtener(item, "inmueble.ubicacion.provincia")),

            "Lindero norte": limpiar_texto(obtener(item, "inmueble.linderos.norte")),
            "Lindero sur": limpiar_texto(obtener(item, "inmueble.linderos.sur")),
            "Lindero este": limpiar_texto(obtener(item, "inmueble.linderos.este")),
            "Lindero oeste": limpiar_texto(obtener(item, "inmueble.linderos.oeste")),

            "Acreedor": limpiar_texto(obtener(item, "acreedor_persiguiente.nombre")),
            "Tipo acreedor": limpiar_texto(obtener(item, "acreedor_persiguiente.tipo_persona")),
            "RNC/Cédula acreedor": limpiar_texto(obtener(item, "acreedor_persiguiente.cedula_o_rnc")),
            "Domicilio acreedor": limpiar_texto(obtener(item, "acreedor_persiguiente.domicilio")),

            "Deudor": limpiar_texto(obtener(item, "deudor_embargado.nombre")),
            "Tipo deudor": limpiar_texto(obtener(item, "deudor_embargado.tipo_persona")),
            "RNC/Cédula deudor": limpiar_texto(obtener(item, "deudor_embargado.cedula_o_rnc")),
            "Domicilio deudor": limpiar_texto(obtener(item, "deudor_embargado.domicilio")),

            "Abogados persiguientes": limpiar_texto(item.get("abogados_persiguientes")),
            "Alguaciles": limpiar_texto(item.get("alguaciles")),

            "Matrículas detectadas": limpiar_texto(obtener(item, "identificadores_registrales.matriculas")),
            "Designaciones detectadas": limpiar_texto(obtener(item, "identificadores_registrales.designaciones_catastrales")),
            "Parcelas/Solares/Manzanas detectadas": limpiar_texto(obtener(item, "identificadores_registrales.parcelas_solares_manzanas")),

            "Campos críticos faltantes": limpiar_texto(obtener(item, "control.campos_criticos_faltantes")),
            "Posibles errores OCR": limpiar_texto(obtener(item, "control.posibles_errores_ocr")),
            "Observaciones": limpiar_texto(obtener(item, "control.observaciones")),
            "Resumen operativo": limpiar_texto(item.get("resumen_operativo")),
        }

        filas.append(fila)

    return filas


def crear_excel(json_path, output_path):
    json_path = Path(json_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(json_path, "r", encoding="utf-8") as f:
        registros = json.load(f)

    if isinstance(registros, dict):
        registros = [registros]

    filas = construir_filas(registros)

    df = pd.DataFrame(filas)

    df_control = df[
        [
            "ID",
            "Tipo aviso",
            "Confianza extracción",
            "Nivel relevancia",
            "Campos críticos faltantes",
            "Posibles errores OCR",
            "Observaciones",
            "Matrícula",
            "Designación catastral",
            "Parcela",
            "Municipio",
            "Provincia",
        ]
    ].copy()

    df_fragmentos = pd.DataFrame(
        [
            {
                "ID": i,
                "Periódico": limpiar_texto(obtener(item, "fuente.periodico")),
                "Página": limpiar_texto(obtener(item, "fuente.pagina")),
                "Fragmento original": limpiar_texto(item.get("fragmento_original")),
            }
            for i, item in enumerate(registros, start=1)
        ]
    )

    resumen = {
        "Métrica": [
            "Total registros",
            "Total monto primera puja",
            "Promedio monto primera puja",
            "Mayor primera puja",
            "Registros con matrícula",
            "Registros con designación catastral",
            "Registros con certificado de título",
            "Confianza promedio",
        ],
        "Valor": [
            len(df),
            df["Monto primera puja"].sum(),
            df["Monto primera puja"].mean(),
            df["Monto primera puja"].max(),
            (df["Matrícula"] != "").sum(),
            (df["Designación catastral"] != "").sum(),
            (df["Certificado título"] != "").sum(),
            df["Confianza extracción"].mean(),
        ],
    }

    df_dashboard = pd.DataFrame(resumen)

    conteo_provincia = (
        df.groupby("Provincia", dropna=False)
        .size()
        .reset_index(name="Cantidad")
        .sort_values("Cantidad", ascending=False)
    )

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        df_dashboard.to_excel(writer, sheet_name="Dashboard", index=False, startrow=1)
        conteo_provincia.to_excel(writer, sheet_name="Dashboard", index=False, startrow=12)

        df.to_excel(writer, sheet_name="Subastas", index=False)
        df_control.to_excel(writer, sheet_name="Revision_Control", index=False)
        df_fragmentos.to_excel(writer, sheet_name="Fragmentos", index=False)

    aplicar_estilos(output_path)

    print(f"Excel generado correctamente: {output_path}")


def aplicar_estilos(output_path):
    wb = load_workbook(output_path)

    color_azul = "1F4E78"
    color_azul_claro = "D9EAF7"
    color_verde = "E2F0D9"
    color_rojo = "FCE4D6"
    color_gris = "F2F2F2"
    color_blanco = "FFFFFF"

    borde_fino = Side(style="thin", color="D9D9D9")

    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        ws.sheet_view.showGridLines = False

        max_row = ws.max_row
        max_col = ws.max_column

        for cell in ws[1]:
            cell.font = Font(bold=True, color=color_blanco)
            cell.fill = PatternFill("solid", fgColor=color_azul)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = Border(bottom=borde_fino)

        for row in ws.iter_rows(min_row=2, max_row=max_row, max_col=max_col):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = Border(bottom=borde_fino)

        ws.auto_filter.ref = ws.dimensions

        for col_idx in range(1, max_col + 1):
            col_letter = get_column_letter(col_idx)
            max_length = 0

            for cell in ws[col_letter]:
                if cell.value is not None:
                    max_length = max(max_length, len(str(cell.value)))

            width = min(max(max_length + 2, 12), 45)
            ws.column_dimensions[col_letter].width = width

        for row_idx in range(2, max_row + 1):
            ws.row_dimensions[row_idx].height = 32

    ws = wb["Subastas"]

    # Tabla profesional
    table_range = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
    tabla = Table(displayName="TablaSubastas", ref=table_range)
    style = TableStyleInfo(
        name="TableStyleMedium2",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    tabla.tableStyleInfo = style
    ws.add_table(tabla)

    # Formatos monetarios y numéricos
    columnas = {cell.value: cell.column for cell in ws[1]}

    if "Monto primera puja" in columnas:
        col = columnas["Monto primera puja"]
        for row in range(2, ws.max_row + 1):
            ws.cell(row=row, column=col).number_format = '"RD$"#,##0.00'

    if "Extensión" in columnas:
        col = columnas["Extensión"]
        for row in range(2, ws.max_row + 1):
            ws.cell(row=row, column=col).number_format = '#,##0.00'

    if "Confianza extracción" in columnas:
        col_letter = get_column_letter(columnas["Confianza extracción"])
        ws.conditional_formatting.add(
            f"{col_letter}2:{col_letter}{ws.max_row}",
            ColorScaleRule(
                start_type="num",
                start_value=0.70,
                start_color="F8696B",
                mid_type="num",
                mid_value=0.85,
                mid_color="FFEB84",
                end_type="num",
                end_value=1,
                end_color="63BE7B",
            ),
        )

    # Colorear filas con posibles errores OCR
    if "Posibles errores OCR" in columnas:
        col_ocr = columnas["Posibles errores OCR"]
        for row in range(2, ws.max_row + 1):
            valor = ws.cell(row=row, column=col_ocr).value
            if valor:
                for col in range(1, ws.max_column + 1):
                    ws.cell(row=row, column=col).fill = PatternFill("solid", fgColor=color_rojo)

    # Hoja dashboard
    ws_dash = wb["Dashboard"]
    ws_dash["A1"] = "Dashboard de Subastas Inmobiliarias"
    ws_dash["A1"].font = Font(bold=True, size=16, color=color_blanco)
    ws_dash["A1"].fill = PatternFill("solid", fgColor=color_azul)
    ws_dash.merge_cells("A1:D1")

    for row in range(3, 10):
        ws_dash.cell(row=row, column=2).number_format = '#,##0.00'

    ws_dash["A12"] = "Subastas por provincia"
    ws_dash["A12"].font = Font(bold=True, size=13, color=color_blanco)
    ws_dash["A12"].fill = PatternFill("solid", fgColor=color_azul)
    ws_dash.merge_cells("A12:B12")

    # Gráfico de barras por provincia
    if ws_dash.max_row >= 14:
        chart = BarChart()
        chart.title = "Cantidad de registros por provincia"
        chart.y_axis.title = "Cantidad"
        chart.x_axis.title = "Provincia"

        data = Reference(ws_dash, min_col=2, min_row=13, max_row=ws_dash.max_row)
        cats = Reference(ws_dash, min_col=1, min_row=14, max_row=ws_dash.max_row)

        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        chart.height = 7
        chart.width = 14

        ws_dash.add_chart(chart, "D12")

    # Hoja de fragmentos: texto largo más legible
    ws_frag = wb["Fragmentos"]
    if "Fragmento original" in [cell.value for cell in ws_frag[1]]:
        ws_frag.column_dimensions["D"].width = 120
        for row in range(2, ws_frag.max_row + 1):
            ws_frag.row_dimensions[row].height = 180
            ws_frag.cell(row=row, column=4).alignment = Alignment(
                vertical="top",
                wrap_text=True
            )

    # Hoja control
    ws_control = wb["Revision_Control"]
    table_range = f"A1:{get_column_letter(ws_control.max_column)}{ws_control.max_row}"
    tabla_control = Table(displayName="TablaRevisionControl", ref=table_range)
    tabla_control.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium4",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    ws_control.add_table(tabla_control)

    wb.save(output_path)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso:")
        print("python export/excel_subasta.py archivo_entrada.json salida.xlsx")
        sys.exit(1)

    entrada = sys.argv[1]
    salida = sys.argv[2] if len(sys.argv) >= 3 else "subastas_inmobiliarias.xlsx"

    crear_excel(entrada, salida)