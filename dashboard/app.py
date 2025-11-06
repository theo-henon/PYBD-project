import datetime
import logging

import dash
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.express as px
import plotly.graph_objs as go
import sqlalchemy
from dash import Input, Output, State, callback, dash_table, dcc, html

# Configuration du logger
logging.basicConfig(level=logging.INFO)

DATABASE_URI = "timescaledb://ricou:monmdp@db:5432/bourse"
engine = sqlalchemy.create_engine(DATABASE_URI)

app = dash.Dash(
    __name__,
    title="Dashboard Boursorama",
    suppress_callback_exceptions=True,
    external_stylesheets=[dbc.themes.ZEPHYR],
)
server = app.server


# Stocker les symboles existants
def load_symbol():
    query = "SELECT DISTINCT symbol FROM companies ORDER BY symbol;"
    df = pd.read_sql_query(query, engine)
    stock_options = [{"label": symbol, "value": symbol} for symbol in df["symbol"]]
    return stock_options


def get_top_5_stocks_by_volume(start_date, end_date):
    query = """
    SELECT 
        c.name AS company_name, 
        SUM(d.volume) AS total_volume, 
        AVG(d.close) AS average_price, 
        SUM(d.close * d.volume) AS total_value
    FROM daystocks d
    JOIN companies c ON d.cid = c.id
    WHERE d.date BETWEEN %s AND %s
    GROUP BY d.cid, c.name
    ORDER BY total_volume DESC
    LIMIT 5;
    """
    return pd.read_sql_query(query, engine, params=(start_date, end_date))


def calculate_bollinger_bands(df, window=5, num_std=2):
    """Calculer les Bandes de Bollinger pour un DataFrame donné."""
    rolling_mean = df["close"].rolling(window=window).mean()
    rolling_std = df["close"].rolling(window=window).std()

    upper_band = rolling_mean + (rolling_std * num_std)
    lower_band = rolling_mean - (rolling_std * num_std)

    return rolling_mean, upper_band, lower_band


# Sidebar layout
sidebar = html.Div(
    [
        html.H2("Menu", className="display-4"),
        html.Hr(),
        dbc.Nav(
            [
                dbc.NavLink("Array", href="/", active="exact"),
                dbc.NavLink("SQL Query", href="/sql-query", active="exact"),
                dbc.NavLink("Actions Graph", href="/graph1", active="exact"),
                dbc.NavLink("Bollinger Bands", href="/graph2", active="exact"),
                dbc.NavLink("Leaderboard", href="/leaderboard", active="exact"),
            ],
            vertical=True,
            pills=True,
        ),
    ],
    style={"width": "18rem", "padding": "20px"},
)

content = html.Div(id="page-content")

app.layout = dbc.Container(
    [
        dcc.Location(id="url", refresh=False),
        dbc.Row(
            dbc.Col(
                html.H1(
                    "Bousorama Dashboard", className="text-center text-primary mb-4"
                ),
                width=12,
            )
        ),
        dbc.Row(
            [
                dbc.Col(sidebar, lg=3, md=4, sm=12),
                dbc.Col(content, lg=9, md=8, sm=12),
            ]
        ),
    ],
    fluid=True,
    style={"backgroundColor": "#f8f9fa"},
)


