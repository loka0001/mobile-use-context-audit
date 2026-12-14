"""Download the android_env accessibility protos and compile them for convert.py."""

import subprocess
import sys
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/google-deepmind/android_env/main/android_env/proto/a11y/"
FILES = [
    "android_accessibility_forest",
    "android_accessibility_window_info",
    "android_accessibility_tree",
    "android_accessibility_node_info",
    "android_accessibility_action",
    "android_accessibility_node_info_clickable_span",
    "rect",
]
EXAMPLE = """syntax = "proto3";
package tfmini;
message BytesList { repeated bytes value = 1; }
message FloatList { repeated float value = 1 [packed = true]; }
message Int64List { repeated int64 value = 1 [packed = true]; }
message Feature { oneof kind { BytesList bytes_list = 1; FloatList float_list = 2; Int64List int64_list = 3; } }
message Features { map<string, Feature> feature = 1; }
message Example { Features features = 1; }
"""


def main(out):
    a11y = out / "android_env" / "proto" / "a11y"
    a11y.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        with urllib.request.urlopen(BASE + name + ".proto") as r:
            (a11y / f"{name}.proto").write_bytes(r.read())
    (out / "example.proto").write_text(EXAMPLE)
    protos = ["example.proto"] + [f"android_env/proto/a11y/{n}.proto" for n in FILES]
    subprocess.run(
        [sys.executable, "-m", "grpc_tools.protoc", "-I.", "--python_out=.", *protos],
        cwd=out,
        check=True,
    )


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "proto"))
