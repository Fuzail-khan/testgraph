#!/usr/bin/env bash
# testgraph runner — a make-free alternative that works anywhere bash does.
#
#   ./run.sh demo               build + visualize + generate on the demo graph
#   ./run.sh crawl [url]        crawl a URL, then build + generate from it
#
set -euo pipefail

PYTHON="${PYTHON:-python}"
CMD="${1:-demo}"

case "$CMD" in
  demo)
    PRODUCT="${2:-demo_product.json}"
    echo "== Product memory (context handed to the model) =="
    "$PYTHON" graph_model.py "$PRODUCT"
    echo
    echo "== Rendering interactive graph =="
    "$PYTHON" visualize.py "$PRODUCT" graph.html
    echo
    echo "== Generating intent-based tests =="
    "$PYTHON" generate_tests.py "$PRODUCT" generated_tests.md
    ;;

  crawl)
    URL="${2:-https://www.saucedemo.com}"
    "$PYTHON" crawl.py "$URL" crawled_product.json
    "$PYTHON" visualize.py crawled_product.json crawled_graph.html
    "$PYTHON" generate_tests.py crawled_product.json crawled_tests.md
    ;;

  *)
    echo "usage: ./run.sh [demo|crawl] [product.json|url]" >&2
    exit 1
    ;;
esac
