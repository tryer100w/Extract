"""应用配置管理 - 从 YAML 文件加载配置."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.logger import get_logger

logger = get_logger(__name__)


class ConfigError(Exception):
    """配置错误基础异常类."""

    def __init__(self, message: str, error_type: str, solution: str):
        super().__init__(message)
        self.error_type = error_type
        self.solution = solution


class ConfigFileNotFoundError(ConfigError):
    """配置文件不存在时抛出."""

    def __init__(self, config_path: Path):
        message = f"配置文件未找到: {config_path}"
        error_type = "CONFIG_FILE_NOT_FOUND"
        solution = f"请检查配置文件是否存在于: {config_path}\n" \
                   f"可以通过复制模板或运行初始化脚本来创建."
        super().__init__(message, error_type, solution)


class ConfigFileReadError(ConfigError):
    """配置文件无法读取时抛出."""

    def __init__(self, config_path: Path, cause: Exception):
        message = f"读取配置文件失败: {config_path}\n" \
                  f"原因: {str(cause)}"
        error_type = "CONFIG_FILE_READ_ERROR"
        solution = f"请检查文件权限，确保文件可读.\n" \
                   f"文件路径: {config_path}"
        super().__init__(message, error_type, solution)


class ConfigParseError(ConfigError):
    """配置文件 YAML 格式无效时抛出."""

    def __init__(self, config_path: Path, cause: Exception):
        message = f"解析配置文件失败: {config_path}\n" \
                  f"原因: {str(cause)}"
        error_type = "CONFIG_PARSE_ERROR"
        solution = f"请检查配置文件中的 YAML 语法.\n" \
                   f"常见问题: 缺少冒号、缩进不正确、无效的特殊字符.\n" \
                   f"文件路径: {config_path}"
        super().__init__(message, error_type, solution)


class ConfigDependencyError(ConfigError):
    """缺少必要依赖时抛出."""

    def __init__(self, dependency: str):
        message = f"缺少必要的依赖 '{dependency}'."
        error_type = "CONFIG_DEPENDENCY_ERROR"
        solution = f"请安装必要的依赖:\n" \
                   f"pip install {dependency}"
        super().__init__(message, error_type, solution)


class ConfigKeyError(ConfigError):
    """缺少必要配置项时抛出."""

    def __init__(self, key_path: str):
        message = f"缺少必要的配置项: {key_path}"
        error_type = "CONFIG_KEY_ERROR"
        solution = f"请在 config.yaml 中添加缺失的配置项:\n" \
                   f"  {key_path.replace('.', ': ')}"
        super().__init__(message, error_type, solution)


class ConfigTypeError(ConfigError):
    """配置值类型错误时抛出."""

    def __init__(self, key_path: str, expected_type: str, actual_value: Any):
        message = f"配置项 '{key_path}' 的类型不正确.\n" \
                  f"期望类型: {expected_type}, 实际类型: {type(actual_value).__name__} ({actual_value!r})"
        error_type = "CONFIG_TYPE_ERROR"
        solution = f"请修正 config.yaml 中的值类型:\n" \
                   f"  {key_path.replace('.', ': ')}: <{expected_type}>"
        super().__init__(message, error_type, solution)


def load_config(config_path: Path) -> dict[str, Any]:
    """从 YAML 文件加载配置.

    参数:
        config_path: YAML 配置文件路径.

    返回:
        包含配置的字典.

    异常:
        ConfigFileNotFoundError: 配置文件不存在时抛出.
        ConfigFileReadError: 配置文件无法读取时抛出.
        ConfigParseError: 配置文件 YAML 格式无效时抛出.
        ConfigDependencyError: 缺少必要依赖（PyYAML）时抛出.
    """
    if not config_path.exists():
        raise ConfigFileNotFoundError(config_path)

    try:
        import yaml
    except ImportError:
        raise ConfigDependencyError("pyyaml")

    try:
        content = config_path.read_text(encoding="utf-8")
    except Exception as exc:
        raise ConfigFileReadError(config_path, exc) from exc

    try:
        config = yaml.safe_load(content)
        if config is None:
            return {}
        if not isinstance(config, dict):
            raise ConfigParseError(config_path, ValueError("配置文件必须包含 YAML 字典"))
        return config
    except yaml.YAMLError as exc:
        raise ConfigParseError(config_path, exc) from exc
    except Exception as exc:
        raise ConfigParseError(config_path, exc) from exc


def resolve_config_path(base_dir: Path, raw_path: str) -> Path:
    """如果路径不是绝对路径，则相对于基础目录解析.

    参数:
        base_dir: 解析相对路径的基础目录.
        raw_path: 要解析的路径字符串.

    返回:
        解析后的绝对路径.
    """
    path = Path(raw_path)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path


def get_config_value(config: dict[str, Any], key_path: str, required: bool = True) -> Any:
    """使用点分隔的键路径获取配置值.

    参数:
        config: 配置字典.
        key_path: 点分隔的键路径（例如 "app.port"）.
        required: 键是否为必需项.

    返回:
        配置值.

    异常:
        ConfigKeyError: 键为必需项但未找到时抛出.
    """
    keys = key_path.split(".")
    value: Any = config

    for key in keys:
        if isinstance(value, dict) and key in value:
            value = value[key]
        else:
            if required:
                raise ConfigKeyError(key_path)
            return None

    return value


def get_config_int(config: dict[str, Any], key_path: str, required: bool = True) -> int:
    """获取配置值并转换为整数.

    参数:
        config: 配置字典.
        key_path: 点分隔的键路径.
        required: 键是否为必需项.

    返回:
        配置值的整数形式.

    异常:
        ConfigKeyError: 键为必需项但未找到时抛出.
        ConfigTypeError: 值不是整数时抛出.
    """
    value = get_config_value(config, key_path, required)
    if value is None:
        return 0 if not required else None

    try:
        return int(value)
    except (TypeError, ValueError):
        raise ConfigTypeError(key_path, "int", value)


def get_config_str(config: dict[str, Any], key_path: str, required: bool = True) -> str:
    """获取配置值并转换为字符串.

    参数:
        config: 配置字典.
        key_path: 点分隔的键路径.
        required: 键是否为必需项.

    返回:
        配置值的字符串形式.

    异常:
        ConfigKeyError: 键为必需项但未找到时抛出.
        ConfigTypeError: 值不是字符串时抛出.
    """
    value = get_config_value(config, key_path, required)
    if value is None:
        return "" if not required else None

    if not isinstance(value, str):
        raise ConfigTypeError(key_path, "str", value)
    return value
