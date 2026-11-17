"""infrastructure.config.roles_loader —— role 配置加载（L1，唯一的 YAML 读取点）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Union

import yaml

from design_system.contracts.roles import Config, ConfigError, REQUIRED_ROLES  # noqa: F401

__all__ = ["load_roles", "load_default_roles"]


def load_roles(path: Union[str, Path]) -> Config:
    p = Path(path)
    if not p.exists():
        raise ConfigError("role 表不存在：%s" % p)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError("role 表不可读：%s（%s）" % (p, exc)) from exc
    try:
        obj = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError("roles.yaml 解析失败：%s（%s）" % (p, exc)) from exc
    if not isinstance(obj, dict):
        raise ConfigError("roles.yaml 根必须是映射（mapping）")
    return Config.from_dict(obj, source=str(p))


def load_default_roles(root: Union[str, Path]) -> Config:
    return load_roles(Path(root) / "config" / "roles.yaml")
