# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the purefb_ad module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import re
import sys
import types
from unittest.mock import MagicMock, Mock, call, patch

import pytest

# Mock external dependencies before importing module
sys.modules["pypureclient"] = MagicMock()
sys.modules["pypureclient.flashblade"] = MagicMock()
sys.modules["urllib3"] = MagicMock()
sys.modules["distro"] = MagicMock()
sys.modules["grp"] = MagicMock()
sys.modules["fcntl"] = MagicMock()
sys.modules["pwd"] = MagicMock()
sys.modules["syslog"] = MagicMock()
sys.modules["tty"] = MagicMock()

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

# The version gates must compare real version strings, so the vendored
# LooseVersion is wired in instead of a MagicMock.
from plugins.module_utils.version import LooseVersion  # noqa: E402

_version_module = MagicMock()
_version_module.LooseVersion = LooseVersion
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.version"] = (
    _version_module
)

# test_account is imported under another name so pytest does not collect it.
from plugins.modules.purefb_ad import (  # noqa: E402
    _account_name,
    _ca_reference_kwargs,
    _check_certificate,
    _check_server,
    _get_account,
    _leaf,
    _reference_name,
    _server_of,
    create_account,
    main,
    test_account as ad_test_account,
    update_account,
)

MODULE_PATH = "plugins.modules.purefb_ad"

# What the array answers to a lookup by a name it does not hold. REST 2.30
# answers both lookups with an error. REST 2.17 words the error of the account
# lookup differently, listing the account part of the names, and answers the
# server lookup with an empty list.
AD_MISSING = "Active directory does not exist."
SERVER_MISSING = "Server does not exist."
AD_MISSING_LISTED = (
    "Active Directory configurations with the following names do not exist: {0}"
)
# What a task that joins, changes, tests or rotates is told when it names
# another server than the default one on an array that has no other.
OTHER_SERVER_MESSAGE = (
    "Active Directory Account {0} of server {1} cannot be addressed: servers "
    "require FlashBlade REST version 2.16 or later and this array supports "
    "{2}. It has the default server only, whose account {0} is not the "
    "account the task names."
)


def _error_message(response, default="Unknown error"):
    """What module_utils.common.get_error_message returns for a response."""
    errors = list(getattr(response, "errors", None) or [])
    return errors[0].message if errors else default


@pytest.fixture(autouse=True)
def _array_error_messages():
    """module_utils is mocked, so the error text is read from the response."""
    with patch(MODULE_PATH + ".get_error_message", side_effect=_error_message):
        yield


def _params(**overrides):
    params = {
        "state": "present",
        "username": None,
        "password": None,
        "name": "ad1",
        "computer": None,
        "service": "",
        "existing": False,
        "local_only": False,
        "domain": None,
        "join_ou": None,
        "server": None,
        "directory_servers": None,
        "kerberos_servers": None,
        "service_principals": None,
        "global_catalog_servers": None,
        "encryption": ["aes256-cts-hmac-sha1-96"],
        "ca_certificate": None,
        "ca_certificate_group": None,
    }
    params.update(overrides)
    return params


def _join_params(**overrides):
    params = {
        "domain": "acme.com",
        "username": "Administrator",
        "password": "secret",
    }
    params.update(overrides)
    return _params(**params)


def _module(**overrides):
    module = Mock()
    module.params = _params(**overrides)
    module.check_mode = False
    module.fail_json = Mock(side_effect=SystemExit)
    module.exit_json = Mock(side_effect=SystemExit)
    return module


def _reference(name):
    ref = Mock(spec=["name"])
    ref.name = name
    return ref


def _current(ca_certificate=None, ca_certificate_group=None, **fields):
    """An AD configuration shaped like a GET result.

    ``spec`` matters: the real ActiveDirectory model raises AttributeError for
    anything outside its field set.
    """
    obj = Mock(
        spec=[
            "id",
            "name",
            "computer_name",
            "domain",
            "directory_servers",
            "kerberos_servers",
            "global_catalog_servers",
            "service_principal_names",
            "join_ou",
            "encryption_types",
            "ca_certificate",
            "ca_certificate_group",
            "server",
        ]
    )
    obj.name = "ad1"
    obj.computer_name = "AD1"
    obj.domain = "acme.com"
    obj.directory_servers = ["ldap.acme.com"]
    obj.kerberos_servers = ["kdc.acme.com"]
    obj.global_catalog_servers = ["gc.acme.com"]
    obj.service_principal_names = ["nfs/ad1.acme.com"]
    obj.join_ou = "CN=Computers"
    obj.encryption_types = ["aes256-cts-hmac-sha1-96"]
    obj.ca_certificate = _reference(ca_certificate) if ca_certificate else None
    obj.ca_certificate_group = (
        _reference(ca_certificate_group) if ca_certificate_group else None
    )
    obj.server = None
    for key, value in fields.items():
        setattr(obj, key, value)
    return obj


def _response(status_code=200, items=None, message="array error"):
    """A response shaped like the SDK's.

    An error response carries the array's message and, like the SDK's
    ErrorResponse, has no items.
    """
    if status_code != 200:
        response = Mock(spec=["status_code", "errors"])
        response.status_code = status_code
        response.errors = [Mock(spec=["message"], message=message)]
        return response
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    return response


def _server(name):
    """A server shaped like a GET result, under its stored spelling."""
    server = Mock(spec=["id", "name", "dns", "directory_services"])
    server.name = name
    return server


def _array(accounts=(), servers=("_array_server",), rest="2.30"):
    """A client that answers lookups by name the way the array does.

    Names match without regard to case and come back in their stored
    spelling. A name the array does not hold is answered as the array of
    that REST version does: see AD_MISSING above.
    """
    blade = _blade()
    held = dict((name.lower(), _current(name=name)) for name in accounts)
    known_servers = dict((name.lower(), _server(name)) for name in servers)

    def get_active_directory(names=None, **kwargs):
        account = held.get(names[0].lower())
        if account is not None:
            return _response(items=[account])
        if rest == "2.17":
            return _response(
                status_code=400,
                message=AD_MISSING_LISTED.format(_leaf(names[0])),
            )
        return _response(status_code=400, message=AD_MISSING)

    def get_servers(names=None, **kwargs):
        server = known_servers.get(names[0].lower())
        if server is not None:
            return _response(items=[server])
        if rest == "2.17":
            return _response(items=[])
        return _response(status_code=400, message=SERVER_MISSING)

    blade.get_active_directory.side_effect = get_active_directory
    blade.get_servers.side_effect = get_servers
    return blade


def _blade(status_code=200, items=None):
    blade = Mock()
    response = _response(status_code, items)
    for call in (
        "get_active_directory",
        "post_active_directory",
        "patch_active_directory",
        "delete_active_directory",
        "get_active_directory_test",
        "patch_active_directory_test",
        "get_certificates",
        "get_certificate_groups",
        "get_servers",
        "post_keytabs",
    ):
        getattr(blade, call).return_value = response
    return blade


def _component(success=True):
    component = Mock(
        spec=[
            "component_name",
            "description",
            "destination",
            "enabled",
            "success",
            "test_type",
            "resource",
        ]
    )
    component.component_name = "fm1"
    component.description = "LDAPS connection"
    component.destination = "ldap.acme.com:636"
    component.enabled = True
    component.success = success
    component.test_type = "connectivity"
    component.resource = _reference("ad1")
    return component


class TestCaHelpers:
    """Reference helpers shared by the create, update and test paths."""

    def test_reference_name_returns_name(self):
        assert (
            _reference_name(_current(ca_certificate="ca1"), "ca_certificate") == "ca1"
        )

    def test_reference_name_none_when_unset(self):
        current = _current(ca_certificate="ca1")
        assert _reference_name(current, "ca_certificate_group") is None

    def test_reference_name_none_when_field_missing(self):
        """Older models carry neither field."""
        assert _reference_name(Mock(spec=["name"]), "ca_certificate") is None

    def test_ca_reference_kwargs_empty_without_options(self):
        assert _ca_reference_kwargs(_module()) == {}

    @patch(MODULE_PATH + ".Reference")
    def test_ca_reference_kwargs_certificate(self, mock_reference):
        kwargs = _ca_reference_kwargs(_module(ca_certificate="ca1"))
        mock_reference.assert_called_once_with(name="ca1")
        assert kwargs == {"ca_certificate": mock_reference.return_value}

    @patch(MODULE_PATH + ".Reference")
    def test_ca_reference_kwargs_group(self, mock_reference):
        kwargs = _ca_reference_kwargs(_module(ca_certificate_group="grp1"))
        mock_reference.assert_called_once_with(name="grp1")
        assert kwargs == {"ca_certificate_group": mock_reference.return_value}

    def test_check_certificate_skips_when_unset(self):
        module = _module()
        blade = _blade()
        _check_certificate(module, blade, "ca_certificate")
        blade.get_certificates.assert_not_called()
        module.fail_json.assert_not_called()

    def test_check_certificate_passes_when_present(self):
        module = _module(ca_certificate="ca1")
        blade = _blade()
        _check_certificate(module, blade, "ca_certificate")
        blade.get_certificates.assert_called_once_with(names=["ca1"])
        module.fail_json.assert_not_called()

    @patch(MODULE_PATH + ".get_error_message", return_value="not found")
    def test_check_certificate_fails_when_missing(self, mock_error):
        module = _module(ca_certificate="nope")
        blade = _blade(status_code=400)
        try:
            _check_certificate(module, blade, "ca_certificate")
        except SystemExit:
            pass
        mock_error.assert_called_once_with(blade.get_certificates.return_value)
        module.fail_json.assert_called_once_with(
            msg="Certificate nope does not exist. Error: not found"
        )

    @patch(MODULE_PATH + ".get_error_message", return_value="not found")
    def test_check_certificate_group_fails_when_missing(self, mock_error):
        module = _module(ca_certificate_group="nope")
        blade = _blade(status_code=400)
        try:
            _check_certificate(module, blade, "ca_certificate_group")
        except SystemExit:
            pass
        blade.get_certificate_groups.assert_called_once_with(names=["nope"])
        module.fail_json.assert_called_once_with(
            msg="Certificate group nope does not exist. Error: not found"
        )


@patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
class TestCreateAccount:
    """POST carries the CA reference in both the new and existing-account paths."""

    @patch(MODULE_PATH + ".Reference")
    @patch(MODULE_PATH + ".ActiveDirectoryPost")
    def test_new_account_sends_ca_certificate_reference(
        self, mock_post, mock_reference, _version
    ):
        module = _module(**_join_params(ca_certificate="ca1"))
        blade = _blade()
        try:
            create_account(module, blade)
        except SystemExit:
            pass
        mock_reference.assert_called_once_with(name="ca1")
        post_kwargs = mock_post.call_args[1]
        assert post_kwargs["ca_certificate"] is mock_reference.return_value
        assert "ca_certificate_group" not in post_kwargs
        assert post_kwargs["domain"] == "acme.com"
        blade.post_active_directory.assert_called_once_with(
            names=["ad1"], active_directory=mock_post.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".Reference")
    @patch(MODULE_PATH + ".ActiveDirectoryPost")
    def test_existing_account_sends_ca_certificate_group(
        self, mock_post, mock_reference, _version
    ):
        module = _module(**_join_params(existing=True, ca_certificate_group="grp1"))
        blade = _blade()
        try:
            create_account(module, blade)
        except SystemExit:
            pass
        mock_reference.assert_called_once_with(name="grp1")
        post_kwargs = mock_post.call_args[1]
        assert post_kwargs["ca_certificate_group"] is mock_reference.return_value
        assert "ca_certificate" not in post_kwargs
        # The existing-account body still omits what the domain already holds.
        assert "service_principal_names" not in post_kwargs
        assert "join_ou" not in post_kwargs
        blade.post_active_directory.assert_called_once_with(
            names=["ad1"],
            active_directory=mock_post.return_value,
            join_existing_account=True,
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".Reference")
    @patch(MODULE_PATH + ".ActiveDirectoryPost")
    def test_without_ca_sends_no_reference(self, mock_post, mock_reference, _version):
        module = _module(**_join_params())
        try:
            create_account(module, _blade())
        except SystemExit:
            pass
        mock_reference.assert_not_called()
        post_kwargs = mock_post.call_args[1]
        assert "ca_certificate" not in post_kwargs
        assert "ca_certificate_group" not in post_kwargs

    @patch(MODULE_PATH + ".ActiveDirectoryPost")
    def test_check_mode_makes_no_post(self, mock_post, _version):
        module = _module(**_join_params(ca_certificate="ca1"))
        module.check_mode = True
        blade = _blade()
        try:
            create_account(module, blade)
        except SystemExit:
            pass
        blade.post_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".ActiveDirectoryPost")
    def test_api_error_fails(self, mock_post, _version):
        module = _module(**_join_params(ca_certificate="ca1"))
        blade = _blade(status_code=400)
        try:
            create_account(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to add Active Directory Account ad1" in msg


@patch(MODULE_PATH + ".get_rest_api_version", return_value="2.30")
class TestUpdateAccount:
    """PATCH carries a CA reference only when the name differs."""

    def _blade_with(self, current):
        """A client, carrying the account main() read for update_account."""
        blade = _blade()
        blade.current_ad = current
        return blade

    def test_no_change_when_ca_matches(self, _version):
        module = _module(ca_certificate="ca1")
        blade = self._blade_with(_current(ca_certificate="ca1"))
        try:
            update_account(module, blade, blade.current_ad)
        except SystemExit:
            pass
        blade.patch_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_no_change_when_ca_omitted(self, _version):
        """An omitted option never clears the configured CA."""
        module = _module()
        blade = self._blade_with(_current(ca_certificate="ca1"))
        try:
            update_account(module, blade, blade.current_ad)
        except SystemExit:
            pass
        blade.patch_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".Reference")
    @patch(MODULE_PATH + ".ActiveDirectoryPatch")
    def test_patches_ca_certificate_change(self, mock_patch, mock_reference, _version):
        module = _module(ca_certificate="ca2")
        blade = self._blade_with(_current(ca_certificate="ca1"))
        try:
            update_account(module, blade, blade.current_ad)
        except SystemExit:
            pass
        mock_reference.assert_called_once_with(name="ca2")
        mock_patch.assert_called_once_with(ca_certificate=mock_reference.return_value)
        blade.patch_active_directory.assert_called_once_with(
            names=["ad1"], active_directory=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".Reference")
    @patch(MODULE_PATH + ".ActiveDirectoryPatch")
    def test_switch_to_group_sends_only_the_group(
        self, mock_patch, mock_reference, _version
    ):
        module = _module(ca_certificate_group="grp1")
        blade = self._blade_with(_current(ca_certificate="ca1"))
        try:
            update_account(module, blade, blade.current_ad)
        except SystemExit:
            pass
        mock_reference.assert_called_once_with(name="grp1")
        mock_patch.assert_called_once_with(
            ca_certificate_group=mock_reference.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_group_match_is_idempotent(self, _version):
        module = _module(ca_certificate_group="grp1")
        blade = self._blade_with(_current(ca_certificate_group="grp1"))
        try:
            update_account(module, blade, blade.current_ad)
        except SystemExit:
            pass
        blade.patch_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".ActiveDirectoryPatch")
    def test_check_mode_reports_change_without_patching(self, mock_patch, _version):
        module = _module(ca_certificate="ca2")
        module.check_mode = True
        blade = self._blade_with(_current(ca_certificate="ca1"))
        try:
            update_account(module, blade, blade.current_ad)
        except SystemExit:
            pass
        blade.patch_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".ActiveDirectoryPatch")
    def test_api_error_fails(self, mock_patch, _version):
        module = _module(ca_certificate="ca2")
        blade = self._blade_with(_current(ca_certificate="ca1"))
        blade.patch_active_directory.return_value = _response(status_code=400)
        try:
            update_account(module, blade, blade.current_ad)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to update Active Directory Account ad1" in msg


