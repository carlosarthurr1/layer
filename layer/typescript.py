"""Parse TypeScript blobs with Layer's own compiler, without loading the project."""

import json
import os
from pathlib import Path

from .store import Refused, call

EXTENSIONS = (".ts", ".tsx", ".mts", ".cts")
HELPER = Path(__file__).resolve().with_suffix(".cjs")


def process(files: dict[str, list[bytes]]) -> dict[str, bytes]:
    """Validate single blobs and resolve base/head/tip triples in one compiler run."""
    if not files:
        return {}
    requests = []
    for path, blobs in files.items():
        try:
            requests.append([path, [blob.decode() for blob in blobs]])
        except UnicodeDecodeError as e:
            raise Refused(f"Invalid TypeScript encoding in {path}") from e
    env = os.environ.copy()
    env.pop("NODE_OPTIONS", None)
    env.pop("NODE_PATH", None)
    try:
        output = call(
            [env.get("LAYER_NODE") or "node", HELPER],
            data=json.dumps(requests).encode(),
            env=env,
        )
    except OSError as e:
        raise Refused("TypeScript requires Node on PATH or in LAYER_NODE") from e
    try:
        merged = {path: text.encode() for path, text in json.loads(output)}
    except (ValueError, TypeError, AttributeError) as e:
        raise Refused("Invalid TypeScript compiler response") from e
    if merged.keys() != {path for path, blobs in files.items() if len(blobs) == 3}:
        raise Refused("Incomplete TypeScript compiler response")
    return merged
