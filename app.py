from flask import Flask, render_template, request, redirect, url_for, flash
import numpy as np
import numpy_financial as npf
import pandas as pd
import json
import plotly.graph_objects as go
from math import isclose

# Plotly
import plotly
import plotly.graph_objs as go
import plotly.io as pio

app = Flask(__name__)
app.secret_key = "cambiar_esta_clave"  # cambia por una clave segura

# ---------- Funciones financieras ----------
def npv(rate, cashflows):
    try:
        return float(npf.npv(rate, cashflows))
    except Exception:
        return None

def irr(cashflows):
    try:
        r = float(npf.irr(cashflows))
        if np.isnan(r):
            return None
        return r
    except Exception:
        return None

def benefit_cost_ratio(rate, cashflows):
    if rate is None:
        r = 0.0
    else:
        r = rate
    discounted = [cf / ((1 + r) ** t) for t, cf in enumerate(cashflows)]
    total_benefits = sum(x for x in discounted if x > 0)
    total_costs = -sum(x for x in discounted if x < 0)
    if isclose(total_costs, 0.0):
        return float('inf') if total_benefits > 0 else None
    return total_benefits / total_costs

def payback_period(cashflows):
    cum = 0.0
    for t, cf in enumerate(cashflows):
        cum += cf
        # payback medido desde inversión inicial negativa en t=0
        if cum >= 0 and t > 0:
            return t
    return None

# Clasificación de indicadores
def classify_van(van):
    if van is None:
        return "Indeterminado", "No hay datos suficientes."
    if van > 0:
        return "Rentable", "El VAN es positivo: el valor presente de ingresos excede a los costos."
    elif isclose(van, 0.0, abs_tol=1e-6):
        return "Neutral", "VAN cercano a cero: el proyecto recupera exactamente la tasa de descuento."
    else:
        return "No rentable", "El VAN es negativo: el proyecto no cubre la tasa de descuento."

def classify_tir(tir, rate):
    if tir is None:
        return "Indeterminado", "No fue posible calcular la TIR con los flujos proporcionados."
    if rate is None:
        return "Indeterminado", "No se especificó una tasa de comparación."
    if tir > rate:
        return "Rentable", f"La TIR ({tir:.2%}) es mayor que la tasa de descuento ({rate:.2%})."
    elif isclose(tir, rate, rel_tol=1e-3):
        return "Neutral", f"La TIR ({tir:.2%}) es aproximadamente igual a la tasa de descuento."
    else:
        return "No rentable", f"La TIR ({tir:.2%}) es menor que la tasa de descuento ({rate:.2%})."

def classify_bc(bc):
    if bc is None:
        return "Indeterminado", "No hay costos o hay división por cero."
    if bc > 1:
        return "Rentable", "El valor presente de beneficios excede el de los costos (BC > 1)."
    elif isclose(bc, 1.0, rel_tol=1e-3):
        return "Neutral", "BC ≈ 1: beneficios igualan costos."
    else:
        return "No rentable", "BC < 1: beneficios no cubren costos."

# ---------- Indicadores adicionales ----------

# Índice de Rentabilidad (IR)
def calculate_ir(van, investment):
    if investment == 0:
        return None
    return van / investment

# Periodo de Recuperación de la Inversión (PRI)
def calculate_pri(cashflows):
    cum = 0.0
    if len(cashflows) == 0 or cashflows[0] >= 0:
        return 0.0  # inversión ya recuperada o no hay inversión
    inv = -cashflows[0]  # inversión inicial positiva
    for t in range(1, len(cashflows)):
        cum += cashflows[t]
        if cum >= inv:
            prev_cum = cum - cashflows[t]
            pri = (t-1) + (inv - prev_cum)/cashflows[t]
            return round(pri, 2)  # días exactos
    return None  # no se recupera inversión en periodo analizado


# ---------- Rutas ----------
@app.route("/", methods=["GET", "POST"])
def index():
    # Página principal: formulario para precios, inversión y número de días.
    return render_template("index.html")

@app.route("/build_table", methods=["POST"])
def build_table():
    # Recibe precios, inversión y número de días -> muestra la tabla para ingreso día a día
    try:
        price_choco = float(request.form.get("price_choco", "0"))
        price_queque = float(request.form.get("price_queque", "0"))
        days = int(request.form.get("days", "0"))
        investment = float(request.form.get("investment", "0"))
    except Exception as e:
        flash("Valores inválidos. Revisa los campos.", "danger")
        return redirect(url_for("index"))

    if days <= 0:
        flash("Ingresa un número de días mayor a 0.", "danger")
        return redirect(url_for("index"))

    # Renderizar una página con la tabla de días (inputs en arrays)
    return render_template("day_table.html",
                           price_choco=price_choco,
                           price_queque=price_queque,
                           days=days,
                           investment=investment)

