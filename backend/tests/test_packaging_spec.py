"""tsp.spec 打包不变量 — 运行时动态发现的模块必须随冻结产物发布 (issue #459)。

app/extensions/loader.py 用 importlib.import_module + pkgutil.iter_modules 在
运行时发现 app/custom/*, 两条链路对 PyInstaller 静态分析都不可见; tsp.spec
未声明时冻结产物里扩展静默消失(桌面版 AI 对话助手 405, 且无任何日志)。
锁定双声明契约: 
  - hiddenimports(collect_submodules) 进 PYZ —— 保 import_module 可导入; 
  - datas 落盘到 app/custom —— frozen 下 app.__path__ 解析到 _internal/app, 
    保 pkgutil.iter_modules 可枚举(与 fuyao 插件同一处理方式)。
"""

import ast
import re
from pathlib import Path
from xml.etree import ElementTree

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_TEXT = (REPO_ROOT / "packaging" / "tsp.spec").read_text(encoding="utf-8")
# 只断言代码行, 避免被注释里的字样误判为已声明
SPEC_CODE = "\n".join(
    line for line in SPEC_TEXT.splitlines() if not line.lstrip().startswith("#")
)


def test_spec_declares_custom_extensions():
    """app/custom/* 双声明: PYZ 可导入 + 磁盘可枚举, 缺一冻结后扩展静默消失。"""
    assert 'collect_submodules("app.custom")' in SPEC_CODE
    assert '"app/custom"' in SPEC_CODE


def test_spec_carries_strategy_prompts_as_files():
    assert '(str(ROOT / "backend" / "app" / "strategy" / "prompts"), "app/strategy/prompts")' in SPEC_CODE


def test_spec_carries_builtin_strategies_as_files():
    """内置策略按目录扫描加载, 未落盘则冻结包里 0 个内置策略。"""
    assert '(str(ROOT / "backend" / "app" / "strategy" / "builtin"), "app/strategy/builtin")' in SPEC_CODE


def test_spec_carries_external_systems_builtins_json():
    """外部系统内置站点清单按 Path(__file__).with_name 读取, 未落盘则桌面版为 0 站点。"""
    assert (
        '(str(ROOT / "backend" / "app" / "services" / "external_systems_builtins.json"), "app/services")'
        in SPEC_CODE
    )


def _eval_spec_path(node: ast.AST, env: dict[str, Path]) -> Path | None:
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return Path(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1:
        return _eval_spec_path(node.args[0], env)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _eval_spec_path(node.left, env)
        if left is not None and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
            return left / node.right.value
    return None


def _extract_app_data_mappings(spec_text: str, repo_root: Path) -> list[tuple[Path, str]]:
    tree = ast.parse(spec_text, filename="packaging/tsp.spec")
    env: dict[str, Path] = {"ROOT": repo_root}
    mappings: list[tuple[Path, str]] = []
    backend_app = (repo_root / "backend" / "app").resolve()

    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            val = _eval_spec_path(node.value, env)
            if val is not None:
                env[node.targets[0].id] = val
        elif (
            isinstance(node, ast.AugAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "datas"
            and isinstance(node.op, ast.Add)
            and isinstance(node.value, ast.List)
        ):
            for elt in node.value.elts:
                if isinstance(elt, ast.Tuple) and len(elt.elts) == 2:
                    src = _eval_spec_path(elt.elts[0], env)
                    dst_node = elt.elts[1]
                    if src is not None and isinstance(dst_node, ast.Constant) and isinstance(dst_node.value, str):
                        resolved = src.resolve()
                        if resolved == backend_app or backend_app in resolved.parents:
                            mappings.append((resolved, dst_node.value.replace("\\", "/").strip("/")))
    return mappings


def test_spec_covers_all_backend_app_non_py_assets():
    """backend/app/ 下所有非 .py 静态资源必须由 tsp.spec 落盘到 _internal/app/ 对应路径。"""
    backend_app = (REPO_ROOT / "backend" / "app").resolve()
    mappings = _extract_app_data_mappings(SPEC_TEXT, REPO_ROOT)
    assert mappings, "未能从 packaging/tsp.spec 解析出任何 backend/app datas 条目"

    covered: set[Path] = set()
    for src, dst in mappings:
        if src.is_file():
            expected_dst = f"app/{src.parent.relative_to(backend_app).as_posix()}".rstrip("/")
            if src.parent == backend_app:
                expected_dst = "app"
            assert dst == expected_dst, f"{src.relative_to(REPO_ROOT)} 目标路径不匹配: {dst} != {expected_dst}"
            covered.add(src)
        elif src.is_dir():
            expected_dst = f"app/{src.relative_to(backend_app).as_posix()}"
            assert dst == expected_dst, f"{src.relative_to(REPO_ROOT)} 目标目录不匹配: {dst} != {expected_dst}"
            for p in src.rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".py", ".pyc", ".pyo"):
                    covered.add(p.resolve())

    all_assets = {
        p.resolve()
        for p in backend_app.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".py", ".pyc", ".pyo")
    }
    missing = sorted(p.relative_to(backend_app).as_posix() for p in all_assets - covered)
    assert not missing, f"packaging/tsp.spec 遗漏以下 backend/app 非 .py 资源: {missing}"


def test_spec_declares_builtin_plugin_fuyao():
    """fuyao 插件双声明不被回归 (同类动态发现问题, 见 spec 内注释)。"""
    assert "app.plugins.fuyao.provider" in SPEC_CODE
    assert "app/plugins/fuyao" in SPEC_CODE


def test_spec_declares_builtin_plugin_tdx():
    """tdx 插件双声明不被回归 (与 fuyao 同一处理方式; probe 子进程入口也要可导入)。"""
    assert "app.plugins.tdxquant.provider" in SPEC_CODE
    assert "app.plugins.tdxquant.client" in SPEC_CODE
    assert "app.plugins.tdxquant.probe" in SPEC_CODE
    assert '"plugins" / "tdxquant" / "plugin.yaml"' in SPEC_CODE  # 源路径必须指向现存目录


def test_installer_launches_desktop_only_once():
    """重复 postinstall 条目会同时拉起两个桌面后端。"""
    text = (REPO_ROOT / "packaging" / "tsp.iss").read_text(encoding="utf-8")
    section = text.split("[Run]", 1)[1].split("[UninstallRun]", 1)[0]
    launches = [
        line for line in section.splitlines()
        if line.startswith("Filename:") and "{#MyAppExeName}" in line
    ]
    assert len(launches) == 1


def test_installer_deploys_dotnet_config_beside_executable():
    """.NET 只读取 EXE 同目录的配置，放进 _internal 无法解除组件来源限制。"""
    installer = REPO_ROOT / "packaging" / "tsp.iss"
    text = installer.read_text(encoding="utf-8")
    exe_name = re.search(r'#define MyAppExeName\s+"([^"]+)"', text)
    assert exe_name is not None
    config_name = f"{exe_name.group(1)}.config"
    section = text.split("[Files]", 1)[1].split("[Icons]", 1)[0]
    entries = [
        line for line in section.splitlines()
        if line.startswith(f'Source: "{config_name}";')
    ]
    assert len(entries) == 1, "Windows 安装包必须显式携带 EXE 配置文件"
    assert 'DestDir: "{app}";' in entries[0]
    assert "ignoreversion" in entries[0]

    config = ElementTree.parse(installer.parent / config_name)
    assert config.getroot().tag == "configuration"
    setting = config.find("./runtime/loadFromRemoteSources")
    assert setting is not None
    assert setting.get("enabled") == "true"
