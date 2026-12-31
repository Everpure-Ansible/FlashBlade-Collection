# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_telemetry_target module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import sys
import multiprocessing
import ctypes
from contextlib import ExitStack
from unittest.mock import Mock, patch, MagicMock

import pytest

# Mock multiprocessing context for Windows
if sys.platform == "win32":
    original_get_context = multiprocessing.get_context

    def mock_get_context(method=None):
        if method == "fork":
            return original_get_context("spawn")
        return original_get_context(method)

    multiprocessing.get_context = mock_get_context

    # Mock ctypes LoadLibrary to prevent Windows errors
    original_load_library = ctypes.cdll.LoadLibrary

    def mock_load_library(name):
        if name is None or not isinstance(name, str):
            return MagicMock()
        try:
            return original_load_library(name)
        except (OSError, TypeError):
            return MagicMock()

    ctypes.cdll.LoadLibrary = mock_load_library

# Mock external dependencies before importing module
sys.modules["pypureclient"] = MagicMock()
sys.modules["pypureclient.flashblade"] = MagicMock()
sys.modules["urllib3"] = MagicMock()
sys.modules["distro"] = MagicMock()
# Mock Unix-specific modules for Windows compatibility
sys.modules["grp"] = MagicMock()
sys.modules["fcntl"] = MagicMock()
sys.modules["pwd"] = MagicMock()
sys.modules["syslog"] = MagicMock()
# Mock termios with required constants
mock_termios = MagicMock()
mock_termios.TCSAFLUSH = 2
sys.modules["termios"] = mock_termios
sys.modules["tty"] = MagicMock()

# Mock ansible_collections module structure
sys.modules["ansible_collections"] = MagicMock()
sys.modules["ansible_collections.everpure"] = MagicMock()
sys.modules["ansible_collections.everpure.flashblade"] = MagicMock()
sys.modules["ansible_collections.everpure.flashblade.plugins"] = MagicMock()
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils"] = (
    MagicMock()
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.purefb"] = (
    MagicMock()
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.common"] = (
    MagicMock()
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.version"] = (
    MagicMock()
)

from plugins.modules.purefb_telemetry_target import (
    main,
    _attribute_set,
    _context_kwargs,
    _get_target,
    _reference_name,
)

