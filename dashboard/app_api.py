import os
import json
import pandas as pd
import requests
import streamlit as st
import plotly.express as px
import pydeck as pdk

st.set_page_config(
    page_title="Dashboard NASA FIRMS - Incendios México",
    layout="wide"
)

base_dir = os.path.expanduser("~/bigdata-firms")
output_dir = os.path.join(base_dir, "data/output")

@st.cache_data
def cargar_csv(nombre):
    return pd.read_csv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "output", nombre))

@st.cache_data(ttl=30)
def cargar_api(ruta, es_lista=True):
    try:
        respuesta = requests.get(
            os.getenv("API_BASE_URL", "http://127.0.0.1:8000") + ruta,
            headers={"X-API-Key": os.getenv("FIRMS_KEY_DEMO", "")},
            timeout=30
        )

        respuesta.raise_for_status()
        datos = respuesta.json()

        return pd.DataFrame(
            datos if es_lista else [datos]
        )

    except requests.RequestException as error:
        st.error(f"Error al consultar FastAPI: {error}")
        st.info("Comprueba que Uvicorn siga funcionando.")
        st.stop()

resumen_general = cargar_api("/api/summary", es_lista=False)
incendios_anio = cargar_api("/api/years")
incendios_mes = cargar_csv("incendios_por_mes_final.csv")
dia_noche = cargar_csv("incendios_por_dia_noche_final.csv")
confianza = cargar_csv("incendios_por_confianza_final.csv")
top_dias = cargar_csv("top_dias_incendios_final.csv")
zonas = cargar_csv("zonas_aproximadas_final.csv")
clusters = cargar_api("/api/clusters")
metricas = cargar_csv("metricas_modelo_final.csv")
puntos = cargar_api("/api/points?limit=5000")

st.title("Pipeline Big Data para análisis de incendios forestales en México")
st.caption("Dataset: NASA FIRMS VIIRS S-NPP | Procesamiento: PySpark | Modelo: K-Means con SparkML")

total_incendios = int(resumen_general.loc[0, "total_incendios"])
fecha_inicio = resumen_general.loc[0, "fecha_inicio"]
fecha_fin = resumen_general.loc[0, "fecha_fin"]
frp_promedio = float(resumen_general.loc[0, "frp_promedio"])
frp_maximo = float(resumen_general.loc[0, "frp_maximo"])
silhouette = float(metricas.loc[0, "silhouette_score"])

col1, col2, col3, col4, col5 = st.columns(5)

col1.metric("Total de detecciones", f"{total_incendios:,}")
col2.metric("Fecha inicial", str(fecha_inicio))
col3.metric("Fecha final", str(fecha_fin))
col4.metric("FRP promedio", f"{frp_promedio:.2f}")
col5.metric("Silhouette (prueba)", f"{silhouette:.4f}")

st.divider()

st.subheader("Análisis temporal")

col_a, col_b = st.columns(2)

with col_a:
    fig_anio = px.bar(
        incendios_anio,
        x="anio",
        y="total_incendios",
        title="Detecciones de incendios por año",
        text="total_incendios"
    )
    st.plotly_chart(fig_anio, width="stretch")

with col_b:
    fig_mes = px.line(
        incendios_mes,
        x="mes",
        y="total_incendios",
        color="anio",
        markers=True,
        title="Detecciones de incendios por mes"
    )
    st.plotly_chart(fig_mes, width="stretch")

st.subheader("Distribución por periodo y confianza")

col_c, col_d = st.columns(2)

with col_c:
    fig_dia_noche = px.pie(
        dia_noche,
        names="periodo",
        values="total_incendios",
        title="Detecciones de día y noche"
    )
    st.plotly_chart(fig_dia_noche, width="stretch")

with col_d:
    fig_confianza = px.bar(
        confianza,
        x="confianza",
        y="total_incendios",
        title="Detecciones por nivel de confianza",
        text="total_incendios"
    )
    st.plotly_chart(fig_confianza, width="stretch")

st.divider()

st.subheader("Modelo K-Means y niveles de riesgo")

st.write(
    "El modelo agrupó las detecciones en 3 clusters usando latitud, longitud, brillo, FRP, confianza y periodo día/noche. "
    "Los niveles Alto, Medio y Bajo son etiquetas exploratorias ordenadas por FRP promedio; no representan probabilidades de incendios futuros."
)

st.dataframe(clusters, width="stretch")

color_riesgo_plot = {
    "Alto": "#d62728",
    "Medio": "#ff7f0e",
    "Bajo": "#1f77b4"
}

fig_clusters = px.bar(
    clusters,
    x="riesgo",
    y="total_incendios",
    color="riesgo",
    color_discrete_map=color_riesgo_plot,
    title="Cantidad de detecciones por nivel de riesgo",
    text="total_incendios",
    category_orders={"riesgo": ["Alto", "Medio", "Bajo"]}
)
st.plotly_chart(fig_clusters, width="stretch")

st.divider()

