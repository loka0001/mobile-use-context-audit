"""Convert AndroidControl accessibility trees into uiautomator2-style XML dumps.

AndroidControl (Google Research, 2024) records real screens from real Android
apps as accessibility forests. uiautomator2's dump_hierarchy() is built from the
same accessibility nodes, so each window tree is written out with the attribute
names and value formats uiautomator2 uses. Only nodes visible to the user are
kept, which makes the token counts here conservative.

Usage:
    python convert.py SHARD_PART PROTO_DIR OUT_DIR [--max-screens N]

SHARD_PART may be a truncated download of a gzipped TFRecord shard; reading
stops cleanly at the last complete record.
"""

import argparse
import gzip
import json
import struct
import sys
import zlib
from pathlib import Path
from xml.sax.saxutils import quoteattr

FLAGS = [
    ("checkable", "is_checkable"),
    ("checked", "is_checked"),
    ("clickable", "is_clickable"),
    ("enabled", "is_enabled"),
    ("focusable", "is_focusable"),
    ("focused", "is_focused"),
    ("scrollable", "is_scrollable"),
    ("long-clickable", "is_long_clickable"),
    ("password", "is_password"),
    ("selected", "is_selected"),
    ("visible-to-user", "is_visible_to_user"),
]


def records(path):
    with gzip.open(path, "rb") as f:
        while True:
            try:
                head = f.read(12)
                if len(head) < 12:
                    return
                (n,) = struct.unpack("<Q", head[:8])
                data, tail = f.read(n), f.read(4)
            except (EOFError, OSError, zlib.error):
                return
            if len(data) < n or len(tail) < 4:
                return
            yield data


def b(x):
    return "true" if x else "false"


def node_xml(node, by_id, index, out, depth):
    r = node.bounds_in_screen
    attrs = [
        ("index", str(index)),
        ("text", node.text),
        ("resource-id", node.view_id_resource_name),
        ("class", node.class_name),
        ("package", node.package_name),
        ("content-desc", node.content_description),
    ]
    attrs += [(name, b(getattr(node, field))) for name, field in FLAGS]
    attrs += [
        ("bounds", f"[{r.left},{r.top}][{r.right},{r.bottom}]"),
        ("drawing-order", str(node.drawing_order)),
        ("hint", node.hint_text),
        ("display-id", "0"),
    ]
    pad = "  " * depth
    attr_text = " ".join(f"{k}={quoteattr(v)}" for k, v in attrs)
    kids = [by_id[c] for c in node.child_ids if c in by_id and by_id[c].is_visible_to_user]
    if not kids:
        out.append(f"{pad}<node {attr_text} />")
        return
    out.append(f"{pad}<node {attr_text}>")
    for i, child in enumerate(kids):
        node_xml(child, by_id, i, out, depth + 1)
    out.append(f"{pad}</node>")


def forest_xml(forest):
    out = ["<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>", '<hierarchy rotation="0">']
    for window in forest.windows:
        nodes = list(window.tree.nodes)
        if not nodes:
            continue
        by_id = {n.unique_id: n for n in nodes}
        children = {c for n in nodes for c in n.child_ids}
        roots = [n for n in nodes if n.unique_id not in children and n.is_visible_to_user]
        for i, root in enumerate(roots):
            node_xml(root, by_id, i, out, 1)
    out.append("</hierarchy>")
    return "\n".join(out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("shard", type=Path)
    p.add_argument("proto_dir", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--max-screens", type=int, default=10_000)
    a = p.parse_args()
    sys.path.insert(0, str(a.proto_dir))
    import example_pb2
    from android_env.proto.a11y import android_accessibility_forest_pb2 as forest_pb2

    a.out.mkdir(parents=True, exist_ok=True)
    index, screens = [], 0
    for data in records(a.shard):
        ex = example_pb2.Example()
        ex.ParseFromString(data)
        f = ex.features.feature
        episode = f["episode_id"].int64_list.value[0]
        goal = f["goal"].bytes_list.value[0].decode()
        for step, raw in enumerate(f["accessibility_trees"].bytes_list.value):
            forest = forest_pb2.AndroidAccessibilityForest()
            forest.ParseFromString(raw)
            name = f"ep{episode}_s{step}.xml"
            (a.out / name).write_text(forest_xml(forest))
            packages = sorted({n.package_name for w in forest.windows for n in w.tree.nodes} - {""})
            index.append(dict(file=name, episode=episode, step=step, goal=goal, packages=packages))
            screens += 1
            if screens >= a.max_screens:
                break
        if screens >= a.max_screens:
            break
    (a.out / "index.json").write_text(json.dumps(index, indent=1))
    print(json.dumps({"episodes": len({x["episode"] for x in index}), "screens": screens}))


if __name__ == "__main__":
    main()
