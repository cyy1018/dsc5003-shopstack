#!/usr/bin/env python3
"""Render ER diagram (Chen notation) and 3-tier architecture diagram."""
import os

import graphviz

os.makedirs("report/figures", exist_ok=True)


def er_diagram() -> None:
    g = graphviz.Digraph("ER", format="png")
    g.attr(rankdir="LR", bgcolor="white", fontname="Helvetica",
           nodesep="0.55", ranksep="1.0")
    g.attr("node", fontname="Helvetica", fontsize="11")

    def entity(name, attrs, key):
        label = "«entity»\\n" + name
        g.node(name, label=label, shape="box", style="filled,bold",
               fillcolor="#dbeafe", color="#1e40af", margin="0.15,0.08")
        for a in attrs:
            an = f"{name}.{a}"
            style = "filled"
            fill = "#fef9c3" if a == key else "#f8fafc"
            lab = f"<<u>{a}</u>>" if a == key else a
            g.node(an, label=lab, shape="ellipse", style=style,
                   fillcolor=fill, color="#64748b", fontsize="10")
            g.edge(name, an, arrowhead="none", color="#94a3b8")

    def rel(name, e1, e2, card1, card2, attrs=()):
        g.node(name, label=name, shape="diamond", style="filled",
               fillcolor="#fce7f3", color="#be185d", width="1.1", height="0.7")
        g.edge(e1, name, label=card1, arrowhead="none", color="#334155")
        g.edge(name, e2, label=card2, arrowhead="none", color="#334155")
        for a in attrs:
            an = f"{name}.{a}"
            g.node(an, label=a, shape="ellipse", style="filled",
                   fillcolor="#f8fafc", color="#64748b", fontsize="10")
            g.edge(name, an, arrowhead="none", color="#94a3b8")

    entity("CUSTOMER", ["customer_id", "name", "email", "phone",
                        "city", "country", "registered_at"], "customer_id")
    entity("ORDERS", ["order_id", "order_date", "status",
                      "total_amount"], "order_id")
    entity("PRODUCT", ["product_id", "sku", "name", "unit_price",
                       "stock_qty", "created_at"], "product_id")
    entity("CATEGORY", ["category_id", "name", "description"], "category_id")
    entity("PAYMENT", ["payment_id", "method", "amount", "paid_at"], "payment_id")

    rel("places", "CUSTOMER", "ORDERS", "1", "N")
    rel("contains", "ORDERS", "PRODUCT", "1", "M",
        attrs=["quantity", "unit_price (snapshot)"])
    rel("belongs to", "PRODUCT", "CATEGORY", "N", "1")
    rel("settled by", "ORDERS", "PAYMENT", "1", "0..1")

    g.render("report/figures/er_diagram", cleanup=True)
    print("wrote report/figures/er_diagram.png")


def architecture() -> None:
    g = graphviz.Digraph("arch", format="png")
    g.attr(rankdir="TB", bgcolor="white", fontname="Helvetica",
           nodesep="0.4", ranksep="0.55")
    g.attr("node", fontname="Helvetica", fontsize="11", style="filled",
           color="#334155")

    with g.subgraph(name="cluster_ui") as c:
        c.attr(label="Presentation tier", style="rounded,filled",
               fillcolor="#eff6ff", fontname="Helvetica", color="#bfdbfe")
        c.node("ui", "Single-page dashboard\n(HTML / CSS / vanilla JS + Chart.js)\n"
                     "Analytics · Orders · Place Order · Products · Customers",
               shape="box", fillcolor="white")

    with g.subgraph(name="cluster_app") as c:
        c.attr(label="Application tier", style="rounded,filled",
               fillcolor="#f0fdf4", color="#bbf7d0")
        c.node("api", "Flask REST API (Python)\n"
                      "· JSON endpoints for CRUD + analytics\n"
                      "· order placement as one ACID transaction\n"
                      "· parameterised SQL (injection-safe)\n"
                      "· per-request timing for evaluation",
               shape="box", fillcolor="white")

    with g.subgraph(name="cluster_db") as c:
        c.attr(label="Data tier", style="rounded,filled",
               fillcolor="#fff7ed", color="#fed7aa")
        c.node("db", "SQLite 3 relational database (WAL mode)\n"
                     "6 tables in 3NF · PK/FK + CHECK constraints\n"
                     "8 secondary B-tree indexes · 1 view\n"
                     "real Olist dataset: 99,441 orders · 102k items\n"
                     "32,951 products · 99,441 customers",
               shape="cylinder", fillcolor="white")

    g.edge("ui", "api", label="HTTP / JSON (fetch)", color="#334155")
    g.edge("api", "db", label="SQL via sqlite3 driver", color="#334155")
    g.render("report/figures/architecture", cleanup=True)
    print("wrote report/figures/architecture.png")


if __name__ == "__main__":
    er_diagram()
    architecture()