class TestTestAccount:
    """state=test is read-only and picks GET or PATCH /test by the CA options."""

    def test_without_ca_uses_get(self):
        module = _module(state="test")
        blade = _blade(items=[_component(success=False)])
        try:
            ad_test_account(module, blade)
        except SystemExit:
            pass
        blade.get_active_directory_test.assert_called_once_with(names=["ad1"])
        blade.patch_active_directory_test.assert_not_called()
        kwargs = module.exit_json.call_args[1]
        assert kwargs["changed"] is False
        assert kwargs["test_response"][0]["component_name"] == "fm1"
        assert kwargs["test_response"][0]["success"] == "false"
        assert kwargs["test_response"][0]["enabled"] == "true"
        assert kwargs["test_response"][0]["resource_name"] == "ad1"

    @patch(MODULE_PATH + ".Reference")
    @patch(MODULE_PATH + ".ActiveDirectoryTestPatch")
    def test_with_certificate_uses_patch_test(self, mock_test_patch, mock_reference):
        module = _module(state="test", ca_certificate="ca2")
        blade = _blade(items=[_component()])
        try:
            ad_test_account(module, blade)
        except SystemExit:
            pass
        mock_reference.assert_called_once_with(name="ca2")
        mock_test_patch.assert_called_once_with(
            ca_certificate=mock_reference.return_value
        )
        blade.patch_active_directory_test.assert_called_once_with(
            names=["ad1"], active_directory=mock_test_patch.return_value
        )
        blade.get_active_directory_test.assert_not_called()
        # A test never touches the stored configuration.
        blade.patch_active_directory.assert_not_called()
        kwargs = module.exit_json.call_args[1]
        assert kwargs["changed"] is False
        assert kwargs["test_response"][0]["success"] == "true"

    @patch(MODULE_PATH + ".Reference")
    @patch(MODULE_PATH + ".ActiveDirectoryTestPatch")
    def test_with_group_uses_patch_test(self, mock_test_patch, mock_reference):
        module = _module(state="test", ca_certificate_group="grp1")
        blade = _blade(items=[_component()])
        try:
            ad_test_account(module, blade)
        except SystemExit:
            pass
        mock_test_patch.assert_called_once_with(
            ca_certificate_group=mock_reference.return_value
        )
        blade.patch_active_directory_test.assert_called_once()
        module.exit_json.assert_called_once()

    def test_api_error_fails(self):
        module = _module(state="test", ca_certificate="ca2")
        blade = _blade(status_code=400)
        try:
            ad_test_account(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to test Active Directory Account ad1" in msg


@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
@patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
class TestMain:
    """Version gate and certificate validation run before any write."""

    def _setup(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        params,
        api_version="2.30",
        current=None,
    ):
        module = _module(**params)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade
        mock_version.return_value = api_version
        if current is None:
            blade.get_active_directory.return_value = _response(
                status_code=400, message=AD_MISSING
            )
        else:
            blade.get_active_directory.return_value = _response(items=[current])
        return module, blade

    def _run(self):
        try:
            main()
        except SystemExit:
            pass

    def test_ca_options_are_mutually_exclusive(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        self._setup(mock_ansible_module, mock_get_system, mock_version, _params())
        self._run()
        assert mock_ansible_module.call_args[1]["mutually_exclusive"] == [
            ["ca_certificate", "ca_certificate_group"]
        ]

    def test_gate_blocks_create_on_old_rest(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(ca_certificate="ca1"),
            api_version="2.26",
        )
        self._run()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "ca_certificate" in msg
        assert "2.27" in msg
        blade.post_active_directory.assert_not_called()
        blade.get_certificates.assert_not_called()

    def test_gate_blocks_update_on_old_rest(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(ca_certificate="ca2"),
            api_version="2.26",
            current=_current(ca_certificate="ca1"),
        )
        self._run()
        module.fail_json.assert_called_once()
        blade.patch_active_directory.assert_not_called()

    def test_gate_blocks_test_on_old_rest(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(state="test", ca_certificate_group="grp1"),
            api_version="2.26",
            current=_current(),
        )
        self._run()
        module.fail_json.assert_called_once()
        assert "ca_certificate_group" in module.fail_json.call_args[1]["msg"]
        blade.patch_active_directory_test.assert_not_called()
        blade.get_active_directory_test.assert_not_called()

    def test_gate_passes_at_2_27(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(ca_certificate="ca1"),
            api_version="2.27",
        )
        self._run()
        blade.get_certificates.assert_called_once_with(names=["ca1"])
        blade.post_active_directory.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    def test_without_ca_old_rest_is_not_gated(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(),
            api_version="2.16",
        )
        self._run()
        module.fail_json.assert_not_called()
        blade.post_active_directory.assert_called_once()

    @patch(MODULE_PATH + ".HAS_AD_TEST_PATCH", False)
    def test_old_sdk_without_ca_options_still_joins(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """An SDK without the REST 2.27 models still serves a plain join."""
        module, blade = self._setup(
            mock_ansible_module, mock_get_system, mock_version, _join_params()
        )
        self._run()
        module.fail_json.assert_not_called()
        blade.post_active_directory.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE_PATH + ".HAS_AD_TEST_PATCH", False)
    def test_old_sdk_refuses_ca_before_post(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """The array gate cannot see the SDK, so the CA option is refused first."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(ca_certificate="ca1"),
        )
        self._run()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "ca_certificate" in msg
        assert "py-pure-client" in msg
        assert "2.27" in msg
        mock_get_system.assert_not_called()
        blade.get_certificates.assert_not_called()
        blade.post_active_directory.assert_not_called()

    @patch(MODULE_PATH + ".HAS_AD_TEST_PATCH", False)
    def test_old_sdk_refuses_ca_before_patch(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(ca_certificate_group="grp1"),
            current=_current(ca_certificate="ca1"),
        )
        self._run()
        module.fail_json.assert_called_once()
        assert "ca_certificate_group" in module.fail_json.call_args[1]["msg"]
        blade.patch_active_directory.assert_not_called()

    @patch(MODULE_PATH + ".HAS_AD_TEST_PATCH", False)
    def test_old_sdk_refuses_ca_test(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(state="test", ca_certificate="ca2"),
            current=_current(),
        )
        self._run()
        module.fail_json.assert_called_once()
        blade.patch_active_directory_test.assert_not_called()
        blade.get_active_directory_test.assert_not_called()

    def test_missing_certificate_fails_before_post(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(ca_certificate="nope"),
        )
        blade.get_certificates.return_value = _response(
            status_code=400, message="not found"
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg="Certificate nope does not exist. Error: not found"
        )
        blade.post_active_directory.assert_not_called()

    def test_missing_group_fails_before_patch(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(ca_certificate_group="nope"),
            current=_current(ca_certificate="ca1"),
        )
        blade.get_certificate_groups.return_value = _response(
            status_code=400, message="not found"
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg="Certificate group nope does not exist. Error: not found"
        )
        blade.patch_active_directory.assert_not_called()

    def test_present_with_matching_ca_is_idempotent(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(ca_certificate="ca1"),
            current=_current(ca_certificate="ca1"),
        )
        self._run()
        blade.patch_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_test_state_with_ca_runs_patch_test(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(state="test", ca_certificate="ca2"),
            current=_current(ca_certificate="ca1"),
        )
        blade.patch_active_directory_test.return_value = _response(items=[_component()])
        self._run()
        blade.get_certificates.assert_called_once_with(names=["ca2"])
        blade.patch_active_directory_test.assert_called_once()
        blade.patch_active_directory.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_test_state_on_missing_account_fails(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """No account: there is nothing to test, and the task says so."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(state="test", ca_certificate="ca1"),
        )
        self._run()
        blade.patch_active_directory_test.assert_not_called()
        blade.get_active_directory_test.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Active Directory Account ad1 does not exist."
        )

    def test_absent_does_not_validate_ca(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """The CA options play no part in a delete."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(state="absent", ca_certificate="nope"),
            current=_current(),
        )
        blade.get_certificates.return_value = _response(status_code=400)
        self._run()
        blade.get_certificates.assert_not_called()
        blade.delete_active_directory.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)


class TestNameHelpers:
    """Server and account parts of a name, and the full name of a task."""

    @pytest.mark.parametrize(
        "name, server, account",
        [
            ("acct", "", "acct"),
            ("srv1::acct", "srv1", "acct"),
            ("realm1::srv1::acct", "realm1::srv1", "acct"),
        ],
    )
    def test_server_and_leaf(self, name, server, account):
        assert _server_of(name) == server
        assert _leaf(name) == account

    @pytest.mark.parametrize(
        "name, server, expected",
        [
            ("acct", None, "acct"),
            ("acct", "srv1", "srv1::acct"),
            ("acct", "realm1::srv1", "realm1::srv1::acct"),
            ("realm1::srv1::acct", None, "realm1::srv1::acct"),
            ("srv1::acct", "srv1", "srv1::acct"),
            ("realm1::srv1::acct", "realm1::srv1", "realm1::srv1::acct"),
            ("Realm1::SRV1::acct", "realm1::srv1", "Realm1::SRV1::acct"),
            ("acct", "_array_server", "acct"),
            ("acct", "_ARRAY_SERVER", "acct"),
        ],
    )
    def test_account_name(self, name, server, expected):
        module = _module(name=name, server=server)
        assert _account_name(module, "2.30") == expected
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize(
        "name, server",
        [
            ("srv2::acct", "srv1"),
            ("realm1::srv1::acct", "srv1"),
            ("srv1::acct", "realm1::srv1"),
            ("realm2::srv1::acct", "realm1::srv1"),
            ("srv1::acct", "_array_server"),
        ],
    )
    def test_account_name_refuses_two_different_servers(self, name, server):
        module = _module(name=name, server=server)
        try:
            _account_name(module, "2.30")
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert name in msg
        assert "but server is {0}".format(server) in msg

    def test_server_option_is_not_used_before_rest_2_16(self):
        """Servers arrived with REST 2.16; before that the name stays as given."""
        module = _module(name="acct", server="srv1")
        assert _account_name(module, "2.15") == "acct"


@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
@patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
class TestServerAndRealmAccounts:
    """One full name per task: lookup, join, update, test, rotate and delete."""

    def _setup(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        params,
        accounts=(),
        servers=("_array_server", "srv1", "realm1::srv1"),
        api_version="2.30",
        check_mode=False,
    ):
        module = _module(**params)
        module.check_mode = check_mode
        mock_ansible_module.return_value = module
        blade = _array(accounts=accounts, servers=servers)
        mock_get_system.return_value = blade
        mock_version.return_value = api_version
        return module, blade

    def _run(self):
        try:
            main()
        except SystemExit:
            pass

    @pytest.mark.parametrize(
        "name, server, full_name",
        [
            ("acct", "srv1", "srv1::acct"),
            ("acct", "realm1::srv1", "realm1::srv1::acct"),
            ("realm1::srv1::acct", None, "realm1::srv1::acct"),
            ("srv1::acct", "srv1", "srv1::acct"),
            ("SRV1::acct", "srv1", "SRV1::acct"),
            ("acct", "_array_server", "acct"),
        ],
    )
    def test_join_addresses_the_full_name(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        name,
        server,
        full_name,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server),
        )
        self._run()
        blade.get_active_directory.assert_called_once_with(names=[full_name])
        blade.post_active_directory.assert_called_once()
        assert blade.post_active_directory.call_args[1]["names"] == [full_name]
        module.exit_json.assert_called_once_with(changed=True)

    def test_two_different_servers_fail_before_any_request(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="srv2::acct", server="srv1"),
            check_mode=True,
        )
        self._run()
        module.fail_json.assert_called_once()
        blade.get_active_directory.assert_not_called()
        blade.post_active_directory.assert_not_called()

    def test_default_server_is_the_only_one_before_rest_2_16(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """Servers are not read there, and the plain name is the full name."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="_array_server"),
            api_version="2.15",
        )
        self._run()
        blade.get_servers.assert_not_called()
        assert blade.post_active_directory.call_args[1]["names"] == ["acct"]

    def test_join_for_another_server_fails_before_rest_2_16(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """The account of the default server is not the account of srv1."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="srv1"),
            api_version="2.15",
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=OTHER_SERVER_MESSAGE.format("acct", "srv1", "2.15")
        )
        blade.get_active_directory.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.post_active_directory.assert_not_called()

    def test_namesake_on_the_default_server_is_not_adopted(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """An account acct on the default server is not the account of srv1."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="srv1"),
            accounts=["acct"],
        )
        self._run()
        blade.get_active_directory.assert_called_once_with(names=["srv1::acct"])
        blade.patch_active_directory.assert_not_called()
        assert blade.post_active_directory.call_args[1]["names"] == ["srv1::acct"]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_second_run_finds_the_account_and_changes_nothing(
        self, mock_ansible_module, mock_get_system, mock_version, check_mode
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="realm1::srv1"),
            accounts=["acct", "realm1::srv1::acct"],
            check_mode=check_mode,
        )
        self._run()
        blade.get_active_directory.assert_called_once_with(names=["realm1::srv1::acct"])
        blade.post_active_directory.assert_not_called()
        blade.patch_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_account_is_read_once_for_an_update(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="ad1"),
            accounts=["ad1"],
        )
        self._run()
        blade.get_active_directory.assert_called_once_with(names=["ad1"])
        module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE_PATH + ".ActiveDirectoryPatch")
    def test_update_patches_the_full_name(
        self, mock_patch, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(
                name="acct",
                server="realm1::srv1",
                kerberos_servers=["kdc2.acme.com"],
            ),
            accounts=["acct", "realm1::srv1::acct"],
        )
        self._run()
        mock_patch.assert_called_once_with(kerberos_servers=["kdc2.acme.com"])
        blade.patch_active_directory.assert_called_once_with(
            names=["realm1::srv1::acct"], active_directory=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_deletes_the_account_of_the_server(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="srv1", state="absent"),
            accounts=["acct", "srv1::acct"],
        )
        self._run()
        blade.delete_active_directory.assert_called_once_with(
            names=["srv1::acct"], local_only=False
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_leaves_the_namesake_on_the_default_server(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="srv1", state="absent"),
            accounts=["acct"],
        )
        self._run()
        blade.delete_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_absent_is_unchanged_when_the_server_is_gone(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """No server, so no account: the task repeats without an error."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="gone", state="absent"),
        )
        self._run()
        module.fail_json.assert_not_called()
        blade.delete_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_absent_on_a_missing_account_is_unchanged(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", state="absent"),
        )
        self._run()
        blade.delete_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_delete_failure_reports_the_array_message(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", state="absent"),
            accounts=["acct"],
        )
        blade.delete_active_directory.return_value = _response(
            status_code=400, message="Cannot reach the domain."
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg="Failed to delete AD Account acct. Error: Cannot reach the domain."
        )

    @patch(MODULE_PATH + ".KeytabPost")
    @patch(MODULE_PATH + ".Reference")
    def test_rotate_names_the_account_of_the_server(
        self,
        mock_reference,
        mock_keytab,
        mock_ansible_module,
        mock_get_system,
        mock_version,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="realm1::srv1", state="rotate"),
            accounts=["acct", "realm1::srv1::acct"],
        )
        self._run()
        mock_reference.assert_called_once_with(
            name="realm1::srv1::acct", resource_type="active-directory"
        )
        mock_keytab.assert_called_once_with(source=mock_reference.return_value)
        blade.post_keytabs.assert_called_once_with(keytab=mock_keytab.return_value)
        module.exit_json.assert_called_once_with(changed=True)

    def test_test_runs_against_the_account_of_the_server(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="srv1", state="test"),
            accounts=["srv1::acct"],
        )
        blade.get_active_directory_test.return_value = _response(items=[_component()])
        self._run()
        blade.get_active_directory_test.assert_called_once_with(names=["srv1::acct"])
        assert module.exit_json.call_args[1]["changed"] is False
        assert len(module.exit_json.call_args[1]["test_response"]) == 1

    @pytest.mark.parametrize("state", ["test", "rotate"])
    @pytest.mark.parametrize("check_mode", [False, True])
    def test_test_and_rotate_fail_without_the_account(
        self, mock_ansible_module, mock_get_system, mock_version, check_mode, state
    ):
        """The namesake on the default server does not stand in for it."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="srv1", state=state),
            accounts=["acct"],
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg="Active Directory Account srv1::acct does not exist."
        )
        blade.get_active_directory_test.assert_not_called()
        blade.post_keytabs.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "absent", "test", "rotate"])
    def test_refused_lookup_fails_with_the_array_message(
        self, mock_ansible_module, mock_get_system, mock_version, state
    ):
        """Only "does not exist" means absent; a refusal is not a reason to join."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="realm1::srv1::acct", state=state),
        )
        blade.get_active_directory.side_effect = None
        blade.get_active_directory.return_value = _response(
            status_code=403, message="Operation not permitted."
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=(
                "Failed to read Active Directory Account realm1::srv1::acct. "
                "Error: Operation not permitted."
            )
        )
        blade.post_active_directory.assert_not_called()
        blade.delete_active_directory.assert_not_called()

    def test_empty_answer_reads_as_absent(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct"),
        )
        blade.get_active_directory.side_effect = None
        blade.get_active_directory.return_value = _response(items=[])
        self._run()
        blade.post_active_directory.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "name, server, computer, expected",
        [
            ("realm1::srv1::my_acct", None, None, "my-acct"),
            ("srv1::my_acct", None, None, "my-acct"),
            ("my_acct", "realm1::srv1", None, "my-acct"),
            ("my_acct", None, None, "my-acct"),
            ("realm1::srv1::my_acct", None, "FB_R1", "FB_R1"),
        ],
    )
    @patch(MODULE_PATH + ".ActiveDirectoryPost")
    def test_computer_defaults_to_the_account_part_of_the_name(
        self,
        mock_post,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        name,
        server,
        computer,
        expected,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server, computer=computer),
        )
        self._run()
        assert mock_post.call_args[1]["computer_name"] == expected
        blade.post_active_directory.assert_called_once()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server, missing",
        [
            ("realm1::nosrv::acct", None, "realm1::nosrv"),
            ("norealm::srv1::acct", None, "norealm::srv1"),
            ("acct", "nosrv", "nosrv"),
        ],
    )
    def test_join_onto_a_missing_server_fails_before_the_post(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        name,
        server,
        missing,
        check_mode,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server),
            check_mode=check_mode,
        )
        self._run()
        blade.get_servers.assert_called_once_with(names=[missing])
        module.fail_json.assert_called_once_with(
            msg="Server {0} does not exist on this FlashBlade.".format(missing)
        )
        blade.post_active_directory.assert_not_called()

    def test_refused_server_read_fails_with_the_array_message(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="srv1"),
        )
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _response(
            status_code=403, message="Operation not permitted."
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg="Failed to read server srv1. Error: Operation not permitted."
        )
        blade.post_active_directory.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_default_server_named_in_the_option_is_read(
        self, mock_ansible_module, mock_get_system, mock_version, check_mode
    ):
        """An administrator who cannot see the default server gets a refusal."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="_array_server"),
            servers=["realm1::srv1"],
            check_mode=check_mode,
        )
        self._run()
        blade.get_servers.assert_called_once_with(names=["_array_server"])
        module.fail_json.assert_called_once_with(
            msg="Server _array_server does not exist on this FlashBlade."
        )
        blade.post_active_directory.assert_not_called()

    def test_account_of_the_default_server_needs_no_server_read(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct"),
        )
        self._run()
        blade.get_servers.assert_not_called()
        assert blade.post_active_directory.call_args[1]["names"] == ["acct"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "without, named",
        [
            (
                {"domain": None, "username": None, "password": None},
                "domain, username, password",
            ),
            ({"password": None}, "password"),
            ({"domain": ""}, "domain"),
        ],
    )
    def test_join_without_its_required_options_fails_before_the_post(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        without,
        named,
        check_mode,
    ):
        """What an update task leaves out cannot create the account."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="srv1", **without),
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=(
                "Active Directory Account srv1::acct does not exist. "
                "Creating it requires {0}."
            ).format(named)
        )
        blade.post_active_directory.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "test", "rotate"])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server",
        [
            ("", None),
            ("", "srv1"),
            ("", "realm1::srv1"),
            ("srv1::", None),
            ("realm1::srv1::", "realm1::srv1"),
            ("  ", "srv1"),
        ],
    )
    def test_name_without_an_account_fails_before_any_request(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        name,
        server,
        check_mode,
        state,
    ):
        """An empty name behind a server is not an account that is missing.

        A removing task for such a name is in TestAbsentNames.
        """
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server, state=state),
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=(
                "name '{0}' holds no account name. Use account, "
                "server::account or realm::server::account."
            ).format(name)
        )
        module.exit_json.assert_not_called()
        blade.get_active_directory.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.post_active_directory.assert_not_called()
        blade.delete_active_directory.assert_not_called()
        blade.post_keytabs.assert_not_called()

    def test_empty_name_is_refused_before_rest_2_16(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        """The server option is not used there, the name still has to be one."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="", server="srv1"),
            api_version="2.15",
        )
        self._run()
        module.fail_json.assert_called_once()
        assert "holds no account name" in module.fail_json.call_args[1]["msg"]
        blade.get_active_directory.assert_not_called()
        blade.post_active_directory.assert_not_called()