st.subheader("Mapa de detecciones con clusters de riesgo")

st.write("El mapa consulta 5,000 detecciones reales mediante FastAPI y SQLite.")

riesgo_color = {
    "Alto": [220, 40, 40, 160],
    "Medio": [255, 165, 0, 150],
    "Bajo": [40, 120, 220, 130]
}

puntos["color"] = puntos["riesgo"].map(riesgo_color)

layer = pdk.Layer(
    "ScatterplotLayer",
    data=puntos,
    get_position="[longitude, latitude]",
    get_fill_color="color",
    get_radius=2500,
    pickable=True,
    opacity=0.7
)

view_state = pdk.ViewState(
    latitude=23.6345,
    longitude=-102.5528,
    zoom=4,
    pitch=0
)

tooltip = {
    "html": """
    <b>Riesgo:</b> {riesgo}<br/>
    <b>Cluster:</b> {cluster}<br/>
    <b>FRP:</b> {frp}<br/>
    <b>Brightness:</b> {brightness}<br/>
    <b>Fecha:</b> {acq_date}
    """,
    "style": {"backgroundColor": "black", "color": "white"}
}

st.pydeck_chart(
    pdk.Deck(
        map_style=None,
        initial_view_state=view_state,
        layers=[layer],
        tooltip=tooltip
    )
)

st.divider()

st.subheader("Top 10 días con más detecciones")

st.dataframe(top_dias, width="stretch")

fig_top = px.bar(
    top_dias,
    x="acq_date",
    y="total_incendios",
    title="Top 10 días con más incendios detectados",
    text="total_incendios"
)
st.plotly_chart(fig_top, width="stretch")

st.subheader("Zonas aproximadas con más detecciones")

st.dataframe(zonas, width="stretch")

st.caption("Proyecto final de Big Data | NASA FIRMS + PySpark + SparkML + Streamlit")


# Panel administrativo protegido por una clave independiente
st.sidebar.subheader("Administracion")
clave_admin = st.sidebar.text_input("Clave de administrador", type="password")
if clave_admin:
    with st.sidebar:
        try:
            r = requests.get(
                os.getenv("API_BASE_URL", "http://127.0.0.1:8000") + "/api/admin",
                headers={"X-API-Key": clave_admin}, timeout=15
            )
            if r.status_code in (401, 403):
                st.error("Acceso administrativo no autorizado")
            else:
                r.raise_for_status()
                info = r.json()
                st.success("API operativa")
                st.caption("Ambiente: " + info["ambiente"] + " | Historial acumulado")
                st.metric("Peticiones", info["peticiones"])
                st.metric("Consultas facturables", info["consultas_facturables"])
                st.metric("Errores HTTP", info["errores_http"])
                st.metric("Latencia p95 (ms)", info["p95_ms"] if info["p95_ms"] is not None else "Sin datos")
                st.write("p50 / p99 (ms):", info["p50_ms"], "/", info["p99_ms"])
                st.write("Modelo activo:", info["modelo_activo"].get("version_modelo", "Sin registro"))
                for alerta in info["alertas"]:
                    st.warning(alerta)
                if not info["alertas"]:
                    st.success("Sin alertas registradas")
                st.divider()
                st.subheader("FinOps")
                rf = requests.get(
                    os.getenv("API_BASE_URL", "http://127.0.0.1:8000") + "/api/admin/finops",
                    headers={"X-API-Key": clave_admin}, timeout=15
                )
                rf.raise_for_status()
                fin = rf.json()
                st.caption(fin["mes"] + " | Estimacion de referencia, no factura")
                st.metric("API hoy (MXN estimado)", f"${fin['api_hoy_estimado_mxn']:.6f}")
                st.metric("API mes (MXN estimado)", f"${fin['api_mes_estimado_mxn']:.6f}")
                unitario = fin["costo_unitario_facturable_mxn"]
                st.metric("Costo directo por consulta (estimado)", f"${unitario:.8f}" if unitario is not None else "Sin datos")
                st.metric("Presupuesto mensual (MXN)", f"${fin['presupuesto_mxn']:,.2f}")
                st.caption("Gasto real registrado: " + (f"${fin['gasto_real_registrado_mes_mxn']:,.2f}" if fin['gasto_real_registrado_mes_mxn'] is not None else "No disponible"))
                if fin["alerta_presupuesto"]:
                    st.warning("Umbral de presupuesto alcanzado (importe parcial)")
                else:
                    st.info("Presupuesto: sin alerta por importes conocidos; cobertura incompleta.")
                with st.expander("Costos por componente y cobertura"):
                    st.dataframe(pd.DataFrame(fin["componentes"]), hide_index=True)
                    st.caption(fin["limitacion"])
                st.download_button("Descargar evidencia FinOps", data=json.dumps(fin, indent=2, ensure_ascii=False), file_name="finops_v1.json", mime="application/json")
        except requests.RequestException:
            st.error("No se pudo consultar el estado del sistema")