@app.callback(
    Output("page-content", "children"),
    [Input("url", "pathname")],
)
def render_page_content(pathname):
    if pathname == "/":
        return html.Div(
            [
                html.H3("Vue Données Brutes"),
                html.Div(
                    [
                        html.Label("Sélectionnez le symbole de l'action:"),
                        dcc.Dropdown(
                            id="stats-symbol-input",
                            options=load_symbol(),
                            value="AAPL",  # default value
                            multi=False,
                            searchable=True,
                            placeholder="Sélectionnez un symbole d'action",
                        ),
                    ],
                    style={"padding": "20px", "width": "40%"},
                ),
                html.Div(
                    [
                        html.Label("Sélectionnez la plage de dates:"),
                        dcc.DatePickerRange(
                            id="stats-date-picker-range",
                            start_date="2019-01-01",
                            end_date="2023-12-31",
                            display_format="YYYY-MM-DD",
                        ),
                    ],
                    style={"padding": "20px", "width": "40%"},
                ),
                dcc.Loading(
                    id="loading-stats",
                    type="circle",
                    children=dash_table.DataTable(id="stats-table"),
                ),
            ]
        )

    elif pathname == "/sql-query":
        return dcc.Loading(
            id="loading-sql",
            type="circle",
            children=dbc.Card(
                dbc.CardBody(
                    [
                        html.H3("SQL Query Execution"),
                        dcc.Textarea(
                            id="sql-query-text",
                            value="SELECT * FROM table WHERE condition;",
                            style={"width": "100%", "height": 200},
                        ),
                        html.Button(
                            "Execute", id="execute-query", n_clicks=0, className="mt-2"
                        ),
                        html.Div(id="query-result", className="mt-2"),
                    ]
                ),
                className="mt-3",
            ),
        )
    elif pathname == "/graph1":
        return html.Div(
            [
                html.Div(
                    [
                        html.H3("Action View"),
                        html.Label("Select Stock Symbol:"),
                        dcc.Dropdown(
                            id="graph1-symbol-input",
                            options=load_symbol(),
                            value=["AAPL"],
                            multi=True,
                            searchable=True,
                            placeholder="Select stock symbols",
                        ),
                        html.Label("Select Date Range:"),
                        dcc.DatePickerRange(
                            id="graph1-date-picker-range",
                            start_date="2019-01-01",
                            end_date="2023-12-31",
                            display_format="YYYY-MM-DD",
                        ),
                        html.Label("Select Graph Type:"),
                        dcc.Dropdown(
                            id="graph1-graph-options-selector",
                            options=[
                                {"label": "Line Chart", "value": "line"},
                                {"label": "Candlestick Chart", "value": "candlestick"},
                                {"label": "Logarithmic Scale", "value": "log"},
                            ],
                            value="line",
                            clearable=False,
                        ),
                    ],
                    style={"padding": "20px"},
                ),
                dcc.Loading(
                    id="loading-action-graph",
                    type="circle",
                    children=[dcc.Graph(id="action-graph")],
                ),
            ]
        )

    elif pathname == "/graph2":
        return html.Div(
            [
                html.H3("Visualisation avec Bandes de Bollinger"),
                html.Div(
                    [
                        html.Label("Sélectionnez le symbole de l'action :"),
                        dcc.Dropdown(
                            id="symbol-input",
                            options=load_symbol(),
                            value="AAPL",  # Default value for demonstration
                            searchable=True,
                            placeholder="Sélectionnez un symbole d'action",
                        ),
                        html.Label("Sélectionnez la plage de dates :"),
                        dcc.DatePickerRange(
                            id="date-picker-range",
                            start_date="2019-01-01",
                            end_date="2023-12-31",
                            display_format="YYYY-MM-DD",
                        ),
                    ],
                    style={"padding": "20px"},
                ),
                dcc.Loading(
                    id="loading-bollinger",
                    type="circle",
                    children=[dcc.Graph(id="bollinger-graph")],
                ),
            ]
        )

    elif pathname == "/leaderboard":
        return html.Div(
            [
                html.H3("Leaderboard - Top 5 des actions les plus vendues"),
                dcc.DatePickerRange(
                    id="leaderboard-date-picker-range",
                    start_date="2019-01-01",
                    end_date="2023-12-31",
                    display_format="YYYY-MM-DD",
                ),
                dcc.Loading(
                    id="loading-leaderboard",
                    type="circle",
                    children=html.Div(id="leaderboard-content"),
                ),
            ]
        )

    return dbc.Card(
        dbc.CardBody(
            [
                html.H1("404: Not found", className="text-danger"),
                html.Hr(),
                html.P(f"The pathname {pathname} was not recognised..."),
            ]
        ),
        className="mt-3",
    )


