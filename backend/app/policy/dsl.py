"""
Policy DSL parser.
Parses YAML policy definitions into typed rule objects.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import yaml


class RuleType(str, Enum):
    forbid_phrases = "forbid_phrases"
    require_phrases = "require_phrases"
    max_response_length = "max_response_length"
    forbid_promises_above = "forbid_promises_above"
    llm_judge = "llm_judge"


class Severity(str, Enum):
    warn = "warn"
    block = "block"


@dataclass
class PolicyRule:
    rule_type: RuleType
    severity: Severity
    config: dict[str, Any] = field(default_factory=dict)
    name: str = ""

    def __post_init__(self):
        if not self.name:
            self.name = f"{self.rule_type.value}"


@dataclass
class PolicyDefinition:
    name: str
    version: int
    rules: list[PolicyRule]


def parse_policy_yaml(yaml_text: str) -> PolicyDefinition:
    """Parse a YAML policy definition into a PolicyDefinition."""
    data = yaml.safe_load(yaml_text)

    if not isinstance(data, dict):
        raise ValueError("Policy YAML must be a mapping")

    name = data.get("name", "unnamed")
    version = data.get("version", 1)
    raw_rules = data.get("rules", [])

    rules = []
    for i, raw in enumerate(raw_rules):
        rule_type = RuleType(raw["type"])
        severity = Severity(raw.get("severity", "block"))

        # Everything except type and severity goes into config
        config = {k: v for k, v in raw.items() if k not in ("type", "severity")}

        rule = PolicyRule(
            rule_type=rule_type,
            severity=severity,
            config=config,
            name=raw.get("name", f"{rule_type.value}_{i}"),
        )
        rules.append(rule)

    return PolicyDefinition(name=name, version=version, rules=rules)