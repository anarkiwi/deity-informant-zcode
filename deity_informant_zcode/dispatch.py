"""Backward SSA slices and guarded specialization of packed routine calls."""

from collections import defaultdict
from dataclasses import dataclass
from llvm_irbridge import ir

from .packing import routine_terms


@dataclass(frozen=True)
class Target:
    """A packed routine's symbol, default locals and whether it counts arguments."""

    symbol: str
    defaults: tuple[int, ...]
    counted: bool


def catalog(functions, data):
    """Index immutable routine headers using the decoder's argument convention."""
    version = data[0]
    scale, offset = routine_terms(data)
    first = int.from_bytes(data[14:16], "big")
    known = {}
    rejected = {}
    for fn in functions:
        if fn.prop("z.address") is None:
            continue
        address = fn.int_prop("z.address")
        symbol = fn.prop("sym_name")
        packed, rem = divmod(address - offset, scale)
        if not symbol.isascii() or not symbol.isidentifier():
            rejected[symbol] = "unsupported symbol"
        elif rem or not 0 < packed < 65536:
            rejected[symbol] = "not packable"
        elif not first <= address < len(data):
            rejected[symbol] = "mutable or missing header"
        elif data[address] > 15 or (
            version < 5 and address + 2 * data[address] >= len(data)
        ):
            rejected[symbol] = "invalid routine header"
        elif packed in known:
            raise ValueError("ambiguous packed routine")
        else:
            arity = min(data[address], 3 if version == 3 else 7)
            if (
                fn.prop("function_type")
                != "(" + ", ".join(["i16"] * arity) + ") -> i16"
            ):
                rejected[symbol] = "signature differs from routine header"
                continue
            start = address + 1
            defaults = tuple(
                int.from_bytes(data[i : i + 2], "big") if version < 5 else 0
                for i in range(start, start + 2 * arity, 2)
            )
            known[packed] = Target(
                symbol, defaults, any(op.name == "z.arguments" for op in fn.walk())
            )
    return known, rejected


def _address(values, op, base):
    if op.name in ("z.get", "z.set"):
        return base + 2 * (op.int_prop("variable") - 16)
    pair = [values.defs.get(arg) for arg in op.args[-2:]]
    if any(x is None or x.name != "arith.constant" for x in pair):
        return None
    ptr, index = (x.int_prop("value") for x in pair)
    return (ptr + index * (2 if op.name.endswith("w") else 1)) & 65535


def _read(values, load, story, evidence):
    """Follow a complete word definition. Overlaps and opaque calls kill it."""
    base = story.layout["globals_base"]
    at = _address(values, load, base)
    if at is None or not 0 <= at < story.layout["limit"] - 1:
        return None
    if at >= story.layout["dynamic_end"]:
        number = int.from_bytes(story.data[at : at + 2], "big")
        evidence.append({"immutable": at, "word": number})
        return number
    incoming = defaultdict(list)
    for block in values.blocks:
        for dest in block.ops[-1].succs:
            incoming[dest].append(block)
    work = [values.where[id(load)]]
    seen = set()
    writers = set()
    while work:
        block, index = work.pop()
        point = (block.name, index)
        if point in seen:
            continue
        seen.add(point)
        for op in reversed(block.ops[:index]):
            if op.name.startswith(("arith.", "cf.")) or op.name in (
                "z.get",
                "z.loadb",
                "z.loadw",
            ):
                continue
            if op.name not in ("z.set", "z.storeb", "z.storew"):
                evidence.append({"barrier": op.name, "location": op.where})
                return None
            dest = _address(values, op, base)
            if dest is None:
                evidence.append({"alias": op.where, "operation": op.name})
                return None
            width = 1 if op.name == "z.storeb" else 2
            if dest == at and width == 2:
                evidence.append(
                    {"writer": op.where, "address": at, "value": op.args[0]}
                )
                writers.add(op.args[0])
                break
            if dest < at + 2 and dest + width > at:
                evidence.append({"overlap": op.where, "address": dest})
                return None
        else:
            if block is values.blocks[0] or not incoming[block.name]:
                evidence.append({"live_in": at})
                return None
            work.extend((pred, len(pred.ops)) for pred in incoming[block.name])
    return sorted(writers) or None


