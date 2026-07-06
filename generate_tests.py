"""
generate_tests.py — the point of the project.

Scripted tests check *steps*. Agentic tests need *product memory* to reason
about intent. This script takes the knowledge graph (pages, actions, flows,
past bugs), serializes it into a compact text context, and asks an LLM to
propose intent-based test scenarios grounded in that memory.

Each scenario is returned as JSON:
    {
      "intent":          "the user goal",
      "why_it_matters":  "why this scenario is worth testing",
      "flow_covered":    "the page/action path it exercises",
      "steps":           ["step 1", "step 2", ...],
      "guards_past_bug": "BUG-1" | null
    }

We require at least one scenario that specifically guards each known past bug.
If the model misses one, we backfill it deterministically so the guarantee
holds regardless.

Output: a clean rich table in the terminal AND generated_tests.md for a writeup.

Provider selection (first available wins):
    1. GEMINI_API_KEY    -> Google Gemini (gemini-2.5-flash)
    2. ANTHROPIC_API_KEY -> Anthropic (claude-haiku-4-5)
    3. neither           -> built-in template generator (zero setup)

If no key is set (or the API call fails) we print a clear message and fall back
to the template generator, so the tool always runs end to end. When you clone
this repo, set your own GEMINI_API_KEY (or ANTHROPIC_API_KEY) for local testing.

Usage:
    python generate_tests.py [product.json] [output.md]
"""

from __future__ import annotations

import json
import os
import sys
from typing import Dict, List, Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from graph_model import ProductGraph, load_graph

GEMINI_MODEL = "gemini-2.5-flash"
ANTHROPIC_MODEL = "claude-haiku-4-5"

# JSON Schema for structured output. Kept within the structured-output subset
# (no minItems/maxLength etc.). guards_past_bug is a string id or null.
SCENARIO_SCHEMA = {
    "type": "object",
    "properties": {
        "scenarios": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "intent": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                    "flow_covered": {"type": "string"},
                    "steps": {"type": "array", "items": {"type": "string"}},
                    "guards_past_bug": {"type": ["string", "null"]},
                },
                "required": [
                    "intent",
                    "why_it_matters",
                    "flow_covered",
                    "steps",
                    "guards_past_bug",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scenarios"],
    "additionalProperties": False,
}

console = Console()


# --------------------------------------------------------------------------
# Prompting
# --------------------------------------------------------------------------

def build_prompt(pg: ProductGraph) -> str:
    context = pg.to_context_text()
    bug_ids = ", ".join(b.id for b in pg.past_bugs) or "(none)"
    return f"""You are an agentic QA engineer. Below is a knowledge graph that is
your MEMORY of a web product: its pages, the actions available on each page,
how pages flow into one another, and the bugs this product has regressed on
before.

Use this memory to design INTENT-BASED test scenarios — tests framed around a
real user goal, not just a click-path. Ground every scenario in the graph:
reference actual pages, actions, and flows.

--- PRODUCT MEMORY ---
{context}
--- END PRODUCT MEMORY ---

Produce 5 to 6 test scenarios. Requirements:
- Cover the primary happy-path flow at least once.
- You MUST include at least one scenario that specifically guards EACH known
  past bug ({bug_ids}). For those, set "guards_past_bug" to the exact bug id
  (e.g. "BUG-1") and make the steps directly re-exercise the conditions that
  caused that bug.
- For scenarios not tied to a past bug, set "guards_past_bug" to null.
- "steps" should be concrete, ordered, and executable by a tester or an agent.

Return only the structured scenarios."""


# --------------------------------------------------------------------------
# LLM path — Gemini (primary) and Anthropic (optional). Both raise on failure
# so the caller can fall back to the template generator.
# --------------------------------------------------------------------------

def generate_with_gemini(pg: ProductGraph) -> List[Dict]:
    """Call Google Gemini with structured JSON output. Returns a list of scenarios."""
    from typing import Optional as _Optional

    from google import genai
    from pydantic import BaseModel

    class _Scenario(BaseModel):
        intent: str
        why_it_matters: str
        flow_covered: str
        steps: List[str]
        guards_past_bug: _Optional[str]

    client = genai.Client()  # reads GEMINI_API_KEY (or GOOGLE_API_KEY) from env
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=build_prompt(pg),
        config={
            "response_mime_type": "application/json",
            "response_schema": list[_Scenario],
        },
    )
    text = response.text
    if not text:
        raise RuntimeError("Gemini returned no text (possibly blocked).")
    data = json.loads(text)
    # response_schema=list[...] yields a top-level JSON array.
    return data if isinstance(data, list) else data.get("scenarios", [])


