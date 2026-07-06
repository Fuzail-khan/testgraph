# testgraph — convenience targets
#
#   make demo   -> build + visualize + generate on the baked-in demo graph
#   make crawl  -> crawl a live URL, then build + generate from it
#
# Override defaults, e.g.:
#   make crawl URL=https://example.com

PYTHON      ?= python
PRODUCT     ?= demo_product.json
GRAPH_HTML  ?= graph.html
TESTS_MD    ?= generated_tests.md

URL         ?= https://www.saucedemo.com
CRAWL_JSON  ?= crawled_product.json
CRAWL_HTML  ?= crawled_graph.html
CRAWL_MD    ?= crawled_tests.md

.PHONY: demo crawl install clean

install:
	$(PYTHON) -m pip install -r requirements.txt

demo:
	@echo "== Product memory (context handed to the model) =="
	$(PYTHON) graph_model.py $(PRODUCT)
	@echo ""
	@echo "== Rendering interactive graph =="
	$(PYTHON) visualize.py $(PRODUCT) $(GRAPH_HTML)
	@echo ""
	@echo "== Generating intent-based tests =="
	$(PYTHON) generate_tests.py $(PRODUCT) $(TESTS_MD)

crawl:
	$(PYTHON) crawl.py $(URL) $(CRAWL_JSON)
	$(PYTHON) visualize.py $(CRAWL_JSON) $(CRAWL_HTML)
	$(PYTHON) generate_tests.py $(CRAWL_JSON) $(CRAWL_MD)

clean:
	rm -f $(GRAPH_HTML) $(TESTS_MD) $(CRAWL_JSON) $(CRAWL_HTML) $(CRAWL_MD)
