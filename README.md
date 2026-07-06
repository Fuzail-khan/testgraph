# testgraph — a knowledge graph as memory for a test agent

**Thesis:** Scripted tests check *steps*. Agentic tests need *product memory*.

A traditional test suite encodes a fixed click-path: "click A, then B, assert C."
It has no idea *why* those steps matter, what else the product can do, or what
broke last time. An agent asked to "test the checkout flow" needs something a
script doesn't have — a model of the product it can reason over.

`testgraph` is a minimal version of that memory. It models a web product as a
**knowledge graph** (pages, actions, flows, and past bugs) and uses that graph
as context to have an LLM write **intent-based** test scenarios — tests framed
around a user goal, grounded in the real structure of the product, and
deliberately guarding the bugs that regressed before.

The concept is the *agentic-QA / knowledge-graph-as-memory* idea: give the model
durable, structured memory of the product instead of re-deriving it from
scratch on every run.

---

## What's in the graph

Built with [networkx](https://networkx.org/):

| Node type | Meaning                          | Example                |
|-----------|----------------------------------|------------------------|
| `Page`    | a screen the user can be on       | Cart, Checkout, Payment |
| `Action`  | something you can do on a page     | Apply Discount Code     |
| `Feature` | a capability pages/actions belong to | Checkout             |

| Edge type    | Meaning                       |
|--------------|-------------------------------|
| `LEADS_TO`   | Page → Page (navigation/flow)  |
| `HAS_ACTION` | Page → Action                  |
| `PART_OF`    | Page/Action → Feature          |

Plus a separate list of **past bugs**, each anchored to a node id. Those are the
scars of the product — and the reason graph-as-memory beats a plain sitemap.

The baked-in [`demo_product.json`](demo_product.json) is a real-shaped
e-commerce checkout flow: `Cart → Checkout → Payment → Confirmation`, with the
actions *Apply Discount Code*, *Remove Item*, *Submit Payment*, and two past
bugs:

1. **BUG-1** — *Order total not recalculated after coupon removal* (on *Remove Item*)
2. **BUG-2** — *Expired discount code shows no error* (on *Apply Discount Code*)

---

## Zero-setup demo

Everything ships working with a baked-in graph. No API key required — the test
generator falls back to a built-in template generator when `ANTHROPIC_API_KEY`
is not set.

```bash
pip install -r requirements.txt

# 1. Build + visualize + generate, all on the demo graph:
make demo          # or: bash run.sh demo
```

That will:

1. Print the graph context (`graph_model.py`)
2. Render the interactive **[graph.html](graph.html)** (`visualize.py`) — the hero visual
3. Generate test scenarios and write **[generated_tests.md](generated_tests.md)** (`generate_tests.py`)

Open `graph.html` in any browser (it's fully self-contained — vis-network is
inlined, no server, works offline). Nodes are coloured by type, edges are
labelled with their relationship, and **any node with a past bug is drawn in
red**.

---

## The files

| File                 | What it does |
|----------------------|--------------|
| `graph_model.py`     | Graph schema (networkx) + `PastBug` + `load_graph()` + serialization to LLM context |
| `demo_product.json`  | Baked-in e-commerce checkout graph with 2 past bugs |
| `visualize.py`       | Renders an interactive `graph.html` with pyvis (the hero visual) |
| `generate_tests.py`  | Serializes the graph and asks an LLM (Gemini `gemini-2.5-flash`, or Anthropic `claude-haiku-4-5`) for intent-based scenarios; prints a rich table and writes `generated_tests.md` |
| `crawl.py`           | **Optional bonus** — crawl a live URL with Playwright and emit the same JSON schema |
| `requirements.txt`   | networkx, pyvis, anthropic, rich, playwright |
| `Makefile` / `run.sh`| `demo` and `crawl` targets |

---

## Running each part on its own

```bash
# Inspect the context the model is given:
python graph_model.py demo_product.json

# Just the visual:
python visualize.py demo_product.json graph.html

# Just the test generation:
python generate_tests.py demo_product.json generated_tests.md
```

### With the LLM (optional — bring your own key)

Set an API key and `generate_tests.py` calls a real model with the graph as
context instead of using the template fallback. **You supply your own key** —
none is bundled. Provider is picked automatically (first key wins):

| Env var             | Provider / model                 |
|---------------------|----------------------------------|
| `GEMINI_API_KEY`    | Google Gemini — `gemini-2.5-flash` (primary) |
| `ANTHROPIC_API_KEY` | Anthropic — `claude-haiku-4-5`    |

```bash
# Gemini (primary)
export GEMINI_API_KEY=...              # PowerShell: $env:GEMINI_API_KEY="..."
python generate_tests.py

# or Anthropic
export ANTHROPIC_API_KEY=sk-ant-...
python generate_tests.py
```

The model is required to produce at least one scenario that specifically guards
**each** known past bug. If it misses one, the tool backfills a guarding
scenario deterministically, so the guarantee always holds. If the API call
fails for any reason, it falls back to the template generator — the demo never
breaks.

---

## Bonus: build a graph from a live site

```bash
pip install playwright && playwright install chromium

make crawl                                   # defaults to https://www.saucedemo.com
# or:
python crawl.py https://www.saucedemo.com crawled_product.json
python visualize.py crawled_product.json crawled_graph.html
python generate_tests.py crawled_product.json crawled_tests.md
```

`crawl.py` walks 1–2 levels, turns same-origin links into `LEADS_TO` edges and
interactive elements into `Action` nodes, and emits the exact same JSON schema
as `demo_product.json`. It's defensive (timeouts + try/except throughout) so it
never blocks the core demo. Past bugs can't be inferred from a crawl, so the
emitted `past_bugs` list is empty — annotate it by hand to give the crawled
product its own memory.

---

## Example generated output

Terminal (rich table) and `generated_tests.md` both contain scenarios like:

> ### Guard against regression of BUG-1 on 'Remove Item' — 🛡 guards `BUG-1`
>
> **Why it matters:** This product regressed here before: Order total not
> recalculated after coupon removal. Product memory says re-test it every time.
>
> **Flow covered:** Remove Item (within the Cart → Checkout → Payment → Confirmation flow)
>
> **Steps:**
> 1. Add two items to the cart and note the order total
> 2. Apply a valid discount code and confirm the total drops
> 3. Use 'Remove Item' to remove the coupon (or the discounted item)
> 4. Assert the order total is recalculated correctly, not left stale

Every past bug gets a dedicated guarding scenario, plus happy-path and
exploratory scenarios derived from the flow.

---

## Credit

The concept — giving an agent a **knowledge graph as durable memory** so it can
write better, intent-driven tests instead of brittle scripted ones — comes from
the broader **agentic-QA / knowledge-graph-as-memory** line of work. `testgraph`
is a small, self-contained demonstration of that idea.