def generate_with_anthropic(pg: ProductGraph) -> List[Dict]:
    """Call the Anthropic API with structured output. Returns a list of scenarios."""
    import anthropic

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env
    response = client.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=4000,
        messages=[{"role": "user", "content": build_prompt(pg)}],
        output_config={"format": {"type": "json_schema", "schema": SCENARIO_SCHEMA}},
    )
    text = next((b.text for b in response.content if b.type == "text"), "")
    data = json.loads(text)
    return data["scenarios"]


# --------------------------------------------------------------------------
# Template fallback (no API key, or API failure)
# --------------------------------------------------------------------------

def template_scenarios(pg: ProductGraph) -> List[Dict]:
    """Deterministic, graph-derived scenarios so the tool always produces output."""
    flow = [pg.label(p) for p in pg.page_flow()]
    flow_str = " -> ".join(flow) if flow else "the checkout flow"

    scenarios: List[Dict] = []

    # 1. Happy path down the LEADS_TO chain.
    scenarios.append(
        {
            "intent": "Complete a purchase from cart to confirmation",
            "why_it_matters": (
                "The core revenue path. If any hop in the flow breaks, the "
                "product cannot make money."
            ),
            "flow_covered": flow_str,
            "steps": [
                f"Start on {flow[0]}" if flow else "Start on the first page",
                "Proceed through each page in order",
                "Submit payment on the Payment page",
                "Verify the Confirmation page shows an order number and correct total",
            ],
            "guards_past_bug": None,
        }
    )

    # 2. One scenario per known past bug (this is the memory paying off).
    for bug in pg.past_bugs:
        where = pg.label(bug.node_id)
        scenarios.append(
            {
                "intent": f"Guard against regression of {bug.id} on '{where}'",
                "why_it_matters": (
                    f"This product regressed here before: {bug.description}. "
                    "Product memory says re-test it every time."
                ),
                "flow_covered": f"{where} (within the {flow_str} flow)",
                "steps": _steps_for_bug(bug.id, where, bug.description),
                "guards_past_bug": bug.id,
            }
        )

    return scenarios


def _steps_for_bug(bug_id: str, where: str, description: str) -> List[str]:
    desc = description.lower()
    if "coupon" in desc or "total not recalculated" in desc:
        return [
            "Add two items to the cart and note the order total",
            "Apply a valid discount code and confirm the total drops",
            f"Use '{where}' to remove the coupon (or the discounted item)",
            "Assert the order total is recalculated correctly, not left stale",
        ]
    if "expired" in desc or "no error" in desc:
        return [
            f"Open the page that exposes '{where}'",
            "Enter a known-expired discount code",
            "Submit the code",
            "Assert a clear, visible error message is shown (not silent success)",
        ]
    return [
        f"Reproduce the conditions described: {description}",
        f"Exercise '{where}'",
        "Assert the product behaves correctly and does not regress",
    ]


# --------------------------------------------------------------------------
# Coverage guarantee
# --------------------------------------------------------------------------

def ensure_bug_coverage(scenarios: List[Dict], pg: ProductGraph) -> List[Dict]:
    """Backfill a guarding scenario for any past bug the model didn't cover."""
    covered = {
        s.get("guards_past_bug")
        for s in scenarios
        if s.get("guards_past_bug")
    }
    templates = {s["guards_past_bug"]: s for s in template_scenarios(pg) if s["guards_past_bug"]}
    for bug in pg.past_bugs:
        if bug.id not in covered and bug.id in templates:
            scenarios.append(templates[bug.id])
    return scenarios


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_table(scenarios: List[Dict], source: str) -> None:
    table = Table(
        title=f"Intent-based test scenarios  [{source}]",
        show_lines=True,
        header_style="bold cyan",
    )
    table.add_column("#", style="dim", width=3)
    table.add_column("Intent", style="bold", max_width=28)
    table.add_column("Why it matters", max_width=32)
    table.add_column("Flow", max_width=22)
    table.add_column("Steps", max_width=40)
    table.add_column("Guards", justify="center", width=8)

    for i, s in enumerate(scenarios, 1):
        steps = "\n".join(f"{j}. {step}" for j, step in enumerate(s.get("steps", []), 1))
        guards = s.get("guards_past_bug")
        guard_cell = f"[red bold]{guards}[/]" if guards else "[dim]-[/]"
        table.add_row(
            str(i),
            s.get("intent", ""),
            s.get("why_it_matters", ""),
            s.get("flow_covered", ""),
            steps,
            guard_cell,
        )

    console.print(table)


