"""Resolve direct targets and object-property callbacks from static references."""

from bisect import bisect_right
from collections import defaultdict

from deity_informant_ir.layout import Issue

from ._packing import routine_terms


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


def recover(story, image, audit, listing, info=None):
    """Prefer a grounded direct reference over a stranded sweep interpretation."""
    roots = set(_roots(image, audit))
    if info:
        roots.update(_table_roots(image, audit, listing, info))
    roots = sorted(roots)
    if not roots:
        return []
    discovered = story.disasm(routines=roots, sweep=False)
    targets = {r["address"] for r in discovered["routines"]}
    records = {r["entry"]: r for r in listing["routines"]}
    owner = {byte: k for k, r in records.items() for byte in _bytes(r)}
    issues = []
    added = set()
    stranded = {r["address"] for r in audit.get("stranded_routines", ())}
    for fn in discovered["routines"]:
        entry = fn["entry"]
        if entry in records and records[entry]["code"] == fn["code"]:
            continue
        cells = list(_bytes(fn))
        covered = set(cells)
        touched = {owner[b] for b in covered if b in owner}
        if any(op.get("call") and op["call"] not in targets for op in fn["code"]):
            issues.append(Issue("competing_code", entry, 0, "invalid direct target"))
            continue
        if len(covered) != len(cells) or any(
            records[k]["basis"] != "candidate"
            or (
                records[k]["address"] not in stranded
                and not covered.issuperset(_bytes(records[k]))
            )
            for k in touched
        ):
            issues.append(
                Issue("competing_code", entry, 0, "conflicting direct-call descent")
            )
            continue
        for key in touched:
            displaced = records.pop(key)
            for byte in _bytes(displaced):
                del owner[byte]
            for byte in sorted(set(_bytes(displaced)) - covered):
                issues.append(
                    Issue("displaced_candidate", byte, 1, "superseded by direct target")
                )
        records[entry] = dict(fn, basis="referenced")
        owner.update(dict.fromkeys(covered, entry))
        added.update(o["pc"] for o in fn["code"])
    listing["routines"] = sorted(records.values(), key=lambda r: r["entry"])
    active = {op["pc"] for fn in records.values() for op in fn["code"]}
    listing["unresolved"] = [
        item for item in listing["unresolved"] if item["pc"] in active
    ]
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


def _words(info):
    for obj in info["objects"] or ():
        for prop in obj["properties"]:
            if len(prop["data"]) == 2:
                yield int.from_bytes(prop["data"], "big")


def _routine(image, packed):
    scale, offset = routine_terms(image)
    return offset + scale * packed if packed else 0


def _table(image, at, end):
    """Read a zero-terminated sequence of word keys with byte-sized lengths."""
    entries = {}
    while at + 2 <= end:
        key = int.from_bytes(image[at : at + 2], "big")
        if not key:
            return set(entries.values())
        if key in entries or at + 3 > end or image[at + 2] != 2:
            break
        entries[key] = _routine(image, int.from_bytes(image[at + 3 : at + 5], "big"))
        at += 5
    return set()


def _table_roots(image, audit, listing, info):
    spans = audit["spans"]
    starts = [s["address"] for s in spans]
    known = {fn["address"] for fn in listing["routines"]}
    named = set(map(int, listing["xrefs"]["strings"]))
    for at in set(_words(info)):
        if not 0 < at < info["map"]["high"]:
            continue
        span = spans[bisect_right(starts, at) - 1]
        if span["kind"] != "data":
            continue
        addresses = _table(image, at, span["address"] + span["length"])
        if (
            not addresses.isdisjoint(known)
            and addresses.isdisjoint(named)
            and all(
                info["map"]["high"] <= target < audit["length"] and image[target] <= 15
                for target in addresses
            )
        ):
            yield from addresses - known


def _property_roots(image, listing, info):
    known = {fn["address"] for fn in listing["routines"]}
    named = set(map(int, listing["xrefs"]["strings"]))
    for word in set(_words(info)):
        addr = _routine(image, word)
        if (
            info["map"]["high"] <= addr < len(image)
            and image[addr] <= 15
            and addr not in named
            and addr not in known
        ):
            yield addr


def _closed(fn, code):
    work = [fn["entry"]]
    seen = {}
    while work:
        pc = work.pop()
        if pc in seen:
            continue
        if pc not in code or pc < fn["entry"]:
            return None
        op = code[pc]
        if any(
            len(fn["locals"]) < operand.get("variable", 0) < 16
            for operand in op["operands"]
        ):
            return None
        if len(fn["locals"]) < (op["store"] or 0) < 16:
            return None
        seen[pc] = op
        work.extend(op["successors"])
    result = dict(fn, code=[seen[k] for k in sorted(seen)], basis="property")
    cells = list(_bytes(result))
    if len(cells) != len(set(cells)):
        return None
    return result


def _dependencies(roots, functions, code, known, occupied):
    """Find complete call subgraphs, removing invalid callees and all their users."""
    users = defaultdict(set)
    pending = list(roots)
    seen = set(known)
    bodies = {}
    invalid = set()
    owner = {}
    while pending:
        address = pending.pop()
        if address in seen:
            continue
        seen.add(address)
        body = _closed(functions[address], code) if address in functions else None
        if not body or not occupied.isdisjoint(_bytes(body)):
            invalid.add(address)
            continue
        bodies[address] = body
        for byte in _bytes(body):
            if byte in owner:
                invalid.update((owner[byte], address))
            owner[byte] = address
        for op in body["code"]:
            if callee := op.get("call"):
                users[callee].add(address)
                pending.append(callee)
    while invalid:
        address = invalid.pop()
        bodies.pop(address, None)
        invalid.update(users.pop(address, ()))
    pending = list(roots)
    while pending:
        if body := bodies.pop(pending.pop(), None):
            yield body
            pending.extend(op["call"] for op in body["code"] if op.get("call"))


def callbacks(story, image, listing, info):
    """Check single-word object properties for closed, disjoint callback bodies."""
    roots = set(_property_roots(image, listing, info))
    if not roots:
        return
    decoded = story.disasm(routines=sorted(roots), sweep=False)
    functions = {fn["address"]: fn for fn in decoded["routines"]}
    code = {o["pc"]: o for fn in functions.values() for o in fn["code"]}
    known = {fn["address"] for fn in listing["routines"]}
    occupied = {b for fn in listing["routines"] for b in _bytes(fn)}
    added = set()
    for body in _dependencies(roots, functions, code, known, occupied):
        listing["routines"].append(body)
        added.update(o["pc"] for o in body["code"])
    listing["routines"].sort(key=lambda fn: fn["entry"])
    listing["unresolved"].extend(i for i in decoded["unresolved"] if i["pc"] in added)
