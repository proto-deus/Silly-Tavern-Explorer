from __future__ import annotations

import json


from src.ui.widgets.extensions_editor import (
    filter_extensions,
    infer_type,
    parse_value,
    value_to_text,
)


class TestFilterExtensions:
    def test_removes_reserved_keys(self):
        ext = {'talkativeness': 0.5, 'fav': True, 'custom': 'value', 'depth': 3}
        result = filter_extensions(ext)
        assert 'talkativeness' not in result
        assert 'fav' not in result
        assert result == {'custom': 'value', 'depth': 3}

    def test_empty_dict(self):
        assert filter_extensions({}) == {}

    def test_none_input(self):
        assert filter_extensions(None) == {}

    def test_non_dict_input(self):
        assert filter_extensions('not a dict') == {}  # type: ignore

    def test_only_reserved_keys(self):
        assert filter_extensions({'talkativeness': 0.3, 'fav': False}) == {}

    def test_returns_copy(self):
        ext = {'custom': 'value'}
        result = filter_extensions(ext)
        result['custom'] = 'modified'
        assert ext['custom'] == 'value'


class TestInferType:
    def test_string(self):
        assert infer_type('hello') == 'string'

    def test_integer(self):
        assert infer_type(42) == 'number'

    def test_float(self):
        assert infer_type(3.14) == 'number'

    def test_bool(self):
        assert infer_type(True) == 'bool'
        assert infer_type(False) == 'bool'

    def test_none(self):
        assert infer_type(None) == 'null'

    def test_list(self):
        assert infer_type([1, 2, 3]) == 'array'

    def test_dict(self):
        assert infer_type({'a': 1}) == 'object'

    def test_empty_list(self):
        assert infer_type([]) == 'array'

    def test_empty_dict(self):
        assert infer_type({}) == 'object'


class TestParseValue:
    def test_string(self):
        val, err = parse_value('hello world', 'string')
        assert val == 'hello world'
        assert err is None

    def test_string_strips_whitespace(self):
        val, err = parse_value('  spaced  ', 'string')
        assert val == 'spaced'

    def test_null(self):
        val, err = parse_value('null', 'null')
        assert val is None
        assert err is None

    def test_null_empty(self):
        val, err = parse_value('', 'null')
        assert val is None
        assert err is None

    def test_null_invalid(self):
        val, err = parse_value('notnull', 'null')
        assert err is not None

    def test_bool_true(self):
        for text in ('true', 'True', '1', 'yes'):
            val, err = parse_value(text, 'bool')
            assert val is True
            assert err is None

    def test_bool_false(self):
        for text in ('false', 'False', '0', 'no'):
            val, err = parse_value(text, 'bool')
            assert val is False
            assert err is None

    def test_bool_invalid(self):
        val, err = parse_value('maybe', 'bool')
        assert val is None
        assert err is not None

    def test_number_int(self):
        val, err = parse_value('42', 'number')
        assert val == 42
        assert err is None

    def test_number_float(self):
        val, err = parse_value('3.14', 'number')
        assert val == 3.14
        assert err is None

    def test_number_invalid_json(self):
        val, err = parse_value('abc', 'number')
        assert val is None
        assert err is not None

    def test_number_wrong_type(self):
        val, err = parse_value('"not a number"', 'number')
        assert val is None
        assert err is not None

    def test_number_bool_rejected(self):
        val, err = parse_value('true', 'number')
        assert val is None
        assert err is not None

    def test_object(self):
        val, err = parse_value('{"a": 1}', 'object')
        assert val == {'a': 1}
        assert err is None

    def test_object_invalid(self):
        val, err = parse_value('not json', 'object')
        assert val is None
        assert err is not None

    def test_object_wrong_type(self):
        val, err = parse_value('[1, 2]', 'object')
        assert val is None
        assert err is not None

    def test_array(self):
        val, err = parse_value('[1, 2, 3]', 'array')
        assert val == [1, 2, 3]
        assert err is None

    def test_array_wrong_type(self):
        val, err = parse_value('{"a": 1}', 'array')
        assert val is None
        assert err is not None

    def test_unknown_type(self):
        val, err = parse_value('x', 'unknown_type')
        assert val is None
        assert err is not None


class TestValueToText:
    def test_string_as_is(self):
        assert value_to_text('hello') == 'hello'

    def test_none(self):
        assert value_to_text(None) == 'null'

    def test_bool(self):
        assert value_to_text(True) == 'true'
        assert value_to_text(False) == 'false'

    def test_number(self):
        assert value_to_text(42) == '42'
        assert value_to_text(3.14) == '3.14'

    def test_list(self):
        assert json.loads(value_to_text([1, 2, 3])) == [1, 2, 3]

    def test_dict(self):
        assert json.loads(value_to_text({'a': 1})) == {'a': 1}


class TestRoundTrip:
    def test_filter_and_reassemble(self):
        """Filtering out reserved keys and reassembling should preserve custom data."""
        original = {
            'talkativeness': 0.7,
            'fav': True,
            'custom_field': 'hello',
            'depth': 5,
        }
        filtered = filter_extensions(original)
        assert filtered == {'custom_field': 'hello', 'depth': 5}

        type_hints = {k: infer_type(v) for k, v in filtered.items()}
        assert type_hints == {'custom_field': 'string', 'depth': 'number'}

        reassembled = {}
        for key, value in filtered.items():
            parsed, err = parse_value(value_to_text(value), type_hints[key])
            assert err is None
            reassembled[key] = parsed

        assert reassembled == filtered
