import io, json, unicodedata
from pathlib import Path

import openpyxl
import pandas as pd
import streamlit as st
from reportlab.graphics.barcode import code128
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

ARCHIVO_PRECIOS = Path(__file__).with_name("precios.json")


def limpiar_codigo(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def normalizar(texto):
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


def a_numero(v):
    """Acepta 5990, '5990', '$5.990' o '5,990' (pesos sin decimales)."""
    if isinstance(v, (int, float)):
        return None if pd.isna(v) else int(round(v))
    d = "".join(c for c in str(v or "") if c.isdigit())
    return int(d) if d else None


def leer_excel(archivo):
    filas = openpyxl.load_workbook(archivo, data_only=True).active.iter_rows(values_only=True)
    enc = [normalizar(c) for c in next(filas, [])]

    def columna(*claves, defecto):
        for clave in claves:
            for i, nombre in enumerate(enc):
                if clave in nombre:
                    return i
        return defecto

    ic = columna("codigo completo", defecto=0)
    iq = columna("unidad", "cantidad", defecto=2)
    ip = columna("precio", defecto=3)
    items = []
    for f in filas:
        val = lambda i: f[i] if i < len(f) else None
        codigo = limpiar_codigo(val(ic))
        if codigo:
            q = a_numero(val(iq))
            items.append((codigo, 1 if q is None else q, a_numero(val(ip))))
    return items


def agrupar(items):
    """Un solo registro por código, sumando las cantidades."""
    grupos = {}
    for codigo, cantidad, precio in items:
        g = grupos.setdefault(codigo, {"Código": codigo, "Cantidad": 0, "Precio": None})
        g["Cantidad"] += cantidad
        if precio is not None:
            g["Precio"] = precio
    return list(grupos.values())


def cargar_precios():
    if ARCHIVO_PRECIOS.exists():
        return json.loads(ARCHIVO_PRECIOS.read_text(encoding="utf-8"))
    return {}


def guardar_precios(precios):
    ARCHIVO_PRECIOS.write_text(json.dumps(precios, indent=2), encoding="utf-8")


def crear_pdf(productos):
    """A4, 2 columnas separadas 4 cm, 6 filas por hoja."""
    salida = io.BytesIO()
    c = canvas.Canvas(salida, pagesize=A4)
    W, H = A4
    w, h, gx, gy = 75 * mm, 39 * mm, 40 * mm, 8 * mm
    x0, y0 = (W - 2 * w - gx) / 2, (H - 6 * h - 5 * gy) / 2
    for i, p in enumerate(productos):
        if i and i % 12 == 0:
            c.showPage()
        k = i % 12
        x = x0 + (k % 2) * (w + gx)
        y = H - y0 - (k // 2) * (h + gy) - h
        m = x + w / 2
        c.setStrokeGray(0.7)
        c.rect(x, y, w, h)
        c.setFont("Helvetica-Bold", 13)
        c.drawCentredString(m, y + 32 * mm, p["Código"])
        ancho = 0.45 * mm
        barras = code128.Code128(p["Código"], barWidth=ancho, barHeight=16 * mm)
        if barras.width > w:  # códigos largos: se angostan las barras
            barras = code128.Code128(p["Código"], barWidth=ancho * w / barras.width, barHeight=16 * mm)
        barras.drawOn(c, m - barras.width / 2, y + 14 * mm)
        c.setFont("Helvetica", 9)
        c.drawCentredString(m, y + 9 * mm, f"Cantidad: {p['Cantidad']}")
        precio = "______" if p["Precio"] is None else f"{p['Precio']:,}".replace(",", ".")
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(m, y + 4 * mm, f"Precio venta sugerido: ${precio}")
    c.save()
    return salida.getvalue()


ARCHIVO_CAJAS = Path(__file__).with_name("cajas.json")


def cargar_cajas():
    if ARCHIVO_CAJAS.exists():
        return json.loads(ARCHIVO_CAJAS.read_text(encoding="utf-8"))
    return {"actual": [], "cerradas": []}


def guardar_cajas(cajas):
    ARCHIVO_CAJAS.write_text(json.dumps(cajas, indent=2, ensure_ascii=False), encoding="utf-8")


def contar_en_caja():
    codigo = limpiar_codigo(st.session_state.lectura_caja)
    if codigo:
        cajas = cargar_cajas()
        cajas["actual"].append(codigo)
        guardar_cajas(cajas)
        st.toast(f"Contado: {codigo}")


def excel_cajas(cerradas):
    wb = openpyxl.Workbook()
    hoja = wb.active
    hoja.title = "Conteo"
    hoja.append(["Caja", "Código", "Cantidad"])
    for caja in cerradas:
        for p in agrupar([(c, 1, None) for c in caja["codigos"]]):
            hoja.append([caja["nombre"], p["Código"], p["Cantidad"]])
    for letra in "ABC":
        hoja.column_dimensions[letra].width = 20
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def pdf_carteles(cerradas):
    """Una hoja por caja, con el diseño de MODELO.pdf."""
    salida = io.BytesIO()
    c = canvas.Canvas(salida, pagesize=(720, 540))
    for caja in cerradas:
        c.setFont("Helvetica-Bold", 56)
        for texto, y in (("POR FAVOR NO ABRIR", 460), ("CAJA CONTADA PARA", 352), ("INVENTARIO", 284)):
            c.drawCentredString(360, y, texto)
        numero = caja["nombre"].strip().upper()
        if not numero.startswith("CAJA"):
            numero = f"CAJA {numero}"
        tam = min(64, 660 * 64 / c.stringWidth(numero, "Helvetica-Bold", 64))  # nombres largos: letra menor
        c.setFont("Helvetica-Bold", tam)
        c.drawCentredString(360, 168, numero)
        etiqueta = "CANTIDAD DE PRENDAS:"
        c.setFont("Helvetica", 42)
        c.drawString(27, 56, etiqueta)
        x = 27 + c.stringWidth(etiqueta, "Helvetica", 42) + 16
        c.setFont("Helvetica-Bold", 52)
        c.drawString(x, 56, str(len(caja["codigos"])))
        c.showPage()
    c.save()
    return salida.getvalue()


def pantalla_cajas():
    cajas = cargar_cajas()
    nombre = st.text_input("Nombre o número de la caja", f"Caja {len(cajas['cerradas']) + 1}")
    with st.form("lector_caja", clear_on_submit=True):
        st.text_input("Haz clic aquí y escanea el contenido de la caja", key="lectura_caja")
        st.form_submit_button("Agregar", on_click=contar_en_caja)

    codigos = cajas["actual"]
    resumen = agrupar([(c, 1, None) for c in codigos])
    col1, col2 = st.columns(2)
    col1.metric("Total escaneado", len(codigos))
    col2.metric("Códigos distintos", len(resumen))
    if resumen:
        st.caption(f"Último código: {codigos[-1]}")
        st.dataframe(pd.DataFrame(resumen)[["Código", "Cantidad"]], hide_index=True)

    col1, col2 = st.columns(2)
    if col1.button("Deshacer última lectura", disabled=not codigos):
        codigos.pop()
        guardar_cajas(cajas)
        st.rerun()
    if col2.button("Cerrar caja", type="primary", disabled=not codigos):
        cajas["cerradas"].append({"nombre": nombre, "codigos": codigos})
        cajas["actual"] = []
        guardar_cajas(cajas)
        st.rerun()

    if cajas["cerradas"]:
        st.subheader("Cajas cerradas")
        st.dataframe(
            pd.DataFrame([{"Caja": c["nombre"], "Total": len(c["codigos"])} for c in cajas["cerradas"]]),
            hide_index=True,
        )
        st.download_button("Descargar conteo en Excel", excel_cajas(cajas["cerradas"]), "conteo_cajas.xlsx")
        opciones = ["Todas"] + list(range(len(cajas["cerradas"])))
        elegida = st.selectbox(
            "Cartel para imprimir",
            opciones,
            format_func=lambda i: i if i == "Todas" else cajas["cerradas"][i]["nombre"],
        )
        seleccion = cajas["cerradas"] if elegida == "Todas" else [cajas["cerradas"][elegida]]
        st.download_button("Descargar cartel PDF", pdf_carteles(seleccion), "cartel_cajas.pdf", "application/pdf")
        if st.checkbox("Quiero borrar las cajas cerradas") and st.button("Borrar cajas cerradas"):
            cajas["cerradas"] = []
            guardar_cajas(cajas)
            st.rerun()


def agregar_escaneo(codigo):
    codigo = limpiar_codigo(codigo)
    if codigo and codigo.isascii() and codigo.isprintable():
        st.session_state.escaneos.append(codigo)
        st.toast(f"Agregado: {codigo}")


st.set_page_config(page_title="Etiquetas con código de barras")
modo = st.sidebar.radio("¿Qué quieres hacer?", ["Etiquetas", "Conteo de cajas"])
if modo == "Conteo de cajas":
    st.title("Conteo de cajas")
    pantalla_cajas()
    st.stop()
st.title("Etiquetas con código de barras")
st.session_state.setdefault("escaneos", [])
st.session_state.setdefault("precios_sesion", {})

tab_excel, tab_scan = st.tabs(["Excel", "Lector de códigos"])
with tab_excel:
    archivo = st.file_uploader("Sube la planilla (.xlsx)", type=["xlsx"])
with tab_scan:
    with st.form("escaner", clear_on_submit=True):
        texto = st.text_input("Haz clic aquí y dispara con la pistola (o escribe el código y presiona Enter)")
        if st.form_submit_button("Agregar"):
            agregar_escaneo(texto)
if st.session_state.escaneos and st.button("Borrar escaneos"):
    st.session_state.escaneos = []
    st.rerun()

items = []
if archivo:
    try:
        items = leer_excel(archivo)
    except Exception as e:
        st.error(f"No se pudo leer el Excel: {e}")
items += [(c, 1, None) for c in st.session_state.escaneos]
productos = agrupar(items)

if not productos:
    st.info("Sube un Excel o escanea un código para comenzar.")
    st.stop()

guardados = cargar_precios()
for p in productos:
    # Prioridad: precio de esta sesión, precio permanente, precio del Excel
    for fuente in (st.session_state.precios_sesion, guardados):
        if p["Código"] in fuente:
            p["Precio"] = fuente[p["Código"]]
            break
    p["Permanente"] = p["Código"] in guardados

st.subheader(f"{len(productos)} códigos, {sum(p['Cantidad'] for p in productos)} unidades")
with st.form("precios"):
    tabla = st.data_editor(
        pd.DataFrame(productos).astype({"Precio": "Int64"}),
        hide_index=True,
        disabled=["Código", "Cantidad"],
        column_config={
            "Precio": st.column_config.NumberColumn("Precio venta sugerido", min_value=0, step=10),
            "Permanente": st.column_config.CheckboxColumn(help="Marcado: se recuerda para la próxima vez"),
        },
    )
    if st.form_submit_button("Aplicar precios"):
        for f in tabla.to_dict("records"):
            codigo = f["Código"]
            precio = None if pd.isna(f["Precio"]) else int(f["Precio"])
            if precio is None:
                st.session_state.precios_sesion.pop(codigo, None)
                guardados.pop(codigo, None)
                continue
            st.session_state.precios_sesion[codigo] = precio
            if f["Permanente"]:
                guardados[codigo] = precio
            else:
                guardados.pop(codigo, None)
        guardar_precios(guardados)
        st.rerun()

st.download_button("Descargar PDF", crear_pdf(productos), "etiquetas.pdf", "application/pdf", type="primary")
