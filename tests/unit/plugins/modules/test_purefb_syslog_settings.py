# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the purefb_syslog_settings module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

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

from plugins.modules.purefb_syslog_settings import (
    main,
    get_settings,
    update_settings,
    _reference_name,
)

MODULE_PATH = "plugins.modules.purefb_syslog_settings"


def _params(**overrides):
    params = {
        "name": None,
        "state": "present",
        "ca_certificate": None,
        "ca_certificate_group": None,
    }
    params.update(overrides)
    return params


def _module(**overrides):
    module = Mock()
    module.params = _params(**overrides)
    module.check_mode = False
    module.fail_json = Mock(side_effect=SystemExit)
    module.exit_json = Mock(side_effect=SystemExit)
    return module


def _ref(name):
    """A reference as the array returns it: a dict, all-None when unset."""
    if name:
        return {"name": name, "id": "ref-id", "resource_type": "certificates"}
    return {"name": None, "id": None, "resource_type": None}


def _settings(ca_certificate=None, ca_certificate_group=None):
    """The settings singleton shaped like a GET result."""
    obj = Mock(spec=["id", "name", "ca_certificate", "ca_certificate_group"])
    obj.name = "management"
    obj.ca_certificate = _ref(ca_certificate)
    obj.ca_certificate_group = _ref(ca_certificate_group)
    return obj


def _response(status_code=200, items=None):
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    return response


def _named(*names):
    """Lookup items as the array returns them: objects carrying the stored name."""
    items = []
    for name in names:
        item = Mock(spec=["name"])
        item.name = name
        items.append(item)
    return items


def _blade(settings=None, cert_status=200, group_status=200, patch_status=200):
    blade = Mock()
    blade.get_syslog_servers_settings.return_value = _response(
        items=[settings] if settings is not None else []
    )
    blade.get_certificates.return_value = _response(cert_status)
    blade.get_certificate_groups.return_value = _response(group_status)
    blade.patch_syslog_servers_settings.return_value = _response(patch_status)
    return blade


class TestReferenceName:
    """_reference_name must read dict references, object references and unset values."""

    def test_reads_name_from_dict(self):
        assert (
            _reference_name(_settings(ca_certificate="ca1"), "ca_certificate") == "ca1"
        )

    def test_unset_dict_is_none(self):
        assert _reference_name(_settings(), "ca_certificate") is None

    def test_empty_name_is_none(self):
        obj = Mock(spec=["ca_certificate"])
        obj.ca_certificate = {"name": ""}
        assert _reference_name(obj, "ca_certificate") is None

    def test_reads_name_from_object(self):
        ref = Mock(spec=["name"])
        ref.name = "grp1"
        obj = Mock(spec=["ca_certificate_group"])
        obj.ca_certificate_group = ref
        assert _reference_name(obj, "ca_certificate_group") == "grp1"

    def test_missing_field_is_none(self):
        assert _reference_name(Mock(spec=["name"]), "ca_certificate") is None


