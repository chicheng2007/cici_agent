"""分层契约：每层只和**相邻的下一层**交互。

    runtime    →  tools, engine, providers(可选注入，不 import)
    providers  →  engine.ports
    engine     →  storage
    tools      →  （无）
    storage    →  （无）

这条测试是架构护栏：以后谁在 runtime 里 `from ..storage import ...`，这里就红。
"""
import ast
import pathlib
import unittest

CICI = pathlib.Path(__file__).resolve().parents[1] / "cici"

#: 每层允许依赖的 cici 包（空集合 = 叶子层）
ALLOWED = {
    "runtime": {"cici.engine", "cici.tools"},
    "providers": {"cici.engine"},
    "engine": {"cici.storage"},
    "storage": set(),
    "tools": set(),
}


def package_deps(pkg: str) -> set[str]:
    out: set[str] = set()
    for p in (CICI / pkg).glob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                if node.level == 1:
                    target = f"cici.{pkg}." + (node.module or "")
                else:
                    target = "cici." + (node.module or "")
                parts = target.split(".")
                if len(parts) >= 2 and parts[1]:
                    dep = f"cici.{parts[1]}"
                    if dep != f"cici.{pkg}":
                        out.add(dep)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("cici."):
                        dep = "cici." + alias.name.split(".")[1]
                        if dep != f"cici.{pkg}":
                            out.add(dep)
    return out


class TestLayers(unittest.TestCase):
    def test_each_layer_only_depends_on_next(self):
        for pkg, allowed in ALLOWED.items():
            with self.subTest(pkg=pkg):
                got = package_deps(pkg)
                self.assertTrue(
                    got <= allowed,
                    f"cici.{pkg} 依赖了 {sorted(got - allowed)}，只允许 {sorted(allowed)}",
                )

    def test_runtime_does_not_touch_storage(self):
        self.assertNotIn("cici.storage", package_deps("runtime"))

    def test_storage_and_tools_are_leaves(self):
        self.assertEqual(package_deps("storage"), set())
        self.assertEqual(package_deps("tools"), set())

    def test_engine_does_not_depend_on_providers(self):
        """引擎只认端口，不认识具体供应商。"""
        self.assertNotIn("cici.providers", package_deps("engine"))

    def test_providers_only_needs_engine_ports(self):
        deps = package_deps("providers")
        self.assertEqual(deps, {"cici.engine"})
        # 更细：只允许 engine.ports
        for p in (CICI / "providers").glob("*.py"):
            tree = ast.parse(p.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level and node.module:
                    if node.module.startswith("engine"):
                        self.assertEqual(node.module, "engine.ports",
                                         f"{p.name} 从 {node.module} 导入，只允许 engine.ports")


if __name__ == "__main__":
    unittest.main()