def targets(values, root, story):
    """Union all incoming alternatives, including cyclic block arguments."""
    work = [root]
    seen, numbers, evidence = set(), set(), []
    while work:
        value = work.pop()
        if value in seen:
            continue
        seen.add(value)
        op = values.defs.get(value)
        edges = values.arg_src.get(value)
        if edges:
            work.extend(term.args[i] for term, i, _ in edges)
        elif op and op.name == "arith.constant":
            numbers.add(op.int_prop("value") & 65535)
        elif op and op.name == "z.pop":
            block, index = values.where[id(op)]
            if not index or block.ops[index - 1].name != "z.push":
                evidence.append({"open_value": value, "source": op.name})
                return None, evidence
            work.append(block.ops[index - 1].args[0])
        elif op and op.name == "arith.select":
            work.extend(op.args[1:])
        elif (
            op
            and op.name in ("z.loadw", "z.get")
            and (result := _read(values, op, story, evidence)) is not None
        ):
            if isinstance(result, int):
                numbers.add(result)
            else:
                work.extend(result)
        else:
            evidence.append(
                {"open_value": value, "source": op.name if op else "parameter"}
            )
            return None, evidence
    return sorted(numbers) or None, evidence


def _call(target, given, n):
    args = [f"%a{i}" for i in range(min(given, len(target.defaults)))]
    lines = []
    for i in range(given, len(target.defaults)):
        args.append(f"%d{n}_{i}")
        lines.append(f"%d{n}_{i} = arith.constant {target.defaults[i]} : i16")
    if target.counted:
        lines.append(f"%count{n} = arith.constant {given} : i16")
        args.insert(0, f"%count{n}")
    types = ", ".join(["i16"] * len(args))
    lines.append(
        f"%v{n} = func.call @{target.symbol}({', '.join(args)}) : ({types}) -> i16"
    )
    lines.append(f"return %v{n} : i16")
    return lines


def _router(name, given, cases, known, residual):
    params = ["%key"] + [f"%a{i}" for i in range(given)]
    signature = ", ".join(x + ": i16" for x in params)
    lines = [f"func.func @{name}({signature}) -> i16 {{"]
    labels = {n: f"^case{n}" for n in cases}
    default = "^other" if residual else labels.pop(cases[0])
    if labels:
        arms = [f"default: {default}"] + [
            f"{n}: {label}" for n, label in labels.items()
        ]
        lines.append("cf.switch %key : i16, [" + ", ".join(arms) + "]")
    else:
        lines.append(f"cf.br {default}")
    if residual:
        lines.append("^other:")
        types = ", ".join(["i16"] * len(params))
        lines.append(
            f"%fallback = func.call @vm_dispatch_{given}({', '.join(params)}) : ({types}) -> i16"
        )
        lines.append("return %fallback : i16")
    for n in cases:
        lines.append(f"^case{n}:")
        if not n:
            lines.extend(["%zero = arith.constant 0 : i16", "return %zero : i16"])
        else:
            lines.extend(_call(known[n], given, n))
    return "\n".join(lines + ["}"])


def specialize(module, story, metadata):
    """Route each dispatch through a switch helper; return helpers and open arities."""
    funcs = module.regions[0][0].ops
    known, rejected = catalog(funcs, story.data)
    universe = (0, *sorted(known))
    sites = []
    routes = {}
    for fn in funcs:
        calls = [op for op in fn.walk() if op.name == "z.dispatch"]
        if not calls:
            continue
        values = ir.Values(fn.regions[0])
        for op in calls:
            domain, evidence = targets(values, op.args[0], story)
            given = len(op.args) - 1
            cases = (
                tuple(n for n in domain if not n or n in known) if domain else universe
            )
            residual = domain is None or len(cases) != len(domain)
            key = (given, cases, residual)
            name = routes.setdefault(key, f"packed_call_{len(routes)}")
            sites.append(
                {
                    "function": fn.prop("sym_name"),
                    "location": op.where,
                    "domain": domain,
                    "evidence": evidence,
                    "route": name,
                }
            )
            op.name = "func.call"
            op.props = "callee = @" + name
            op.attrs = ""
    metadata["dispatch"] = {"sites": sites, "rejected": rejected, "routes": {}}
    helpers = []
    extern = set()
    for (given, cases, residual), name in routes.items():
        if name in metadata["functions"]:
            raise ValueError("dispatch symbol collision")
        if residual:
            extern.add(given)
        helpers.append(_router(name, given, cases, known, residual))
        metadata["functions"][name] = {
            "address": None,
            "basis": "dispatch",
            "undefined_slots": [],
        }
        metadata["dispatch"]["routes"][name] = {
            "given": given,
            "residual": residual,
            "targets": {str(n): known[n].symbol if n else None for n in cases},
        }
    return helpers, extern