@app.callback(
    Output("query-result", "children"),
    [Input("execute-query", "n_clicks")],
    [State("sql-query-text", "value")],
)
def run_query(n_clicks, query):
    if n_clicks > 0:
        try:
            result_df = pd.read_sql_query(query, engine)
            return html.Pre(result_df.to_string())
        except Exception as e:
            return html.Pre(f"Erreur: {str(e)}")
    return "Entrez une requête et appuyez sur Exécuter."


@app.callback(
    Output("stats-table", "data"),
    Output("stats-table", "columns"),
    [
        Input("stats-symbol-input", "value"),
        Input("stats-date-picker-range", "start_date"),
        Input("stats-date-picker-range", "end_date"),
    ],
)
def update_stats_table(symbol, start_date, end_date):
    if symbol and start_date and end_date:
        query = f"""
    SELECT date, MIN(low) AS Min, MAX(high) AS Max, AVG(open) AS Debut, AVG(close) AS Fin,
           AVG(mean) AS Moyenne, AVG(std) AS Ecart_Type
    FROM daystocks
    WHERE cid = (SELECT id FROM companies WHERE symbol = '{symbol}')
          AND date BETWEEN '{start_date}' AND '{end_date}'
    GROUP BY date
    ORDER BY date;
    """
        df = pd.read_sql_query(query, engine)

        if df.empty:
            return [], []
        columns = [{"name": i, "id": i} for i in df.columns]
        data = df.to_dict("records")

        return data, columns
    return [], []


@app.callback(
    Output("action-graph", "figure"),
    [
        Input("graph1-symbol-input", "value"),
        Input("graph1-date-picker-range", "start_date"),
        Input("graph1-date-picker-range", "end_date"),
        Input("graph1-graph-options-selector", "value"),
    ],
)
def update_graph1(selected_symbols, start_date, end_date, graph_option):
    traces = []
    graph_title = "Graphique"
    colors = px.colors.qualitative.Plotly

    used_colors = set()
    color_pairs = []
    for i in range(len(selected_symbols)):
        available_colors = [color for color in colors if color not in used_colors]
        if len(available_colors) < 2:
            used_colors.clear()
            available_colors = colors.copy()
        increasing_color, decreasing_color = available_colors[:2]
        used_colors.update([increasing_color, decreasing_color])
        color_pairs.append((increasing_color, decreasing_color))

    for i, symbol in enumerate(selected_symbols):
        query = """
            SELECT date, open, high, low, close
            FROM daystocks
            WHERE cid = (SELECT id FROM companies WHERE symbol = %s)
              AND date BETWEEN %s AND %s
            ORDER BY date ASC;
        """
        df = pd.read_sql_query(query, engine, params=(symbol, start_date, end_date))

        if graph_option == "candlestick":
            increasing_color, decreasing_color = color_pairs[i]
            traces.append(
                go.Candlestick(
                    x=df["date"],
                    open=df["open"],
                    high=df["high"],
                    low=df["low"],
                    close=df["close"],
                    name=symbol,
                    increasing_line_color=increasing_color,
                    decreasing_line_color=decreasing_color,
                    increasing_fillcolor=increasing_color,
                    decreasing_fillcolor=decreasing_color,
                )
            )
        else:
            traces.append(
                go.Scatter(
                    x=df["date"],
                    y=df["close"],
                    mode="lines",
                    name=symbol,
                    line=dict(color=colors[i % len(colors)]),
                )
            )

        graph_title = (
            f"Montant total échangé pour {symbol}"
            if len(selected_symbols) == 1
            else "Montant total échangé pour plusieurs symboles"
        )

    fig = go.Figure(data=traces)
    fig.update_layout(
        title=graph_title,
        xaxis_title="Date",
        yaxis_title="Montant total échangé",
        plot_bgcolor="white",
        paper_bgcolor="lightgrey",
        font=dict(family="Arial, sans-serif", size=12, color="#000"),
        yaxis_type="log" if graph_option == "log" else "linear",
    )
    return fig