COMMA_MESSAGE = (
    "{0} '{1}' holds a comma, which the array reads as a separator of names. "
    "Give the name of one {2}."
)


@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
@patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
class TestSingleName:
    """A task addresses one account: a comma in name or server is refused.

    That is for a task that creates, changes, tests or rotates. A removing
    task for such a name is in TestAbsentNames.
    """

    def _setup(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        params,
        accounts=(),
        servers=("_array_server", "srv1", "srv2", "realm1::srv1"),
        api_version="2.30",
        check_mode=False,
    ):
        module = _module(**params)
        module.check_mode = check_mode
        mock_ansible_module.return_value = module
        blade = _array(accounts=accounts, servers=servers)
        mock_get_system.return_value = blade
        mock_version.return_value = api_version
        return module, blade

    def _run(self):
        try:
            main()
        except SystemExit:
            pass

    def _assert_nothing_sent(self, mock_get_system, blade):
        mock_get_system.assert_not_called()
        for call in (
            "get_active_directory",
            "get_servers",
            "get_certificates",
            "get_certificate_groups",
            "post_active_directory",
            "patch_active_directory",
            "delete_active_directory",
            "get_active_directory_test",
            "patch_active_directory_test",
            "post_keytabs",
        ):
            getattr(blade, call).assert_not_called()

    @pytest.mark.parametrize("state", ["present", "test", "rotate"])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server",
        [
            ("acct1,acct2", None),
            ("acct1, acct2", None),
            ("acct1,", None),
            (",acct1", None),
            (",", None),
            ("srv1::acct1,acct2", None),
            ("srv1::acct1,srv2::acct2", None),
            ("realm1::srv1::acct1,realm1::srv1::acct2", None),
            ("acct1,acct2", "srv1"),
            ("acct1,acct2", "realm1::srv1"),
            ("acct1,acct2", "_array_server"),
            ("realm1::srv1::acct1,acct2", "realm1::srv1"),
        ],
    )
    def test_comma_in_name_fails_before_the_array_is_contacted(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        name,
        server,
        check_mode,
        state,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server, state=state),
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=COMMA_MESSAGE.format("name", name, "Active Directory account")
        )
        module.exit_json.assert_not_called()
        self._assert_nothing_sent(mock_get_system, blade)

    @pytest.mark.parametrize("state", ["present", "test", "rotate"])
    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server",
        [
            ("acct", "srv1,srv2"),
            ("acct", "srv1,"),
            ("acct", "realm1::srv1,realm1::srv2"),
            ("acct", "_array_server,srv1"),
        ],
    )
    def test_comma_in_server_fails_before_the_array_is_contacted(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        name,
        server,
        check_mode,
        state,
    ):
        """The server becomes part of the account name."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server, state=state),
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=COMMA_MESSAGE.format("server", server, "server")
        )
        module.exit_json.assert_not_called()
        self._assert_nothing_sent(mock_get_system, blade)

    def test_comma_in_name_is_reported_before_one_in_server(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="srv1,srv2::acct", server="srv1,srv2"),
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=COMMA_MESSAGE.format(
                "name", "srv1,srv2::acct", "Active Directory account"
            )
        )
        self._assert_nothing_sent(mock_get_system, blade)

    @pytest.mark.parametrize(
        "name, server",
        [("acct1,acct2", None), ("acct1,acct2", "srv1"), ("acct", "srv1,srv2")],
    )
    def test_comma_is_refused_before_rest_2_16(
        self, mock_ansible_module, mock_get_system, mock_version, name, server
    ):
        """The refusal reads the options only, whatever the array supports."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server),
            api_version="2.15",
        )
        self._run()
        module.fail_json.assert_called_once()
        assert "holds a comma" in module.fail_json.call_args[1]["msg"]
        self._assert_nothing_sent(mock_get_system, blade)

    @patch(MODULE_PATH + ".HAS_AD_TEST_PATCH", False)
    def test_comma_is_reported_before_the_sdk_check_of_the_ca_options(
        self, mock_ansible_module, mock_get_system, mock_version
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct1,acct2", ca_certificate="ca1"),
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg=COMMA_MESSAGE.format("name", "acct1,acct2", "Active Directory account")
        )
        self._assert_nothing_sent(mock_get_system, blade)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server, full_name",
        [
            ("acct", None, "acct"),
            ("acct", "srv1", "srv1::acct"),
            ("srv1::acct", None, "srv1::acct"),
            ("realm1::srv1::acct", None, "realm1::srv1::acct"),
            ("acct", "realm1::srv1", "realm1::srv1::acct"),
        ],
    )
    @patch(MODULE_PATH + ".ActiveDirectoryPost")
    def test_commas_in_other_options_do_not_stop_a_join(
        self,
        mock_post,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        name,
        server,
        full_name,
        check_mode,
    ):
        """Only name and server are names in a request; join_ou is a DN."""
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(
                name=name,
                server=server,
                join_ou="OU=Arrays,OU=Storage",
                service_principals=["nfs/vip1.acme.com", "HOST/vip2.acme.com"],
            ),
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_not_called()
        blade.get_active_directory.assert_called_once_with(names=[full_name])
        assert mock_post.call_args[1]["join_ou"] == "OU=Arrays,OU=Storage"
        if check_mode:
            blade.post_active_directory.assert_not_called()
        else:
            assert blade.post_active_directory.call_args[1]["names"] == [full_name]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("state", ["absent", "test", "rotate"])
    @pytest.mark.parametrize("name", ["acct", "srv1::acct", "realm1::srv1::acct"])
    def test_one_name_still_reaches_the_account(
        self, mock_ansible_module, mock_get_system, mock_version, name, state
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name=name, state=state),
            accounts=[name],
        )
        blade.get_active_directory_test.return_value = _response(items=[_component()])
        self._run()
        module.fail_json.assert_not_called()
        blade.get_active_directory.assert_called_once_with(names=[name])
        if state == "absent":
            blade.delete_active_directory.assert_called_once_with(
                names=[name], local_only=False
            )
        elif state == "test":
            blade.get_active_directory_test.assert_called_once_with(names=[name])
        else:
            blade.post_keytabs.assert_called_once()


