from enum import StrEnum
from pathlib import Path
import yaml
import fnmatch
from pydantic import BaseModel, Field

class Decision(StrEnum):
    """Possible policy decisions."""
    ALLOW = "allow"
    DENY = "deny"
    LOG_ONLY = "log_only"

class Rule(BaseModel):
    """A policy rule defining allowed or denied flows between sources and sinks."""
    name: str = Field(min_length=1)
    source: str = Field(min_length=1)
    sink: str = Field(min_length=1)
    action: Decision

class Policy(BaseModel):
    """Root policy container."""
    version: int = 1
    default: Decision = Decision.ALLOW
    rules: list[Rule]

def load_policy(path: Path) -> Policy:
    """Loads a policy from a YAML file and validates it.
    
    Raises:
        FileNotFoundError: If the file does not exist.
        ValidationError: If the YAML content does not match the Policy schema.
        yaml.YAMLError: If the file is not valid YAML.
    """
    with open(path, "r") as f:
        data = yaml.safe_load(f)
    
    return Policy.model_validate(data)

def evaluate(policy: Policy, sink: str, sources: set[str]) -> tuple[Decision, str | None]:
    """Evaluates a sink and its sources against the policy.
    
    Returns (decision, rule_name). rule_name is None if the default action was used.
    First matching rule wins.
    """
    for rule in policy.rules:
        # Sink matching
        if not fnmatch.fnmatch(sink, rule.sink):
            continue
            
        # Source matching
        source_matched = False
        if rule.source == "*":
            if sources:
                source_matched = True
        elif rule.source in sources:
            source_matched = True
            
        if source_matched:
            return rule.action, rule.name
            
    return policy.default, None