MODULE = "plugins.modules.purefb_telemetry_target"
ENDPOINT = "collector.example.com:4318/v1/metrics"
# What the array says for a target it does not hold, for a read it refuses
# and for a request whose context names no array of the fleet.
NOT_FOUND = "Telemetry Target does not exist."
REFUSED = "Operation not permitted."
NOT_IN_FLEET = "Cannot find array in fleet"
LIST_OR_PATTERN = (
    "name {0!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
EMPTY_NAME = (
    "name {0!r} is not the name of one object: it is empty. Nothing was removed."
)
EXCLUSIVE = "parameters are mutually exclusive: ca_certificate|ca_certificate_group"
WRITES = (
    "post_telemetry_targets",
    "patch_telemetry_targets",
    "delete_telemetry_targets",
)


def _error_message(response, default="Unknown error"):
    """What get_error_message of module_utils returns for a response."""
    for error in getattr(response, "errors", None) or []:
        if getattr(error, "message", None):
            return error.message
    return default


@pytest.fixture(autouse=True)
def messages_of_the_collection():
    """Give the module the functions that word a refused request.

    The module imports them from module_utils, which this file replaces with
    a stand-in. A test that wants another message patches it itself.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MODULE + ".get_error_message", side_effect=_error_message), patch(
        MODULE + ".context_not_in_fleet", common.context_not_in_fleet, create=True
    ):
        yield


def _base_params(**overrides):
    params = {
        "name": "otel",
        "state": "present",
        "endpoint": ENDPOINT,
        "transport": "otlp-http-protobuf",
        "vendor": "generic-otlp",
        "source": "data-vip",
        "enabled": False,
        "target_api_token": None,
        "ca_certificate": None,
        "ca_certificate_group": None,
        "client_certificate": None,
        "resource_attributes": [{"key": "env", "value": "prod"}],
        "rename": None,
        "context": "",
    }
    params.update(overrides)
    return params


def _attr(key, value):
    attr = Mock(spec=["key", "value"])
    attr.key = key
    attr.value = value
    return attr


def _ref(name):
    ref = Mock(spec=["name"])
    ref.name = name
    return ref


def _existing(**overrides):
    """A target as the array returns it, matching _base_params by default."""
    target = Mock(
        spec=[
            "name",
            "enabled",
            "endpoint",
            "transport",
            "vendor",
            "source",
            "ca_certificate",
            "ca_certificate_group",
            "client_certificate",
            "api_token",
            "resource_attributes",
        ]
    )
    target.name = "otel"
    target.enabled = False
    target.endpoint = ENDPOINT
    target.transport = "otlp-http-protobuf"
    target.vendor = "generic-otlp"
    target.source = _ref("data-vip")
    # unset references come back as empty objects
    target.ca_certificate = {}
    target.ca_certificate_group = {}
    target.client_certificate = {}
    target.api_token = None
    target.resource_attributes = [_attr("env", "prod")]
    for key, value in overrides.items():
        setattr(target, key, value)
    return target


def _response(status_code=200, items=None, message=None):
    res = Mock()
    res.status_code = status_code
    res.items = items if items is not None else []
    res.errors = []
    if message is not None:
        error = Mock(spec=["message"])
        error.message = message
        res.errors = [error]
    return res


def _missing():
    """The answer of the array for a target it does not hold."""
    return _response(400, message=NOT_FOUND)


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    return module


def _run():
    try:
        main()
    except SystemExit:
        pass


class TestPurefbTelemetryTargetHelpers:
    """Helper-function unit tests"""

    def test_context_kwargs_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}

    def test_context_kwargs_when_set(self):
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    def test_reference_name_unset_reference(self):
        target = _existing()
        assert _reference_name(target, "ca_certificate") is None
        assert _reference_name(target, "missing") is None

    def test_reference_name_set_reference(self):
        target = _existing()
        assert _reference_name(target, "source") == "data-vip"

    def test_attribute_set_is_order_insensitive(self):
        play = [{"key": "b", "value": "2"}, {"key": "a", "value": "1"}]
        array = [_attr("a", "1"), _attr("b", "2")]
        assert _attribute_set(play) == _attribute_set(array)
        assert _attribute_set(None) == set()
        assert _attribute_set([{"key": "a", "value": "x"}]) != _attribute_set(array)

    def test_get_target_returns_item(self):
        module = Mock()
        module.params = {"context": ""}
        target = _existing()
        blade = Mock()
        blade.get_telemetry_targets.return_value = _response(200, [target])
        assert _get_target(module, blade, "otel") is target
        blade.get_telemetry_targets.assert_called_once_with(names=["otel"])

    def test_get_target_passes_context(self):
        module = Mock()
        module.params = {"context": "peer1"}
        blade = Mock()
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        _get_target(module, blade, "otel")
        blade.get_telemetry_targets.assert_called_once_with(
            names=["otel"], context_names=["peer1"]
        )

    def test_get_target_none_when_missing(self):
        module = Mock()
        module.params = {"context": ""}
        blade = Mock()
        blade.get_telemetry_targets.return_value = _missing()
        assert _get_target(module, blade, "otel") is None
        blade.get_telemetry_targets.return_value = _response(200, [])
        assert _get_target(module, blade, "otel") is None


@patch(MODULE + ".LooseVersion")
@patch(MODULE + ".get_system")
@patch(MODULE + ".AnsibleModule")
@patch(MODULE + ".HAS_PYPURECLIENT", True)
class TestPurefbTelemetryTargetMain:
    """main() flows; the version gate passes unless a test says otherwise"""

    @staticmethod
    def _setup(
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        params,
        check_mode=False,
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(params, check_mode)
        mock_ansible_module.return_value = module
        blade = Mock()
        mock_get_system.return_value = blade
        return module, blade

    # ---------------- create ----------------

    @patch(MODULE + ".TelemetryTargetResourceAttributes")
    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".TelemetryTargetPost")
    def test_create_target(
        self, mock_post_model, mock_ref, mock_attr_model, mock_am, mock_gs, mock_lv
    ):
        module, blade = self._setup(mock_am, mock_gs, mock_lv, _base_params())
        blade.get_telemetry_targets.return_value = _missing()
        blade.post_telemetry_targets.return_value = _response(200)

        _run()

        blade.post_telemetry_targets.assert_called_once()
        call_kwargs = blade.post_telemetry_targets.call_args[1]
        assert call_kwargs["names"] == ["otel"]
        assert "context_names" not in call_kwargs
        body = mock_post_model.call_args[1]
        assert body["endpoint"] == ENDPOINT
        assert body["transport"] == "otlp-http-protobuf"
        assert body["vendor"] == "generic-otlp"
        assert body["enabled"] is False
        assert "api_token" not in body
        assert "ca_certificate" not in body
        mock_ref.assert_called_once_with(name="data-vip")
        mock_attr_model.assert_called_once_with(key="env", value="prod")
        assert len(body["resource_attributes"]) == 1
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".TelemetryTargetPost")
    def test_create_target_with_token_certificates_and_context(
        self, mock_post_model, mock_ref, mock_am, mock_gs, mock_lv
    ):
        params = _base_params(
            target_api_token="secret",
            ca_certificate_group="public-cas",
            client_certificate="fb-client",
            resource_attributes=None,
            context="peer1",
        )
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        blade.get_telemetry_targets.return_value = _missing()
        blade.post_telemetry_targets.return_value = _response(200)

        _run()

        call_kwargs = blade.post_telemetry_targets.call_args[1]
        assert call_kwargs["context_names"] == ["peer1"]
        blade.get_telemetry_targets.assert_called_once_with(
            names=["otel"], context_names=["peer1"]
        )
        body = mock_post_model.call_args[1]
        assert body["api_token"] == "secret"
        assert "resource_attributes" not in body
        assert "ca_certificate" not in body
        mock_ref.assert_any_call(name="public-cas")
        mock_ref.assert_any_call(name="fb-client")
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".TelemetryTargetPost")
    def test_create_applies_array_defaults_for_omitted_options(
        self, mock_post_model, mock_ref, mock_am, mock_gs, mock_lv
    ):
        params = _base_params(
            transport=None,
            vendor=None,
            enabled=None,
            ca_certificate="",
            resource_attributes=None,
        )
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        blade.get_telemetry_targets.return_value = _missing()
        blade.post_telemetry_targets.return_value = _response(200)

        _run()

        body = mock_post_model.call_args[1]
        assert body["transport"] == "otlp-http-protobuf"
        assert body["vendor"] == "generic-otlp"
        # an omitted enabled is not sent; the array default (disabled) applies
        assert "enabled" not in body
        # an empty certificate reference is not sent on create
        assert "ca_certificate" not in body
        mock_ref.assert_called_once_with(name="data-vip")
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_check_mode_skips_post(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(), check_mode=True
        )
        blade.get_telemetry_targets.return_value = _missing()

        _run()

        blade.post_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_requires_endpoint(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(endpoint=None)
        )
        blade.get_telemetry_targets.return_value = _missing()

        _run()

        blade.post_telemetry_targets.assert_not_called()
        module.fail_json.assert_called_once()
        assert "endpoint is required" in module.fail_json.call_args[1]["msg"]

    def test_create_requires_source(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(source=None)
        )
        blade.get_telemetry_targets.return_value = _missing()

        _run()

        blade.post_telemetry_targets.assert_not_called()
        module.fail_json.assert_called_once()
        assert "source is required" in module.fail_json.call_args[1]["msg"]

    def test_create_fails_on_api_error(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(mock_am, mock_gs, mock_lv, _base_params())
        blade.get_telemetry_targets.return_value = _missing()
        blade.post_telemetry_targets.return_value = _response(400)

        _run()

        module.fail_json.assert_called_once()
        assert (
            "Failed to create telemetry target otel"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- update ----------------

    def test_update_idempotent(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(mock_am, mock_gs, mock_lv, _base_params())
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])

        _run()

        blade.patch_telemetry_targets.assert_not_called()
        blade.post_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_update_idempotent_attribute_order(self, mock_am, mock_gs, mock_lv):
        params = _base_params(
            resource_attributes=[
                {"key": "team", "value": "ops"},
                {"key": "env", "value": "prod"},
            ]
        )
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        existing = _existing(
            resource_attributes=[_attr("env", "prod"), _attr("team", "ops")]
        )
        blade.get_telemetry_targets.return_value = _response(200, [existing])

        _run()

        blade.patch_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_endpoint_only_sends_changed_field(
        self, mock_patch_model, mock_am, mock_gs, mock_lv
    ):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(endpoint="new.example.com:4318")
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        blade.patch_telemetry_targets.assert_called_once()
        assert blade.patch_telemetry_targets.call_args[1]["names"] == ["otel"]
        mock_patch_model.assert_called_once_with(endpoint="new.example.com:4318")
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_enable_recovers_disabled_target(
        self, mock_patch_model, mock_am, mock_gs, mock_lv
    ):
        # the alert 10176 recovery play: only name and enabled are given
        params = _base_params(
            endpoint=None,
            transport=None,
            vendor=None,
            source=None,
            enabled=True,
            resource_attributes=None,
        )
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        existing = _existing(
            transport="otlp-http-protobuf-without-tls", vendor="splunk"
        )
        blade.get_telemetry_targets.return_value = _response(200, [existing])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        mock_patch_model.assert_called_once_with(enabled=True)
        module.exit_json.assert_called_once_with(changed=True)

    def test_update_omitted_options_are_not_sent(self, mock_am, mock_gs, mock_lv):
        params = _base_params(transport=None, vendor=None, enabled=None)
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        existing = _existing(
            transport="otlp-grpc-without-tls", vendor="dynatrace", enabled=True
        )
        blade.get_telemetry_targets.return_value = _response(200, [existing])

        _run()

        blade.patch_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE + ".TelemetryTargetResourceAttributes")
    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_replaces_attribute_list(
        self, mock_patch_model, mock_attr_model, mock_am, mock_gs, mock_lv
    ):
        params = _base_params(
            resource_attributes=[
                {"key": "env", "value": "prod"},
                {"key": "team", "value": "ops"},
            ]
        )
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        body = mock_patch_model.call_args[1]
        assert list(body) == ["resource_attributes"]
        # the whole desired list is sent, not only the new pair
        assert mock_attr_model.call_count == 2
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_sets_references(
        self, mock_patch_model, mock_ref, mock_am, mock_gs, mock_lv
    ):
        params = _base_params(source="other-vip", ca_certificate="receiver-ca")
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        body = mock_patch_model.call_args[1]
        assert sorted(body) == ["ca_certificate", "source"]
        mock_ref.assert_any_call(name="other-vip")
        mock_ref.assert_any_call(name="receiver-ca")
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_empty_string_clears_certificate(
        self, mock_patch_model, mock_ref, mock_am, mock_gs, mock_lv
    ):
        # ca_certificate is removed; client_certificate is already unset
        params = _base_params(ca_certificate="", client_certificate="")
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        existing = _existing(ca_certificate=_ref("receiver-ca"))
        blade.get_telemetry_targets.return_value = _response(200, [existing])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        body = mock_patch_model.call_args[1]
        assert list(body) == ["ca_certificate"]
        mock_ref.assert_called_once_with(name="")
        module.exit_json.assert_called_once_with(changed=True)

    def test_update_empty_string_on_unset_certificate_is_noop(
        self, mock_am, mock_gs, mock_lv
    ):
        params = _base_params(ca_certificate_group="", client_certificate="")
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])

        _run()

        blade.patch_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_swaps_ca_certificate_for_group(
        self, mock_patch_model, mock_ref, mock_am, mock_gs, mock_lv
    ):
        # the array clears ca_certificate itself when a group is set
        params = _base_params(ca_certificate_group="public-cas")
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        existing = _existing(ca_certificate=_ref("receiver-ca"))
        blade.get_telemetry_targets.return_value = _response(200, [existing])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        body = mock_patch_model.call_args[1]
        assert list(body) == ["ca_certificate_group"]
        mock_ref.assert_called_once_with(name="public-cas")
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_token_always_sent(
        self, mock_patch_model, mock_am, mock_gs, mock_lv
    ):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(target_api_token="secret")
        )
        blade.get_telemetry_targets.return_value = _response(
            200, [_existing(api_token="***")]
        )
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        mock_patch_model.assert_called_once_with(api_token="secret")
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_empty_token_clears(
        self, mock_patch_model, mock_am, mock_gs, mock_lv
    ):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(target_api_token="")
        )
        blade.get_telemetry_targets.return_value = _response(
            200, [_existing(api_token="***")]
        )
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        mock_patch_model.assert_called_once_with(api_token="")
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".TelemetryTargetPatch")
    def test_update_rename(self, mock_patch_model, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(rename="otel-prod")
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        # looked up by the current name only; the PATCH addresses it too
        blade.get_telemetry_targets.assert_called_once_with(names=["otel"])
        assert blade.patch_telemetry_targets.call_args[1]["names"] == ["otel"]
        mock_patch_model.assert_called_once_with(name="otel-prod")
        module.exit_json.assert_called_once_with(changed=True)

    def test_rename_already_done_is_idempotent(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(rename="otel-prod")
        )
        blade.get_telemetry_targets.side_effect = [
            _missing(),
            _response(200, [_existing(name="otel-prod")]),
        ]

        _run()

        assert blade.get_telemetry_targets.call_count == 2
        blade.get_telemetry_targets.assert_any_call(names=["otel-prod"])
        blade.patch_telemetry_targets.assert_not_called()
        blade.post_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE + ".TelemetryTargetPatch")
    def test_rename_already_done_still_applies_other_changes(
        self, mock_patch_model, mock_am, mock_gs, mock_lv
    ):
        params = _base_params(rename="otel-prod", enabled=True)
        module, blade = self._setup(mock_am, mock_gs, mock_lv, params)
        blade.get_telemetry_targets.side_effect = [
            _missing(),
            _response(200, [_existing(name="otel-prod")]),
        ]
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        assert blade.patch_telemetry_targets.call_args[1]["names"] == ["otel-prod"]
        mock_patch_model.assert_called_once_with(enabled=True)
        module.exit_json.assert_called_once_with(changed=True)

    def test_rename_missing_target_fails(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(rename="otel-prod")
        )
        blade.get_telemetry_targets.return_value = _missing()

        _run()

        assert blade.get_telemetry_targets.call_count == 2
        blade.post_telemetry_targets.assert_not_called()
        blade.patch_telemetry_targets.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "does not exist" in msg
        assert "cannot rename" in msg

    def test_update_check_mode_skips_patch(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(enabled=True), check_mode=True
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])

        _run()

        blade.patch_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_update_fails_on_api_error(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(enabled=True)
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.patch_telemetry_targets.return_value = _response(400)

        _run()

        module.fail_json.assert_called_once()
        assert (
            "Failed to update telemetry target otel"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- delete ----------------

    def test_delete_target(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="absent")
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.delete_telemetry_targets.return_value = _response(200)

        _run()

        blade.delete_telemetry_targets.assert_called_once_with(names=["otel"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_missing_is_noop(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="absent")
        )
        blade.get_telemetry_targets.return_value = _missing()

        _run()

        blade.delete_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_delete_check_mode_skips_call(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="absent"), check_mode=True
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])

        _run()

        blade.delete_telemetry_targets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(
        MODULE + ".get_error_message",
        return_value="Target otel is referenced by policy metrics-default.",
    )
    def test_delete_referenced_by_policy_adds_hint(
        self, mock_err, mock_am, mock_gs, mock_lv
    ):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="absent")
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.delete_telemetry_targets.return_value = _response(400)

        _run()

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to delete telemetry target otel" in msg
        assert "referenced by policy metrics-default" in msg
        assert "Remove the target from every telemetry metrics policy" in msg

    @patch(MODULE + ".get_error_message", return_value="Context peer1 not found.")
    def test_delete_other_400_has_no_policy_hint(
        self, mock_err, mock_am, mock_gs, mock_lv
    ):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="absent")
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.delete_telemetry_targets.return_value = _response(400)

        _run()

        msg = module.fail_json.call_args[1]["msg"]
        assert "Context peer1 not found" in msg
        assert "telemetry metrics policy" not in msg

    # ---------------- test ----------------

    def test_state_test_reports_result(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="test")
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        component = Mock(
            spec=[
                "component_address",
                "component_name",
                "description",
                "destination",
                "enabled",
                "result_details",
                "success",
                "test_type",
                "resource",
            ]
        )
        component.component_address = "ch1.fm1"
        component.component_name = "ch1.fm1"
        component.description = "Send a test metric"
        component.destination = ENDPOINT
        component.enabled = False
        component.result_details = ""
        component.success = True
        component.test_type = "telemetry-target"
        component.resource = _ref("otel")
        blade.get_telemetry_targets_test.return_value = _response(200, [component])

        _run()

        blade.get_telemetry_targets_test.assert_called_once_with(names=["otel"])
        module.exit_json.assert_called_once()
        kwargs = module.exit_json.call_args[1]
        assert kwargs["changed"] is False
        assert kwargs["test_response"] == [
            {
                "component_address": "ch1.fm1",
                "component_name": "ch1.fm1",
                "description": "Send a test metric",
                "destination": ENDPOINT,
                "enabled": False,
                "result_details": "",
                "success": True,
                "test_type": "telemetry-target",
                "resource_name": "otel",
            }
        ]

    def test_state_test_missing_target_fails(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="test")
        )
        blade.get_telemetry_targets.return_value = _missing()

        _run()

        blade.get_telemetry_targets_test.assert_not_called()
        module.fail_json.assert_called_once()
        assert "does not exist" in module.fail_json.call_args[1]["msg"]

    def test_state_test_api_error(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="test")
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.get_telemetry_targets_test.return_value = _response(400)

        _run()

        module.fail_json.assert_called_once()
        assert (
            "Failed to test telemetry target otel"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_state_test_rejects_context(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="test", context="peer1")
        )

        _run()

        mock_gs.assert_not_called()
        module.fail_json.assert_called_once()
        assert (
            "context is not supported with state=test"
            in module.fail_json.call_args[1]["msg"]
        )

    # ---------------- validation and gates ----------------

    def test_version_gate_blocks_before_any_call(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(mock_am, mock_gs, mock_lv, _base_params())
        mock_lv.return_value.__gt__ = Mock(return_value=True)

        _run()

        blade.get_telemetry_targets.assert_not_called()
        blade.post_telemetry_targets.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "REST version not supported" in msg
        assert "2.29" in msg

    def test_too_many_resource_attributes(self, mock_am, mock_gs, mock_lv):
        attrs = [{"key": "k%d" % i, "value": "v"} for i in range(11)]
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(resource_attributes=attrs)
        )

        _run()

        mock_gs.assert_not_called()
        module.fail_json.assert_called_once()
        assert "at most 10 resource attributes" in module.fail_json.call_args[1]["msg"]

    def test_attribute_value_with_hyphen_rejected(self, mock_am, mock_gs, mock_lv):
        # the array only answers "Unexpected error" to a hyphen
        attrs = [{"key": "env", "value": "lab-1"}]
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(resource_attributes=attrs)
        )

        _run()

        mock_gs.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Invalid resource attribute value 'lab-1'" in msg
        assert "alphanumeric" in msg

    def test_attribute_key_with_hyphen_rejected(self, mock_am, mock_gs, mock_lv):
        attrs = [{"key": "deployment-env", "value": "prod"}]
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(resource_attributes=attrs)
        )

        _run()

        mock_gs.assert_not_called()
        module.fail_json.assert_called_once()
        assert (
            "Invalid resource attribute key 'deployment-env'"
            in module.fail_json.call_args[1]["msg"]
        )

    @patch(MODULE + ".TelemetryTargetResourceAttributes")
    @patch(MODULE + ".TelemetryTargetPatch")
    def test_attribute_underscore_and_dot_accepted(
        self, mock_patch_model, mock_attr_model, mock_am, mock_gs, mock_lv
    ):
        attrs = [{"key": "deployment.environment", "value": "prod_1"}]
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(resource_attributes=attrs)
        )
        blade.get_telemetry_targets.return_value = _response(200, [_existing()])
        blade.patch_telemetry_targets.return_value = _response(200)

        _run()

        mock_attr_model.assert_called_once_with(
            key="deployment.environment", value="prod_1"
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_empty_source_rejected(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(mock_am, mock_gs, mock_lv, _base_params(source=""))

        _run()

        mock_gs.assert_not_called()
        blade.patch_telemetry_targets.assert_not_called()
        module.fail_json.assert_called_once()
        assert "source cannot be removed" in module.fail_json.call_args[1]["msg"]

    def test_endpoint_with_scheme_rejected(self, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(endpoint="https://collector:4318")
        )

        _run()

        mock_gs.assert_not_called()
        module.fail_json.assert_called_once()
        assert "without a scheme" in module.fail_json.call_args[1]["msg"]

    @patch(MODULE + ".purefb_argument_spec", return_value={})
    def test_argument_spec_declared(self, mock_spec, mock_am, mock_gs, mock_lv):
        module, blade = self._setup(
            mock_am, mock_gs, mock_lv, _base_params(state="absent")
        )
        blade.get_telemetry_targets.return_value = _missing()

        _run()

        kwargs = mock_am.call_args[1]
        assert kwargs["supports_check_mode"] is True
        # checked by the module itself, for the states that are no removal
        assert "mutually_exclusive" not in kwargs
        spec = mock_am.call_args[0][0]
        assert spec["target_api_token"]["no_log"] is True
        assert spec["resource_attributes"]["options"]["key"]["no_log"] is False
        # omitted options are left alone on an existing target
        for option in ("enabled", "transport", "vendor"):
            assert "default" not in spec[option]
        assert spec["enabled"]["type"] == "bool"
        assert "otlp-grpc-without-tls" in spec["transport"]["choices"]
        assert "datadog" in spec["vendor"]["choices"]


@patch(MODULE + ".LooseVersion")
@patch(MODULE + ".get_system")
@patch(MODULE + ".AnsibleModule")
@patch(MODULE + ".HAS_PYPURECLIENT", False)
def test_main_fails_without_sdk(mock_am, mock_gs, mock_lv):
    module = _module(_base_params())
    mock_am.return_value = module

    _run()

    mock_gs.assert_not_called()
    module.fail_json.assert_called_once()
    assert "py-pure-client" in module.fail_json.call_args[1]["msg"]


def _array(targets=()):
    """A stand-in for the array that reads names as the array does.

    In a read a comma separates names, an empty entry is dropped, letter
    case and white space around a name do not count, * is no pattern and one
    missing name refuses the request.
    """
    blade = Mock()
    by_name = dict((target.name.lower(), target) for target in targets)

    def get_telemetry_targets(names=None, context_names=None):
        wanted = [
            part.strip().lower()
            for name in names
            for part in name.split(",")
            if part.strip()
        ]
        if wanted and not [name for name in wanted if name not in by_name]:
            return _response(200, [by_name[name] for name in wanted])
        return _missing()

    blade.get_telemetry_targets.side_effect = get_telemetry_targets
    blade.get_telemetry_targets_test.return_value = _response(200, [])
    for method in WRITES:
        getattr(blade, method).return_value = _response(200)
    return blade


def _task(params, blade, check_mode=False, version_ok=True):
    """Run main() against the stand-in array and return the module."""
    module = _module(params, check_mode)
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
        module.get_system = stack.enter_context(
            patch(MODULE + ".get_system", return_value=blade)
        )
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        loose = stack.enter_context(patch(MODULE + ".LooseVersion"))
        loose.return_value.__gt__ = Mock(return_value=not version_ok)
        _run()
    return module


def _requests(blade):
    """The requests a task sent to the array, as (method, keyword arguments)."""
    return [
        (name, kwargs)
        for name, args, kwargs in blade.mock_calls
        if name.startswith(("get_", "post_", "patch_", "delete_"))
    ]


def _no_write(blade):
    for method in WRITES:
        getattr(blade, method).assert_not_called()


def _two_targets():
    return [_existing(), _existing(name="otel2")]


class TestPurefbTelemetryTargetRemovalName:
    """state=absent removes the one target that the task names, or nothing."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MODULE].absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        ["otel,otel2", "otel,otel", "otel,", ",otel", "otel, otel2", "otel*", "*"],
    )
    def test_list_or_pattern_removes_nothing(self, name, check_mode):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(LIST_OR_PATTERN.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["", " ", "   "])
    def test_empty_name_removes_nothing(self, name, check_mode):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(EMPTY_NAME.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "state, name",
        [("present", "otel,"), ("test", "otel,"), ("test", "otel,otel2")],
    )
    def test_only_a_removing_task_is_settled_by_its_name(self, state, name):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, state=state), blade, check_mode=True)
        module.warn.assert_not_called()
        module.get_system.assert_called_once()
        blade.get_telemetry_targets.assert_called_once_with(names=[name])

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["OTEL", " otel ", "Otel"])
    def test_other_spelling_is_removed_under_the_stored_name(self, name, check_mode):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            _no_write(blade)
        else:
            blade.delete_telemetry_targets.assert_called_once_with(names=["otel"])

    def test_refused_delete_names_the_target_as_stored(self):
        blade = _array(_two_targets())
        blade.delete_telemetry_targets.return_value = _response(
            400, message="Telemetry Target is in use by a policy."
        )
        module = _task(_base_params(name="OTEL", state="absent"), blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to delete telemetry target otel. Error: Telemetry Target "
            "is in use by a policy. Remove the target from every telemetry "
            "metrics policy before deleting it."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["otel9", "OTEL9", "realm1::otel"])
    def test_missing_target_is_unchanged_without_a_warning(self, name, check_mode):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, state="absent"), blade, check_mode)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        _no_write(blade)


