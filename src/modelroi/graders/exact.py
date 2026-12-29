import json
import re

# Bump whenever pass/fail rules change; frozen suites record the version they were scored with.
GRADER_VERSION = "json-exact-v2"
# Datasets whose numbers are compared by value, so 26 and 26.0 match; booleans never equal numbers.
NUMERIC_BY_VALUE = {"analytical-v1", "hospital-ops-v1"}
# Datasets scored field by field as well, for extraction F1.
FIELD_SCORED = {"hospital-ops-v1"}

# One Markdown code block around the whole answer, as small models often add despite "Return only JSON".
FENCE = re.compile(r"\s*```[A-Za-z0-9_-]*[ \t]*\n(.*?)\n?[ \t]*```\s*", re.DOTALL)


def parse(output):
    """Decode an answer as JSON, unwrapping a single fenced block. Returns (value, fenced)."""
    if isinstance(output, str) and (match := FENCE.fullmatch(output)):
        return json.loads(match.group(1)), True
    return json.loads(output), False


def grade(case, output):
    """Explicit types matter: JSON true must not equal numeric 1."""
    try:
        actual, fenced = parse(output)
    except (ValueError, TypeError):
        return {"passed": False, "reason": "invalid_json"}
    expected = case.expected

    def same(a, b):
        if case.dataset_version in NUMERIC_BY_VALUE and type(a) in (int, float) and type(b) in (int, float):
            return a == b
        if type(a) is not type(b):
            return False
        if isinstance(a, dict):
            return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
        if isinstance(a, list):
            return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
        return a == b

    passed = same(actual, expected)
    result = {"passed": passed, "reason": "exact_match" if passed else "field_or_type_mismatch"}
    if fenced:
        result["json_fenced"] = True
    return result


JSON_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def matches_schema(value, schema):
    """The subset of JSON Schema used for typed answers: type, enum, properties, required, items."""
    types = schema.get("type")
    if types is not None:
        allowed = [types] if isinstance(types, str) else types
        ok = any(
            (t == "number" and type(value) in (int, float))
            or (t == "integer" and type(value) is int)
            or (t in JSON_TYPES and type(value) is JSON_TYPES[t])
            for t in allowed
        )
        if not ok:
            return False
    if "enum" in schema and not any(type(value) is type(option) and value == option for option in schema["enum"]):
        return False
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not set(schema.get("required", [])) <= value.keys():
            return False
        if schema.get("additionalProperties") is False and not value.keys() <= properties.keys():
            return False
        return all(matches_schema(value[k], properties[k]) for k in value if k in properties)
    if isinstance(value, list) and "items" in schema:
        return all(matches_schema(item, schema["items"]) for item in value)
    return True


def structure_metrics(case, output, schema=None):
    """Check the key/type contract: the suite's response schema when given, else the expected JSON's shape."""
    try:
        actual, _ = parse(output)
    except (ValueError, TypeError):
        actual = None
    expected = case.expected

    def shape(value, example):
        if case.dataset_version in NUMERIC_BY_VALUE and type(example) in (float, int):
            return type(value) in (float, int)
        if type(value) is not type(example):
            return False
        if isinstance(example, dict):
            return value.keys() == example.keys() and all(shape(value[k], v) for k, v in example.items())
        if isinstance(example, list):
            return len(value) == len(example) and all(shape(a, b) for a, b in zip(value, example, strict=True))
        return True

    metrics = {"schema_valid": matches_schema(actual, schema) if schema else shape(actual, expected)}
    if (case.task_type == "structured_extraction" or case.dataset_version in FIELD_SCORED) and isinstance(
        expected, dict
    ):
        fields = actual if isinstance(actual, dict) else {}
        correct = sum(k in fields and shape(fields[k], v) and fields[k] == v for k, v in expected.items())
        metrics["field_counts"] = [correct, len(fields), len(expected)]
    return metrics
