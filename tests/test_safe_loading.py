import datetime

import pytest
import yaml

import audobject


class DummyNonObject:
    r"""Inert non-Object callable: records invocation in a sentinel file."""

    sentinel_path = None

    def __init__(self, value=None):
        if self.sentinel_path is not None:
            with open(self.sentinel_path, "w") as fp:
                fp.write(f"invoked value={value}")
        self.value = value


def _dummy_key():
    return f"${__name__}.DummyNonObject"


def _apply_payload(sentinel):
    path = str(sentinel).replace("\\", "/")
    return (
        "$audobject.core.testing.TestObject:\n"
        "  name: test\n"
        f"x-note: !!python/object/apply:os.system ['echo pwned > {path}']\n"
    )


def test_from_yaml_s_rejects_python_object_apply(tmp_path):
    sentinel = tmp_path / "pwned.txt"
    with pytest.raises(yaml.constructor.ConstructorError):
        audobject.from_yaml_s(_apply_payload(sentinel))
    assert not sentinel.exists()


def test_from_yaml_rejects_python_object_apply(tmp_path):
    sentinel = tmp_path / "pwned.txt"
    path = tmp_path / "evil.yaml"
    path.write_text(_apply_payload(sentinel))
    with pytest.raises(yaml.constructor.ConstructorError):
        audobject.from_yaml(str(path))
    assert not sentinel.exists()


@pytest.mark.parametrize(
    "d",
    [
        {"$subprocess.Popen": {"args": ["echo", "pwned"]}},
        {"$os.system": {"command": "echo pwned"}},
    ],
)
def test_from_dict_rejects_non_object_callables_by_default(d):
    with pytest.raises(RuntimeError, match="does not derive"):
        audobject.from_dict(d)


def test_from_dict_rejects_non_object_by_default(tmp_path):
    sentinel = tmp_path / "invoked.txt"
    DummyNonObject.sentinel_path = str(sentinel)
    try:
        with pytest.raises(RuntimeError, match="does not derive"):
            audobject.from_dict({_dummy_key(): {"value": "top"}})
        assert not sentinel.exists()

        nested_yaml_s = (
            "$audobject.core.testing.TestObject:\n"
            "  name: test\n"
            "  evil:\n"
            f"    {_dummy_key()}:\n"
            "      value: nested\n"
        )
        with pytest.raises(RuntimeError, match="does not derive"):
            audobject.from_yaml_s(nested_yaml_s)
        assert not sentinel.exists()
    finally:
        DummyNonObject.sentinel_path = None


def test_from_dict_allows_non_object_with_auto_install(tmp_path):
    sentinel = tmp_path / "invoked.txt"
    DummyNonObject.sentinel_path = str(sentinel)
    try:
        obj = audobject.from_dict(
            {_dummy_key(): {"value": "auto"}},
            auto_install=True,
        )
        assert isinstance(obj, DummyNonObject)
        assert obj.value == "auto"
        assert sentinel.read_text() == "invoked value=auto"
    finally:
        DummyNonObject.sentinel_path = None


def _parameter_payload(sentinel):
    path = str(sentinel).replace("\\", "/")
    return f"__import__('os').system('echo pwned > {path}') or str"


def test_parameter_value_type_attack_from_yaml_s(tmp_path):
    sentinel = tmp_path / "pwned.txt"
    yaml_s = (
        "$audobject.core.parameter.Parameter:\n"
        f"  value_type: \"{_parameter_payload(sentinel)}\"\n"
        "  description: test\n"
    )
    with pytest.raises(ValueError, match="Cannot decode"):
        audobject.from_yaml_s(yaml_s)
    assert not sentinel.exists()


def test_parameter_value_type_attack_nested(tmp_path):
    sentinel = tmp_path / "pwned.txt"
    yaml_s = (
        "$audobject.core.testing.TestObject:\n"
        "  name: test\n"
        "  param:\n"
        "    $audobject.core.parameter.Parameter:\n"
        f"      value_type: \"{_parameter_payload(sentinel)}\"\n"
    )
    with pytest.raises(ValueError, match="Cannot decode"):
        audobject.from_yaml_s(yaml_s)
    assert not sentinel.exists()


def test_parameter_value_type_attack_from_dict(tmp_path):
    sentinel = tmp_path / "pwned.txt"
    d = {
        "$audobject.core.parameter.Parameter": {
            "value_type": _parameter_payload(sentinel),
            "description": "test",
        },
    }
    with pytest.raises(ValueError, match="Cannot decode"):
        audobject.from_dict(d)
    assert not sentinel.exists()


@pytest.mark.parametrize(
    "value_type",
    [str, int, float, bool, datetime.date],
)
def test_parameter_value_type_round_trip(value_type):
    param = audobject.Parameter(
        value_type=value_type,
        description="test",
    )
    loaded = audobject.from_yaml_s(param.to_yaml_s(include_version=False))
    assert loaded.value_type is value_type
    loaded = audobject.from_dict(param.to_dict(include_version=False))
    assert loaded.value_type is value_type


@pytest.mark.parametrize(
    "value",
    [
        "__import__('os').system('echo pwned') or str",  # call expression
        "str or int",  # operator expression
        "list[int]",  # subscript expression
        "",  # empty string
        "os.system",  # dotted path to a function, not a class
        "eval",  # builtin function, not a class
    ],
)
def test_type_decode_rejects_non_class_expressions(value):
    with pytest.raises(ValueError, match="Cannot decode"):
        audobject.resolver.Type().decode(value)