class TestMissingAnswers:
    """The answers of both REST versions to a name the array does not hold."""

    @pytest.mark.parametrize(
        "name, message",
        [
            ("acct", AD_MISSING),
            ("srv1::acct", AD_MISSING),
            ("realm1::srv1::acct", AD_MISSING),
            ("acct", AD_MISSING_LISTED.format("acct")),
            ("srv1::acct", AD_MISSING_LISTED.format("acct")),
        ],
    )
    def test_account_read_takes_both_wordings_as_absent(self, name, message):
        module = _module()
        blade = _blade()
        blade.get_active_directory.return_value = _response(
            status_code=400, message=message
        )
        assert _get_account(module, blade, name) is None
        module.fail_json.assert_not_called()

    def test_account_read_reports_any_other_refusal(self):
        module = _module()
        blade = _blade()
        blade.get_active_directory.return_value = _response(
            status_code=403, message="Operation not permitted."
        )
        with pytest.raises(SystemExit):
            _get_account(module, blade, "acct")
        module.fail_json.assert_called_once_with(
            msg=(
                "Failed to read Active Directory Account acct. "
                "Error: Operation not permitted."
            )
        )

    @pytest.mark.parametrize(
        "message",
        [
            "An account of this name cannot exist on this server.",
            "The request names a domain that may not exist.",
        ],
    )
    def test_account_read_reports_a_refusal_that_only_sounds_alike(self, message):
        """Stand-ins for a refusal whose words come close to a missing name."""
        module = _module()
        blade = _blade()
        blade.get_active_directory.return_value = _response(
            status_code=400, message=message
        )
        with pytest.raises(SystemExit):
            _get_account(module, blade, "acct")
        module.fail_json.assert_called_once_with(
            msg="Failed to read Active Directory Account acct. Error: " + message
        )

    def test_server_read_reports_a_refusal_that_only_sounds_alike(self):
        module = _module(name="acct", server="srv1")
        blade = _blade()
        blade.get_servers.return_value = _response(
            status_code=400, message="A server of this name cannot exist."
        )
        with pytest.raises(SystemExit):
            _check_server(module, blade)
        module.fail_json.assert_called_once_with(
            msg=(
                "Failed to read server srv1. "
                "Error: A server of this name cannot exist."
            )
        )

    @pytest.mark.parametrize(
        "server, listed",
        [
            ("srv*", ["srv1"]),
            ("srv*", ["srv1", "srv2"]),
            ("srv1", ["srv10"]),
            ("srv1", ["realm1::srv10"]),
            ("realm1::srv1", ["realm2::srv1"]),
        ],
    )
    def test_server_read_does_not_take_another_server_for_the_one_asked(
        self, server, listed
    ):
        """An answer that lists only other servers does not hold the server."""
        module = _module(name="acct", server=server)
        blade = _blade()
        blade.get_servers.return_value = _response(
            items=[_server(name) for name in listed]
        )
        with pytest.raises(SystemExit):
            _check_server(module, blade)
        module.fail_json.assert_called_once_with(
            msg="Server {0} does not exist on this FlashBlade.".format(server)
        )

    @pytest.mark.parametrize(
        "name, server, read",
        [
            ("acct", "nosrv", "nosrv"),
            ("nosrv::acct", None, "nosrv"),
        ],
    )
    @pytest.mark.parametrize(
        "answer",
        [
            dict(status_code=400, message=SERVER_MISSING),
            dict(items=[]),
        ],
    )
    def test_server_read_takes_both_answers_as_missing(
        self, answer, name, server, read
    ):
        module = _module(name=name, server=server)
        blade = _blade()
        blade.get_servers.return_value = _response(**answer)
        with pytest.raises(SystemExit):
            _check_server(module, blade)
        blade.get_servers.assert_called_once_with(names=[read])
        module.fail_json.assert_called_once_with(
            msg="Server {0} does not exist on this FlashBlade.".format(read)
        )

    @pytest.mark.parametrize(
        "server, stored",
        [
            ("srv1", "srv1"),
            ("SRV1", "srv1"),
            ("realm1::srv1", "Realm1::srv1"),
            ("_array_server", "_array_server"),
            ("_ARRAY_SERVER", "_array_server"),
            (" srv1 ", "srv1"),
            ("srv1", "realm1::srv1"),
            ("realm1::srv1", "srv1"),
        ],
    )
    def test_server_read_finds_the_server_in_its_stored_spelling(self, server, stored):
        """The stored spelling counts in any letter case, with or without its realm."""
        module = _module(name="acct", server=server)
        blade = _blade()
        blade.get_servers.return_value = _response(items=[_server(stored)])
        _check_server(module, blade)
        module.fail_json.assert_not_called()

    def test_server_read_reports_any_other_refusal(self):
        module = _module(name="acct", server="srv1")
        blade = _blade()
        blade.get_servers.return_value = _response(
            status_code=403, message="Operation not permitted."
        )
        with pytest.raises(SystemExit):
            _check_server(module, blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to read server srv1. Error: Operation not permitted."
        )

    def test_plain_name_makes_no_server_read(self):
        module = _module(name="acct")
        blade = _blade()
        _check_server(module, blade)
        blade.get_servers.assert_not_called()
        module.fail_json.assert_not_called()


