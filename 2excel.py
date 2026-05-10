#!/usr/bin/env python3
"""
Script para transformar la salida JSON del analizador de avisos legales inmobiliarios
en un archivo Excel plano. Diseñado para ser utilizado como parte del pipeline
de extracción de datos para inteligencia inmobiliaria.

Uso:
    python json_a_excel.py entrada.json salida.xlsx
"""

import json
import sys
import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd  # Requiere instalación: pip install pandas openpyxl


def flatten_list(value: Optional[List[Any]], separator: str = "; ") -> str:
    """Convierte una lista en una cadena separada por el separador dado."""
    if value is None:
        return ""
    if isinstance(value, list):
        return separator.join(str(item) for item in value)
    return str(value)


def flatten_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    Aplana un registro JSON anidado en un diccionario de columnas planas
    adecuado para una hoja de Excel.
    """
    flat = {}

    # Campo de control
    flat["incluir_en_excel"] = record.get("incluir_en_excel", True)

    # Fuente
    fuente = record.get("fuente") or {}
    flat["periodico"] = fuente.get("periodico")
    flat["fecha_periodico"] = fuente.get("fecha_periodico")
    flat["pagina"] = fuente.get("pagina")
    flat["seccion"] = fuente.get("seccion")
    flat["titulo_aviso"] = fuente.get("titulo_aviso")

    # Clasificación
    clasif = record.get("clasificacion") or {}
    flat["tipo_aviso"] = clasif.get("tipo_aviso")
    flat["categoria"] = clasif.get("categoria")
    flat["nivel_relevancia"] = clasif.get("nivel_relevancia")
    flat["confianza_extraccion"] = clasif.get("confianza_extraccion")

    # Identificación del inmueble
    inm = record.get("identificacion_inmueble") or {}
    flat["tipo_inmueble"] = inm.get("tipo_inmueble")
    flat["matricula"] = inm.get("matricula")
    flat["certificado_titulo"] = inm.get("certificado_titulo")
    flat["carta_constancia"] = inm.get("carta_constancia")
    flat["designacion_catastral"] = inm.get("designacion_catastral")
    flat["parcela"] = inm.get("parcela")
    flat["solar"] = inm.get("solar")
    flat["manzana"] = inm.get("manzana")
    flat["distrito_catastral"] = inm.get("distrito_catastral")
    flat["posicional"] = inm.get("posicional")
    flat["unidad_funcional"] = inm.get("unidad_funcional")
    flat["otros_identificadores"] = flatten_list(inm.get("otros_identificadores"))

    # Ubicación
    ubic = record.get("ubicacion") or {}
    flat["direccion"] = ubic.get("direccion")
    flat["sector"] = ubic.get("sector")
    flat["seccion"] = ubic.get("seccion")
    flat["paraje"] = ubic.get("paraje")
    flat["municipio"] = ubic.get("municipio")
    flat["provincia"] = ubic.get("provincia")
    flat["referencia_ubicacion"] = ubic.get("referencia_ubicacion")

    # Tamaño y descripción
    tam = record.get("tamano_y_descripcion") or {}
    flat["extension_superficial"] = tam.get("extension_superficial")
    flat["unidad_superficie"] = tam.get("unidad_superficie")
    flat["descripcion_original_inmueble"] = tam.get("descripcion_original_inmueble")
    flat["mejoras"] = tam.get("mejoras")
    linderos = tam.get("linderos") or {}
    flat["lindero_norte"] = linderos.get("norte")
    flat["lindero_sur"] = linderos.get("sur")
    flat["lindero_este"] = linderos.get("este")
    flat["lindero_oeste"] = linderos.get("oeste")

    # Partes básicas
    partes = record.get("partes_basicas") or {}
    for rol in ["propietario", "reclamante", "acreedor_o_persiguiente", "deudor_o_embargado"]:
        persona = partes.get(rol) or {}
        flat[f"{rol}_nombre"] = persona.get("nombre")
        flat[f"{rol}_cedula_o_rnc"] = persona.get("cedula_o_rnc")

    # Datos del proceso
    proc = record.get("datos_proceso_basicos") or {}
    flat["tribunal"] = proc.get("tribunal")
    flat["jurisdiccion"] = proc.get("jurisdiccion")
    flat["tipo_proceso"] = proc.get("tipo_proceso")
    flat["fecha_audiencia_o_subasta"] = proc.get("fecha_audiencia_o_subasta")
    flat["hora_audiencia_o_subasta"] = proc.get("hora_audiencia_o_subasta")
    flat["lugar_audiencia_o_subasta"] = proc.get("lugar_audiencia_o_subasta")
    flat["monto_primera_puja"] = proc.get("monto_primera_puja")
    flat["moneda"] = proc.get("moneda")
    flat["registro_titulos"] = proc.get("registro_titulos")

    # Datos para búsqueda (listas)
    busq = record.get("datos_para_busqueda") or {}
    flat["identificadores_encontrados"] = flatten_list(busq.get("identificadores_encontrados"))
    flat["matriculas_encontradas"] = flatten_list(busq.get("matriculas_encontradas"))
    flat["certificados_titulo_encontrados"] = flatten_list(busq.get("certificados_titulo_encontrados"))
    flat["designaciones_catastrales_encontradas"] = flatten_list(busq.get("designaciones_catastrales_encontradas"))
    flat["parcelas_solares_manzanas_encontradas"] = flatten_list(busq.get("parcelas_solares_manzanas_encontradas"))
    flat["municipios_encontrados"] = flatten_list(busq.get("municipios_encontrados"))
    flat["provincias_encontradas"] = flatten_list(busq.get("provincias_encontradas"))

    # Resumen
    resumen = record.get("resumen") or {}
    flat["resumen_operativo"] = resumen.get("resumen_operativo")
    flat["fragmento_relevante_original"] = resumen.get("fragmento_relevante_original")
    flat["frases_clave_detectadas"] = flatten_list(resumen.get("frases_clave_detectadas"))

    # Control de calidad
    ctrl = record.get("control_calidad") or {}
    flat["es_inmueble"] = ctrl.get("es_inmueble")
    flat["es_aviso_legal"] = ctrl.get("es_aviso_legal")
    flat["descartar"] = ctrl.get("descartar")
    flat["motivo_descarte"] = ctrl.get("motivo_descarte")
    flat["campos_clave_faltantes"] = flatten_list(ctrl.get("campos_clave_faltantes"))
    flat["posibles_errores_ocr"] = flatten_list(ctrl.get("posibles_errores_ocr"))
    flat["observaciones"] = ctrl.get("observaciones")

    return flat


def json_to_excel(input_path: Path, output_path: Path) -> None:
    """
    Lee un archivo JSON con la estructura esperada, lo aplana y
    escribe un archivo Excel.
    """
    # Cargar datos
    try:
        with open(input_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"Error al leer el archivo JSON: {e}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(data, list):
        print("Error: Se esperaba un array JSON en la raíz.", file=sys.stderr)
        sys.exit(1)

    # Aplanar cada registro
    flat_records = [flatten_record(rec) for rec in data]

    # Si no hay registros, crear archivo vacío con columnas
    if not flat_records:
        # Definir columnas esperadas (usamos un diccionario vacío con todas las claves posibles)
        empty_row = flatten_record({})
        df = pd.DataFrame(columns=list(empty_row.keys()))
    else:
        df = pd.DataFrame(flat_records)

    # Guardar Excel
    try:
        df.to_excel(output_path, index=False, engine="openpyxl")
        print(f"Excel generado exitosamente en: {output_path}")
    except Exception as e:
        print(f"Error al escribir el archivo Excel: {e}", file=sys.stderr)
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="Convierte JSON de avisos legales inmobiliarios a Excel."
    )
    parser.add_argument(
        "input_json",
        type=Path,
        help="Archivo JSON de entrada (array de avisos)."
    )
    parser.add_argument(
        "output_excel",
        type=Path,
        help="Archivo Excel de salida."
    )
    args = parser.parse_args()

    json_to_excel(args.input_json, args.output_excel)


if __name__ == "__main__":
    main()