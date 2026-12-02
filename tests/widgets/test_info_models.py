import pytest

from rana_qgis_plugin.widgets.info_models import FieldValue, parse_username


def test_field_value_from_dict_valid():
    fv = FieldValue.from_dict({"foo": "bar"}, "foo")
    assert fv.error is False
    assert fv.value == "bar"


@pytest.mark.parametrize(
    "dict_data,key",
    [
        ({"foo": "bar"}, "missing"),
        (None, "foo"),
        ({}, "foo"),
    ],
)
def test_field_value_from_dict_with_error(dict_data, key):
    fv = FieldValue.from_dict(dict_data, key, default="fallback")
    assert fv.error == True
    assert fv.value == "fallback"


def test_missing_field_is_explicitly_marked():
    field = FieldValue.from_dict({}, "name")

    assert field.error is True
    assert field.value is None


@pytest.mark.parametrize(
    "user_dict, expected_username",
    [
        (None, None),
        ({}, None),
        ({"given_name": "foo"}, "foo"),
        ({"family_name": "bar"}, "bar"),
        ({"given_name": "foo", "family_name": "bar"}, "foo bar"),
    ],
)
def test_file_info_model_username(user_dict, expected_username):
    user = parse_username(user_dict)
    assert user.value == expected_username
