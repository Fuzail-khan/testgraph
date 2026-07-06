"""
visualize.py — render a product graph to an interactive graph.html (pyvis).

This is the hero visual. It answers "what does the test agent's memory look
like?" at a glance:

  - Nodes are coloured by type (Page / Action / Feature)
  - Edges are labelled with their relationship (LEADS_TO / HAS_ACTION / PART_OF)
  - Any node with a linked past bug is drawn in red, so the scars of the
    product jump out immediately

The output is a single self-contained HTML file (vis-network is inlined), so
it opens offline with no server and no network.

Usage:
    python visualize.py [product.json] [output.html]
"""

from __future__ import annotations

import sys
from pathlib import Path

from pyvis.network import Network

from graph_model import ProductGraph, load_graph

# Colour by node type. Buggy nodes override to red.
TYPE_COLORS = {
    "Page": "#4C9BE8",     # blue
    "Action": "#5FB878",   # green
    "Feature": "#B07CE8",  # purple
}
BUG_COLOR = "#E4572E"      # red
TYPE_SHAPES = {
    "Page": "box",
    "Action": "ellipse",
    "Feature": "diamond",
}


def build_network(pg: ProductGraph) -> Network:
    net = Network(
        height="750px",
        width="100%",
        directed=True,
        bgcolor="#ffffff",
        font_color="#1a1a1a",
        notebook=False,
        cdn_resources="in_line",  # self-contained HTML, works offline
    )
    net.barnes_hut(spring_length=180, gravity=-12000)

    buggy = pg.buggy_node_ids()

    for node_id, data in pg.graph.nodes(data=True):
        node_type = data.get("type", "Page")
        label = data.get("label", node_id)

        is_buggy = node_id in buggy
        color = BUG_COLOR if is_buggy else TYPE_COLORS.get(node_type, "#888888")

        # Tooltip shows the type and any past bugs anchored to this node.
        title_lines = [f"{label}  ({node_type})"]
        for bug in pg.bugs_for(node_id):
            title_lines.append(f"🐞 {bug.id}: {bug.description}")
        title = "\n".join(title_lines)

        display_label = f"⚠ {label}" if is_buggy else label

        net.add_node(
            node_id,
            label=display_label,
            title=title,
            color=color,
            shape=TYPE_SHAPES.get(node_type, "dot"),
            borderWidth=3 if is_buggy else 1,
            font={"size": 18, "color": "#111111"},
        )

    for source, target, data in pg.graph.edges(data=True):
        edge_type = data.get("type", "")
        net.add_edge(
            source,
            target,
            label=edge_type,
            title=edge_type,
            arrows="to",
            color="#9aa4b2",
            font={"size": 11, "color": "#5a6472", "align": "middle"},
            smooth={"type": "dynamic"},
        )

    return net


def visualize(product_json: str, output_html: str = "graph.html") -> str:
    pg = load_graph(product_json)
    net = build_network(pg)

    out = Path(output_html)
    # Generate the HTML ourselves and write UTF-8. pyvis' write_html() opens the
    # file with the platform default codec (cp1252 on Windows), which throws on
    # the emoji/unicode in our labels and tooltips.
    try:
        html = net.generate_html(notebook=False)
    except TypeError:  # older pyvis signature
        html = net.generate_html()
    out.write_text(html, encoding="utf-8")

    n_nodes = pg.graph.number_of_nodes()
    n_edges = pg.graph.number_of_edges()
    n_bugs = len(pg.past_bugs)
    print(
        f"[ok] Wrote {out.resolve()}  "
        f"({n_nodes} nodes, {n_edges} edges, {n_bugs} past bugs in red)"
    )
    return str(out)


if __name__ == "__main__":
    product = sys.argv[1] if len(sys.argv) > 1 else "demo_product.json"
    output = sys.argv[2] if len(sys.argv) > 2 else "graph.html"
    visualize(product, output)
