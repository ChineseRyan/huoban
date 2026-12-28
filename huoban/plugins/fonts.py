"""字体插件的桌面受管副本与配置层（内部模块，不暴露 UI/公开 API）。

目录布局：
    <plugin_dir>/config.json
    <plugin_dir>/files/<sha256>.<ext>

默认目录是 %LOCALAPPDATA%\\huoban\\plugins\\fonts\\；环境变量
HUOBAN_FONT_PLUGIN_DIR 可整目录覆盖（测试隔离与网页虚拟 FS 用）。
config.json 固定结构：
    {"version": 1, "roles": {"body": {"name": ..., "sha256": ..., "file": ...}, ...}}
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

import platform_layer
from huoban.fonts import (
    MAX_FONT_BYTES,
    ROLE_ORDER,
    font_problem,
)

CONFIG_VERSION = 1
_FILES_DIR = "files"
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_FILE_RE = re.compile(r"^[0-9a-f]{64}\.(ttf|otf|ttc|otc)$")


def plugin_dir(base_dir: str | Path | None = None) -> Path:
    """插件根目录：显式参数 > HUOBAN_FONT_PLUGIN_DIR > 本机默认目录。"""
    if base_dir is not None:
        return Path(base_dir)
    env = os.environ.get("HUOBAN_FONT_PLUGIN_DIR")
    if env:
        return Path(env)
    local = platform_layer.local_app_data()
    if local is not None:
        return local / "huoban" / "plugins" / "fonts"
    return Path.home() / ".huoban" / "plugins" / "fonts"


def default_plugin_dir() -> Path:
    return plugin_dir()


font_plugin_dir = plugin_dir


def config_path(base_dir: str | Path | None = None) -> Path:
    return plugin_dir(base_dir) / "config.json"


def _empty_config() -> dict:
    return {"version": CONFIG_VERSION, "roles": {}}


def _validate_file_name(record: dict) -> str | None:
    name = record.get("name")
    sha = record.get("sha256")
    file_name = record.get("file")
    if not isinstance(name, str) or not name:
        return "name 缺失"
    if not isinstance(sha, str) or not _SHA_RE.match(sha):
        return "sha256 不合法"
    if not isinstance(file_name, str) or not _SAFE_FILE_RE.match(file_name):
        return "file 字段不合法"
    if not file_name.startswith(sha + "."):
        return "file 与 sha256 不匹配"
    return None


def _normalize_config(raw) -> tuple[dict, str | None]:
    if not isinstance(raw, dict):
        return _empty_config(), "配置不是 JSON 对象"
    if raw.get("version") != CONFIG_VERSION:
        return _empty_config(), f"配置版本不支持（version={raw.get('version')!r}）"
    roles_raw = raw.get("roles")
    if not isinstance(roles_raw, dict):
        return _empty_config(), "roles 不是对象"
    roles: dict[str, dict] = {}
    for role, record in roles_raw.items():
        if role not in ROLE_ORDER:
            continue
        if not isinstance(record, dict):
            return _empty_config(), f"{role} 配置项不是对象"
        problem = _validate_file_name(record)
        if problem:
            return _empty_config(), f"{role} 配置项损坏（{problem}）"
        roles[role] = {
            "name": str(record["name"]),
            "sha256": str(record["sha256"]),
            "file": str(record["file"]),
        }
    return {"version": CONFIG_VERSION, "roles": roles}, None


def read_config(base_dir: str | Path | None = None) -> dict:
    """读取并清洗 config.json；缺失/损坏时返回空配置（不抛异常）。"""
    p = config_path(base_dir)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return _empty_config()
    config, _problem = _normalize_config(raw)
    return config


load_config = read_config


def config_problem(base_dir: str | Path | None = None) -> str | None:
    """返回配置文件缺失(空)/损坏原因；不存在返回 None。"""
    p = config_path(base_dir)
    if not p.exists():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return f"配置文件损坏，读不出来（{exc}）"
    _config, problem = _normalize_config(raw)
    return f"配置文件损坏（{problem}）" if problem else None


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_config(config: dict, base_dir: str | Path | None = None) -> dict:
    """原子写 config.json，返回实际写入的规范化配置。"""
    normalized, problem = _normalize_config(config)
    if problem:
        raise ValueError(problem)
    _atomic_write_json(config_path(base_dir), normalized)
    return normalized


write_config = save_config


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_atomic(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".font-", suffix=".tmp", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out, 1024 * 1024)
        os.replace(tmp_name, dest)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def try_import_font(
    role: str,
    source: str | Path,
    base_dir: str | Path | None = None,
) -> tuple[dict | None, str]:
    """校验并把用户字体复制进受管目录，原子更新 config.json。

    返回 (record, "") 或 (None, 人话原因)。不抛异常给调用方。
    """
    if role not in ROLE_ORDER:
        return None, f"不认识的字体角色：{role}"
    src = Path(source)
    problem = font_problem(src)
    if problem is not None:
        return None, f"字体 {src.name} 无法导入（{problem}）"
    try:
        if src.suffix.lower() in (".ttc", ".otc"):
            from huoban import fonts as fonts_mod

            try:
                sample = "\u3000"
                font = fonts_mod._open_font(src, lazy=True)
                try:
                    chars = fonts_mod._cmap_chars(font) if font is not None else set()
                finally:
                    if font is not None:
                        font.close()
                sample = next(iter(chars), sample)
                fonts_mod._subset_bytes(src, {sample})
            except Exception as exc:  # noqa: BLE001 - 集合字体第 0 面不能子集化时提前拒绝
                return None, f"字体 {src.name} 无法导入（第 0 面不能子集化：{exc}）"
        if src.stat().st_size > MAX_FONT_BYTES:
            return None, f"字体 {src.name} 超过 128 MB 上限"
        sha = _hash_file(src)
        ext = src.suffix.lower().lstrip(".")
        file_name = f"{sha}.{ext}"
        root = plugin_dir(base_dir)
        files_dir = root / _FILES_DIR
        dest = files_dir / file_name
        if not dest.is_file() or _hash_file(dest) != sha:
            _copy_atomic(src, dest)
        config = read_config(base_dir)
        record = {"name": src.name, "sha256": sha, "file": file_name}
        config["roles"][role] = record
        save_config(config, base_dir)
        return dict(record), ""
    except Exception as exc:  # noqa: BLE001 - 导入失败给原因，不炸调用方
        return None, f"字体 {src.name} 导入失败（{exc}）"


def import_font(role: str, source: str | Path, base_dir: str | Path | None = None) -> dict:
    """同 try_import_font，失败抛 ValueError（带明确原因）。"""
    record, problem = try_import_font(role, source, base_dir)
    if record is None:
        raise ValueError(problem)
    return record


add_font = import_font
install_font = import_font


def remove_font(role: str, base_dir: str | Path | None = None) -> bool:
    """从配置里移除一个角色（不删除 files/ 下可能被别的配置引用的文件）。"""
    if role not in ROLE_ORDER:
        return False
    p = config_path(base_dir)
    if not p.is_file():
        return False
    config = read_config(base_dir)
    if role not in config["roles"]:
        return False
    del config["roles"][role]
    save_config(config, base_dir)
    return True


def _resolved_config(
    base_dir: str | Path | None,
    config: dict | None,
) -> tuple[dict | None, str | None]:
    if config is None:
        p = config_path(base_dir)
        if not p.is_file():
            return _empty_config(), None
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            return None, f"字体插件配置文件损坏（{exc}）：所有角色退回系统字体回退链"
    else:
        raw = config
    normalized, problem = _normalize_config(raw)
    if problem:
        return None, f"字体插件配置文件损坏（{problem}）：所有角色退回系统字体回退链"
    return normalized, None


def _resolve_role_copy(root: Path, role: str, record: dict) -> tuple[str | None, str | None]:
    """校验单个角色的受管副本；返回 (路径, 告警)，二者恰有一个非空。"""
    copy_path = root / _FILES_DIR / record["file"]
    try:
        if not copy_path.is_file():
            return None, f"受管字体副本丢失：{record['name']}（{role}）退回系统字体回退链"
        size = copy_path.stat().st_size
        if size <= 0 or size > MAX_FONT_BYTES:
            return None, (
                f"受管字体副本不可用：{record['name']}（{role}，大小 {size} 字节）"
                "退回系统字体回退链"
            )
        actual = _hash_file(copy_path)
    except OSError as exc:
        return None, f"受管字体副本读不出来：{record['name']}（{role}，{exc}）退回系统字体回退链"
    if actual != record["sha256"]:
        return None, f"受管字体副本哈希不符：{record['name']}（{role}）退回系统字体回退链"
    problem = font_problem(copy_path)
    if problem is not None:
        return None, (
            f"受管字体副本不可嵌入：{record['name']}（{role}，{problem}）退回系统字体回退链"
        )
    return str(copy_path), None


def resolve_selection(
    base_dir: str | Path | dict | None = None,
    *,
    config: dict | None = None,
) -> tuple[dict[str, str], list[str]]:
    """把插件配置解析成显式角色选择 `{role: 受管副本路径}` 与告警列表。"""
    if isinstance(base_dir, dict):
        config = base_dir
        base_dir = None
    normalized, error = _resolved_config(base_dir, config)
    if normalized is None:
        return {}, [error] if error else []
    root = plugin_dir(base_dir)
    selection: dict[str, str] = {}
    warnings: list[str] = []
    for role in ROLE_ORDER:
        record = normalized["roles"].get(role)
        if not record:
            continue
        copy_path, warning = _resolve_role_copy(root, role, record)
        if warning:
            warnings.append(warning)
        elif copy_path:
            selection[role] = copy_path
    return selection, warnings


resolve_roles = resolve_selection
resolve_font_roles = resolve_selection
