"""Application configuration management - load config from YAML file."""
from __future__ import annotations

from pathlib import Path
from typing import Any


class ConfigError(Exception):
    """Base exception for configuration errors."""

    def __init__(self, message: str, error_type: str, solution: str):
        super().__init__(message)
        self.error_type = error_type
        self.solution = solution


class ConfigFileNotFoundError(ConfigError):
    """Raised when config file does not exist."""

    def __init__(self, config_path: Path):
        message = f"Configuration file not found: {config_path}"
        error_type = "CONFIG_FILE_NOT_FOUND"
        solution = f"Please check if the config file exists at: {config_path}\n" \
                   f"You can create it by copying from a template or running the setup script."
        super().__init__(message, error_type, solution)


class ConfigFileReadError(ConfigError):
    """Raised when config file cannot be read."""

    def __init__(self, config_path: Path, cause: Exception):
        message = f"Failed to read configuration file: {config_path}\n" \
                  f"Cause: {str(cause)}"
        error_type = "CONFIG_FILE_READ_ERROR"
        solution = f"Please check the file permissions and ensure the file is readable.\n" \
                   f"File path: {config_path}"
        super().__init__(message, error_type, solution)


class ConfigParseError(ConfigError):
    """Raised when config file has invalid YAML format."""

    def __init__(self, config_path: Path, cause: Exception):
        message = f"Failed to parse configuration file: {config_path}\n" \
                  f"Cause: {str(cause)}"
        error_type = "CONFIG_PARSE_ERROR"
        solution = f"Please check the YAML syntax in the config file.\n" \
                   f"Common issues: missing colons, incorrect indentation, invalid special characters.\n" \
                   f"File path: {config_path}"
        super().__init__(message, error_type, solution)


class ConfigDependencyError(ConfigError):
    """Raised when required dependency is missing."""

    def __init__(self, dependency: str):
        message = f"Required dependency '{dependency}' is not installed."
        error_type = "CONFIG_DEPENDENCY_ERROR"
        solution = f"Please install the required dependency:\n" \
                   f"pip install {dependency}"
        super().__init__(message, error_type, solution)


class ConfigKeyError(ConfigError):
    """Raised when a required configuration key is missing."""

    def __init__(self, key_path: str):
        message = f"Missing required configuration key: {key_path}"
        error_type = "CONFIG_KEY_ERROR"
        solution = f"Please add the missing configuration key to config.yaml:\n" \
                   f"  {key_path.replace('.', ': ')}"
        super().__init__(message, error_type, solution)


class ConfigTypeError(ConfigError):
    """Raised when a configuration value has incorrect type."""

    def __init__(self, key_path: str, expected_type: str, actual_value: Any):
        message = f"Configuration key '{key_path}' has incorrect type.\n" \
                  f"Expected: {expected_type}, Got: {type(actual_value).__name__} ({actual_value!r})"
        error_type = "CONFIG_TYPE_ERROR"
        solution = f"Please correct the value type in config.yaml:\n" \
                   f"  {key_path.replace('.', ': ')}: <{expected_type}>"
        super().__init__(message, error_type, solution)


def load_config(config_path: Path) -> dict[str, Any]:
    """Load configuration from YAML file.

    Args:
        config_path: Path to the YAML configuration file.

    Returns:
        Dictionary containing the configuration.

    Raises:
        ConfigFileNotFoundError: If the config file does not exist.
        ConfigFileReadError: If the config file cannot be read.
        ConfigParseError: If the config file has invalid YAML format.
        ConfigDependencyError: If required dependencies (PyYAML) are missing.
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
            raise ConfigParseError(config_path, ValueError("Config file must contain a YAML dictionary"))
        return config
    except yaml.YAMLError as exc:
        raise ConfigParseError(config_path, exc) from exc
    except Exception as exc:
        raise ConfigParseError(config_path, exc) from exc


def resolve_config_path(base_dir: Path, raw_path: str) -> Path:
    """Resolve a config path relative to base directory if not absolute.

    Args:
        base_dir: Base directory for resolving relative paths.
        raw_path: Path string to resolve.

    Returns:
        Resolved absolute path.
    """
    path = Path(raw_path)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path


def get_config_value(config: dict[str, Any], key_path: str, required: bool = True) -> Any:
    """Get a config value using dot-separated key path.

    Args:
        config: Configuration dictionary.
        key_path: Dot-separated key path (e.g., "app.port").
        required: Whether the key is required.

    Returns:
        The configuration value.

    Raises:
        ConfigKeyError: If the key is required but not found.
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
    """Get a config value as integer.

    Args:
        config: Configuration dictionary.
        key_path: Dot-separated key path.
        required: Whether the key is required.

    Returns:
        The configuration value as integer.

    Raises:
        ConfigKeyError: If the key is required but not found.
        ConfigTypeError: If the value is not an integer.
    """
    value = get_config_value(config, key_path, required)
    if value is None:
        return 0 if not required else None

    try:
        return int(value)
    except (TypeError, ValueError):
        raise ConfigTypeError(key_path, "int", value)


def get_config_str(config: dict[str, Any], key_path: str, required: bool = True) -> str:
    """Get a config value as string.

    Args:
        config: Configuration dictionary.
        key_path: Dot-separated key path.
        required: Whether the key is required.

    Returns:
        The configuration value as string.

    Raises:
        ConfigKeyError: If the key is required but not found.
        ConfigTypeError: If the value is not a string.
    """
    value = get_config_value(config, key_path, required)
    if value is None:
        return "" if not required else None

    if not isinstance(value, str):
        raise ConfigTypeError(key_path, "str", value)
    return value