@patch(MODULE_PATH + ".get_rest_api_version")
@patch(MODULE_PATH + ".get_system")
@patch(MODULE_PATH + ".AnsibleModule")
@patch(MODULE_PATH + ".HAS_PYPURECLIENT", True)
@pytest.mark.parametrize("rest", ["2.30", "2.17"])
class TestMissingAccountOnBothRestVersions:
    """A missing account or server is recognised however the array says so."""

    def _setup(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        params,
        rest,
        accounts=(),
        check_mode=False,
    ):
        module = _module(**params)
        module.check_mode = check_mode
        mock_ansible_module.return_value = module
        blade = _array(accounts=accounts, servers=("_array_server", "srv1"), rest=rest)
        mock_get_system.return_value = blade
        mock_version.return_value = rest
        return module, blade

    def _run(self):
        try:
            main()
        except SystemExit:
            pass

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server, full_name",
        [
            ("acct", None, "acct"),
            ("acct", "_array_server", "acct"),
            ("acct", "srv1", "srv1::acct"),
            ("acct", "SRV1", "SRV1::acct"),
            ("srv1::acct", None, "srv1::acct"),
        ],
    )
    def test_present_joins_a_missing_account(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        rest,
        name,
        server,
        full_name,
        check_mode,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server),
            rest,
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_not_called()
        blade.get_active_directory.assert_called_once_with(names=[full_name])
        if check_mode:
            blade.post_active_directory.assert_not_called()
        else:
            assert blade.post_active_directory.call_args[1]["names"] == [full_name]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server",
        [("acct", None), ("acct", "srv1"), ("acct", "nosrv"), ("nosrv::acct", None)],
    )
    def test_absent_on_a_missing_account_is_unchanged(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        rest,
        name,
        server,
        check_mode,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name=name, server=server, state="absent"),
            rest,
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_not_called()
        blade.delete_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("state", ["test", "rotate"])
    def test_test_and_rotate_name_the_missing_account(
        self, mock_ansible_module, mock_get_system, mock_version, rest, state
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="srv1", state=state),
            rest,
        )
        self._run()
        module.fail_json.assert_called_once_with(
            msg="Active Directory Account srv1::acct does not exist."
        )
        blade.get_active_directory_test.assert_not_called()
        blade.post_keytabs.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name, server", [("acct", "nosrv"), ("nosrv::acct", None)])
    def test_join_onto_a_missing_server_fails_before_the_post(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_version,
        rest,
        name,
        server,
        check_mode,
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name=name, server=server),
            rest,
            check_mode=check_mode,
        )
        self._run()
        blade.get_servers.assert_called_once_with(names=["nosrv"])
        module.fail_json.assert_called_once_with(
            msg="Server nosrv does not exist on this FlashBlade."
        )
        blade.post_active_directory.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_join_onto_a_server_the_answer_does_not_hold_fails_before_the_post(
        self, mock_ansible_module, mock_get_system, mock_version, rest, check_mode
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _join_params(name="acct", server="srv*"),
            rest,
            check_mode=check_mode,
        )
        blade.get_servers.side_effect = None
        blade.get_servers.return_value = _response(items=[_server("srv1")])
        self._run()
        blade.get_servers.assert_called_once_with(names=["srv*"])
        module.fail_json.assert_called_once_with(
            msg="Server srv* does not exist on this FlashBlade."
        )
        blade.post_active_directory.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_existing_account_is_found(
        self, mock_ansible_module, mock_get_system, mock_version, rest, check_mode
    ):
        module, blade = self._setup(
            mock_ansible_module,
            mock_get_system,
            mock_version,
            _params(name="acct", server="srv1"),
            rest,
            accounts=["srv1::acct"],
            check_mode=check_mode,
        )
        self._run()
        module.fail_json.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.post_active_directory.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


class TestOptionalImport:
    """An SDK without ActiveDirectoryTestPatch must still load the module."""

    def test_missing_model_keeps_sdk_usable(self):
        ad_module = sys.modules[MODULE_PATH]
        full_sdk = sys.modules["pypureclient.flashblade"]
        # An SDK that stops at REST 2.26: the four long-standing names exist,
        # ActiveDirectoryTestPatch does not, so its import raises ImportError.
        old_sdk = types.ModuleType("pypureclient.flashblade")
        for name in (
            "ActiveDirectoryPost",
            "ActiveDirectoryPatch",
            "Reference",
            "KeytabPost",
        ):
            setattr(old_sdk, name, MagicMock())
        sys.modules["pypureclient.flashblade"] = old_sdk
        try:
            importlib.reload(ad_module)
            assert ad_module.HAS_PYPURECLIENT is True
            assert ad_module.HAS_AD_TEST_PATCH is False
        finally:
            sys.modules["pypureclient.flashblade"] = full_sdk
            importlib.reload(ad_module)
        assert ad_module.HAS_PYPURECLIENT is True
        assert ad_module.HAS_AD_TEST_PATCH is True


NO_NAME = "Missing or invalid parameter."
TOO_MANY = "Cannot process more than one name at a time."
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"

# Values of name and server that no account can be named by: the two
# options, the part that is no name, what the warning calls it, and why.
NO_ACCOUNT_NAMES = [
    ("acct1,acct2", None, "acct1,acct2", "name", LIST_OR_PATTERN),
    ("acct1,", None, "acct1,", "name", LIST_OR_PATTERN),
    (",acct1", None, ",acct1", "name", LIST_OR_PATTERN),
    ("acct*", None, "acct*", "name", LIST_OR_PATTERN),
    ("*", None, "*", "name", LIST_OR_PATTERN),
    ("acct1\nacct2", None, "acct1\nacct2", "name", CONTROL_CHARACTER),
    ("", None, "", "name", EMPTY),
    ("", "srv1", "", "name", EMPTY),
    ("  ", "srv1", "  ", "name", EMPTY),
    ("srv1::", None, "", "name", EMPTY),
    ("realm1::srv1::", "realm1::srv1", "", "name", EMPTY),
    ("srv1::acct1,acct2", None, "acct1,acct2", "name", LIST_OR_PATTERN),
    ("srv1::acct*", "srv1", "acct*", "name", LIST_OR_PATTERN),
    ("::acct1", None, "", "server in name", EMPTY),
    ("srv*::acct1", None, "srv*", "server in name", LIST_OR_PATTERN),
    ("realm1::srv*::acct1", None, "srv*", "server in name", LIST_OR_PATTERN),
    ("srv1::acct1,srv2::acct2", None, "acct1,srv2", "server in name", LIST_OR_PATTERN),
    ("acct1,acct2", "srv1,srv2", "acct1,acct2", "name", LIST_OR_PATTERN),
    ("acct1", "srv1,srv2", "srv1,srv2", "server", LIST_OR_PATTERN),
    ("acct1", "srv1,", "srv1,", "server", LIST_OR_PATTERN),
    ("acct1", "srv*", "srv*", "server", LIST_OR_PATTERN),
    ("acct1", "  ", "  ", "server", EMPTY),
    ("acct1", "realm1::", "", "server", EMPTY),
    ("acct1", "::srv1", "", "realm in server", EMPTY),
    ("acct1", "realm*::srv1", "realm*", "realm in server", LIST_OR_PATTERN),
]

