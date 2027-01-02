"""The package decodes instructions and exports layouts. It neither lifts nor compiles."""

import ast
from pathlib import Path

from deity_informant_ir import Provider
import deity_informant_zcode

PACKAGE = Path(deity_informant_zcode.__file__).parent
FORBIDDEN = {"llvm_irbridge", "deity_informant_emitc", "deity_informant", "subprocess"}
TOOLS = ("mlir-opt", "mlir-translate", "clang", "gcc", "dezorkify ")
PUBLIC = {
    "assembly",
    "corpus",
    "host",
    "layout_ir",
    "literal",
    "provider",
    "reference",
    "survey",
}


def _trees():
    for path in sorted(PACKAGE.glob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf8"))


def _imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module
        elif (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", "") == "import_module"
        ):
            yield from (
                arg.value for arg in node.args[:1] if isinstance(arg, ast.Constant)
            )


def test_package_imports_no_lifter_compiler_or_process():
    """Package imports no lifter compiler or process."""
    found = {
        (path.name, name)
        for path, tree in _trees()
        for name in _imports(tree)
        if name.split(".")[0] in FORBIDDEN
    }
    assert not found


def test_tests_and_tools_import_no_lifter_or_compiler():
    """Tests and tools import no lifter or compiler."""
    roots = [Path(__file__).parent, Path(__file__).parents[1] / "tools"]
    found = {
        (path.name, name)
        for root in roots
        for path in sorted(root.glob("*.py"))
        for name in _imports(ast.parse(path.read_text(encoding="utf8")))
        if name.split(".")[0] in FORBIDDEN - {"subprocess"}
    }
    assert not found


def _strings(tree):
    """String constants that are not documentation."""
    documented = (ast.Module, ast.ClassDef, ast.FunctionDef)
    skipped = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, documented) and ast.get_docstring(node) is not None
    }
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skipped
        ):
            yield node.value


def test_package_names_no_compiler_tool():
    """Package names no compiler tool."""
    found = {
        (path.name, text)
        for path, tree in _trees()
        for text in _strings(tree)
        if any(tool in text for tool in TOOLS)
    }
    assert not found


def test_dezorkify_is_used_through_its_python_package_in_named_modules():
    """Dezorkify is used through its python package in named modules."""
    users = {
        path.stem
        for path, tree in _trees()
        if any(name.split(".")[0] == "dezorkify" for name in _imports(tree))
    }
    assert users == {"layout_ir", "reference"}


def test_public_modules_and_names():
    """Public modules and names."""
    modules = {path.stem for path, _ in _trees() if not path.stem.startswith("_")}
    assert modules == PUBLIC
    assert set(deity_informant_zcode.__all__) == {
        *("Z3", "Z4", "Z5", "Z7", "Z8", "ZMachine"),
        *("assemble", "choices", "encode", "layout_ir"),
    }
    assert all(
        hasattr(deity_informant_zcode, name) for name in deity_informant_zcode.__all__
    )


def test_every_version_is_a_stateless_provider():
    """Every version is a stateless provider."""
    versions = [getattr(deity_informant_zcode, f"Z{n}") for n in (3, 4, 5, 7, 8)]
    for kind in versions:
        assert issubclass(kind, deity_informant_zcode.ZMachine) and issubclass(
            kind, Provider
        )
        assert deity_informant_zcode.ZMachine.of(kind.version) is kind
        assert kind.address_bits == 24 and kind.register_bytes and kind.fetch_bytes
