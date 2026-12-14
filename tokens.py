"""Token cost of the UI hierarchy that Cortex sends on every step.

Each screen goes through mobile-use's own parser
(minitap.mobile_use.clients.ui_automator_client._parse_hierarchy_xml_to_elements)
and is serialized three ways:

  current   json.dumps(elements, indent=2, ensure_ascii=False), as Cortex does
  compact   the same JSON without indentation
  defaults  compact, and attributes equal to their default ("false" or empty)
            are omitted, as is accessibilityText when it repeats content-desc

The third form is lossless: expand() rebuilds the original elements exactly and
every screen is checked. Tokens are counted with o200k_base, the tokenizer of
the default Cortex model in llm-config.defaults.jsonc (gpt-5).
"""

import argparse
import json
import statistics
from pathlib import Path

import tiktoken
from minitap.mobile_use.clients.ui_automator_client import _parse_hierarchy_xml_to_elements

PREFIX = "Here is the UI hierarchy:\n"
BOOLEAN = {
    "checkable",
    "checked",
    "clickable",
    "enabled",
    "focusable",
    "focused",
    "scrollable",
    "long-clickable",
    "password",
    "selected",
    "visible-to-user",
}


def strip_defaults(element):
    out = {}
    for key, value in element.items():
        if key == "accessibilityText" and value == element.get("content-desc"):
            continue
        if value in ("", "false"):
            continue
        out[key] = value
    return out


def expand(element, keys):
    """Inverse of strip_defaults for an element that originally had `keys`."""
    out = {}
    for key in keys:
        if key in element:
            out[key] = element[key]
        elif key == "accessibilityText":
            out[key] = element.get("content-desc", "")
        elif key in BOOLEAN:
            out[key] = "false"
        else:
            out[key] = ""
    return out


def forms(elements):
    current = json.dumps(elements, indent=2, ensure_ascii=False)
    compact = json.dumps(elements, ensure_ascii=False, separators=(",", ":"))
    stripped = [strip_defaults(e) for e in elements]
    for original, small in zip(elements, stripped, strict=True):
        if expand(small, list(original)) != original:
            raise AssertionError("default stripping lost information")
    defaults = json.dumps(stripped, ensure_ascii=False, separators=(",", ":"))
    return {"current": current, "compact": compact, "defaults": defaults}


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * (len(values) - 1) + 0.5))]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("screens", type=Path, help="folder of uiautomator XML dumps")
    p.add_argument("--price", type=float, default=1.25, help="USD per million input tokens")
    p.add_argument("--out", type=Path, default=Path("results/tokens.json"))
    a = p.parse_args()
    enc = tiktoken.get_encoding("o200k_base")
    rows = []
    for path in sorted(a.screens.glob("*.xml")):
        elements = _parse_hierarchy_xml_to_elements(path.read_text())
        counts = {k: len(enc.encode(PREFIX + v)) for k, v in forms(elements).items()}
        rows.append(dict(file=path.name, elements=len(elements), **counts))
    summary = {"screens": len(rows), "tokenizer": "o200k_base", "usd_per_million": a.price}
    for k in ("elements", "current", "compact", "defaults"):
        vals = [r[k] for r in rows]
        summary[k] = dict(
            median=statistics.median(vals),
            mean=statistics.fmean(vals),
            p90=pct(vals, 0.9),
            max=max(vals),
            total=sum(vals),
        )
    for k in ("compact", "defaults"):
        summary[f"{k}_saving"] = 1 - summary[k]["total"] / summary["current"]["total"]
    per_call = summary["current"]["mean"] - summary["defaults"]["mean"]
    summary["tokens_saved_per_cortex_call"] = per_call
    summary["usd_saved_per_1000_cortex_calls"] = per_call * 1000 * a.price / 1e6
    a.out.parent.mkdir(exist_ok=True)
    a.out.write_text(json.dumps({"summary": summary, "screens": rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