BAD_VALUES = [
    {"endpoint": "https://collector.example.com:4318"},
    {"source": ""},
    {"resource_attributes": [{"key": "a b", "value": "v"}]},
    {"resource_attributes": [{"key": "k", "value": "v-1"}]},
    {"resource_attributes": [{"key": "k%d" % i, "value": "v"} for i in range(11)]},
    {"ca_certificate": "ca1", "ca_certificate_group": "group1"},
    {"ca_certificate": "", "ca_certificate_group": ""},
]


class TestPurefbTelemetryTargetRemovalValues:
    """What decides nothing for a removal does not fail it."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("values", BAD_VALUES)
    def test_values_do_not_fail_a_removal_of_nothing(self, values, check_mode):
        blade = _array()
        module = _task(_base_params(state="absent", **values), blade, check_mode)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        _no_write(blade)

    @pytest.mark.parametrize("values", BAD_VALUES)
    def test_values_do_not_fail_a_removal(self, values):
        blade = _array(_two_targets())
        module = _task(_base_params(state="absent", **values), blade)
        module.fail_json.assert_not_called()
        blade.delete_telemetry_targets.assert_called_once_with(names=["otel"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("state", ["present", "test"])
    @pytest.mark.parametrize("values", BAD_VALUES)
    def test_values_still_fail_the_other_states(self, values, state):
        blade = _array(_two_targets())
        module = _task(_base_params(state=state, **values), blade)
        module.fail_json.assert_called_once()
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("state", ["present", "test"])
    @pytest.mark.parametrize("group", ["group1", ""])
    def test_two_certificate_options_are_refused(self, group, state):
        blade = _array(_two_targets())
        module = _task(
            _base_params(state=state, ca_certificate="ca1", ca_certificate_group=group),
            blade,
        )
        module.fail_json.assert_called_once_with(msg=EXCLUSIVE)
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("values", [{}] + BAD_VALUES)
    def test_array_without_telemetry_targets_has_nothing_to_remove(
        self, values, check_mode
    ):
        """Such an array has no telemetry targets, so none is there."""
        blade = _array(_two_targets())
        module = _task(
            _base_params(state="absent", **values), blade, check_mode, version_ok=False
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _requests(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["present", "test"])
    def test_array_without_telemetry_targets_still_fails_the_other_states(
        self, state, check_mode
    ):
        blade = _array(_two_targets())
        module = _task(_base_params(state=state), blade, check_mode, version_ok=False)
        module.fail_json.assert_called_once()
        assert "Minimum version required: 2.29" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()
        assert _requests(blade) == []


class TestPurefbTelemetryTargetRefusedRead:
    """A read the array refuses says nothing about the target."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present", "test"])
    def test_refused_read_fails(self, state, check_mode):
        blade = _array(_two_targets())
        blade.get_telemetry_targets.side_effect = None
        blade.get_telemetry_targets.return_value = _response(403, message=REFUSED)
        module = _task(_base_params(state=state), blade, check_mode)
        module.fail_json.assert_called_once_with(
            msg="Failed to read telemetry target otel. Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()
        _no_write(blade)
        blade.get_telemetry_targets_test.assert_not_called()

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_refused_read_without_a_message_fails(self, state):
        blade = _array(_two_targets())
        blade.get_telemetry_targets.side_effect = None
        blade.get_telemetry_targets.return_value = _response(500)
        module = _task(_base_params(state=state), blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to read telemetry target otel. Error: Unknown error"
        )
        _no_write(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet(self, state, check_mode):
        blade = _array(_two_targets())
        blade.get_telemetry_targets.side_effect = None
        blade.get_telemetry_targets.return_value = _response(400, message=NOT_IN_FLEET)
        module = _task(_base_params(state=state, context="array9"), blade, check_mode)
        module.fail_json.assert_called_once_with(
            msg="Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        module.exit_json.assert_not_called()
        blade.get_telemetry_targets.assert_called_once_with(
            names=["otel"], context_names=["array9"]
        )
        _no_write(blade)

    def test_same_refusal_without_a_context_keeps_the_message_of_the_array(self):
        blade = _array(_two_targets())
        blade.get_telemetry_targets.side_effect = None
        blade.get_telemetry_targets.return_value = _response(400, message=NOT_IN_FLEET)
        module = _task(_base_params(state="absent"), blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to read telemetry target otel. "
            "Error: Cannot find array in fleet"
        )

    def test_rename_target_whose_read_is_refused_fails(self):
        blade = _array()
        blade.get_telemetry_targets.side_effect = [
            _missing(),
            _response(403, message=REFUSED),
        ]
        module = _task(_base_params(rename="otel-prod"), blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to read telemetry target otel-prod. "
            "Error: Operation not permitted."
        )
        _no_write(blade)


class TestPurefbTelemetryTargetContext:
    """Every request of a task goes to the array its context names."""

    def _flows(self):
        return [
            (_base_params(state="absent"), _two_targets()),
            (_base_params(state="absent", name=" OTEL "), _two_targets()),
            (_base_params(endpoint="other.example.com:4318"), _two_targets()),
            (_base_params(rename="otel-prod", enabled=True), _two_targets()),
            (_base_params(name="otel3"), _two_targets()),
        ]

    @pytest.mark.parametrize("context", ["", "array2"])
    def test_every_request_carries_the_context_or_none_does(self, context):
        for params, targets in self._flows():
            params["context"] = context
            blade = _array(targets)
            module = _task(params, blade)
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=True)
            requests = _requests(blade)
            assert [name for name, kwargs in requests if name in WRITES]
            for name, kwargs in requests:
                if context:
                    assert kwargs.get("context_names") == [context], name
                else:
                    assert "context_names" not in kwargs, name


SEVERAL_TARGETS = (
    "name must be the name of one telemetry target: in {0} the array reads a "
    "comma as a separator of names."
)
NOT_TESTED = "Telemetry target {0} was not tested: check mode sends no test metric."


class TestPurefbTelemetryTargetOneTarget:
    """state=present creates or changes the one target that the task names."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "overrides",
        [
            {},
            {"enabled": True},
            {"rename": "otel3"},
            {"endpoint": "other.example.com:4318"},
            {"resource_attributes": []},
        ],
    )
    @pytest.mark.parametrize(
        "name",
        [
            "otel,otel2",
            "otel2,otel",
            "otel, otel2",
            ",otel,otel2,",
            "otel,otel9",
            "otel8,otel9",
            "otel,*",
        ],
    )
    def test_list_of_targets_is_refused_before_the_array_is_contacted(
        self, name, overrides, check_mode
    ):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, **overrides), blade, check_mode)
        module.fail_json.assert_called_once_with(msg=SEVERAL_TARGETS.format(name))
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            "otel",
            "OTEL",
            " otel ",
            "otel,",
            ",otel",
            "otel, ",
            "otel,otel",
            "otel,OTEL",
        ],
    )
    def test_one_name_changes_that_target_under_its_stored_name(self, name, check_mode):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, enabled=True), blade, check_mode)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        requests = _requests(blade)
        assert requests[0] == ("get_telemetry_targets", {"names": [name]})
        if check_mode:
            assert len(requests) == 1
        else:
            assert [method for method, kwargs in requests[1:]] == [
                "patch_telemetry_targets"
            ]
            assert requests[1][1]["names"] == ["otel"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["otel9", "otel9,", "otel*", "*"])
    def test_name_the_array_does_not_have_is_left_to_the_create(self, name, check_mode):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name), blade, check_mode)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        requests = _requests(blade)
        assert requests[0] == ("get_telemetry_targets", {"names": [name]})
        if check_mode:
            assert len(requests) == 1
        else:
            assert [method for method, kwargs in requests[1:]] == [
                "post_telemetry_targets"
            ]
            assert requests[1][1]["names"] == [name]

    def test_test_of_a_list_is_not_refused(self):
        blade = _array(_two_targets())
        module = _task(_base_params(name="otel,otel2", state="test"), blade)
        module.fail_json.assert_not_called()
        assert _requests(blade) == [
            ("get_telemetry_targets", {"names": ["otel,otel2"]}),
            ("get_telemetry_targets_test", {"names": ["otel,otel2"]}),
        ]


class TestPurefbTelemetryTargetTestInCheckMode:
    """Check mode sends no test: it would deliver a metric to the receiver."""

    @pytest.mark.parametrize("name, stored", [("otel", "otel"), ("OTEL2", "otel2")])
    def test_check_mode_reads_the_target_and_sends_no_test(self, name, stored):
        blade = _array(_two_targets())
        module = _task(_base_params(name=name, state="test"), blade, check_mode=True)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(
            changed=False, test_response=[], msg=NOT_TESTED.format(name)
        )
        assert _requests(blade) == [("get_telemetry_targets", {"names": [name]})]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_missing_target_fails_in_check_mode_as_in_a_real_run(self, check_mode):
        blade = _array(_two_targets())
        module = _task(_base_params(name="otel9", state="test"), blade, check_mode)
        module.fail_json.assert_called_once_with(
            msg="Telemetry target otel9 does not exist"
        )
        blade.get_telemetry_targets_test.assert_not_called()

    def test_real_run_sends_the_test(self):
        blade = _array(_two_targets())
        module = _task(_base_params(state="test"), blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, test_response=[])
        assert _requests(blade) == [
            ("get_telemetry_targets", {"names": ["otel"]}),
            ("get_telemetry_targets_test", {"names": ["otel"]}),
        ]