@app.route("/calculate", methods=["POST"])
def calculate():
    # Leer datos diarios (vienen como listas)
    try:
        price_choco = float(request.form.get("price_choco", 0))
        price_queque = float(request.form.get("price_queque", 0))
        investment = float(request.form.get("investment", 0))
        rate_percent = float(request.form.get("rate", 10))
        rate = rate_percent / 100.0

        qty_choco_list = request.form.getlist("qty_choco[]")
        qty_queque_list = request.form.getlist("qty_queque[]")
        cost_ing_list = request.form.getlist("cost_ing[]")
        cost_serv_list = request.form.getlist("cost_serv[]")
        cost_ins_list = request.form.getlist("cost_ins[]")
        gastos_list = request.form.getlist("gastos[]")

        # convertir a floats y validar longitudes iguales
        n = len(qty_choco_list)
        if not (len(qty_queque_list) == n == len(cost_ing_list) == len(cost_serv_list) == len(cost_ins_list) == len(gastos_list)):
            flash("Error: las listas de días no tienen la misma longitud.", "danger")
            return redirect(url_for("index"))

        # Construir arrays numéricos
        qty_choco = [float(x or 0) for x in qty_choco_list]
        qty_queque = [float(x or 0) for x in qty_queque_list]
        cost_ing = [float(x or 0) for x in cost_ing_list]
        cost_serv = [float(x or 0) for x in cost_serv_list]
        cost_ins = [float(x or 0) for x in cost_ins_list]
        gastos = [float(x or 0) for x in gastos_list]
    except Exception as e:
        flash("Error al leer datos del formulario. Revisa los valores.", "danger")
        return redirect(url_for("index"))

    days = n

    # Calcular ingresos, egresos y flujos por día
    ingresos = []
    egresos = []
    flujos = []
    for i in range(days):
        ingreso = price_choco * qty_choco[i] + price_queque * qty_queque[i]
        costo = cost_ing[i] + cost_serv[i] + cost_ins[i]
        egreso = costo + gastos[i]
        flujo = ingreso - egreso
        ingresos.append(ingreso)
        egresos.append(egreso)
        flujos.append(flujo)

    # Vector de flujos para indicadores: inversión inicial en t=0 si >0
    cashflows = []
    if investment and investment != 0:
        cashflows.append(-abs(investment))  # t=0 (negativo)
        for f in flujos:
            cashflows.append(f)
    else:
        # si no hay inversión inicial, asumimos que los flujos comienzan en t=0
        # pero convención financiera suele esperar inversión en t=0, aquí lo dejamos así:
        cashflows = flujos.copy()

    # Calcular indicadores
    van = npv(rate, cashflows)
    tir_value = irr(cashflows)
    bc = benefit_cost_ratio(rate, cashflows)
    # Calcular IR y PRI
    ir = calculate_ir(van, investment)
    pri = calculate_pri(cashflows)

    payback = payback_period(cashflows)

    van_class, van_expl = classify_van(van)
    tir_class, tir_expl = classify_tir(tir_value, rate)
    bc_class, bc_expl = classify_bc(bc)

    # Preparar dataframes y gráficos
    df = pd.DataFrame({
        "t": list(range(len(cashflows))),
        "cashflow": cashflows
    })

    # Gráfica 1: barras de flujos (usa to_plotly_json => dict)

     
 

# --- NUEVA GRÁFICA 9: Heatmap general ---
    heat_data = [ingresos, egresos, flujos]

    fig9 = go.Figure(data=go.Heatmap(
        z=heat_data,
        x=list(range(1, days+1)),
        y=["Ingresos", "Egresos", "Flujo"]
    ))

    fig9.update_layout(
        title="Mapa de calor: Ingresos, Egresos y Flujos"
    )

    graph9 = fig9.to_plotly_json()


    # --- NUEVA GRÁFICA 3: Ingresos vs Egresos por día ---
    fig3 = go.Figure()
    fig3.add_bar(name='Ingresos', x=list(range(1, days+1)), y=ingresos)
    fig3.add_bar(name='Egresos', x=list(range(1, days+1)), y=egresos)

    fig3.update_layout(
        barmode='group',
        title="Comparación diaria: Ingresos vs Egresos",
        xaxis_title="Día",
        yaxis_title="Monto"
    )

    graph3 = fig3.to_plotly_json()

    # --- NUEVA GRÁFICA 4: Flujos diarios (ganancia/perdida) ---
    colors = ['green' if f >= 0 else 'red' for f in flujos]

    fig4 = go.Figure()
    fig4.add_bar(
        x=list(range(1, days+1)),
        y=flujos,
        marker_color=colors
    )

    fig4.update_layout(
        title="Flujo de caja diario (verde = positivo, rojo = negativo)",
        xaxis_title="Día",
        yaxis_title="Flujo"
    )

    graph4 = fig4.to_plotly_json()

    # Paquete de resultados para la plantilla
    results = {
        "cashflows": cashflows,
        "van": van,
        "tir": tir_value,
        "bc": bc,
        #"payback": payback,
        "ir": ir,
        "pri": pri,
        "van_class": van_class,
        "van_expl": van_expl,
        "tir_class": tir_class,
        "tir_expl": tir_expl,
        "bc_class": bc_class,
        "bc_expl": bc_expl,
        "ingresos": ingresos,
        "egresos": egresos,
        "flujos": flujos,
    }

    # Enviar todo al template
    return render_template("results.html",
                           results=results,
                           graph9=graph9,
                           graph3=graph3,
                           graph4=graph4,
                           price_choco=price_choco,
                           price_queque=price_queque,
                           investment=investment,
                           days=days)

#if __name__ == "__main__":
 #   app.run(debug=True)
if __name__ == "__main__":
    app.run()