def write_markdown(scenarios: List[Dict], pg: ProductGraph, source: str, out_path: str) -> None:
    lines: List[str] = []
    lines.append(f"# Generated intent-based tests — {pg.name}")
    lines.append("")
    lines.append(f"_Source: {source}. {len(scenarios)} scenarios._")
    lines.append("")
    origin = (
        "an LLM" if source.startswith("LLM") else "the built-in template generator"
    )
    lines.append(
        f"These tests were generated by {origin} using a **knowledge graph as "
        "memory** of the product — its pages, actions, flows, and past bugs. "
        "Scripted tests check steps; here the generator reasons about *intent* and "
        "deliberately guards the things that broke before."
    )
    lines.append("")

    lines.append("## Product memory handed to the model")
    lines.append("")
    lines.append("```")
    lines.append(pg.to_context_text())
    lines.append("```")
    lines.append("")

    lines.append("## Scenarios")
    lines.append("")
    for i, s in enumerate(scenarios, 1):
        guards = s.get("guards_past_bug")
        badge = f" — 🛡 guards `{guards}`" if guards else ""
        lines.append(f"### {i}. {s.get('intent', '')}{badge}")
        lines.append("")
        lines.append(f"**Why it matters:** {s.get('why_it_matters', '')}")
        lines.append("")
        lines.append(f"**Flow covered:** {s.get('flow_covered', '')}")
        lines.append("")
        lines.append("**Steps:**")
        lines.append("")
        for j, step in enumerate(s.get("steps", []), 1):
            lines.append(f"{j}. {step}")
        lines.append("")

    from pathlib import Path

    Path(out_path).write_text("\n".join(lines), encoding="utf-8")
    print(f"[ok] Wrote {Path(out_path).resolve()}")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def _fallback(pg: ProductGraph, exc: Exception):
    """Report an LLM failure and switch to the template generator."""
    console.print(
        Panel(
            f"[yellow]LLM call failed ({type(exc).__name__}: {exc}).[/]\n"
            "Falling back to the built-in template generator.",
            title="Heads up",
            border_style="yellow",
        )
    )
    return template_scenarios(pg), "template fallback (LLM error)"


def main() -> None:
    product = sys.argv[1] if len(sys.argv) > 1 else "demo_product.json"
    out_md = sys.argv[2] if len(sys.argv) > 2 else "generated_tests.md"

    pg = load_graph(product)

    # Provider selection: Gemini first (GEMINI_API_KEY), then Anthropic.
    provider: Optional[str] = None
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        provider = "gemini"
    elif os.environ.get("ANTHROPIC_API_KEY"):
        provider = "anthropic"

    if provider == "gemini":
        try:
            console.print(f"[cyan]Calling {GEMINI_MODEL} with the product graph as context...[/]")
            scenarios = generate_with_gemini(pg)
            source = f"LLM (Gemini {GEMINI_MODEL})"
        except Exception as exc:  # noqa: BLE001 — never let the demo break
            scenarios, source = _fallback(pg, exc)
    elif provider == "anthropic":
        try:
            console.print(f"[cyan]Calling {ANTHROPIC_MODEL} with the product graph as context...[/]")
            scenarios = generate_with_anthropic(pg)
            source = f"LLM ({ANTHROPIC_MODEL})"
        except Exception as exc:  # noqa: BLE001
            scenarios, source = _fallback(pg, exc)
    else:
        console.print(
            Panel(
                "[yellow]No LLM API key found (GEMINI_API_KEY / ANTHROPIC_API_KEY).[/]\n"
                "Using the built-in template-based generator so the tool still runs.\n"
                f"Set [bold]GEMINI_API_KEY[/] (or ANTHROPIC_API_KEY) to have an LLM "
                "write richer, intent-driven scenarios.",
                title="No API key",
                border_style="yellow",
            )
        )
        scenarios = template_scenarios(pg)
        source = "template fallback (no API key)"

    scenarios = ensure_bug_coverage(scenarios, pg)

    render_table(scenarios, source)
    write_markdown(scenarios, pg, source, out_md)

    # Report the guarantee explicitly.
    covered = {s.get("guards_past_bug") for s in scenarios if s.get("guards_past_bug")}
    for bug in pg.past_bugs:
        mark = "[green]covered[/]" if bug.id in covered else "[red]MISSING[/]"
        console.print(f"  past bug {bug.id} ({pg.label(bug.node_id)}): {mark}")


if __name__ == "__main__":
    main()