@app.callback(
    Output("bollinger-graph", "figure"),
    [
        Input("symbol-input", "value"),
        Input("date-picker-range", "start_date"),
        Input("date-picker-range", "end_date"),
    ],
)
def update_graph2(symbol, start_date, end_date):
    if symbol and start_date and end_date:
        query = f"""
            SELECT date, open, high, low, close
            FROM daystocks
            WHERE cid = (SELECT id FROM companies WHERE symbol = '{symbol}')
            AND date BETWEEN '{start_date}' AND '{end_date}'
            ORDER BY date ASC;
        """
        df = pd.read_sql_query(query, engine, params=(symbol, start_date, end_date))

        if df.empty:
            return go.Figure()

        rolling_mean, upper_band, lower_band = calculate_bollinger_bands(df)

        # Préparation des données pour la zone ombrée
        dates_combined = pd.concat([df["date"], df["date"].iloc[::-1]])
        values_combined = pd.concat([upper_band, lower_band.iloc[::-1]])

        # Création de la figure
        fig = go.Figure()

        # Ajout des chandeliers pour le cours de l'action
        fig.add_trace(
            go.Candlestick(
                x=df["date"],
                open=df["open"],
                high=df["high"],
                low=df["low"],
                close=df["close"],
                name="Cours",
                increasing_line_color="cyan",
                decreasing_line_color="gray",
            )
        )

        # Ajout de la zone ombrée entre la bande supérieure et inférieure
        fig.add_trace(
            go.Scatter(
                x=dates_combined,
                y=values_combined,
                fill="toself",
                fillcolor="rgba(68, 68, 68, 0.3)",
                line=dict(color="rgba(255,255,255,0)"),
                showlegend=False,
                name="Bandes",
            )
        )

        # Ajout de la ligne pour la moyenne mobile (SMA)
        fig.add_trace(
            go.Scatter(
                x=df["date"],
                y=rolling_mean,
                mode="lines",
                name="Moyenne mobile (SMA)",
                line=dict(color="blue", width=2),
            )
        )

        fig.update_layout(
            title=f"Bandes de Bollinger pour {symbol}",
            xaxis_title="Date",
            yaxis_title="Prix",
            xaxis_rangeslider_visible=False,
            plot_bgcolor="white",
            paper_bgcolor="lightgrey",
        )

        return fig


@app.callback(
    Output("leaderboard-content", "children"),
    [
        Input("leaderboard-date-picker-range", "start_date"),
        Input("leaderboard-date-picker-range", "end_date"),
    ],
)
def update_leaderboard(start_date, end_date):
    if start_date and end_date:
        df = get_top_5_stocks_by_volume(start_date, end_date)
        if not df.empty:
            df["total_volume"] = df["total_volume"].apply(lambda x: f"{x:,}")
            df["average_price"] = df["average_price"].apply(lambda x: f"{x:,.3f}")
            df["total_value"] = df["total_value"].apply(lambda x: f"{x:,.3f}")

            # Apply padding to the first column header
            table_header = [
                html.Thead(
                    html.Tr(
                        [
                            (
                                html.Th(
                                    col,
                                    style={
                                        "font-weight": "bold",
                                        "padding-left": "10px",
                                    },
                                )
                                if i == 0
                                else html.Th(col, style={"font-weight": "bold"})
                            )
                            for i, col in enumerate(df.columns)
                        ]
                    )
                )
            ]

            rows = []
            for index, row in df.iterrows():
                rows.append(
                    html.Tr(
                        [
                            (
                                html.Td(row[col], style={"padding-left": "10px"})
                                if i == 0
                                else html.Td(row[col])
                            )
                            for i, col in enumerate(df.columns)
                        ]
                    )
                )

            table_body = [html.Tbody(rows)]
            table = dbc.Table(
                table_header + table_body,
                striped=True,
                bordered=True,
                hover=True,
                responsive=True,
            )

            return table
        else:
            return html.Div("No data available for the selected date range.")
    return html.Div("Please select a date range.")


if __name__ == "__main__":
    app.run_server(debug=True)
