"""
crawl.py — OPTIONAL bonus: build a product graph from a live URL.

Given a URL, this uses Playwright to crawl 1-2 levels deep, extract pages
(same-origin links become LEADS_TO edges) and interactive elements
(buttons / inputs / submits become Action nodes via HAS_ACTION), and emit the
SAME JSON schema as demo_product.json so the crawled product drops straight
into visualize.py and generate_tests.py.

It is deliberately defensive — timeouts and try/except everywhere — so a slow
or hostile page never blocks the core demo. Past bugs are not inferred from a
crawl (there's no way to), so the emitted "past_bugs" list is empty; you can
hand-annotate it afterwards.

Default target for a quick test: https://www.saucedemo.com

Usage:
    pip install playwright && playwright install chromium
    python crawl.py [url] [output.json] [--depth N] [--max-pages N]

Then:
    python visualize.py crawled_product.json crawled_graph.html
    python generate_tests.py crawled_product.json crawled_tests.md
"""

from __future__ import annotations

import json
import re
import sys
from collections import deque
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

DEFAULT_URL = "https://www.saucedemo.com"
NAV_TIMEOUT_MS = 15000


def _slug(text: str, fallback: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text or fallback


def _page_id(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/") or "/"
    slug = _slug(f"{path}", "home")
    return f"page_{slug}"


def _same_origin(a: str, b: str) -> bool:
    pa, pb = urlparse(a), urlparse(b)
    return (pa.scheme, pa.netloc) == (pb.scheme, pb.netloc)


def crawl(url: str, depth: int = 1, max_pages: int = 8) -> dict:
    """Crawl up to `depth` levels and `max_pages` pages; return the JSON schema."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit(
            "Playwright is not installed. Run:\n"
            "  pip install playwright && playwright install chromium"
        )

    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    seen_edges: set[tuple] = set()
    visited: set[str] = set()

    def add_node(node_id: str, node_type: str, label: str) -> None:
        if node_id not in nodes:
            nodes[node_id] = {"id": node_id, "type": node_type, "label": label[:60]}

    def add_edge(source: str, target: str, edge_type: str) -> None:
        key = (source, target, edge_type)
        if key not in seen_edges and source in nodes and target in nodes:
            seen_edges.add(key)
            edges.append({"source": source, "target": target, "type": edge_type})

    feature_id = "feature_site"
    root_host = urlparse(url).netloc or "site"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        queue: deque[tuple[str, int]] = deque([(urldefrag(url)[0], 0)])

        while queue and len(visited) < max_pages:
            current, level = queue.popleft()
            if current in visited:
                continue
            visited.add(current)

            try:
                page.goto(current, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001
                print(f"  [skip] {current} ({type(exc).__name__})")
                continue

            try:
                title = page.title() or current
            except Exception:  # noqa: BLE001
                title = current

            src_id = _page_id(current)
            add_node(src_id, "Page", title)
            add_edge(src_id, feature_id, "PART_OF")

            # -- interactive elements -> Action nodes --------------------
            try:
                actions = _extract_actions(page)
            except Exception as exc:  # noqa: BLE001
                print(f"  [warn] could not read actions on {current}: {exc}")
                actions = []

            for label in actions:
                act_id = f"action_{src_id}_{_slug(label, 'element')}"
                add_node(act_id, "Action", label)
                add_edge(src_id, act_id, "HAS_ACTION")
                add_edge(act_id, feature_id, "PART_OF")

            # -- same-origin links -> LEADS_TO edges ---------------------
            if level < depth:
                try:
                    links = _extract_links(page, current)
                except Exception as exc:  # noqa: BLE001
                    print(f"  [warn] could not read links on {current}: {exc}")
                    links = []

                for link in links:
                    if not _same_origin(url, link):
                        continue
                    tgt_id = _page_id(link)
                    add_node(tgt_id, "Page", tgt_id.replace("page_", "").replace("_", " "))
                    add_edge(src_id, tgt_id, "LEADS_TO")
                    add_edge(tgt_id, feature_id, "PART_OF")
                    if link not in visited:
                        queue.append((link, level + 1))

            print(f"  [ok] {current}  ({len(actions)} actions)")

        browser.close()

    add_node(feature_id, "Feature", root_host)

    return {
        "product": f"Crawled: {root_host}",
        "nodes": list(nodes.values()),
        "edges": edges,
        "past_bugs": [],  # crawling can't infer past bugs — annotate by hand
    }


def _extract_actions(page) -> list[str]:
    """Buttons, submit inputs, and named text inputs become Action labels."""
    labels: list[str] = []
    seen: set[str] = set()

    def push(label: str) -> None:
        label = (label or "").strip()
        if label and label.lower() not in seen and len(label) < 60:
            seen.add(label.lower())
            labels.append(label)

    for el in page.query_selector_all("button, input[type=submit], input[type=button]"):
        try:
            push(el.inner_text() or el.get_attribute("value") or el.get_attribute("name"))
        except Exception:  # noqa: BLE001
            continue

    for el in page.query_selector_all("input[type=text], input[type=password], input[type=email]"):
        try:
            name = el.get_attribute("placeholder") or el.get_attribute("name") or el.get_attribute("id")
            if name:
                push(f"Enter {name}")
        except Exception:  # noqa: BLE001
            continue

    return labels[:12]  # keep the graph readable


def _extract_links(page, base_url: str) -> list[str]:
    links: list[str] = []
    for el in page.query_selector_all("a[href]"):
        try:
            href = el.get_attribute("href")
            if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
                continue
            links.append(urldefrag(urljoin(base_url, href))[0])
        except Exception:  # noqa: BLE001
            continue
    return links


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    url = args[0] if args else DEFAULT_URL
    out = args[1] if len(args) > 1 else "crawled_product.json"

    depth = 1
    max_pages = 8
    for i, a in enumerate(sys.argv):
        if a == "--depth" and i + 1 < len(sys.argv):
            depth = int(sys.argv[i + 1])
        if a == "--max-pages" and i + 1 < len(sys.argv):
            max_pages = int(sys.argv[i + 1])

    print(f"Crawling {url} (depth={depth}, max_pages={max_pages}) ...")
    data = crawl(url, depth=depth, max_pages=max_pages)

    Path(out).write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(
        f"[ok] Wrote {Path(out).resolve()}  "
        f"({len(data['nodes'])} nodes, {len(data['edges'])} edges)"
    )
    print("Next:")
    print(f"  python visualize.py {out} crawled_graph.html")
    print(f"  python generate_tests.py {out} crawled_tests.md")


if __name__ == "__main__":
    main()
