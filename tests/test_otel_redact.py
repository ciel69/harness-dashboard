"""Owner test for the redaction pattern: it must cover message sub-keys and spare the fields we use."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "ops", "otel", "otelcol.yaml")


def redaction_patterns():
    """Every delete_matching_keys regex in the collector config, as compiled patterns."""
    text = open(CONFIG, encoding="utf-8").read()
    patterns = []
    for line in text.splitlines():
        if "delete_matching_keys" not in line:
            continue
        match = re.search(r'delete_matching_keys\(attributes,\s*"(.+?)"\)', line)
        if not match:
            continue
        # YAML single-quoted scalars escape backslashes as \\ ; JSON-style unescape twice.
        raw = match.group(1).replace("\\\\", "\\")
        patterns.append(re.compile(raw))
    return patterns


class RedactionTests(unittest.TestCase):
    def test_the_config_has_at_least_one_pattern(self):
        self.assertTrue(redaction_patterns(), "no delete_matching_keys statement found")

    def test_message_sub_keys_are_deleted(self):
        """The producer sends the whole message list; the bare key is not enough.

        `llm.input_messages` alone matched before this test existed, while
        `llm.input_messages.0.content` - the actual prompt text - walked into Tempo.
        """
        patterns = redaction_patterns()
        for key in ("llm.input_messages.0.content",
                    "llm.output_messages.3.content.text",
                    "gen_ai.prompt",
                    "gen_ai.completion.0.content",
                    "tool.parameters",
                    "tool.result",
                    "input.value",
                    "content",
                    "text"):
            self.assertTrue(any(p.search(key) for p in patterns),
                            "%s is not deleted by any pattern" % key)

    def test_fields_a_predicate_needs_survive(self):
        """Redaction must not eat what the predicates and the dashboards read."""
        patterns = redaction_patterns()
        for key in ("gen_ai.request.model",
                    "gen_ai.operation.name",
                    "gen_ai.provider.name",
                    "gen_ai.usage.input_tokens",
                    "harness.task_key",
                    "harness.dispatch_id",
                    "session_id"):
            self.assertFalse(any(p.search(key) for p in patterns),
                             "%s would be deleted" % key)


if __name__ == "__main__":
    unittest.main(verbosity=2)