# Tasks that name one account the array holds: name, server, the stored name.
HELD_ACCOUNTS = [
    ("acct1", None, "acct1"),
    ("ACCT1", None, "acct1"),
    (" acct1 ", None, "acct1"),
    ("acct1", "", "acct1"),
    ("acct1", "_array_server", "acct1"),
    ("acct1", "srv1", "srv1::acct1"),
    (" Acct1 ", " SRV1 ", "srv1::acct1"),
    ("SRV1::ACCT1", None, "srv1::acct1"),
    ("srv1::acct1", "SRV1", "srv1::acct1"),
    ("acct1", "realm1::srv1", "realm1::srv1::acct1"),
    (" Realm1::Srv1::Acct1 ", None, "realm1::srv1::acct1"),
]
STORED = ["acct1", "acct2", "srv1::acct1", "srv2::acct1", "realm1::srv1::acct1"]


def _pattern_array(*names):
    """A stand-in array that holds accounts under the stored names given.

    A read takes a comma as a list of names and * as a pattern, matches
    without regard to letter case and to blanks around a name and answers
    with the stored names, as the array does. A delete removes the one
    account it is given the name of and expands nothing.
    """
    stored = list(names)
    blade = Mock()

    def _asked(names):
        parts = [part.strip() for name in names for part in name.split(",")]
        return [part for part in parts if part]

    def _matches(part):
        pattern = re.escape(part.lower()).replace("\\*", ".*")
        return [name for name in stored if re.fullmatch(pattern, name.lower())]

    def _get(names=None, **kwargs):
        asked = _asked(names)
        if not asked:
            return _response(status_code=400, message=NO_NAME)
        items = []
        for part in asked:
            found = _matches(part)
            if not found:
                return _response(status_code=400, message=AD_MISSING)
            items.extend(_current(name=name) for name in found)
        return _response(items=items)

    def _delete(names=None, **kwargs):
        asked = _asked(names)
        if len(asked) > 1:
            return _response(status_code=400, message=TOO_MANY)
        found = [name for name in stored if asked and name.lower() == asked[0].lower()]
        if not found:
            return _response(status_code=400, message=AD_MISSING)
        stored.remove(found[0])
        return _response()

    blade.get_active_directory.side_effect = _get
    blade.delete_active_directory.side_effect = _delete
    blade.stored = stored
    return blade


def _remove(blade, api_version="2.30", check_mode=False, **params):
    """Run a removing task; return its module and the login it had.

    The version gates get the real LooseVersion here as well: a reload of
    the module in an earlier test can leave it with a stand-in.
    """
    params.setdefault("state", "absent")
    module = _module(**params)
    module.check_mode = check_mode
    with patch(MODULE_PATH + ".AnsibleModule", return_value=module), patch(
        MODULE_PATH + ".get_system", return_value=blade
    ) as login, patch(
        MODULE_PATH + ".get_rest_api_version", return_value=api_version
    ), patch(
        MODULE_PATH + ".HAS_PYPURECLIENT", True
    ), patch(
        MODULE_PATH + ".LooseVersion", LooseVersion
    ):
        with pytest.raises(SystemExit):
            main()
    return module, login


