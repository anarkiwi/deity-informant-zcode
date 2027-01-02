"""Keep conditional analysis out of the dispatch proof."""

from copy import deepcopy
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from deity_informant_zcode import audit


def reports(digest):
    """Return a strict report and a conditional one with a target and an obligation."""
    strict = {
        "story": {"sha256": digest},
        "assumes": [],
        "options": {"assume": []},
        "routines": [{"address": 123, "code": [[130, 0, 1]]}],
        "facts": [{"name": "z.storew"}, {"name": "z.dispatch", "targets": []}],
    }
    proposal = deepcopy(strict)
    proposal.update(
        options={"basis": True},
        needs=[{"assumptions": ["BOUNDS"], "proven": False}],
        values=[{"numbers": [23]}],
    )
    proposal["facts"][0]["apart"] = [0]
    proposal["facts"][1].update(targets=[777], needs=0)
    return strict, proposal


def test_compare():
    """Comparison keeps strict and conditional targets apart and rejects bad inputs."""
    strict, proposal = reports("abc")
    result = audit.compare("abc", strict, proposal)
    site = result["sites"][0]
    assert site["strict"] == [] and site["conditional"] == [777]
    assert site["dependencies"]["assumptions"] == ["BOUNDS"]
    assert result["memory"][0]["apart"] == [{"numbers": [23]}]
    with pytest.raises(ValueError, match="image"):
        audit.compare("wrong", strict, proposal)
    strict["assumes"] = ["BOUNDS"]
    with pytest.raises(ValueError, match="strict"):
        audit.compare("abc", strict, proposal)


def test_inventory():
    """Reports whose operations differ, are missing or repeat are rejected."""
    strict, proposal = reports("s")
    proposal["facts"][1]["name"] = "z.set"
    with pytest.raises(ValueError, match="operation mismatch"):
        audit.compare("s", strict, proposal)
    proposal["routines"].clear()
    with pytest.raises(ValueError, match="inventory"):
        audit.compare("s", strict, proposal)
    strict["routines"] *= 2
    with pytest.raises(ValueError, match="duplicate"):
        audit.compare("s", strict, proposal)


def test_pipeline(tmp_path, monkeypatch):
    """The audit analyzes once without assumptions and once tracking dependencies."""
    story = tmp_path / "input"
    story.write_bytes(b"test")
    results = iter(reports(sha256(b"test").hexdigest()))
    options = []

    def pipeline(_promotion, analysis):
        params = dict(analysis.options)
        options.append(params)

        def run(_tools, raw):
            assert raw == "pcode"
            params["facts"].write_text(json.dumps(next(results)), encoding="utf8")

        return SimpleNamespace(run=run)

    monkeypatch.setattr(audit, "decode", lambda *_: "pcode")
    monkeypatch.setattr(audit, "MLIR", SimpleNamespace(module=pipeline, function=str))
    audit.audit(None, story, "decoder")
    assert options[0]["assume"] == "" and options[1]["basis"]
    assert all(p["closed"] for p in options)
