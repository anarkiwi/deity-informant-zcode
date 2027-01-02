"""Decode the initial V3 data structures alongside the executable graph."""

from importlib import import_module
import json
from struct import unpack_from


def _strings(program, spans):
    for span in spans:
        if span["kind"] != "text":
            continue
        start = span["address"]
        limit = start + span["length"]
        while start < limit:
            text, end = program.text(start)
            if not start < end <= limit:
                raise ValueError(f"inconsistent decoded text at {start}")
            yield {"address": start, "length": end - start, "text": text}
            start = end


def semantic_data(image, functions):
    """Resolve V3 initial structures using the decoder's story and byte ownership APIs."""
    try:
        program = import_module("dezorkify").Program
        if not hasattr(program, "text"):
            raise ImportError("missing Program.text")
    except ImportError as error:
        raise RuntimeError(
            "V3 data needs the dezorkify Python extension with Program.text. "
            "Install the matching dezorkify source checkout."
        ) from error
    story = program(image, compiled=False)
    info = story.info()
    spans = story.audit()["spans"]
    objects = info["map"]["objects"]
    dictionary = info["map"]["dictionary"]
    count = image[dictionary]
    data = {key: info[key] for key in ("objects", "dictionary", "abbreviations", "map")}
    data.update(
        defaults=unpack_from(">31H", image, objects),
        separators=list(image[dictionary + 1 : dictionary + 1 + count]),
        strings=list(_strings(story, spans)),
        tables=[
            span for span in spans if span["kind"] in ("table", "data", "unexplained")
        ],
        routines=[
            {"name": fn.name, "address": fn.address}
            for fn in functions
            if fn.address is not None
        ],
    )
    if info.get("errors"):
        data["errors"] = info["errors"]
    return json.dumps(data, sort_keys=True, separators=(",", ":"))
