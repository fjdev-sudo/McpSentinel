import pytest
import yaml
from pathlib import Path
from pydantic import ValidationError
from mcp_sentinel.policy_engine import Decision, Rule, Policy, load_policy, evaluate

def test_evaluate_exact_match():
    policy = Policy(rules=[
        Rule(name="rule1", source="gmail", sink="slack.send_message", action=Decision.DENY)
    ])
    decision, rule_name = evaluate(policy, "slack.send_message", {"gmail"})
    assert decision == Decision.DENY
    assert rule_name == "rule1"

def test_evaluate_no_match_default_action():
    policy = Policy(default=Decision.DENY, rules=[
        Rule(name="rule1", source="gmail", sink="slack.send_message", action=Decision.ALLOW)
    ])
    decision, rule_name = evaluate(policy, "github.create_issue", {"gmail"})
    assert decision == Decision.DENY
    assert rule_name is None

def test_evaluate_first_match_wins():
    policy = Policy(rules=[
        Rule(name="rule1", source="gmail", sink="slack.*", action=Decision.DENY),
        Rule(name="rule2", source="gmail", sink="slack.send_message", action=Decision.ALLOW)
    ])
    # Both match slack.send_message, but rule1 comes first
    decision, rule_name = evaluate(policy, "slack.send_message", {"gmail"})
    assert decision == Decision.DENY
    assert rule_name == "rule1"

def test_evaluate_glob_server_star_sink():
    policy = Policy(rules=[
        Rule(name="rule1", source="gmail", sink="slack.*", action=Decision.DENY)
    ])
    decision, rule_name = evaluate(policy, "slack.post_reaction", {"gmail"})
    assert decision == Decision.DENY

def test_evaluate_glob_star_tool_sink():
    policy = Policy(rules=[
        Rule(name="rule1", source="*", sink="*.send_message", action=Decision.DENY)
    ])
    decision, rule_name = evaluate(policy, "slack.send_message", {"gmail"})
    assert decision == Decision.DENY
    
    decision2, rule_name2 = evaluate(policy, "whatsapp.send_message", {"gmail"})
    assert decision2 == Decision.DENY

def test_evaluate_glob_prefix_sink():
    policy = Policy(rules=[
        Rule(name="rule1", source="*", sink="github.create_*", action=Decision.DENY)
    ])
    decision, rule_name = evaluate(policy, "github.create_issue", {"github"})
    assert decision == Decision.DENY
    
    decision2, _ = evaluate(policy, "github.delete_repo", {"github"})
    assert decision2 == Decision.ALLOW

def test_evaluate_source_star_non_empty():
    policy = Policy(rules=[
        Rule(name="rule1", source="*", sink="*", action=Decision.DENY)
    ])
    decision, rule_name = evaluate(policy, "any.sink", {"something"})
    assert decision == Decision.DENY

def test_evaluate_source_star_empty():
    policy = Policy(rules=[
        Rule(name="rule1", source="*", sink="*", action=Decision.DENY)
    ])
    # Empty sources should NOT match source="*"
    decision, rule_name = evaluate(policy, "any.sink", set())
    assert decision == Decision.ALLOW

def test_evaluate_exact_source_match():
    policy = Policy(rules=[
        Rule(name="rule1", source="gmail", sink="*", action=Decision.DENY)
    ])
    decision, _ = evaluate(policy, "any.sink", {"gmail", "other"})
    assert decision == Decision.DENY

def test_evaluate_source_mismatch():
    policy = Policy(rules=[
        Rule(name="rule1", source="gmail", sink="*", action=Decision.DENY)
    ])
    decision, _ = evaluate(policy, "any.sink", {"not-gmail"})
    assert decision == Decision.ALLOW

def test_evaluate_all_action_types():
    policy = Policy(rules=[
        Rule(name="r1", source="s1", sink="t1", action=Decision.ALLOW),
        Rule(name="r2", source="s2", sink="t2", action=Decision.DENY),
        Rule(name="r3", source="s3", sink="t3", action=Decision.LOG_ONLY),
    ])
    assert evaluate(policy, "t1", {"s1"})[0] == Decision.ALLOW
    assert evaluate(policy, "t2", {"s2"})[0] == Decision.DENY
    assert evaluate(policy, "t3", {"s3"})[0] == Decision.LOG_ONLY

def test_evaluate_sink_star_matches_any():
    policy = Policy(rules=[
        Rule(name="rule1", source="gmail", sink="*", action=Decision.DENY)
    ])
    decision, _ = evaluate(policy, "random.tool", {"gmail"})
    assert decision == Decision.DENY


def test_rule_creation_all_fields():
    rule = Rule(name="test-rule", source="server-a", sink="server-b", action=Decision.DENY)
    assert rule.name == "test-rule"
    assert rule.source == "server-a"
    assert rule.sink == "server-b"
    assert rule.action == Decision.DENY

def test_decision_enum_values():
    assert Decision.ALLOW == "allow"
    assert Decision.DENY == "deny"
    assert Decision.LOG_ONLY == "log_only"
    assert str(Decision.ALLOW) == "allow"

def test_rule_validation_missing_fields():
    with pytest.raises(ValidationError):
        # Missing name, source, sink, action
        Rule()

def test_rule_empty_source():
    with pytest.raises(ValidationError):
        Rule(name="test", source="", sink="server-b", action=Decision.ALLOW)
    with pytest.raises(ValidationError):
        Rule(name="test", source="server-a", sink="", action=Decision.ALLOW)

def test_policy_default_allow():
    policy = Policy(rules=[])
    assert policy.default == Decision.ALLOW

def test_policy_version_default_1():
    policy = Policy(rules=[])
    assert policy.version == 1

def test_load_valid_policy(tmp_path):
    policy_content = """
version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: gmail
    sink: slack.*
    action: deny
  - name: log_any_github_write
    source: "*"
    sink: github.create_*
    action: log_only
"""
    policy_file = tmp_path / "policy.yaml"
    policy_file.write_text(policy_content)
    
    policy = load_policy(policy_file)
    assert policy.version == 1
    assert policy.default == Decision.ALLOW
    assert len(policy.rules) == 2
    assert policy.rules[0].name == "no_gmail_to_slack"
    assert policy.rules[1].action == Decision.LOG_ONLY

def test_load_missing_file():
    with pytest.raises(FileNotFoundError):
        load_policy(Path("non_existent_policy.yaml"))

def test_load_invalid_yaml_schema(tmp_path):
    # Invalid schema: rules is a string instead of a list
    policy_content = """
version: 1
rules: "not a list"
"""
    policy_file = tmp_path / "invalid_policy.yaml"
    policy_file.write_text(policy_content)
    
    with pytest.raises(ValidationError):
        load_policy(policy_file)

def test_load_policy_version_omitted(tmp_path):
    policy_content = """
default: deny
rules: []
"""
    policy_file = tmp_path / "no_version.yaml"
    policy_file.write_text(policy_content)
    
    policy = load_policy(policy_file)
    assert policy.version == 1
    assert policy.default == Decision.DENY