class TestGetSettings:
    """get_settings must find the singleton and fail clearly otherwise."""

    def test_returns_the_single_object_without_names(self):
        settings = _settings()
        blade = _blade(settings)
        assert get_settings(_module(), blade) is settings
        blade.get_syslog_servers_settings.assert_called_once_with()

    def test_queries_by_name_when_given(self):
        settings = _settings()
        blade = _blade(settings)
        assert get_settings(_module(name="management"), blade) is settings
        blade.get_syslog_servers_settings.assert_called_once_with(names=["management"])

    @patch(MODULE_PATH + ".get_error_message", return_value="boom")
    def test_fails_on_api_error(self, mock_error):
        module = _module()
        blade = _blade()
        blade.get_syslog_servers_settings.return_value = _response(400)
        try:
            get_settings(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read syslog server settings" in msg
        assert "boom" in msg

    def test_fails_when_nothing_is_returned(self):
        module = _module()
        try:
            get_settings(module, _blade())
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "No syslog server settings" in module.fail_json.call_args[1]["msg"]

    def test_fails_when_several_objects_and_no_name(self):
        module = _module()
        other = _settings()
        other.name = "data-audit"
        blade = _blade()
        blade.get_syslog_servers_settings.return_value = _response(
            items=[_settings(), other]
        )
        try:
            get_settings(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "More than one" in msg
        assert "management, data-audit" in msg

    def test_fails_when_name_is_realm_qualified(self):
        """The array returns its object whatever name is asked for."""
        module = _module(name="realm1::management")
        blade = _blade(_settings())
        try:
            get_settings(module, blade)
        except SystemExit:
            pass
        blade.get_syslog_servers_settings.assert_called_once_with(
            names=["realm1::management"]
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "realm1::management does not exist" in msg
        assert "array-wide" in msg
        assert "cannot be scoped to a realm" in msg
        assert msg.endswith("the settings object of this array is management.")

    def test_fails_when_name_is_unknown(self):
        module = _module(name="nosuch")
        blade = _blade(_settings())
        try:
            get_settings(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Syslog server settings object nosuch does not exist" in msg
        assert msg.endswith("the settings object of this array is management.")

    def test_name_selects_one_of_several_objects(self):
        module = _module(name="data-audit")
        other = _settings()
        other.name = "data-audit"
        blade = _blade()
        blade.get_syslog_servers_settings.return_value = _response(
            items=[_settings(), other]
        )
        assert get_settings(module, blade) is other
        module.fail_json.assert_not_called()

    def test_name_mismatch_lists_every_object(self):
        module = _module(name="realm1::data-audit")
        other = _settings()
        other.name = "data-audit"
        blade = _blade()
        blade.get_syslog_servers_settings.return_value = _response(
            items=[_settings(), other]
        )
        try:
            get_settings(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "realm1::data-audit does not exist" in msg
        assert msg.endswith("management, data-audit.")

    def test_name_in_another_case_is_the_settings_object(self):
        """The array matches object names without regard to case."""
        settings = _settings()
        module = _module(name="Management")
        blade = _blade(settings)
        assert get_settings(module, blade) is settings
        blade.get_syslog_servers_settings.assert_called_once_with(names=["Management"])
        module.fail_json.assert_not_called()

    def test_name_in_another_case_selects_one_of_several_objects(self):
        module = _module(name="DATA-AUDIT")
        other = _settings()
        other.name = "data-audit"
        blade = _blade()
        blade.get_syslog_servers_settings.return_value = _response(
            items=[_settings(), other]
        )
        assert get_settings(module, blade) is other
        module.fail_json.assert_not_called()

    def test_realm_qualified_name_in_another_case_still_fails(self):
        module = _module(name="REALM1::Management")
        try:
            get_settings(module, _blade(_settings()))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "REALM1::Management does not exist" in msg
        assert msg.endswith("the settings object of this array is management.")

    def test_object_without_a_name_fails_with_the_message(self):
        """A nameless object must not turn the refusal into an exception."""
        nameless = _settings()
        nameless.name = None
        module = _module(name="management")
        try:
            get_settings(module, _blade(nameless))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Syslog server settings object management does not exist" in msg


class TestUpdateSettings:
    """update_settings must PATCH only what differs and report it."""

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_sets_certificate_when_different(self, mock_model):
        module = _module(ca_certificate="ca2")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_called_once_with(names=["ca2"])
        mock_model.assert_called_once_with(ca_certificate={"name": "ca2"})
        blade.patch_syslog_servers_settings.assert_called_once_with(
            names=["management"], syslog_server_settings=mock_model.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_sets_certificate_when_nothing_configured(self, mock_model):
        module = _module(ca_certificate="ca1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings())
        except SystemExit:
            pass
        mock_model.assert_called_once_with(ca_certificate={"name": "ca1"})
        module.exit_json.assert_called_once_with(changed=True)

    def test_no_change_when_certificate_matches(self):
        module = _module(ca_certificate="ca1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_not_called()
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_switches_to_certificate_group(self, mock_model):
        """The array refuses both references, so the switch clears the certificate."""
        module = _module(ca_certificate_group="grp1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificate_groups.assert_called_once_with(names=["grp1"])
        blade.get_certificates.assert_not_called()
        mock_model.assert_called_once_with(
            ca_certificate_group={"name": "grp1"}, ca_certificate={"name": ""}
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_switches_back_to_certificate(self, mock_model):
        """Switching from a group to a certificate clears the group."""
        module = _module(ca_certificate="ca1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate_group="grp1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_called_once_with(names=["ca1"])
        mock_model.assert_called_once_with(
            ca_certificate={"name": "ca1"}, ca_certificate_group={"name": ""}
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_no_change_when_group_matches(self):
        module = _module(ca_certificate_group="grp1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate_group="grp1"))
        except SystemExit:
            pass
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".get_error_message", return_value="boom")
    def test_fails_when_certificate_is_missing(self, mock_error):
        module = _module(ca_certificate="nope")
        blade = _blade(cert_status=400)
        try:
            update_settings(module, blade, _settings())
        except SystemExit:
            pass
        module.fail_json.assert_called_once_with(
            msg="Certificate nope does not exist. Error: boom"
        )
        blade.patch_syslog_servers_settings.assert_not_called()

    @patch(MODULE_PATH + ".get_error_message", return_value="boom")
    def test_fails_when_certificate_group_is_missing(self, mock_error):
        module = _module(ca_certificate_group="nope")
        blade = _blade(group_status=400)
        try:
            update_settings(module, blade, _settings())
        except SystemExit:
            pass
        module.fail_json.assert_called_once_with(
            msg="Certificate group nope does not exist. Error: boom"
        )
        blade.patch_syslog_servers_settings.assert_not_called()

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_empty_string_clears_certificate(self, mock_model):
        module = _module(ca_certificate="")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_not_called()
        mock_model.assert_called_once_with(ca_certificate={"name": ""})
        blade.patch_syslog_servers_settings.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    def test_empty_string_is_idempotent_when_unset(self):
        module = _module(ca_certificate="")
        blade = _blade()
        try:
            update_settings(module, blade, _settings())
        except SystemExit:
            pass
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_empty_certificate_leaves_a_configured_group_alone(self):
        module = _module(ca_certificate="")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate_group="grp1"))
        except SystemExit:
            pass
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_absent_clears_configured_certificate(self, mock_model):
        module = _module(state="absent")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        mock_model.assert_called_once_with(ca_certificate={"name": ""})
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_absent_clears_configured_group(self, mock_model):
        module = _module(state="absent")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate_group="grp1"))
        except SystemExit:
            pass
        mock_model.assert_called_once_with(ca_certificate_group={"name": ""})
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_is_idempotent_when_nothing_configured(self):
        module = _module(state="absent")
        blade = _blade()
        try:
            update_settings(module, blade, _settings())
        except SystemExit:
            pass
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_absent_ignores_requested_names(self, mock_model):
        module = _module(state="absent", ca_certificate="ca2")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_not_called()
        mock_model.assert_called_once_with(ca_certificate={"name": ""})
        module.exit_json.assert_called_once_with(changed=True)

    def test_nothing_requested_is_no_change(self):
        module = _module()
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_check_mode_reports_change_without_patching(self):
        module = _module(ca_certificate="ca2")
        module.check_mode = True
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".get_error_message", return_value="boom")
    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_fails_when_patch_is_rejected(self, mock_model, mock_error):
        module = _module(ca_certificate="ca2")
        blade = _blade(patch_status=400)
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Updating syslog server settings management failed" in msg
        assert "boom" in msg
        module.exit_json.assert_not_called()

    def test_no_change_when_realm_certificate_matches(self):
        module = _module(ca_certificate="realm1::ca1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="realm1::ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_not_called()
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_realm_certificate_is_looked_up_and_sent_qualified(self, mock_model):
        """A bare name and its realm namesake are different certificates."""
        module = _module(ca_certificate="realm1::ca1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_called_once_with(names=["realm1::ca1"])
        mock_model.assert_called_once_with(ca_certificate={"name": "realm1::ca1"})
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_bare_group_replaces_its_realm_namesake(self, mock_model):
        module = _module(ca_certificate_group="grp1")
        blade = _blade()
        try:
            update_settings(
                module, blade, _settings(ca_certificate_group="realm1::grp1")
            )
        except SystemExit:
            pass
        blade.get_certificate_groups.assert_called_once_with(names=["grp1"])
        mock_model.assert_called_once_with(ca_certificate_group={"name": "grp1"})
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_switches_from_realm_certificate_to_realm_group(self, mock_model):
        module = _module(ca_certificate_group="realm1::grp1")
        blade = _blade()
        try:
            update_settings(module, blade, _settings(ca_certificate="realm1::ca1"))
        except SystemExit:
            pass
        blade.get_certificate_groups.assert_called_once_with(names=["realm1::grp1"])
        mock_model.assert_called_once_with(
            ca_certificate_group={"name": "realm1::grp1"}, ca_certificate={"name": ""}
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_absent_clears_realm_group(self, mock_model):
        module = _module(state="absent")
        blade = _blade()
        try:
            update_settings(
                module, blade, _settings(ca_certificate_group="realm1::grp1")
            )
        except SystemExit:
            pass
        mock_model.assert_called_once_with(ca_certificate_group={"name": ""})
        module.exit_json.assert_called_once_with(changed=True)

    def test_certificate_in_another_case_is_not_a_change(self):
        """The array finds CA1 as ca1; naming it in another case changes nothing."""
        module = _module(ca_certificate="CA1")
        blade = _blade()
        blade.get_certificates.return_value = _response(items=_named("ca1"))
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_called_once_with(names=["CA1"])
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_certificate_in_another_case_is_not_a_change_in_check_mode(self):
        """Check mode must not announce a change the real run would not make."""
        module = _module(ca_certificate="CA1")
        module.check_mode = True
        blade = _blade()
        blade.get_certificates.return_value = _response(items=_named("ca1"))
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_realm_group_in_another_case_is_not_a_change(self):
        module = _module(ca_certificate_group="REALM1::Grp1")
        blade = _blade()
        blade.get_certificate_groups.return_value = _response(
            items=_named("realm1::grp1")
        )
        try:
            update_settings(
                module, blade, _settings(ca_certificate_group="realm1::grp1")
            )
        except SystemExit:
            pass
        blade.get_certificate_groups.assert_called_once_with(names=["REALM1::Grp1"])
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_new_certificate_is_sent_in_the_stored_spelling(self, mock_model):
        """The settings accept a reference only as the array spells it."""
        module = _module(ca_certificate="CA2")
        blade = _blade()
        blade.get_certificates.return_value = _response(items=_named("ca2"))
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        blade.get_certificates.assert_called_once_with(names=["CA2"])
        mock_model.assert_called_once_with(ca_certificate={"name": "ca2"})
        blade.patch_syslog_servers_settings.assert_called_once_with(
            names=["management"], syslog_server_settings=mock_model.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_new_realm_group_is_sent_in_the_stored_spelling(self, mock_model):
        module = _module(ca_certificate_group="REALM1::Grp1")
        blade = _blade()
        blade.get_certificate_groups.return_value = _response(
            items=_named("realm1::grp1")
        )
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        mock_model.assert_called_once_with(
            ca_certificate_group={"name": "realm1::grp1"}, ca_certificate={"name": ""}
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_exact_spelling_wins_over_a_case_variant(self, mock_model):
        module = _module(ca_certificate="ca2")
        blade = _blade()
        blade.get_certificates.return_value = _response(items=_named("CA2", "ca2"))
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        mock_model.assert_called_once_with(ca_certificate={"name": "ca2"})
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    def test_name_is_sent_as_written_when_the_lookup_names_nothing_like_it(
        self, mock_model
    ):
        module = _module(ca_certificate="ca2")
        blade = _blade()
        blade.get_certificates.return_value = _response(items=_named("other", None))
        try:
            update_settings(module, blade, _settings(ca_certificate="ca1"))
        except SystemExit:
            pass
        mock_model.assert_called_once_with(ca_certificate={"name": "ca2"})
        module.exit_json.assert_called_once_with(changed=True)


class TestMain:
    """main() wiring: SDK guard, version gate, argument spec."""

    @patch(MODULE_PATH + ".SyslogServerSettings")
    @patch(MODULE_PATH + ".LooseVersion")
    @patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
    def test_sets_certificate_end_to_end(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_loose_version,
        mock_model,
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(ca_certificate="ca2")
        mock_ansible_module.return_value = module
        blade = _blade(_settings(ca_certificate="ca1"))
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        # the module refuses a task that sets both references itself
        assert "mutually_exclusive" not in mock_ansible_module.call_args[1]
        assert mock_ansible_module.call_args[1]["supports_check_mode"] is True
        mock_model.assert_called_once_with(ca_certificate={"name": "ca2"})
        blade.patch_syslog_servers_settings.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".LooseVersion")
    @patch(MODULE_PATH + ".get_rest_api_version", return_value="1.12")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
    def test_version_gate_fails_before_any_read_or_write(
        self, mock_ansible_module, mock_get_system, mock_version, mock_loose_version
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        module = _module(ca_certificate="ca2")
        mock_ansible_module.return_value = module
        blade = _blade(_settings())
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Minimum version required: 2.0" in msg
        blade.get_syslog_servers_settings.assert_not_called()
        blade.patch_syslog_servers_settings.assert_not_called()

    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", False)
    def test_fails_without_sdk(self, mock_ansible_module, mock_get_system):
        module = _module()
        mock_ansible_module.return_value = module

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once_with(
            msg="py-pure-client sdk is required for this module"
        )
        mock_get_system.assert_not_called()

    @patch(MODULE_PATH + ".SyslogServerSettings")
    @patch(MODULE_PATH + ".LooseVersion")
    @patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
    def test_realm_qualified_name_fails_in_check_mode(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_loose_version,
        mock_model,
    ):
        """Check mode must not report a change for a name the array ignores."""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(name="realm1::management", ca_certificate_group="realm1::grp1")
        module.check_mode = True
        mock_ansible_module.return_value = module
        blade = _blade(_settings(ca_certificate="ca1"))
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "realm1::management does not exist" in msg
        assert "array-wide" in msg
        blade.get_certificate_groups.assert_not_called()
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_not_called()

    @patch(MODULE_PATH + ".SyslogServerSettings")
    @patch(MODULE_PATH + ".LooseVersion")
    @patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
    def test_wrong_name_with_state_absent_clears_nothing(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_loose_version,
        mock_model,
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(name="realm1::management", state="absent")
        mock_ansible_module.return_value = module
        blade = _blade(_settings(ca_certificate="ca1"))
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        # no settings object has that name: there is nothing to clear
        module.fail_json.assert_not_called()
        mock_model.assert_not_called()
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    @patch(MODULE_PATH + ".LooseVersion")
    @patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
    def test_matching_name_sets_realm_group_end_to_end(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_loose_version,
        mock_model,
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(name="management", ca_certificate_group="realm1::grp1")
        mock_ansible_module.return_value = module
        blade = _blade(_settings(ca_certificate="ca1"))
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_not_called()
        blade.get_certificate_groups.assert_called_once_with(names=["realm1::grp1"])
        mock_model.assert_called_once_with(
            ca_certificate_group={"name": "realm1::grp1"}, ca_certificate={"name": ""}
        )
        blade.patch_syslog_servers_settings.assert_called_once_with(
            names=["management"], syslog_server_settings=mock_model.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    @patch(MODULE_PATH + ".LooseVersion")
    @patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
    def test_names_in_another_case_set_the_certificate_end_to_end(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_loose_version,
        mock_model,
    ):
        """The settings name and the reference are matched as the array does."""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(name="MANAGEMENT", ca_certificate="Ca2")
        mock_ansible_module.return_value = module
        blade = _blade(_settings(ca_certificate="ca1"))
        blade.get_certificates.return_value = _response(items=_named("ca2"))
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_not_called()
        mock_model.assert_called_once_with(ca_certificate={"name": "ca2"})
        blade.patch_syslog_servers_settings.assert_called_once_with(
            names=["management"], syslog_server_settings=mock_model.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".SyslogServerSettings")
    @patch(MODULE_PATH + ".LooseVersion")
    @patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
    @patch(MODULE_PATH + ".get_system")
    @patch(MODULE_PATH + ".AnsibleModule")
    @patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
    def test_names_in_another_case_are_unchanged_in_check_mode(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        mock_loose_version,
        mock_model,
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = _module(name="Management", ca_certificate="CA1")
        module.check_mode = True
        mock_ansible_module.return_value = module
        blade = _blade(_settings(ca_certificate="ca1"))
        blade.get_certificates.return_value = _response(items=_named("ca1"))
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_not_called()
        mock_model.assert_not_called()
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


LIST_OR_PATTERN = (
    "name {0!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
EMPTY_NAME = (
    "name {0!r} is not the name of one object: it is empty. Nothing was removed."
)
EXCLUSIVE = "parameters are mutually exclusive: ca_certificate|ca_certificate_group"
NO_OBJECT = (
    "Syslog server settings object {0} does not exist. Syslog server settings "
    "are array-wide and cannot be scoped to a realm; the settings object of "
    "this array is management."
)
EMPTY_NAME_SETS = (
    "name is empty, which is the name of no syslog server settings object. "
    "Omit name to change the settings object of the array."
)
# Tasks that remove references and set none.
CLEARING = [
    {"state": "absent"},
    {"state": "absent", "ca_certificate": "ca2"},
    {"ca_certificate": ""},
    {"ca_certificate_group": ""},
    {"ca_certificate": "", "ca_certificate_group": ""},
]
# Names that are not the name of the settings object of the array, which the
# array answers with that object all the same.
OTHER_NAMES = ["nosuch", "realm1::management", " management ", "management2"]


def _task(blade, check_mode=False, **params):
    """Run main() against the stand-in array and return the module.

    The array answers a read of the settings with its settings object
    whatever name is asked for, as _blade() does. The body of a write is
    the keyword arguments of SyslogServerSettings.
    """
    module = _module(**params)
    module.check_mode = check_mode
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE_PATH + ".AnsibleModule", return_value=module))
        module.get_system = stack.enter_context(
            patch(MODULE_PATH + ".get_system", return_value=blade)
        )
        stack.enter_context(patch(MODULE_PATH + ".HAS_PYPURECLIENT", True))
        stack.enter_context(
            patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
        )
        loose = stack.enter_context(patch(MODULE_PATH + ".LooseVersion"))
        loose.return_value.__gt__ = Mock(return_value=False)
        stack.enter_context(
            patch(MODULE_PATH + ".SyslogServerSettings", side_effect=lambda **kw: kw)
        )
        try:
            main()
        except SystemExit:
            pass
    return module


class TestRemovalName:
    """A task that only clears, clears the references of the settings object
    it names, or nothing."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MODULE_PATH].absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["", " ", "   "])
    @pytest.mark.parametrize("task", CLEARING)
    def test_empty_name_clears_nothing(self, task, name, check_mode):
        """An empty name is not an omitted one."""
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(blade, check_mode, name=name, **task)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(EMPTY_NAME.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            "*",
            "man*",
            "management,nosuch",
        ],
    )
    @pytest.mark.parametrize("task", CLEARING)
    def test_list_or_pattern_clears_nothing(self, task, name, check_mode):
        blade = _blade(_settings(ca_certificate_group="group1"))
        module = _task(blade, check_mode, name=name, **task)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(LIST_OR_PATTERN.format(name))
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", OTHER_NAMES)
    @pytest.mark.parametrize("task", CLEARING)
    def test_name_of_no_settings_object_clears_nothing(self, task, name, check_mode):
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(blade, check_mode, name=name, **task)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_syslog_servers_settings.assert_called_once_with(names=[name])
        blade.patch_syslog_servers_settings.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [None, "management", "MANAGEMENT"])
    @pytest.mark.parametrize("task", CLEARING[:3])
    def test_named_or_omitted_settings_object_is_cleared(self, task, name, check_mode):
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(blade, check_mode, name=name, **task)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            blade.patch_syslog_servers_settings.assert_not_called()
        else:
            blade.patch_syslog_servers_settings.assert_called_once_with(
                names=["management"],
                syslog_server_settings={"ca_certificate": {"name": ""}},
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            "nosuch",
            "",
            " ",
            "*",
        ],
    )
    def test_refused_read_fails_only_a_task_whose_name_can_be_one(
        self, name, check_mode
    ):
        """A value that is no name is settled before the array is asked."""
        blade = _blade(_settings(ca_certificate="ca1"))
        blade.get_syslog_servers_settings.return_value = _response(403)
        with patch(MODULE_PATH + ".get_error_message", return_value="Not permitted."):
            module = _task(blade, check_mode, name=name, state="absent")
        if name == "nosuch":
            module.fail_json.assert_called_once_with(
                msg="Failed to read syslog server settings. Error: Not permitted."
            )
            module.exit_json.assert_not_called()
        else:
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            blade.get_syslog_servers_settings.assert_not_called()

    def test_read_without_an_object_still_fails_a_removal(self):
        blade = _blade()
        module = _task(blade, name="nosuch", state="absent")
        module.fail_json.assert_called_once_with(
            msg="No syslog server settings object found."
        )


class TestNameOfATaskThatSets:
    """A task that sets a reference changes the settings object it names."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task",
        [
            {"ca_certificate": "ca2"},
            {"ca_certificate_group": "group1"},
            {"ca_certificate": "ca1"},
            {"ca_certificate": "ca2", "ca_certificate_group": ""},
        ],
    )
    @pytest.mark.parametrize("name", ["", " ", "   "])
    def test_empty_name_is_not_the_settings_object(self, name, task, check_mode):
        """An empty name is not an omitted one: the task is refused before the
        array is contacted and nothing is set."""
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(blade, check_mode, name=name, **task)
        module.fail_json.assert_called_once_with(msg=EMPTY_NAME_SETS)
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_empty_name_does_not_match_an_object_without_a_name(self):
        nameless = _settings(ca_certificate="ca1")
        nameless.name = None
        blade = _blade(nameless)
        module = _module(name="", ca_certificate="ca2")
        with pytest.raises(SystemExit):
            get_settings(module, blade)
        module.fail_json.assert_called_once_with(
            msg="Syslog server settings object  does not exist. Syslog server "
            "settings are array-wide and cannot be scoped to a realm; the "
            "settings object of this array is ."
        )
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", OTHER_NAMES + ["*", "management,"])
    def test_other_name_still_fails(self, name, check_mode):
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(blade, check_mode, name=name, ca_certificate="ca2")
        module.fail_json.assert_called_once_with(msg=NO_OBJECT.format(name))
        module.warn.assert_not_called()
        blade.get_syslog_servers_settings.assert_called_once_with(names=[name])
        blade.patch_syslog_servers_settings.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_empty_name_of_a_task_that_asks_for_nothing_is_read_as_before(
        self, check_mode
    ):
        """Nothing can change: the task reports the settings object unchanged."""
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(blade, check_mode, name="")
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_syslog_servers_settings.assert_called_once_with()
        blade.patch_syslog_servers_settings.assert_not_called()

    def test_other_name_of_a_task_that_asks_for_nothing_still_fails(self):
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(blade, name="nosuch")
        module.fail_json.assert_called_once_with(msg=NO_OBJECT.format("nosuch"))


class TestTwoReferences:
    """Only a task that sets a certificate and a certificate group is refused."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [None, "management", "nosuch"])
    def test_two_names_are_refused(self, name, check_mode):
        blade = _blade(_settings(ca_certificate="ca1"))
        module = _task(
            blade,
            check_mode,
            name=name,
            ca_certificate="ca2",
            ca_certificate_group="group1",
        )
        module.fail_json.assert_called_once_with(msg=EXCLUSIVE)
        module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removal_ignores_two_names(self, check_mode):
        blade = _blade(_settings(ca_certificate_group="group1"))
        module = _task(
            blade,
            check_mode,
            state="absent",
            ca_certificate="ca2",
            ca_certificate_group="group2",
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_certificates.assert_not_called()
        blade.get_certificate_groups.assert_not_called()
        if not check_mode:
            blade.patch_syslog_servers_settings.assert_called_once_with(
                names=["management"],
                syslog_server_settings={"ca_certificate_group": {"name": ""}},
            )

    @pytest.mark.parametrize(
        "current, body",
        [
            ({"ca_certificate": "ca1"}, {"ca_certificate": {"name": ""}}),
            (
                {"ca_certificate_group": "group1"},
                {"ca_certificate_group": {"name": ""}},
            ),
        ],
    )
    def test_two_empty_strings_clear_what_is_set(self, current, body):
        blade = _blade(_settings(**current))
        module = _task(blade, ca_certificate="", ca_certificate_group="")
        module.fail_json.assert_not_called()
        blade.patch_syslog_servers_settings.assert_called_once_with(
            names=["management"], syslog_server_settings=body
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_two_empty_strings_with_nothing_set_change_nothing(self):
        blade = _blade(_settings())
        module = _task(blade, ca_certificate="", ca_certificate_group="")
        module.fail_json.assert_not_called()
        blade.patch_syslog_servers_settings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_name_and_empty_string_set_one_and_clear_the_other(self):
        blade = _blade(_settings(ca_certificate_group="group1"))
        blade.get_certificates.return_value = _response(items=_named("ca2"))
        module = _task(blade, ca_certificate="ca2", ca_certificate_group="")
        module.fail_json.assert_not_called()
        blade.patch_syslog_servers_settings.assert_called_once_with(
            names=["management"],
            syslog_server_settings={
                "ca_certificate": {"name": "ca2"},
                "ca_certificate_group": {"name": ""},
            },
        )
        module.exit_json.assert_called_once_with(changed=True)
