"""
graph_model.py — the knowledge graph that gives a test agent "product memory".

We model a web product as a directed graph using networkx:

  Node types
    - Page     : a screen the user can be on (Cart, Checkout, ...)
    - Action   : something the user can do on a page (Apply Discount Code, ...)
    - Feature  : a product capability that pages/actions belong to (Checkout)

  Edge types
    - LEADS_TO   : Page  -> Page    (navigation / flow order)
    - HAS_ACTION : Page  -> Action  (an action available on a page)
    - PART_OF    : Page/Action -> Feature

  Past bugs
    A separate list of PastBug items, each linked to a node id. These are the
    scars of the product — the things that broke before and should never break
    silently again. They are what make graph-as-memory more than a sitemap.

The same JSON schema loaded here is also what crawl.py emits, so a crawled
product drops straight into the rest of the pipeline.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

import networkx as nx

NODE_TYPES = ("Page", "Action", "Feature")
EDGE_TYPES = ("LEADS_TO", "HAS_ACTION", "PART_OF")


@dataclass
class PastBug:
    """A previously observed defect, anchored to a node in the graph."""

    id: str
    node_id: str
    description: str


@dataclass
class ProductGraph:
    """A product modelled as a graph plus the memory of its past bugs."""

    name: str
    graph: nx.DiGraph
    past_bugs: List[PastBug] = field(default_factory=list)

    # -- lookups ---------------------------------------------------------

    def label(self, node_id: str) -> str:
        return self.graph.nodes[node_id].get("label", node_id)

    def node_type(self, node_id: str) -> str:
        return self.graph.nodes[node_id].get("type", "Page")

    def nodes_of_type(self, node_type: str) -> List[str]:
        return [n for n, d in self.graph.nodes(data=True) if d.get("type") == node_type]

    def buggy_node_ids(self) -> set:
        """Node ids that have at least one linked past bug (drawn in red)."""
        return {b.node_id for b in self.past_bugs}

    def bugs_for(self, node_id: str) -> List[PastBug]:
        return [b for b in self.past_bugs if b.node_id == node_id]

    # -- flow reconstruction --------------------------------------------

    def page_flow(self) -> List[str]:
        """Best-effort ordered list of pages following LEADS_TO edges."""
        leads_to = nx.DiGraph()
        for u, v, d in self.graph.edges(data=True):
            if d.get("type") == "LEADS_TO":
                leads_to.add_edge(u, v)
        if leads_to.number_of_nodes() == 0:
            return self.nodes_of_type("Page")
        try:
            return list(nx.topological_sort(leads_to))
        except nx.NetworkXUnfeasible:  # cycle — fall back to raw page list
            return self.nodes_of_type("Page")

    # -- serialization for the LLM --------------------------------------

    def to_context_text(self) -> str:
        """
        Serialize the graph + past bugs into a compact, human-readable context
        block. This is the "memory" we hand to the LLM as grounding.
        """
        lines: List[str] = [f"PRODUCT: {self.name}", ""]

        flow = self.page_flow()
        pretty_flow = " -> ".join(self.label(p) for p in flow)
        lines.append(f"PAGE FLOW (LEADS_TO): {pretty_flow}")
        lines.append("")

        lines.append("PAGES AND THEIR ACTIONS (HAS_ACTION):")
        for page in flow:
            actions = [
                v
                for _, v, d in self.graph.out_edges(page, data=True)
                if d.get("type") == "HAS_ACTION"
            ]
            if actions:
                pretty = ", ".join(self.label(a) for a in actions)
            else:
                pretty = "(no actions)"
            lines.append(f"  - {self.label(page)}: {pretty}")
        lines.append("")

        features = self.nodes_of_type("Feature")
        if features:
            lines.append("FEATURES (PART_OF):")
            for feat in features:
                members = [
                    u
                    for u, _, d in self.graph.in_edges(feat, data=True)
                    if d.get("type") == "PART_OF"
                ]
                pretty = ", ".join(self.label(m) for m in members)
                lines.append(f"  - {self.label(feat)}: {pretty}")
            lines.append("")

        lines.append("KNOWN PAST BUGS (memory — these regressed before):")
        if self.past_bugs:
            for b in self.past_bugs:
                where = self.label(b.node_id)
                lines.append(f"  - {b.id} on '{where}': {b.description}")
        else:
            lines.append("  (none recorded)")

        return "\n".join(lines)


def load_graph(path: str | Path) -> ProductGraph:
    """Load a product graph from a demo_product.json-style file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))

    graph = nx.DiGraph()
    for node in data.get("nodes", []):
        node_type = node.get("type", "Page")
        if node_type not in NODE_TYPES:
            node_type = "Page"
        graph.add_node(
            node["id"],
            type=node_type,
            label=node.get("label", node["id"]),
        )

    for edge in data.get("edges", []):
        edge_type = edge.get("type", "LEADS_TO")
        if edge_type not in EDGE_TYPES:
            continue
        # Skip edges to/from unknown nodes so a messy crawl can't crash us.
        if edge["source"] not in graph or edge["target"] not in graph:
            continue
        graph.add_edge(edge["source"], edge["target"], type=edge_type)

    past_bugs = [
        PastBug(id=b["id"], node_id=b["node_id"], description=b["description"])
        for b in data.get("past_bugs", [])
        if b.get("node_id") in graph
    ]

    return ProductGraph(
        name=data.get("product", "Unnamed Product"),
        graph=graph,
        past_bugs=past_bugs,
    )


if __name__ == "__main__":
    import sys

    src = sys.argv[1] if len(sys.argv) > 1 else "demo_product.json"
    pg = load_graph(src)
    print(pg.to_context_text())
