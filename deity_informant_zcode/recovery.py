"""Resolve statically named calls without giving up existing code extents."""

from bisect import bisect_right

from deity_informant_ir.layout import Issue


def _roots(image, audit):
    spans = audit["spans"]
    starts = [span["address"] for span in spans]
    for conflict in audit["conflicts"]:
        if conflict["conflict"] != "call" or conflict["ground"] == "stranded":
            continue
        address = conflict["address"]
        if address >= audit["length"] or image[address] > 15:
            continue
        span = spans[bisect_right(starts, address) - 1]
        if span["kind"] in ("unexplained", "text"):
            yield address


def _bytes(fn):
    if fn["address"] is not None:
        yield from range(fn["address"], fn["entry"])
    for op in fn["code"]:
        yield from range(op["pc"], op["next"])


def recover(story, image, audit, listing):
    """Follow direct references omitted by a whole-routine sweep.

    Require a disjoint byte partition. Stronger roots may subsume an existing
    candidate only when they account for every byte the candidate claimed.
    """
    roots = sorted(set(_roots(image, audit)))
    if not roots:
        return []
    discovered = story.disasm(routines=roots, sweep=False)
    records = {r["entry"]: r for r in listing["routines"]}
    owner = {byte: k for k, r in records.items() for byte in _bytes(r)}
    issues = []
    added = set()
    for fn in discovered["routines"]:
        entry = fn["entry"]
        if entry in records and records[entry]["code"] == fn["code"]:
            continue
        cells = list(_bytes(fn))
        covered = set(cells)
        touched = {owner[b] for b in covered if b in owner}
        if len(covered) != len(cells) or any(
            records[k]["basis"] != "candidate"
            or not covered.issuperset(_bytes(records[k]))
            for k in touched
        ):
            issues.append(
                Issue("competing_code", entry, 0, "conflicting direct-call descent")
            )
            continue
        for key in touched:
            del records[key]
        records[entry] = dict(fn, basis="referenced")
        owner.update(dict.fromkeys(covered, entry))
        added.update(o["pc"] for o in fn["code"])
    listing["routines"] = sorted(records.values(), key=lambda r: r["entry"])
    listing["unresolved"].extend(
        i
        for i in discovered["unresolved"]
        if i["pc"] in added and i not in listing["unresolved"]
    )
    listing["errors"].extend(
        i for i in discovered["errors"] if i not in listing["errors"]
    )
    return issues


def remaining(item, regions, starts):
    """Intersect an unexplained range with the surviving data intervals."""
    start = item["address"]
    stop = start + item["length"]
    index = max(0, bisect_right(starts, start) - 1)
    while index < len(regions) and starts[index] < stop:
        a = max(start, starts[index])
        b = min(stop, starts[index] + len(regions[index].content))
        if b > a:
            yield a, b - a
        index += 1