class TestAbsentNames:
    """A removing task reports ok for what is not there and removes only
    the account that has the name given."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MODULE_PATH], helper) is getattr(
                real_common, helper
            )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name, server, part, label, reason", NO_ACCOUNT_NAMES)
    def test_name_of_no_account_ends_the_removal_unchanged(
        self, name, server, part, label, reason, check_mode
    ):
        blade = _pattern_array(*STORED)
        module, login = _remove(blade, check_mode=check_mode, name=name, server=server)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            "{0} {1!r} is not the name of one object: {2}. "
            "Nothing was removed.".format(label, part, reason)
        )
        login.assert_not_called()
        assert blade.mock_calls == []
        assert blade.stored == STORED

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server",
        [
            ("acct*", None),
            ("*1", None),
            ("acct1,", None),
            ("acct*", "srv1"),
            ("acct1", "srv*"),
            ("srv*::acct1", None),
        ],
    )
    def test_name_that_reads_one_account_removes_nothing(
        self, name, server, check_mode
    ):
        blade = _pattern_array("acct1", "srv1::acct1")
        module, _login = _remove(blade, check_mode=check_mode, name=name, server=server)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_active_directory.assert_not_called()
        assert blade.stored == ["acct1", "srv1::acct1"]

    @pytest.mark.parametrize("state", ["present", "test", "rotate"])
    def test_only_a_removing_task_is_settled_by_its_name(self, state):
        blade = _pattern_array(*STORED)
        module, login = _remove(blade, check_mode=True, name="acct1,acct*", state=state)
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=COMMA_MESSAGE.format("name", "acct1,acct*", "Active Directory account")
        )
        login.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server",
        [
            ("acct9", None),
            (" acct9 ", None),
            ("acct9", "srv1"),
            ("acct2", "srv1"),
            ("acct1", "gone"),
            ("norealm::srv1::acct1", None),
        ],
    )
    def test_missing_account_is_unchanged_without_a_warning(
        self, name, server, check_mode
    ):
        blade = _pattern_array(*STORED)
        module, _login = _remove(blade, check_mode=check_mode, name=name, server=server)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_active_directory.assert_not_called()
        assert blade.stored == STORED

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("local_only", [False, True])
    @pytest.mark.parametrize("name, server, stored", HELD_ACCOUNTS)
    def test_account_is_removed_under_the_stored_name(
        self, name, server, stored, local_only, check_mode
    ):
        blade = _pattern_array(*STORED)
        module, _login = _remove(
            blade,
            check_mode=check_mode,
            name=name,
            server=server,
            local_only=local_only,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.get_active_directory.call_count == 1
        if check_mode:
            blade.delete_active_directory.assert_not_called()
            assert blade.stored == STORED
        else:
            blade.delete_active_directory.assert_called_once_with(
                names=[stored], local_only=local_only
            )
            assert blade.stored == [held for held in STORED if held != stored]

    def test_name_the_array_returns_in_another_form_is_not_taken_over(self):
        blade = _pattern_array()
        blade.get_active_directory.side_effect = None
        blade.get_active_directory.return_value = _response(
            items=[_current(name="acct1")]
        )
        blade.delete_active_directory.side_effect = None
        blade.delete_active_directory.return_value = _response()
        module, _login = _remove(blade, name="acct1", server="realm1::srv1")
        blade.delete_active_directory.assert_called_once_with(
            names=["realm1::srv1::acct1"], local_only=False
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_server_is_not_used_before_rest_2_16(self):
        blade = _pattern_array("acct1")
        module, _login = _remove(
            blade, api_version="2.15", name=" Acct1 ", server="_array_server"
        )
        module.fail_json.assert_not_called()
        blade.get_active_directory.assert_called_once_with(names=["Acct1"])
        blade.delete_active_directory.assert_called_once_with(
            names=["acct1"], local_only=False
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("server", ["srv1", " SRV1 ", "realm1::srv1"])
    def test_account_of_another_server_is_not_there_before_rest_2_16(
        self, server, check_mode
    ):
        """Such an array has the default server only. Its account of the same
        plain name is not the account the task names, so it stays"""
        blade = _pattern_array("acct1")
        module, _login = _remove(
            blade,
            api_version="2.15",
            check_mode=check_mode,
            name="acct1",
            server=server,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert blade.mock_calls == []
        assert blade.stored == ["acct1"]

    @pytest.mark.parametrize("state", ["present", "test", "rotate"])
    def test_other_states_fail_for_another_server_before_rest_2_16(self, state):
        """Only a removing task is settled without a failure: see
        TestOtherServerOnAnArrayWithoutServers"""
        blade = _pattern_array("acct1")
        module, _login = _remove(
            blade,
            api_version="2.15",
            check_mode=True,
            name="acct1",
            server="srv1",
            state=state,
        )
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=OTHER_SERVER_MESSAGE.format("acct1", "srv1", "2.15")
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name, server",
        [
            ("srv1 ::acct9", "srv1"),
            ("SRV1 :: acct9", " srv1"),
            ("realm1 :: srv1::acct9", "realm1::srv1"),
        ],
    )
    def test_one_server_named_twice_is_not_two_servers(self, name, server, check_mode):
        """Blanks around the server that name carries do not make it another
        server than the one in server. The name goes to the array as given"""
        blade = _pattern_array(*STORED)
        module, _login = _remove(blade, check_mode=check_mode, name=name, server=server)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.get_active_directory.assert_called_once_with(names=[name])
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_active_directory.assert_not_called()
        assert blade.stored == STORED

    @pytest.mark.parametrize("state", ["present", "test", "rotate"])
    def test_other_states_compare_the_two_servers_as_given(self, state):
        blade = _pattern_array(*STORED)
        module, _login = _remove(
            blade, check_mode=True, name="srv1 ::acct1", server="srv1", state=state
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert "is named for server srv1 , but server is srv1" in (
            module.fail_json.call_args[1]["msg"]
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("held", [True, False])
    @pytest.mark.parametrize(
        "option, has_model, api_version",
        [
            ("ca_certificate", False, "2.30"),
            ("ca_certificate_group", False, "2.30"),
            ("ca_certificate", True, "2.26"),
            ("ca_certificate_group", True, "2.26"),
        ],
    )
    def test_ca_options_are_not_judged_for_a_removal(
        self, option, has_model, api_version, held, check_mode
    ):
        """A removal sends no CA reference, so what the SDK or the array
        needs for one does not stop it"""
        blade = _pattern_array(*(["acct1"] if held else []))
        with patch(MODULE_PATH + ".HAS_AD_TEST_PATCH", has_model):
            module, _login = _remove(
                blade,
                api_version=api_version,
                check_mode=check_mode,
                name="acct1",
                **{option: "ca1"}
            )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=held)
        assert blade.delete_active_directory.call_count == (
            1 if held and not check_mode else 0
        )
        blade.get_certificates.assert_not_called()
        blade.get_certificate_groups.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "test"])
    @pytest.mark.parametrize(
        "has_model, api_version, said",
        [(False, "2.30", "py-pure-client"), (True, "2.26", "2.27")],
    )
    def test_ca_options_are_still_judged_for_other_states(
        self, has_model, api_version, said, state
    ):
        blade = _pattern_array("acct1")
        with patch(MODULE_PATH + ".HAS_AD_TEST_PATCH", has_model):
            module, _login = _remove(
                blade,
                api_version=api_version,
                name="acct1",
                state=state,
                ca_certificate="ca1",
            )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "ca_certificate requires" in msg
        assert said in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_two_servers_in_one_task_still_fail(self, check_mode):
        """Which account is to go is not settled by the task"""
        blade = _pattern_array(*STORED)
        module, _login = _remove(
            blade, check_mode=check_mode, name="srv1::acct1", server="srv2"
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.fail_json.assert_called_once()
        assert "is named for server srv1, but server is srv2" in (
            module.fail_json.call_args[1]["msg"]
        )
        blade.delete_active_directory.assert_not_called()
        assert blade.stored == STORED

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_read_the_array_refuses_fails_with_its_message(self, check_mode):
        blade = _pattern_array(*STORED)
        blade.get_active_directory.side_effect = None
        blade.get_active_directory.return_value = _response(
            status_code=403, message="Operation not permitted."
        )
        module, _login = _remove(blade, check_mode=check_mode, name="acct1")
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=(
                "Failed to read Active Directory Account acct1. "
                "Error: Operation not permitted."
            )
        )
        blade.delete_active_directory.assert_not_called()

    def test_removal_the_array_refuses_fails_with_its_message(self):
        blade = _pattern_array(*STORED)
        blade.delete_active_directory.side_effect = None
        blade.delete_active_directory.return_value = _response(
            status_code=400, message="Cannot reach the domain."
        )
        module, _login = _remove(blade, name="ACCT1")
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to delete AD Account acct1. Error: Cannot reach the domain."
        )


def _writing_array(*names):
    """_pattern_array() whose join, change, test and rotation go through."""
    blade = _pattern_array(*names)
    for request in (
        "post_active_directory",
        "patch_active_directory",
        "patch_active_directory_test",
        "post_keytabs",
        "get_certificates",
        "get_certificate_groups",
    ):
        getattr(blade, request).return_value = _response()
    blade.get_active_directory_test.return_value = _response(items=[_component()])
    blade.get_servers.return_value = _response(items=[_server("srv1")])
    return blade


# A task of each kind that does not remove, and the request it ends in:
# acct9 is joined, acct1 is changed, tested and rotated.
JOIN = {
    "state": "present",
    "name": "acct9",
    "domain": "acme.com",
    "username": "Administrator",
    "password": "secret",
}
CHANGE = {"state": "present", "name": "acct1", "kerberos_servers": ["kdc2.acme.com"]}
TEST = {"state": "test", "name": "acct1"}
ROTATE = {"state": "rotate", "name": "acct1"}
TASKS = [
    (JOIN, "post_active_directory"),
    (CHANGE, "patch_active_directory"),
    (TEST, "get_active_directory_test"),
    (ROTATE, "post_keytabs"),
]
TASK_IDS = ["join", "change", "test", "rotate"]


class TestOtherServerOnAnArrayWithoutServers:
    """Servers start with REST 2.16. On an older array a task that joins,
    changes, tests or rotates the account of another server fails before
    anything is read: the account of the default server, which has the same
    plain name, is not the account the task names."""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api_version", ["2.12", "2.15"])
    @pytest.mark.parametrize("server", ["srv1", " SRV1 ", "realm1::srv1", "srv*"])
    @pytest.mark.parametrize("task, request_sent", TASKS, ids=TASK_IDS)
    def test_task_for_another_server_fails_and_sends_nothing(
        self, task, request_sent, server, api_version, check_mode
    ):
        blade = _writing_array("acct1")
        module, login = _remove(
            blade, api_version=api_version, check_mode=check_mode, server=server, **task
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=OTHER_SERVER_MESSAGE.format(task["name"], server, api_version)
        )
        login.assert_called_once()
        assert blade.mock_calls == []
        assert blade.stored == ["acct1"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "server", [None, "", "_array_server", "_ARRAY_SERVER", " _array_server "]
    )
    @pytest.mark.parametrize("task, request_sent", TASKS, ids=TASK_IDS)
    def test_task_for_the_default_server_goes_on(
        self, task, request_sent, server, check_mode
    ):
        """The default server is the one such an array has: the plain name
        is the name of its account, and the task is sent as before"""
        blade = _writing_array("acct1")
        module, _login = _remove(
            blade, api_version="2.15", check_mode=check_mode, server=server, **task
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once()
        assert blade.mock_calls[0] == call.get_active_directory(names=[task["name"]])
        blade.get_servers.assert_not_called()
        # A test reads, so it is sent in check mode as well.
        sent = request_sent == "get_active_directory_test" or not check_mode
        assert len(blade.mock_calls) == (2 if sent else 1)
        if sent:
            assert blade.mock_calls[1][0] == request_sent
        if sent and request_sent != "post_keytabs":
            assert blade.mock_calls[1][2]["names"] == [task["name"]]

    @pytest.mark.parametrize("task, request_sent", TASKS, ids=TASK_IDS)
    def test_name_that_carries_its_server_is_sent_as_given(self, task, request_sent):
        """Only the server option is judged: a full name goes to the array,
        which answers for it"""
        blade = _writing_array("acct1")
        name = "srv1::" + task["name"]
        module, _login = _remove(
            blade,
            api_version="2.15",
            check_mode=True,
            server="srv1",
            **dict(task, name=name)
        )
        assert blade.mock_calls[0] == call.get_active_directory(names=[name])
        for failure in module.fail_json.call_args_list:
            assert "cannot be addressed" not in failure[1]["msg"]

    @pytest.mark.parametrize("task, request_sent", TASKS, ids=TASK_IDS)
    def test_server_is_used_from_rest_2_16(self, task, request_sent):
        blade = _writing_array("srv1::acct1")
        module, _login = _remove(
            blade, api_version="2.16", check_mode=True, server="srv1", **task
        )
        assert blade.mock_calls[0] == call.get_active_directory(
            names=["srv1::" + task["name"]]
        )
        for failure in module.fail_json.call_args_list:
            assert "cannot be addressed" not in failure[1]["msg"]


class TestCheckModeOfATest:
    """state=test changes nothing on the array, so check mode runs the tests
    as well and returns their results."""

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_tests_of_the_stored_configuration_are_run(self, check_mode):
        blade = _writing_array("acct1")
        module, _login = _remove(blade, check_mode=check_mode, **TEST)
        module.fail_json.assert_not_called()
        assert blade.mock_calls == [
            call.get_active_directory(names=["acct1"]),
            call.get_active_directory_test(names=["acct1"]),
        ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert [test["success"] for test in result["test_response"]] == ["true"]

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_tests_with_another_ca_are_run_and_nothing_is_stored(self, check_mode):
        blade = _writing_array("acct1")
        blade.patch_active_directory_test.return_value = _response(
            items=[_component(success=False)]
        )
        module, _login = _remove(
            blade, check_mode=check_mode, ca_certificate="ca2", **TEST
        )
        module.fail_json.assert_not_called()
        assert [request[0] for request in blade.mock_calls] == [
            "get_active_directory",
            "get_certificates",
            "patch_active_directory_test",
        ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert [test["success"] for test in result["test_response"]] == ["false"]


class TestSecrets:
    """The password of the account that joins the domain stays out of the
    log, the messages and the result."""

    def test_password_is_marked_as_a_secret(self):
        module = _module(state="absent")
        with patch(MODULE_PATH + ".purefb_argument_spec", return_value={}), patch(
            MODULE_PATH + ".AnsibleModule", return_value=module
        ) as ansible_module, patch(
            MODULE_PATH + ".get_system", return_value=_pattern_array()
        ), patch(
            MODULE_PATH + ".get_rest_api_version", return_value="2.30"
        ), patch(
            MODULE_PATH + ".HAS_PYPURECLIENT", True
        ), patch(
            MODULE_PATH + ".LooseVersion", LooseVersion
        ):
            with pytest.raises(SystemExit):
                main()
        spec = ansible_module.call_args[0][0]
        assert spec["password"]["no_log"] is True
        assert [name for name, option in spec.items() if option.get("no_log")] == [
            "password"
        ]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("refused", [False, True])
    def test_password_reaches_no_message_and_no_result(self, refused, check_mode):
        blade = _writing_array("acct1")
        if refused:
            blade.post_active_directory.return_value = _response(
                status_code=400, message="Cannot reach the domain."
            )
        task = dict(JOIN)
        task["password"] = "p4ss-of-the-join"
        module, _login = _remove(blade, check_mode=check_mode, **task)
        assert module.fail_json.call_count == (1 if refused and not check_mode else 0)
        said = module.fail_json.call_args_list + module.exit_json.call_args_list
        said += module.warn.call_args_list
        assert said
        assert "p4ss-of-the-join" not in repr(said)
