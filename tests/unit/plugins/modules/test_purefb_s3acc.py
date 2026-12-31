# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_s3acc module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import fnmatch
import importlib
import multiprocessing
import ctypes
from unittest.mock import Mock, call, patch, MagicMock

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

import plugins.modules.purefb_s3acc as s3acc
from plugins.modules.purefb_s3acc import (
    main,
    get_s3acc,
    _context_kwargs,
    _requested_export_servers,
    _current_export_servers,
    _check_account_exports,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion

MOD = "plugins.modules.purefb_s3acc"


def _error_message(response, default="Unknown error"):
    """What get_error_message returns: the first error message of a response."""
    errors = getattr(response, "errors", None)
    if errors:
        return list(errors)[0].message
    return default


@pytest.fixture(autouse=True)
def _real_helpers():
    """The module compares versions and reads error messages for real.

    It also words a context outside the fleet with the function of the
    collection, which needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".get_error_message", side_effect=_error_message), patch(
        MOD + ".LooseVersion", RealLooseVersion
    ), patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _base_params(**overrides):
    params = {
        "name": "acme",
        "state": "present",
        "quota": None,
        "default_quota": None,
        "hard_limit": None,
        "default_hard_limit": None,
        "block_new_public_policies": None,
        "block_public_access": None,
        "account_exports": None,
        "context": "",
    }
    params.update(overrides)
    return params


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    return module


def _response(status_code=200, items=None, message=None):
    response = Mock()
    response.status_code = status_code
    response.items = items if items is not None else []
    response.errors = [Mock(message=message)] if message else []
    return response


def _account():
    """An account whose settings match a module call that sets no quota option."""
    account = Mock()
    account.name = "acme"
    account.quota_limit = None
    account.hard_limit_enabled = False
    account.bucket_defaults.quota_limit = None
    account.bucket_defaults.hard_limit_enabled = False
    account.public_access_config.block_new_public_policies = False
    account.public_access_config.block_public_access = False
    return account


def _export(server):
    export = Mock()
    export.name = "{0}::acme".format(server)
    export.server.name = server
    return export


def _blade(account=None, exports=None):
    """A blade where the account exists (or not) and has the given exports."""
    blade = Mock()
    # the SDK client has no per-endpoint attribute such as object_store_accounts
    del blade.object_store_accounts
    if account is None:
        blade.get_object_store_accounts.return_value = _response(
            400, message="Object store account does not exist."
        )
    else:
        blade.get_object_store_accounts.return_value = _response(200, [account])
    blade.get_object_store_account_exports.return_value = _response(
        200, [_export(server) for server in (exports or [])]
    )
    blade.get_fleets.return_value = _response(200, [])
    # the array answers a read of the arrays with itself
    array = Mock()
    array.name = "array1"
    blade.get_arrays.return_value = _response(200, [array])
    blade.post_object_store_accounts.return_value = _response(200)
    blade.patch_object_store_accounts.return_value = _response(200)
    blade.delete_object_store_accounts.return_value = _response(200)
    blade.get_object_store_users.return_value = _response(200, [])
    blade.get_buckets.return_value = _response(200, [])
    realm = Mock()
    realm.name = "realm1"
    realm.destroyed = False
    blade.get_realms.return_value = _response(200, [realm])
    blade.get_servers.return_value = _response(200, [Mock()])
    return blade


def _run():
    try:
        main()
    except SystemExit:
        pass


class TestPurefbS3acc:
    """Test cases for purefb_s3acc module"""

    # ---------------- helper-function unit tests ----------------

    def test_context_kwargs_returns_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}

    def test_context_kwargs_returns_kwargs_when_set(self):
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    def test_requested_export_servers_none_when_unset(self):
        module = Mock()
        module.params = {"account_exports": None}
        assert _requested_export_servers(module) is None

    def test_requested_export_servers_empty_list(self):
        module = Mock()
        module.params = {"account_exports": []}
        assert _requested_export_servers(module) == []

    def test_requested_export_servers_names(self):
        module = Mock()
        module.params = {
            "name": "acme",
            "account_exports": [{"server": "fb-02"}, {"server": "fb-01"}],
        }
        assert _requested_export_servers(module) == ["fb-02", "fb-01"]

    def test_current_export_servers_sorted_and_filtered_by_account(self):
        module = Mock()
        module.params = {"name": "acme", "context": ""}
        blade = _blade(account=_account(), exports=["fb-02", "fb-01"])

        assert _current_export_servers(module, blade) == ["fb-01", "fb-02"]
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme'"
        )

    def test_current_export_servers_passes_context(self):
        module = Mock()
        module.params = {"name": "acme", "context": "peer1"}
        blade = _blade(account=_account(), exports=["_array_server"])

        assert _current_export_servers(module, blade) == ["_array_server"]
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme'", context_names=["peer1"]
        )

    def test_current_export_servers_fails_on_api_error(self):
        module = Mock()
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = {"name": "acme", "context": ""}
        blade = Mock()
        blade.get_object_store_account_exports.return_value = _response(400)

        try:
            _current_export_servers(module, blade)
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "Failed to get exports" in module.fail_json.call_args[1]["msg"]

    def test_check_account_exports_skips_when_unset(self):
        module = Mock()
        module.params = {"name": "acme", "context": "", "account_exports": None}
        blade = Mock()

        _check_account_exports(module, blade)

        blade.get_object_store_account_exports.assert_not_called()
        module.warn.assert_not_called()

    def test_check_account_exports_silent_when_equal(self):
        module = Mock()
        module.params = {
            "name": "acme",
            "context": "",
            "account_exports": [{"server": "fb-01"}, {"server": "_array_server"}],
        }
        blade = _blade(account=_account(), exports=["_array_server", "fb-01"])

        _check_account_exports(module, blade)

        module.warn.assert_not_called()

    def test_check_account_exports_warns_on_difference(self):
        module = Mock()
        module.params = {"name": "acme", "context": "", "account_exports": []}
        blade = _blade(account=_account(), exports=["_array_server"])

        _check_account_exports(module, blade)

        module.warn.assert_called_once()
        message = module.warn.call_args[0][0]
        assert "purefb_s3acc_export" in message
        assert "_array_server" in message
        assert "no server" in message

    # ---------------- main() create flows ----------------

    @patch("plugins.modules.purefb_s3acc.ServerForAccountExport")
    @patch("plugins.modules.purefb_s3acc.Reference")
    @patch("plugins.modules.purefb_s3acc.ObjectStoreAccountPost")
    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_creates_account_without_export(
        self, mock_ansible_module, mock_get_system, mock_post_model, mock_ref, mock_sfe
    ):
        """account_exports: [] sends an empty export list in the POST body"""
        module = _module(_base_params(account_exports=[]))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        blade.post_object_store_accounts.assert_called_once()
        call_kwargs = blade.post_object_store_accounts.call_args[1]
        assert call_kwargs["names"] == ["acme"]
        assert "context_names" not in call_kwargs
        assert call_kwargs["object_store_account"] is mock_post_model.return_value
        mock_post_model.assert_called_once_with(account_exports=[])
        mock_sfe.assert_not_called()
        mock_ref.assert_not_called()
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc.ServerForAccountExport")
    @patch("plugins.modules.purefb_s3acc.Reference")
    @patch("plugins.modules.purefb_s3acc.ObjectStoreAccountPost")
    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_creates_account_with_explicit_server(
        self, mock_ansible_module, mock_get_system, mock_post_model, mock_ref, mock_sfe
    ):
        """Each listed server becomes a ServerForAccountExport in the POST body"""
        module = _module(_base_params(account_exports=[{"server": "fb-01"}]))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        mock_ref.assert_called_once_with(name="fb-01")
        mock_sfe.assert_called_once_with(server=mock_ref.return_value)
        mock_post_model.assert_called_once_with(account_exports=[mock_sfe.return_value])
        call_kwargs = blade.post_object_store_accounts.call_args[1]
        assert call_kwargs["object_store_account"] is mock_post_model.return_value
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc.ObjectStoreAccountPost")
    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_creates_account_with_default_export_when_unset(
        self, mock_ansible_module, mock_get_system, mock_post_model
    ):
        """Without account_exports the POST carries no body (array default export)"""
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        blade.post_object_store_accounts.assert_called_once_with(names=["acme"])
        mock_post_model.assert_not_called()
        blade.get_object_store_account_exports.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc.ObjectStoreAccountPost")
    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_creates_account_with_context(
        self, mock_ansible_module, mock_get_system, mock_post_model
    ):
        """A fleet context is forwarded alongside the export body"""
        module = _module(_base_params(account_exports=[], context="peer1"))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        call_kwargs = blade.post_object_store_accounts.call_args[1]
        assert call_kwargs["names"] == ["acme"]
        assert call_kwargs["context_names"] == ["peer1"]
        assert call_kwargs["object_store_account"] is mock_post_model.return_value

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_create_check_mode_skips_post(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(_base_params(account_exports=[]), check_mode=True)
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.19"),
    )
    def test_main_account_exports_rejected_on_old_api(
        self, mock_ansible_module, mock_get_system
    ):
        """REST below 2.20 fails before the account is even looked up"""
        module = _module(_base_params(account_exports=[]))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        assert "2.20" in module.fail_json.call_args[1]["msg"]
        blade.get_object_store_accounts.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.19"),
    )
    def test_main_old_api_without_account_exports_still_creates(
        self, mock_ansible_module, mock_get_system
    ):
        """The 2.20 gate only applies when account_exports is set"""
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_not_called()
        blade.post_object_store_accounts.assert_called_once_with(names=["acme"])

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_duplicate_servers_fail_before_write(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(
            _base_params(account_exports=[{"server": "fb-01"}, {"server": "fb-01"}])
        )
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        assert "duplicate" in module.fail_json.call_args[1]["msg"]
        blade.post_object_store_accounts.assert_not_called()

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", False)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_fails_when_sdk_missing_for_account_exports(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(_base_params(account_exports=[]))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]
        blade.post_object_store_accounts.assert_not_called()

    @patch("plugins.modules.purefb_s3acc.ObjectStoreAccountPost")
    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_create_failure_calls_fail_json(
        self, mock_ansible_module, mock_get_system, mock_post_model
    ):
        module = _module(_base_params(account_exports=[]))
        mock_ansible_module.return_value = module
        blade = _blade()
        blade.post_object_store_accounts.return_value = _response(400)
        mock_get_system.return_value = blade

        _run()

        module.fail_json.assert_called_once()
        assert "creation failed" in module.fail_json.call_args[1]["msg"]
        blade.patch_object_store_accounts.assert_not_called()

    # ---------------- main() existing-account flows ----------------

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_existing_account_matching_exports_is_silent(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(_base_params(account_exports=[{"server": "_array_server"}]))
        mock_ansible_module.return_value = module
        blade = _blade(account=_account(), exports=["_array_server"])
        mock_get_system.return_value = blade

        _run()

        module.warn.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_existing_account_different_exports_warns_without_change(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(_base_params(account_exports=[]))
        mock_ansible_module.return_value = module
        blade = _blade(account=_account(), exports=["_array_server"])
        mock_get_system.return_value = blade

        _run()

        module.warn.assert_called_once()
        assert "purefb_s3acc_export" in module.warn.call_args[0][0]
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        blade.delete_object_store_account_exports.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_existing_account_without_option_skips_export_lookup(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(_base_params())
        mock_ansible_module.return_value = module
        blade = _blade(account=_account(), exports=["_array_server"])
        mock_get_system.return_value = blade

        _run()

        blade.get_object_store_account_exports.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_deletes_existing_account(self, mock_ansible_module, mock_get_system):
        module = _module(_base_params(state="absent"))
        mock_ansible_module.return_value = module
        blade = _blade(account=_account(), exports=["_array_server"])
        mock_get_system.return_value = blade

        _run()

        blade.delete_object_store_accounts.assert_called_once_with(names=["acme"])
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc.get_system")
    @patch("plugins.modules.purefb_s3acc.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_s3acc.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_s3acc.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_main_absent_missing_account_is_noop(
        self, mock_ansible_module, mock_get_system
    ):
        module = _module(_base_params(state="absent", account_exports=[]))
        mock_ansible_module.return_value = module
        blade = _blade()
        mock_get_system.return_value = blade

        _run()

        blade.delete_object_store_accounts.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


MISSING_ACCOUNT = "Object store account does not exist."
MISSING_REALM = "Realm does not exist."
MISSING_SERVER = "Server does not exist."
NOT_PERMITTED = "Operation not permitted."


def _realm_account(quota=None, hard=False, default_quota=None, default_hard=False):
    """An account in realm1, as the array returns it."""
    account = _account()
    account.name = "realm1::acme"
    account.quota_limit = quota
    account.hard_limit_enabled = hard
    account.bucket_defaults.quota_limit = default_quota
    account.bucket_defaults.hard_limit_enabled = default_hard
    return account


def _realm(name="realm1", destroyed=False):
    realm = Mock()
    realm.name = name
    realm.destroyed = destroyed
    return realm


def _realm_export(server="realm1::fb-01", account="realm1::acme"):
    """An export of a realm account: the array names it server::account."""
    export = Mock()
    export.name = "{0}::{1}".format(server, account)
    export.server.name = server
    export.member.name = account
    return export


def _realm_params(**overrides):
    params = _base_params(name="realm1::acme")
    params.update(overrides)
    return params


def _main(params, blade, check_mode=False, api="2.30"):
    """Run main() with the SDK models mocked; return the module and the models."""
    module = _module(params, check_mode=check_mode)
    models = {}
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ), patch(MOD + ".get_rest_api_version", Mock(return_value=api)), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ), patch(
        MOD + ".ObjectStoreAccountPost"
    ) as post_model, patch(
        MOD + ".ObjectStoreAccountPatch"
    ) as patch_model, patch(
        MOD + ".BucketDefaults"
    ) as defaults_model, patch(
        MOD + ".PublicAccessConfig"
    ) as public_model, patch(
        MOD + ".Reference"
    ) as reference, patch(
        MOD + ".ServerForAccountExport"
    ) as export_model:
        models.update(
            post=post_model,
            patch=patch_model,
            defaults=defaults_model,
            public=public_model,
            reference=reference,
            export=export_model,
        )
        _run()
    return module, models


def _helper(function, module, *args):
    """Call a module helper; True when it ended in fail_json."""
    try:
        getattr(s3acc, function)(module, *args)
    except SystemExit:
        return True
    return False


def _fail_msg(module):
    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    return module.fail_json.call_args[1]["msg"]


class TestPurefbS3accRealms:
    """Realm names, refused reads, check mode and the rollback of a create"""

    # ---------------- names ----------------

    def test_realm_of(self):
        assert s3acc._realm_of("realm1::acme") == "realm1"
        assert s3acc._realm_of("acme") == ""

    def test_qualify_server_bare_name_takes_the_realm_of_the_account(self):
        module = _module(_realm_params())
        assert s3acc._qualify_server(module, "fb-01") == "realm1::fb-01"

    def test_qualify_server_keeps_a_qualified_name(self):
        module = _module(_realm_params())
        assert s3acc._qualify_server(module, "realm2::fb-01") == "realm2::fb-01"

    def test_qualify_server_keeps_the_array_server(self):
        module = _module(_realm_params())
        assert s3acc._qualify_server(module, "_array_server") == "_array_server"

    def test_qualify_server_array_level_account_keeps_a_bare_name(self):
        module = _module(_base_params())
        assert s3acc._qualify_server(module, "fb-01") == "fb-01"

    def test_requested_export_servers_qualifies_bare_names(self):
        module = _module(
            _realm_params(
                account_exports=[{"server": "fb-01"}, {"server": "realm1::fb-02"}]
            )
        )
        assert _requested_export_servers(module) == ["realm1::fb-01", "realm1::fb-02"]

    # ---------------- quota values ----------------

    @pytest.mark.parametrize("value", [None, ""])
    def test_quota_bytes_unset_is_unlimited(self, value):
        module = _module(_base_params())
        assert s3acc._quota_bytes(module, "quota", value) == ""
        module.fail_json.assert_not_called()

    def test_quota_bytes_converts_units(self):
        module = _module(_base_params())
        assert s3acc._quota_bytes(module, "quota", "1K") == "1024"
        assert s3acc._quota_bytes(module, "quota", "20480000") == "20480000"

    def test_quota_bytes_takes_the_largest_quota_exactly(self):
        module = _module(_base_params())
        assert (
            s3acc._quota_bytes(module, "quota", "9223372036854775807")
            == "9223372036854775807"
        )

    @pytest.mark.parametrize("value", ["0", "8E", "9999999P", "9223372036854775808"])
    def test_quota_bytes_out_of_range_fails(self, value):
        module = _module(_base_params())
        assert _helper("_quota_bytes", module, "quota", value)
        msg = _fail_msg(module)
        assert "out of range" in msg
        assert value in msg

    def test_quota_bytes_not_a_size_fails(self):
        module = _module(_base_params())
        assert _helper("_quota_bytes", module, "default_quota", "12 bananas")
        msg = _fail_msg(module)
        assert "default_quota 12 bananas is not a valid size" in msg

    def test_check_hard_limits_needs_a_quota(self):
        module = _module(_realm_params())
        assert _helper("_check_hard_limits", module, "", True, "1024", False)
        assert "hard_limit" in _fail_msg(module)

    def test_check_hard_limits_needs_a_default_quota(self):
        module = _module(_realm_params())
        assert _helper("_check_hard_limits", module, "1024", True, "", True)
        assert "default_hard_limit" in _fail_msg(module)

    def test_check_hard_limits_passes_with_quotas(self):
        module = _module(_realm_params())
        assert not _helper("_check_hard_limits", module, "1024", True, "1024", True)
        assert not _helper("_check_hard_limits", module, "", False, "", False)
        module.fail_json.assert_not_called()

    # ---------------- export scope ----------------

    @pytest.mark.parametrize(
        "name,server",
        [
            ("realm1::acme", "realm2::fb-01"),
            ("realm1::acme", "_array_server"),
            ("acme", "realm1::fb-01"),
        ],
    )
    def test_check_export_scope_refuses_another_realm(self, name, server):
        module = _module(_base_params(name=name))
        assert _helper("_check_export_scope", module, [server])
        msg = _fail_msg(module)
        assert name in msg
        assert server in msg

    @pytest.mark.parametrize(
        "name,server",
        [
            ("realm1::acme", "realm1::fb-01"),
            ("realm1::acme", "REALM1::FB-01"),
            ("acme", "fb-01"),
            ("acme", "_array_server"),
        ],
    )
    def test_check_export_scope_accepts_the_same_realm(self, name, server):
        module = _module(_base_params(name=name))
        assert not _helper("_check_export_scope", module, [server])
        module.fail_json.assert_not_called()

    def test_check_export_scope_without_servers(self):
        module = _module(_realm_params())
        assert not _helper("_check_export_scope", module, None)
        assert not _helper("_check_export_scope", module, [])

    # ---------------- reads ----------------

    def _get(self, blade, params, api="2.30"):
        module = _module(params)
        with patch(MOD + ".get_rest_api_version", Mock(return_value=api)):
            try:
                return module, get_s3acc(module, blade)
            except SystemExit:
                return module, "failed"

    def test_get_s3acc_returns_the_account(self):
        account = _realm_account()
        blade = _blade(account=account)
        module, found = self._get(blade, _realm_params())
        assert found is account
        blade.get_object_store_accounts.assert_called_once_with(names=["realm1::acme"])

    def test_get_s3acc_missing_account_is_none(self):
        module, found = self._get(_blade(), _realm_params())
        assert found is None
        module.fail_json.assert_not_called()

    def test_get_s3acc_refused_read_fails_with_the_array_message(self):
        blade = _blade()
        blade.get_object_store_accounts.return_value = _response(
            403, message=NOT_PERMITTED
        )
        module, found = self._get(blade, _realm_params())
        assert found == "failed"
        msg = _fail_msg(module)
        assert "realm1::acme" in msg
        assert NOT_PERMITTED in msg

    def test_get_s3acc_empty_answer_is_none(self):
        blade = _blade()
        blade.get_object_store_accounts.return_value = _response(200, [])
        module, found = self._get(blade, _realm_params())
        assert found is None

    def test_get_s3acc_context_only_from_rest_2_17(self):
        blade = _blade(account=_realm_account())
        self._get(blade, _realm_params(context="peer1"), api="2.16")
        blade.get_object_store_accounts.assert_called_once_with(names=["realm1::acme"])
        blade = _blade(account=_realm_account())
        self._get(blade, _realm_params(context="peer1"), api="2.17")
        blade.get_object_store_accounts.assert_called_once_with(
            names=["realm1::acme"], context_names=["peer1"]
        )

    # ---------------- check mode reads ----------------

    def test_check_realm_array_level_name_reads_nothing(self):
        blade = _blade()
        module = _module(_base_params())
        assert not _helper("_check_realm", module, blade, "2.30")
        blade.get_realms.assert_not_called()

    def test_check_realm_existing_realm_passes(self):
        blade = _blade()
        module = _module(_realm_params())
        assert not _helper("_check_realm", module, blade, "2.30")
        blade.get_realms.assert_called_once_with(names=["realm1"])

    def test_check_realm_missing_realm_fails(self):
        blade = _blade()
        blade.get_realms.return_value = _response(400, message=MISSING_REALM)
        module = _module(_realm_params())
        assert _helper("_check_realm", module, blade, "2.30")
        msg = _fail_msg(module)
        assert "cannot be created in realm realm1" in msg
        assert MISSING_REALM in msg

    def test_check_realm_destroyed_realm_fails(self):
        blade = _blade()
        blade.get_realms.return_value = _response(200, [_realm(destroyed=True)])
        module = _module(_realm_params())
        assert _helper("_check_realm", module, blade, "2.30")
        assert "Realm has been destroyed." in _fail_msg(module)

    def test_check_realm_refused_read_is_not_an_answer(self):
        blade = _blade()
        blade.get_realms.return_value = _response(403, message=NOT_PERMITTED)
        module = _module(_realm_params())
        assert not _helper("_check_realm", module, blade, "2.30")
        module.fail_json.assert_not_called()

    def test_check_realm_before_realms_exist_reads_nothing(self):
        blade = _blade()
        module = _module(_realm_params())
        assert not _helper("_check_realm", module, blade, "2.18")
        blade.get_realms.assert_not_called()

    def test_check_realm_context_only_from_rest_2_24(self):
        blade = _blade()
        module = _module(_realm_params(context="peer1"))
        assert not _helper("_check_realm", module, blade, "2.23")
        blade.get_realms.assert_not_called()
        assert not _helper("_check_realm", module, blade, "2.24")
        blade.get_realms.assert_called_once_with(
            names=["realm1"], context_names=["peer1"]
        )

    def test_check_export_servers_existing_servers_pass(self):
        blade = _blade()
        module = _module(_realm_params())
        servers = ["realm1::fb-01", "realm1::fb-02"]
        assert not _helper("_check_export_servers", module, blade, "2.30", servers)
        assert blade.get_servers.call_args_list == [
            call(names=["realm1::fb-01"]),
            call(names=["realm1::fb-02"]),
        ]

    def test_check_export_servers_missing_server_fails(self):
        blade = _blade()
        blade.get_servers.return_value = _response(400, message=MISSING_SERVER)
        module = _module(_realm_params())
        assert _helper(
            "_check_export_servers", module, blade, "2.30", ["realm1::fb-01"]
        )
        msg = _fail_msg(module)
        assert "cannot be exported on server realm1::fb-01" in msg
        assert MISSING_SERVER in msg

    def test_check_export_servers_refused_read_is_not_an_answer(self):
        blade = _blade()
        blade.get_servers.return_value = _response(403, message=NOT_PERMITTED)
        module = _module(_realm_params())
        assert not _helper(
            "_check_export_servers", module, blade, "2.30", ["realm1::fb-01"]
        )
        module.fail_json.assert_not_called()

    def test_check_export_servers_without_servers_reads_nothing(self):
        blade = _blade()
        module = _module(_realm_params())
        assert not _helper("_check_export_servers", module, blade, "2.30", None)
        assert not _helper("_check_export_servers", module, blade, "2.30", [])
        blade.get_servers.assert_not_called()

    # ---------------- exports of an existing account ----------------

    def test_check_account_exports_bare_server_matches_the_realm_export(self):
        module = _module(_realm_params(account_exports=[{"server": "fb-01"}]))
        blade = _blade(account=_realm_account())
        blade.get_object_store_account_exports.return_value = _response(
            200, [_realm_export()]
        )

        _check_account_exports(module, blade)

        module.warn.assert_not_called()
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='realm1::acme'"
        )

    def test_check_account_exports_ignores_letter_case(self):
        module = _module(_realm_params(account_exports=[{"server": "REALM1::FB-01"}]))
        blade = _blade(account=_realm_account())
        blade.get_object_store_account_exports.return_value = _response(
            200, [_realm_export()]
        )

        _check_account_exports(module, blade)

        module.warn.assert_not_called()

    def test_check_account_exports_warns_with_the_qualified_name(self):
        module = _module(_realm_params(account_exports=[{"server": "fb-02"}]))
        blade = _blade(account=_realm_account())
        blade.get_object_store_account_exports.return_value = _response(
            200, [_realm_export()]
        )

        _check_account_exports(module, blade)

        module.warn.assert_called_once()
        message = module.warn.call_args[0][0]
        assert "is exported on realm1::fb-01" in message
        assert "lists realm1::fb-02" in message

    # ---------------- main(): create ----------------

    def test_create_realm_account(self):
        blade = _blade()
        module, models = _main(_realm_params(), blade)

        blade.get_object_store_accounts.assert_called_once_with(names=["realm1::acme"])
        blade.post_object_store_accounts.assert_called_once_with(names=["realm1::acme"])
        models["post"].assert_not_called()
        # nothing is sent after the create: the task gives no setting
        blade.patch_object_store_accounts.assert_not_called()
        models["public"].assert_not_called()
        blade.get_realms.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_realm_account_bare_server_is_sent_with_the_realm(self):
        blade = _blade()
        module, models = _main(
            _realm_params(account_exports=[{"server": "fb-01"}]), blade
        )

        models["reference"].assert_called_once_with(name="realm1::fb-01")
        models["export"].assert_called_once_with(
            server=models["reference"].return_value
        )
        models["post"].assert_called_once_with(
            account_exports=[models["export"].return_value]
        )
        blade.post_object_store_accounts.assert_called_once_with(
            names=["realm1::acme"], object_store_account=models["post"].return_value
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_upper_case_name_is_lowered_before_the_server_is_qualified(self):
        blade = _blade()
        module, models = _main(
            _base_params(name="REALM1::Acme", account_exports=[{"server": "fb-01"}]),
            blade,
        )

        module.warn.assert_called_once()
        models["reference"].assert_called_once_with(name="realm1::fb-01")
        assert blade.post_object_store_accounts.call_args[1]["names"] == [
            "realm1::acme"
        ]

    def test_create_realm_account_with_quotas(self):
        blade = _blade()
        module, models = _main(
            _realm_params(quota="2G", hard_limit=True, default_quota="1G"), blade
        )

        models["defaults"].assert_called_once_with(
            hard_limit_enabled=False, quota_limit="1073741824"
        )
        assert models["patch"].call_args_list[0] == call(
            hard_limit_enabled=True,
            quota_limit="2147483648",
            bucket_defaults=models["defaults"].return_value,
        )
        # the quotas are the only settings the task gives
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=["realm1::acme"]
        )
        models["public"].assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_array_level_account_with_quota(self):
        """An account outside of a realm gets the same requests as one in a realm"""
        blade = _blade()
        module, models = _main(_base_params(quota="1G"), blade)

        blade.post_object_store_accounts.assert_called_once_with(names=["acme"])
        models["defaults"].assert_called_once_with(
            hard_limit_enabled=False, quota_limit=""
        )
        models["patch"].assert_called_once_with(
            hard_limit_enabled=False,
            quota_limit="1073741824",
            bucket_defaults=models["defaults"].return_value,
        )
        models["public"].assert_not_called()
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=["acme"]
        )
        blade.get_buckets.assert_not_called()
        blade.get_realms.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_largest_quota_is_sent_exactly(self):
        blade = _blade()
        module, models = _main(_realm_params(quota="9223372036854775807"), blade)

        assert (
            models["patch"].call_args_list[0][1]["quota_limit"] == "9223372036854775807"
        )
        module.fail_json.assert_not_called()

    def test_create_refused_quotas_remove_the_new_account(self):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(_realm_params(quota="1G"), blade)

        blade.post_object_store_accounts.assert_called_once()
        blade.patch_object_store_accounts.assert_called_once()
        blade.delete_object_store_accounts.assert_called_once_with(
            names=["realm1::acme"]
        )
        msg = _fail_msg(module)
        assert "Failed to set quotas correctly for account realm1::acme" in msg
        assert NOT_PERMITTED in msg
        assert "has been removed" in msg

    def test_create_refused_quotas_remove_the_new_account_in_a_context(self):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(_base_params(quota="1G", context="peer1"), blade)

        blade.delete_object_store_accounts.assert_called_once_with(
            names=["acme"], context_names=["peer1"]
        )
        assert "has been removed" in _fail_msg(module)

    def test_create_refused_quotas_report_an_account_that_stays(self):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        blade.delete_object_store_accounts.return_value = _response(
            400, message="Account still has bucket(s)."
        )
        module, models = _main(_realm_params(quota="1G"), blade)

        msg = _fail_msg(module)
        assert NOT_PERMITTED in msg
        assert "could not be removed" in msg
        assert "Account still has bucket(s)." in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("quota", ["9999999P", "0", "12 bananas"])
    def test_create_unusable_quota_fails_before_anything_is_sent(
        self, quota, check_mode
    ):
        blade = _blade()
        module, models = _main(_realm_params(quota=quota), blade, check_mode=check_mode)

        assert quota in _fail_msg(module)
        blade.get_object_store_accounts.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_hard_limit_without_quota_fails_before_the_create(self, check_mode):
        blade = _blade()
        module, models = _main(
            _realm_params(default_quota="1G", hard_limit=True),
            blade,
            check_mode=check_mode,
        )

        assert "hard_limit" in _fail_msg(module)
        blade.post_object_store_accounts.assert_not_called()

    def test_absent_does_not_judge_the_quota(self):
        blade = _blade()
        module, models = _main(_realm_params(state="absent", quota="12 bananas"), blade)

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name,server",
        [
            ("realm1::acme", "_array_server"),
            ("realm1::acme", "realm2::fb-01"),
            ("acme", "realm1::fb-01"),
        ],
    )
    def test_create_export_outside_of_the_realm_fails_before_the_create(
        self, name, server, check_mode
    ):
        blade = _blade()
        module, models = _main(
            _base_params(name=name, account_exports=[{"server": server}]),
            blade,
            check_mode=check_mode,
        )

        msg = _fail_msg(module)
        assert "cannot be exported on server {0}".format(server) in msg
        blade.post_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize(
        "name,servers",
        [
            ("acme", ["fb-01", "FB-01"]),
            ("realm1::acme", ["fb-01", "realm1::fb-01"]),
        ],
    )
    def test_same_server_twice_is_a_duplicate(self, name, servers):
        blade = _blade()
        module, models = _main(
            _base_params(
                name=name, account_exports=[{"server": server} for server in servers]
            ),
            blade,
        )

        assert "duplicate" in _fail_msg(module)
        blade.post_object_store_accounts.assert_not_called()

    def test_create_check_mode_realm_account_reads_the_realm(self):
        blade = _blade()
        module, models = _main(
            _realm_params(account_exports=[{"server": "fb-01"}]),
            blade,
            check_mode=True,
        )

        blade.get_realms.assert_called_once_with(names=["realm1"])
        blade.get_servers.assert_called_once_with(names=["realm1::fb-01"])
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_check_mode_unknown_realm_fails(self):
        blade = _blade()
        blade.get_realms.return_value = _response(400, message=MISSING_REALM)
        module, models = _main(_realm_params(), blade, check_mode=True)

        assert MISSING_REALM in _fail_msg(module)
        blade.post_object_store_accounts.assert_not_called()

    def test_create_check_mode_destroyed_realm_fails(self):
        blade = _blade()
        blade.get_realms.return_value = _response(200, [_realm(destroyed=True)])
        module, models = _main(_realm_params(), blade, check_mode=True)

        assert "Realm has been destroyed." in _fail_msg(module)

    def test_create_check_mode_missing_server_fails(self):
        blade = _blade()
        blade.get_servers.return_value = _response(400, message=MISSING_SERVER)
        module, models = _main(
            _realm_params(account_exports=[{"server": "fb-01"}]),
            blade,
            check_mode=True,
        )

        msg = _fail_msg(module)
        assert "realm1::fb-01" in msg
        assert MISSING_SERVER in msg

    def test_refused_account_read_is_not_a_missing_account(self):
        blade = _blade()
        blade.get_object_store_accounts.return_value = _response(
            403, message=NOT_PERMITTED
        )
        module, models = _main(_realm_params(), blade)

        msg = _fail_msg(module)
        assert "Failed to get Object Store Account realm1::acme" in msg
        assert NOT_PERMITTED in msg
        blade.post_object_store_accounts.assert_not_called()

    # ---------------- main(): update ----------------

    def test_update_realm_account(self):
        blade = _blade(account=_realm_account())
        blade.get_object_store_account_exports.return_value = _response(
            200, [_realm_export()]
        )
        module, models = _main(
            _realm_params(quota="1G", account_exports=[{"server": "fb-01"}]), blade
        )

        # the account is read once and never read without its status checked
        blade.get_object_store_accounts.assert_called_once_with(names=["realm1::acme"])
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='realm1::acme'"
        )
        module.warn.assert_not_called()
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=["realm1::acme"]
        )
        assert models["patch"].call_args[1]["quota_limit"] == "1073741824"
        assert module.exit_json.call_args[1]["changed"] is True

    def test_update_realm_account_unchanged(self):
        blade = _blade(
            account=_realm_account(quota=1073741824, hard=True, default_quota=1024)
        )
        module, models = _main(
            _realm_params(quota="1G", hard_limit=True, default_quota="1K"), blade
        )

        blade.patch_object_store_accounts.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_update_hard_limit_on_an_unlimited_account_fails(self, check_mode):
        blade = _blade(account=_realm_account())
        module, models = _main(
            _realm_params(hard_limit=True), blade, check_mode=check_mode
        )

        assert "hard_limit" in _fail_msg(module)
        blade.patch_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_update_clearing_the_quota_under_a_hard_limit_fails(self, check_mode):
        blade = _blade(account=_realm_account(quota=1073741824, hard=True))
        module, models = _main(_realm_params(quota=""), blade, check_mode=check_mode)

        assert "hard_limit" in _fail_msg(module)
        blade.patch_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_update_default_hard_limit_without_default_quota_fails(self, check_mode):
        blade = _blade(account=_realm_account())
        module, models = _main(
            _realm_params(default_hard_limit=True), blade, check_mode=check_mode
        )

        assert "default_hard_limit" in _fail_msg(module)
        blade.patch_object_store_accounts.assert_not_called()

    def test_update_clearing_quota_and_hard_limit_together(self):
        blade = _blade(account=_realm_account(quota=1073741824, hard=True))
        module, models = _main(_realm_params(quota="", hard_limit=False), blade)

        blade.patch_object_store_accounts.assert_called_once()
        assert models["patch"].call_args[1]["quota_limit"] == ""
        assert models["patch"].call_args[1]["hard_limit_enabled"] is False
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_update_out_of_range_quota_fails_before_the_patch(self, check_mode):
        blade = _blade(account=_realm_account())
        module, models = _main(_realm_params(quota="8E"), blade, check_mode=check_mode)

        assert "out of range" in _fail_msg(module)
        blade.patch_object_store_accounts.assert_not_called()

    # ---------------- main(): delete ----------------

    def test_delete_realm_account(self):
        blade = _blade(account=_realm_account())
        module, models = _main(_realm_params(state="absent"), blade)

        blade.get_object_store_users.assert_called_once_with(
            filter="name='realm1::acme/*'"
        )
        blade.get_buckets.assert_called_once_with(filter="account.name='realm1::acme'")
        blade.delete_object_store_accounts.assert_called_once_with(
            names=["realm1::acme"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_check_mode_sends_nothing(self):
        blade = _blade(account=_realm_account())
        module, models = _main(_realm_params(state="absent"), blade, check_mode=True)

        blade.get_object_store_users.assert_called_once()
        blade.get_buckets.assert_called_once()
        blade.delete_object_store_accounts.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_delete_with_a_user_fails(self, check_mode):
        blade = _blade(account=_realm_account())
        user = Mock()
        user.name = "realm1::acme/joe"
        blade.get_object_store_users.return_value = _response(200, [user])
        module, models = _main(
            _realm_params(state="absent"), blade, check_mode=check_mode
        )

        assert "Remove all Users" in _fail_msg(module)
        blade.delete_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_delete_with_a_bucket_fails(self, check_mode):
        blade = _blade(account=_realm_account())
        bucket = Mock()
        bucket.name = "realm1::bucket1"
        bucket.destroyed = True
        blade.get_buckets.return_value = _response(200, [bucket])
        module, models = _main(
            _realm_params(state="absent"), blade, check_mode=check_mode
        )

        assert "Remove all Buckets" in _fail_msg(module)
        blade.delete_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("read", ["get_object_store_users", "get_buckets"])
    def test_delete_refused_read_fails_with_the_array_message(self, read):
        blade = _blade(account=_realm_account())
        getattr(blade, read).return_value = _response(403, message=NOT_PERMITTED)
        module, models = _main(_realm_params(state="absent"), blade)

        msg = _fail_msg(module)
        assert "of Object Store Account realm1::acme" in msg
        assert NOT_PERMITTED in msg
        blade.delete_object_store_accounts.assert_not_called()

    def test_delete_with_context(self):
        blade = _blade(account=_account())
        module, models = _main(_base_params(state="absent", context="peer1"), blade)

        blade.get_object_store_users.assert_called_once_with(
            filter="name='acme/*'", context_names=["peer1"]
        )
        blade.get_buckets.assert_called_once_with(
            filter="account.name='acme'", context_names=["peer1"]
        )
        blade.delete_object_store_accounts.assert_called_once_with(
            names=["acme"], context_names=["peer1"]
        )

    def test_delete_refused_by_the_array_reports_its_message(self):
        blade = _blade(account=_realm_account())
        blade.delete_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(_realm_params(state="absent"), blade)

        msg = _fail_msg(module)
        assert "deletion failed" in msg
        assert NOT_PERMITTED in msg

    def test_absent_missing_realm_account_reads_no_members(self):
        blade = _blade()
        module, models = _main(_realm_params(state="absent"), blade)

        blade.get_object_store_users.assert_not_called()
        blade.get_buckets.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


def _members_of(account, pattern, members):
    """A filtered read as the array answers it: the filter text is taken as it is.

    A name lookup ignores blanks around a name and reads a comma as a
    separator, a filter does neither, so only the exact text finds members.
    """

    def answer(**kwargs):
        if kwargs.get("filter") == pattern.format(account):
            return _response(200, members)
        return _response(200, [])

    return answer


class TestPurefbS3accOneName:
    """Blanks around a name, lists of names and empty names"""

    def test_one_name_drops_the_blanks_around_a_name(self):
        module = _module(_base_params())
        assert s3acc._one_name(module, "name", " realm1::acme\n") == "realm1::acme"
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("value", ["", "  "])
    def test_one_name_refuses_an_empty_name(self, value):
        module = _module(_base_params())
        assert _helper("_one_name", module, "name", value)
        assert "name must not be empty" in _fail_msg(module)

    @pytest.mark.parametrize("value", ["acme,acme", "acme,", ",acme", "acme, other"])
    def test_one_name_refuses_a_list_of_names(self, value):
        module = _module(_base_params())
        assert _helper("_one_name", module, "name", value)
        msg = _fail_msg(module)
        assert "name {0} names more than one object".format(value) in msg

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name", ["realm1::acme,realm1::acme", "realm1::acme,", "acme,other", "", " "]
    )
    def test_a_list_or_an_empty_name_fails_before_anything_is_read(
        self, name, check_mode
    ):
        blade = _blade(account=_realm_account())
        module, models = _main(
            _base_params(name=name, state="present", quota="1G"),
            blade,
            check_mode=check_mode,
        )

        assert "name" in _fail_msg(module)
        blade.get_object_store_accounts.assert_not_called()
        blade.get_object_store_users.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "name", ["realm1::acme ", " realm1::acme", "REALM1::Acme\n"]
    )
    def test_delete_blanks_around_the_name_do_not_pass_the_user_check(
        self, name, check_mode
    ):
        blade = _blade(account=_realm_account())
        user = Mock()
        user.name = "realm1::acme/joe"
        blade.get_object_store_users.side_effect = _members_of(
            "realm1::acme", "name='{0}/*'", [user]
        )
        module, models = _main(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )

        assert "Remove all Users" in _fail_msg(module)
        blade.get_object_store_accounts.assert_called_once_with(names=["realm1::acme"])
        blade.delete_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_delete_blanks_around_the_name_do_not_pass_the_bucket_check(
        self, check_mode
    ):
        blade = _blade(account=_realm_account())
        bucket = Mock()
        bucket.name = "realm1::bucket1"
        blade.get_buckets.side_effect = _members_of(
            "realm1::acme", "account.name='{0}'", [bucket]
        )
        module, models = _main(
            _base_params(name="realm1::acme ", state="absent"),
            blade,
            check_mode=check_mode,
        )

        assert "Remove all Buckets" in _fail_msg(module)
        blade.delete_object_store_accounts.assert_not_called()

    def test_delete_uses_the_name_without_blanks(self):
        blade = _blade(account=_account())
        module, models = _main(_base_params(name=" acme ", state="absent"), blade)

        blade.get_object_store_users.assert_called_once_with(filter="name='acme/*'")
        blade.get_buckets.assert_called_once_with(filter="account.name='acme'")
        blade.delete_object_store_accounts.assert_called_once_with(names=["acme"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_uses_the_names_without_blanks(self):
        blade = _blade()
        module, models = _main(
            _base_params(
                name=" realm1::acme ",
                quota="1G",
                account_exports=[{"server": " fb-01 "}],
            ),
            blade,
        )

        assert blade.post_object_store_accounts.call_args[1]["names"] == [
            "realm1::acme"
        ]
        models["reference"].assert_called_once_with(name="realm1::fb-01")
        for request in blade.patch_object_store_accounts.call_args_list:
            assert request[1]["names"] == ["realm1::acme"]
        module.fail_json.assert_not_called()

    def test_update_uses_the_name_without_blanks(self):
        blade = _blade(account=_realm_account())
        blade.get_object_store_account_exports.return_value = _response(
            200, [_realm_export()]
        )
        module, models = _main(
            _base_params(
                name="realm1::acme ", quota="1G", account_exports=[{"server": "fb-01 "}]
            ),
            blade,
        )

        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='realm1::acme'"
        )
        module.warn.assert_not_called()
        blade.patch_object_store_accounts.assert_called_once()
        assert blade.patch_object_store_accounts.call_args[1]["names"] == [
            "realm1::acme"
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", ["acme", "realm1::acme"])
    @pytest.mark.parametrize(
        "server,reason",
        [
            ("", "must not be empty"),
            ("  ", "must not be empty"),
            ("fb-01,fb-02", "names more than one object"),
            ("_array_server,_array_server", "names more than one object"),
        ],
    )
    def test_create_empty_server_or_list_of_servers_fails_before_anything_is_read(
        self, server, reason, name, check_mode
    ):
        blade = _blade()
        module, models = _main(
            _base_params(name=name, account_exports=[{"server": server}]),
            blade,
            check_mode=check_mode,
        )

        msg = _fail_msg(module)
        assert "account_exports server" in msg
        assert reason in msg
        blade.get_object_store_accounts.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()

    def test_existing_account_empty_server_fails_too(self):
        blade = _blade(account=_realm_account())
        module, models = _main(_realm_params(account_exports=[{"server": ""}]), blade)

        assert "account_exports server must not be empty" in _fail_msg(module)
        blade.get_object_store_account_exports.assert_not_called()

    def test_hard_limit_message_names_both_ways_out(self):
        module = _module(_realm_params())
        assert _helper("_check_hard_limits", module, "", True, "", False)
        msg = _fail_msg(module)
        assert "Set quota as well, or set hard_limit to false." in msg

    def test_default_hard_limit_message_names_both_ways_out(self):
        module = _module(_realm_params())
        assert _helper("_check_hard_limits", module, "", False, "", True)
        msg = _fail_msg(module)
        assert "or set default_hard_limit to false." in msg


NAMES = ["acme", "realm1::acme"]


def _stored_account(
    name="acme", new_policies=True, access=True, quota=None, hard=False
):
    """An account as the array returns it; a new account blocks public access."""
    account = _account()
    account.name = name
    account.quota_limit = quota
    account.hard_limit_enabled = hard
    account.public_access_config.block_new_public_policies = new_policies
    account.public_access_config.block_public_access = access
    return account


class TestPurefbS3accPublicAccess:
    """The public access settings are sent only when the task gives them"""

    # ---------------- create ----------------

    @pytest.mark.parametrize("name", NAMES)
    def test_create_without_the_options_sends_no_public_access_setting(self, name):
        blade = _blade()
        module, models = _main(_base_params(name=name), blade)

        blade.post_object_store_accounts.assert_called_once_with(names=[name])
        models["public"].assert_not_called()
        models["patch"].assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("name", NAMES)
    def test_create_with_quotas_only_sends_the_quotas(self, name):
        blade = _blade()
        module, models = _main(
            _base_params(name=name, quota="2G", hard_limit=True, default_quota="1G"),
            blade,
        )

        models["public"].assert_not_called()
        models["patch"].assert_called_once_with(
            hard_limit_enabled=True,
            quota_limit="2147483648",
            bucket_defaults=models["defaults"].return_value,
        )
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=[name]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "given",
        [
            {"block_new_public_policies": True},
            {"block_new_public_policies": False},
            {"block_public_access": True},
            {"block_public_access": False},
        ],
    )
    def test_create_with_one_option_sends_only_that_option(self, given, name):
        blade = _blade()
        module, models = _main(_base_params(name=name, **given), blade)

        blade.post_object_store_accounts.assert_called_once_with(names=[name])
        models["public"].assert_called_once_with(**given)
        models["patch"].assert_called_once_with(
            public_access_config=models["public"].return_value
        )
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=[name]
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "new_policies,access",
        [(True, True), (False, False), (True, False), (False, True)],
    )
    def test_create_with_both_options_sends_both(self, new_policies, access, name):
        blade = _blade()
        module, models = _main(
            _base_params(
                name=name,
                block_new_public_policies=new_policies,
                block_public_access=access,
            ),
            blade,
        )

        models["public"].assert_called_once_with(
            block_new_public_policies=new_policies, block_public_access=access
        )
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=[name]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_with_quotas_and_one_option_sends_two_requests(self):
        blade = _blade()
        module, models = _main(
            _realm_params(quota="1G", block_public_access=False), blade
        )

        models["public"].assert_called_once_with(block_public_access=False)
        assert models["patch"].call_args_list == [
            call(
                hard_limit_enabled=False,
                quota_limit="1073741824",
                bucket_defaults=models["defaults"].return_value,
            ),
            call(public_access_config=models["public"].return_value),
        ]
        assert blade.patch_object_store_accounts.call_count == 2
        for sent in blade.patch_object_store_accounts.call_args_list:
            assert sent[1]["names"] == ["realm1::acme"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_with_one_option_in_a_context(self):
        blade = _blade()
        module, models = _main(
            _base_params(block_new_public_policies=False, context="peer1"), blade
        )

        models["public"].assert_called_once_with(block_new_public_policies=False)
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value,
            names=["acme"],
            context_names=["peer1"],
        )

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "given",
        [
            {},
            {"block_public_access": False},
            {"block_new_public_policies": True, "block_public_access": True},
        ],
    )
    def test_create_check_mode_sends_nothing(self, given, name):
        blade = _blade()
        module, models = _main(_base_params(name=name, **given), blade, check_mode=True)

        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        models["public"].assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_before_rest_2_12_sends_no_public_access_setting(self):
        blade = _blade()
        module, models = _main(
            _base_params(block_new_public_policies=True, block_public_access=True),
            blade,
            api="2.11",
        )

        blade.post_object_store_accounts.assert_called_once_with(names=["acme"])
        models["public"].assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_from_rest_2_12_sends_the_given_option(self):
        blade = _blade()
        module, models = _main(
            _base_params(block_public_access=True), blade, api="2.12"
        )

        models["public"].assert_called_once_with(block_public_access=True)
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=["acme"]
        )

    def test_create_refused_public_access_setting_reports_the_array_message(self):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(_realm_params(block_public_access=False), blade)

        msg = _fail_msg(module)
        assert "realm1::acme" in msg
        assert NOT_PERMITTED in msg

    # ---------------- a refused setting removes the new account ----------------

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "given",
        [
            {"block_public_access": False},
            {"block_new_public_policies": False},
            {"block_new_public_policies": True, "block_public_access": True},
        ],
    )
    def test_create_refused_public_access_setting_removes_the_new_account(
        self, given, name
    ):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(_base_params(name=name, **given), blade)

        blade.post_object_store_accounts.assert_called_once_with(names=[name])
        blade.patch_object_store_accounts.assert_called_once()
        blade.delete_object_store_accounts.assert_called_once_with(names=[name])
        assert _fail_msg(module) == (
            "Failed to Public Access config correctly for account {0}. Error: "
            "Operation not permitted. The new account has been removed.".format(name)
        )

    def test_create_refused_public_access_setting_removes_the_account_in_a_context(
        self,
    ):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(
            _base_params(block_public_access=False, context="peer1"), blade
        )

        blade.delete_object_store_accounts.assert_called_once_with(
            names=["acme"], context_names=["peer1"]
        )
        assert "has been removed" in _fail_msg(module)

    @pytest.mark.parametrize("name", NAMES)
    def test_create_refused_public_access_setting_after_accepted_quotas(self, name):
        """The quotas were taken; the refused setting still removes the account"""
        blade = _blade()
        blade.patch_object_store_accounts.side_effect = [
            _response(200),
            _response(400, message=NOT_PERMITTED),
        ]
        module, models = _main(
            _base_params(name=name, quota="1G", block_new_public_policies=False),
            blade,
        )

        assert blade.patch_object_store_accounts.call_count == 2
        blade.delete_object_store_accounts.assert_called_once_with(names=[name])
        msg = _fail_msg(module)
        assert msg.startswith("Failed to Public Access config correctly for account")
        assert NOT_PERMITTED in msg
        assert "has been removed" in msg

    def test_create_refused_public_access_setting_reports_an_account_that_stays(
        self,
    ):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        blade.delete_object_store_accounts.return_value = _response(
            400, message="Account still has bucket(s)."
        )
        module, models = _main(_realm_params(block_public_access=False), blade)

        blade.delete_object_store_accounts.assert_called_once_with(
            names=["realm1::acme"]
        )
        assert _fail_msg(module) == (
            "Failed to Public Access config correctly for account realm1::acme. "
            "Error: Operation not permitted. The new account could not be removed "
            "and is left without these public access settings. Error: Account "
            "still has bucket(s)."
        )

    def test_create_refused_quotas_never_reach_the_public_access_setting(self):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(
            _realm_params(quota="1G", block_public_access=False), blade
        )

        blade.patch_object_store_accounts.assert_called_once()
        models["public"].assert_not_called()
        blade.delete_object_store_accounts.assert_called_once_with(
            names=["realm1::acme"]
        )
        assert _fail_msg(module) == (
            "Failed to set quotas correctly for account realm1::acme. Error: "
            "Operation not permitted. The new account has been removed."
        )

    def test_create_refused_quotas_message_of_an_account_that_stays(self):
        blade = _blade()
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        blade.delete_object_store_accounts.return_value = _response(
            400, message="Account still has bucket(s)."
        )
        module, models = _main(_base_params(quota="1G"), blade)

        assert _fail_msg(module) == (
            "Failed to set quotas correctly for account acme. Error: Operation "
            "not permitted. The new account could not be removed and is left "
            "without these quotas. Error: Account still has bucket(s)."
        )

    @pytest.mark.parametrize("name", NAMES)
    def test_create_accepted_public_access_setting_removes_nothing(self, name):
        blade = _blade()
        module, models = _main(
            _base_params(name=name, quota="1G", block_public_access=False), blade
        )

        assert blade.patch_object_store_accounts.call_count == 2
        blade.delete_object_store_accounts.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_refused_account_removes_nothing(self):
        blade = _blade()
        blade.post_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(_base_params(block_public_access=False), blade)

        blade.patch_object_store_accounts.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()
        assert _fail_msg(module) == (
            "Object Store Account acme creation failed. Error: Operation not "
            "permitted."
        )

    @pytest.mark.parametrize("name", NAMES)
    def test_existing_account_refused_setting_removes_nothing(self, name):
        """Only an account this task has created is removed again"""
        blade = _blade(account=_stored_account(name))
        blade.patch_object_store_accounts.return_value = _response(
            400, message=NOT_PERMITTED
        )
        module, models = _main(
            _base_params(name=name, block_public_access=False), blade
        )

        blade.patch_object_store_accounts.assert_called_once()
        blade.delete_object_store_accounts.assert_not_called()
        assert _fail_msg(module) == (
            "Failed to update account {0}. Error: Operation not "
            "permitted.".format(name)
        )

    # ---------------- existing account ----------------

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "new_policies,access",
        [(True, True), (False, False), (True, False), (False, True)],
    )
    def test_existing_account_without_the_options_is_left_alone(
        self, new_policies, access, name, check_mode
    ):
        blade = _blade(account=_stored_account(name, new_policies, access))
        module, models = _main(_base_params(name=name), blade, check_mode=check_mode)

        blade.patch_object_store_accounts.assert_not_called()
        models["public"].assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "given,sent",
        [
            (
                {"block_public_access": False},
                {"block_new_public_policies": True, "block_public_access": False},
            ),
            (
                {"block_new_public_policies": False},
                {"block_new_public_policies": False, "block_public_access": True},
            ),
            (
                {"block_new_public_policies": False, "block_public_access": False},
                {"block_new_public_policies": False, "block_public_access": False},
            ),
        ],
    )
    def test_existing_account_given_option_is_applied_and_the_other_kept(
        self, given, sent, name
    ):
        blade = _blade(account=_stored_account(name))
        module, models = _main(_base_params(name=name, **given), blade)

        models["public"].assert_called_once_with(**sent)
        blade.patch_object_store_accounts.assert_called_once_with(
            object_store_account=models["patch"].return_value, names=[name]
        )
        assert (
            models["patch"].call_args[1]["public_access_config"]
            is models["public"].return_value
        )
        # the quota settings of the account are sent as they are
        assert models["patch"].call_args[1]["quota_limit"] == ""
        assert models["patch"].call_args[1]["hard_limit_enabled"] is False
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "given",
        [{"block_public_access": False}, {"block_new_public_policies": False}],
    )
    def test_existing_account_given_option_check_mode_sends_nothing(self, given, name):
        blade = _blade(account=_stored_account(name))
        module, models = _main(_base_params(name=name, **given), blade, check_mode=True)

        blade.patch_object_store_accounts.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize(
        "stored,given",
        [
            ((True, True), {"block_public_access": True}),
            ((True, True), {"block_new_public_policies": True}),
            ((False, True), {"block_new_public_policies": False}),
            ((True, False), {"block_public_access": False}),
            (
                (False, False),
                {"block_new_public_policies": False, "block_public_access": False},
            ),
        ],
    )
    def test_existing_account_option_already_set_is_unchanged(
        self, stored, given, name, check_mode
    ):
        blade = _blade(account=_stored_account(name, *stored))
        module, models = _main(
            _base_params(name=name, **given), blade, check_mode=check_mode
        )

        blade.patch_object_store_accounts.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


class TestPurefbS3accNewAccountHardLimit:
    """A hard limit on a new account needs its quota in the same task"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize("quota", [None, ""])
    def test_create_hard_limit_without_quota_fails_before_anything_is_written(
        self, quota, name, check_mode
    ):
        blade = _blade()
        module, models = _main(
            _base_params(name=name, quota=quota, hard_limit=True),
            blade,
            check_mode=check_mode,
        )

        msg = _fail_msg(module)
        assert (
            "Object Store Account {0} cannot have hard_limit set to true".format(name)
            in msg
        )
        assert "Set quota as well, or set hard_limit to false." in msg
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()
        # refused before check mode reads what the create depends on
        blade.get_realms.assert_not_called()
        blade.get_servers.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize("default_quota", [None, ""])
    def test_create_default_hard_limit_without_default_quota_fails_before_anything_is_written(
        self, default_quota, name, check_mode
    ):
        blade = _blade()
        module, models = _main(
            _base_params(
                name=name, default_quota=default_quota, default_hard_limit=True
            ),
            blade,
            check_mode=check_mode,
        )

        msg = _fail_msg(module)
        assert (
            "Object Store Account {0} cannot have default_hard_limit set to "
            "true".format(name) in msg
        )
        assert "or set default_hard_limit to false." in msg
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        blade.get_realms.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_hard_limit_without_quota_fails_with_other_settings_given(
        self, check_mode
    ):
        blade = _blade()
        module, models = _main(
            _realm_params(
                hard_limit=True,
                block_public_access=False,
                account_exports=[{"server": "fb-01"}],
            ),
            blade,
            check_mode=check_mode,
        )

        assert "hard_limit" in _fail_msg(module)
        blade.post_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize(
        "limits,option",
        [
            ({"quota": "1G", "default_hard_limit": True}, "default_hard_limit"),
            ({"default_quota": "1G", "hard_limit": True}, "hard_limit"),
        ],
    )
    def test_create_hard_limit_needs_its_own_quota(self, limits, option, check_mode):
        blade = _blade()
        module, models = _main(_realm_params(**limits), blade, check_mode=check_mode)

        assert "cannot have {0} set to true".format(option) in _fail_msg(module)
        blade.post_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("name", NAMES)
    def test_create_hard_limits_with_their_quotas(self, name):
        blade = _blade()
        module, models = _main(
            _base_params(
                name=name,
                quota="2G",
                hard_limit=True,
                default_quota="1G",
                default_hard_limit=True,
            ),
            blade,
        )

        blade.post_object_store_accounts.assert_called_once_with(names=[name])
        models["defaults"].assert_called_once_with(
            hard_limit_enabled=True, quota_limit="1073741824"
        )
        assert models["patch"].call_args_list[0] == call(
            hard_limit_enabled=True,
            quota_limit="2147483648",
            bucket_defaults=models["defaults"].return_value,
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", NAMES)
    def test_create_hard_limits_false_without_quota(self, name, check_mode):
        blade = _blade()
        module, models = _main(
            _base_params(name=name, hard_limit=False, default_hard_limit=False),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        assert blade.post_object_store_accounts.call_count == (0 if check_mode else 1)
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("name", NAMES)
    def test_existing_account_with_a_quota_takes_a_hard_limit_alone(self, name):
        blade = _blade(account=_stored_account(name, quota=1073741824))
        module, models = _main(_base_params(name=name, hard_limit=True), blade)

        blade.patch_object_store_accounts.assert_called_once()
        assert models["patch"].call_args[1]["hard_limit_enabled"] is True
        assert models["patch"].call_args[1]["quota_limit"] == "1073741824"
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_absent_missing_account_does_not_judge_the_hard_limit(self, check_mode):
        blade = _blade()
        module, models = _main(
            _realm_params(state="absent", hard_limit=True),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


# What the array says to a request whose context names no array of the fleet.
NOT_IN_FLEET = "Cannot find array in fleet"
# The reasons the name check of the collection gives in its warning.
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"


def _named_account(name):
    account = _account()
    account.name = name
    return account


def _array(*names):
    """A blade that reads the name of an account as the array does.

    A comma separates the names of a list and an empty entry is dropped, *
    is a pattern, letter case and blanks around a name are ignored, and the
    stored spelling is returned. A list with a missing name is refused as a
    whole. A delete takes one stored name, letter case aside.
    """
    blade = _blade()
    accounts = dict((name, _named_account(name)) for name in names)

    def read(**kwargs):
        wanted = [
            part.strip().lower()
            for name in kwargs["names"]
            for part in name.split(",")
            if part.strip()
        ]
        if not wanted:
            return _response(400, message="Missing or invalid parameter.")
        found = []
        for want in wanted:
            matches = [
                account
                for name, account in accounts.items()
                if fnmatch.fnmatchcase(name.lower(), want)
            ]
            if not matches:
                if "*" in want:
                    return _response(400, message="Object store account was not found.")
                return _response(400, message=MISSING_ACCOUNT)
            found.extend(account for account in matches if account not in found)
        return _response(200, found)

    def delete(**kwargs):
        wanted = kwargs["names"][0].strip().lower()
        for name in list(accounts):
            if name.lower() == wanted:
                del accounts[name]
                return _response(200)
        return _response(400, message=MISSING_ACCOUNT)

    blade.get_object_store_accounts.side_effect = read
    blade.delete_object_store_accounts.side_effect = delete
    blade.accounts = accounts
    return blade


def _removal(blade, check_mode=False, api="2.30", **overrides):
    """Run a task with state=absent; return the module and get_system."""
    params = _base_params(state="absent")
    params.update(overrides)
    module = _module(params, check_mode=check_mode)
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as get_system, patch(
        MOD + ".get_rest_api_version", Mock(return_value=api)
    ), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ):
        _run()
    return module, get_system


def _only_warning(module):
    module.warn.assert_called_once()
    return module.warn.call_args[0][0]


class TestPurefbS3accAbsent:
    """state=absent reports no change for what is not there or cannot be"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    def test_name_parts(self):
        assert s3acc._name_parts("acme") == {"name": "acme"}
        assert s3acc._name_parts("realm1::acme") == {
            "realm in name": "realm1",
            "name": "acme",
        }
        assert s3acc._name_parts("realm1::") == {"realm in name": "realm1", "name": ""}
        assert s3acc._name_parts("::acme") == {"realm in name": "", "name": "acme"}

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name",
        [
            "acme,other",
            "acme,",
            ",acme",
            "acme*",
            "acm*",
            "*",
            "",
            "  ",
            "acme\nother",
            "realm1::acme,realm1::acme",
            "realm1::acm*",
            "realm*::acme",
            "realm1::",
            "::acme",
            "realm1::  ",
        ],
    )
    def test_name_of_no_account_ends_the_removal_unchanged(self, check_mode, name):
        blade = _array("acme", "other", "realm1::acme")
        module, get_system = _removal(blade, check_mode=check_mode, name=name)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _only_warning(module).endswith("Nothing was removed.")
        get_system.assert_not_called()
        assert blade.mock_calls == []
        assert sorted(blade.accounts) == ["acme", "other", "realm1::acme"]

    @pytest.mark.parametrize(
        "name,label,shown,reason",
        [
            ("acme*", "name", "'acme*'", LIST_OR_PATTERN),
            ("acme,", "name", "'acme,'", LIST_OR_PATTERN),
            ("", "name", "''", EMPTY),
            ("  ", "name", "'  '", EMPTY),
            ("a\nb", "name", "'a\\nb'", CONTROL_CHARACTER),
            ("realm1::acm*", "name", "'acm*'", LIST_OR_PATTERN),
            ("realm1::", "name", "''", EMPTY),
            ("::acme", "realm in name", "''", EMPTY),
            ("realm*::acme", "realm in name", "'realm*'", LIST_OR_PATTERN),
        ],
    )
    def test_warning_names_the_part_that_is_no_name(self, name, label, shown, reason):
        module, get_system = _removal(_array("acme"), name=name)

        assert _only_warning(module) == (
            "{0} {1} is not the name of one object: {2}. Nothing was "
            "removed.".format(label, shown, reason)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["acme*", "acm*", "acme,", ",acme"])
    def test_pattern_or_list_with_one_match_removes_nothing(self, check_mode, name):
        """The array answers such a read with the one account that fits"""
        blade = _array("acme")
        module, get_system = _removal(blade, check_mode=check_mode, name=name)

        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_object_store_accounts.assert_not_called()
        assert sorted(blade.accounts) == ["acme"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["acme,other*", "", "acme*"])
    def test_only_a_removing_task_is_settled_by_its_name(self, check_mode, name):
        blade = _array("acme")
        module, get_system = _removal(
            blade, check_mode=check_mode, name=name, state="present"
        )

        module.warn.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()
        assert "name" in _fail_msg(module)
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["none", "realm1::none", "norealm::acme"])
    def test_missing_account_is_unchanged_without_a_warning(self, check_mode, name):
        blade = _array("acme", "realm1::acme")
        module, get_system = _removal(blade, check_mode=check_mode, name=name)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        blade.get_object_store_users.assert_not_called()
        blade.delete_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("name", [" acme ", "acme\n"])
    def test_padded_name_removes_the_account(self, name):
        blade = _array("acme", "other")
        module, get_system = _removal(blade, name=name)

        module.warn.assert_not_called()
        blade.delete_object_store_accounts.assert_called_once_with(names=["acme"])
        module.exit_json.assert_called_once_with(changed=True)
        assert sorted(blade.accounts) == ["other"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_account_is_removed_under_the_name_the_array_returned(self, check_mode):
        """The users and buckets of an account carry its stored name, and
        the filters that find them take their text as it is"""
        blade = _array("Realm1::acme")
        module, get_system = _removal(blade, check_mode=check_mode, name="realm1::acme")

        blade.get_object_store_users.assert_called_once_with(
            filter="name='Realm1::acme/*'"
        )
        blade.get_buckets.assert_called_once_with(filter="account.name='Realm1::acme'")
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            blade.delete_object_store_accounts.assert_not_called()
        else:
            blade.delete_object_store_accounts.assert_called_once_with(
                names=["Realm1::acme"]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_users_under_the_stored_name_keep_the_account(self, check_mode):
        blade = _array("Realm1::acme")
        user = Mock()
        user.name = "Realm1::acme/joe"
        blade.get_object_store_users.side_effect = _members_of(
            "Realm1::acme", "name='{0}/*'", [user]
        )
        module, get_system = _removal(blade, check_mode=check_mode, name="realm1::acme")

        assert "Remove all Users" in _fail_msg(module)
        blade.delete_object_store_accounts.assert_not_called()

    # ---------------- options a removal does not use ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "exports",
        [
            [{"server": ""}],
            [{"server": "  "}],
            [{"server": "fb-01,fb-02"}],
            [{"server": "fb-01"}, {"server": "FB-01"}],
        ],
    )
    def test_absent_does_not_judge_account_exports(self, exports, check_mode):
        for blade, changed in ((_array(), False), (_array("acme"), True)):
            module, get_system = _removal(
                blade, check_mode=check_mode, account_exports=exports
            )

            module.fail_json.assert_not_called()
            module.warn.assert_not_called()
            module.exit_json.assert_called_once_with(changed=changed)
            blade.get_servers.assert_not_called()
            blade.get_object_store_account_exports.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_with_account_exports_before_rest_2_20(self, check_mode):
        for blade, changed in ((_array(), False), (_array("acme"), True)):
            module, get_system = _removal(
                blade,
                check_mode=check_mode,
                api="2.19",
                account_exports=[{"server": "fb-01"}],
            )

            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=changed)

    def test_present_still_judges_account_exports(self):
        module, get_system = _removal(
            _array(), state="present", account_exports=[{"server": ""}]
        )
        assert "account_exports server must not be empty" in _fail_msg(module)

        module, get_system = _removal(
            _array(), state="present", api="2.19", account_exports=[{"server": "fb-01"}]
        )
        assert "account_exports requires FlashBlade REST version" in _fail_msg(module)

    # ---------------- context ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet_fails_as_that(self, state, check_mode):
        blade = _blade()
        blade.get_object_store_accounts.return_value = _response(
            400, message=NOT_IN_FLEET
        )
        module, get_system = _removal(
            blade, check_mode=check_mode, state=state, context="array9"
        )

        assert _fail_msg(module) == (
            "Array array9 named in context is not in the fleet. Error: "
            "Cannot find array in fleet"
        )
        blade.get_object_store_accounts.assert_called_once_with(
            names=["acme"], context_names=["array9"]
        )
        blade.delete_object_store_accounts.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()

    def test_another_refusal_with_a_context_keeps_its_message(self):
        blade = _blade()
        blade.get_object_store_accounts.return_value = _response(
            403, message=NOT_PERMITTED
        )
        module, get_system = _removal(blade, context="array2")

        assert _fail_msg(module) == (
            "Failed to get Object Store Account acme. Error: " + NOT_PERMITTED
        )

    def test_fleet_message_without_a_context_keeps_the_read_message(self):
        """Below REST 2.17 no context is sent, so none can be outside the fleet"""
        blade = _blade()
        blade.get_object_store_accounts.return_value = _response(
            400, message=NOT_IN_FLEET
        )
        module, get_system = _removal(blade, api="2.16", context="array1")

        blade.get_object_store_accounts.assert_called_once_with(names=["acme"])
        assert _fail_msg(module) == (
            "Failed to get Object Store Account acme. Error: " + NOT_IN_FLEET
        )

    def test_name_of_no_account_is_settled_before_the_context(self):
        blade = _blade()
        blade.get_object_store_accounts.return_value = _response(
            400, message=NOT_IN_FLEET
        )
        module, get_system = _removal(blade, name="acme*", context="array9")

        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removal_with_a_context_sends_it_with_every_request(self, check_mode):
        blade = _array("acme")
        module, get_system = _removal(blade, check_mode=check_mode, context="array2")

        requests = [
            request
            for request in blade.mock_calls
            if request[0] not in ("get_fleets", "get_arrays")
        ]
        assert requests
        for request in requests:
            assert request[2]["context_names"] == ["array2"]
        module.exit_json.assert_called_once_with(changed=True)

    def test_removal_without_a_context_sends_none(self):
        blade = _array("acme")
        module, get_system = _removal(blade)

        for request in blade.mock_calls:
            assert "context_names" not in request[2]
        blade.delete_object_store_accounts.assert_called_once_with(names=["acme"])


PATTERN_NAME = (
    "name {0} names more than one object: the array reads * as a pattern. "
    "Give one name."
)


def _present(blade, check_mode=False, api="2.30", **overrides):
    """Run a task with state=present; return the module and get_system."""
    return _removal(blade, check_mode=check_mode, api=api, state="present", **overrides)


class TestPurefbS3accPresentOneAccount:
    """state=present names one account: a pattern is refused before the
    array is contacted"""

    def test_module_runs_with_the_name_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert sys.modules[MOD].one_object_name is real_common.one_object_name

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name,shown",
        [
            ("acme*", "acme*"),
            ("acm*", "acm*"),
            ("*", "*"),
            (" acme* ", "acme*"),
            ("realm1::acm*", "realm1::acm*"),
            ("realm*::acme", "realm*::acme"),
        ],
    )
    def test_pattern_fails_before_the_array_is_contacted(self, name, shown, check_mode):
        blade = _array("acme", "other", "realm1::acme")
        module, get_system = _present(
            blade, check_mode=check_mode, name=name, quota="1G"
        )

        assert _fail_msg(module) == PATTERN_NAME.format(shown)
        module.warn.assert_not_called()
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["acme*", "acm*", "*"])
    def test_pattern_with_one_match_does_not_stand_for_that_account(
        self, name, check_mode
    ):
        """The array answers a read of such a name with the account that
        fits; its settings are not compared and nothing is changed"""
        blade = _array("acme")
        module, get_system = _present(
            blade, check_mode=check_mode, name=name, quota="1G", hard_limit=True
        )

        assert _fail_msg(module) == PATTERN_NAME.format(name)
        blade.get_object_store_accounts.assert_not_called()
        blade.patch_object_store_accounts.assert_not_called()
        blade.post_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["acme*", "*"])
    def test_pattern_whose_match_has_the_settings_is_not_reported_unchanged(
        self, name, check_mode
    ):
        blade = _array("acme")
        module, get_system = _present(blade, check_mode=check_mode, name=name)

        assert _fail_msg(module) == PATTERN_NAME.format(name)
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_control_character_fails_before_the_array_is_contacted(self, check_mode):
        blade = _array("acme")
        module, get_system = _present(blade, check_mode=check_mode, name="ac\tme")

        assert _fail_msg(module) == (
            "name 'ac\\tme' is not the name of one object: it holds a control "
            "character. Give one name."
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_a_list_is_still_refused_as_a_list(self):
        module, get_system = _present(_array("acme"), name="acme,acm*")

        assert _fail_msg(module) == (
            "name acme,acm* names more than one object: the array reads a comma "
            "as a separator of names. Give one name."
        )
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["acme", " acme ", "acme\n", "ACME"])
    def test_one_name_is_read_and_changed_as_before(self, name, check_mode):
        blade = _array("acme")
        module, get_system = _present(
            blade, check_mode=check_mode, name=name, quota="1G"
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_object_store_accounts.assert_called_once_with(names=["acme"])
        if check_mode:
            blade.patch_object_store_accounts.assert_not_called()
        else:
            blade.patch_object_store_accounts.assert_called_once()
            request = blade.patch_object_store_accounts.call_args[1]
            assert request["names"] == ["acme"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_new_account_is_created_under_its_one_name(self, check_mode):
        blade = _array("other")
        module, get_system = _present(blade, check_mode=check_mode, name="acme")

        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            blade.post_object_store_accounts.assert_not_called()
        else:
            blade.post_object_store_accounts.assert_called_once_with(names=["acme"])

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_server_with_a_star_is_left_to_the_array(self, check_mode):
        """Unchanged: the array does not read the name of a server as a
        pattern and answers that it has no such server"""
        blade = _array()
        blade.get_servers.return_value = _response(
            400, message="Server does not exist."
        )
        blade.post_object_store_accounts.return_value = _response(
            400, message="Server does not exist."
        )
        module, get_system = _present(
            blade, check_mode=check_mode, account_exports=[{"server": "fb-0*"}]
        )

        assert "Server does not exist." in _fail_msg(module)
        if check_mode:
            blade.get_servers.assert_called_once_with(names=["fb-0*"])
            blade.post_object_store_accounts.assert_not_called()
        else:
            blade.post_object_store_accounts.assert_called_once()

    def test_existing_account_server_with_a_star_only_warns(self):
        """Unchanged: account_exports of an existing account is compared"""
        blade = _array("acme")
        blade.get_object_store_account_exports.return_value = _response(
            200, [_export("fb-01")]
        )
        module, get_system = _present(blade, account_exports=[{"server": "fb-0*"}])

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert "account_exports only applies when an account is created" in (
            _only_warning(module)
        )


NO_FLEET = (
    "Array {0} named in context is not in the fleet. Error: Purity//FB on "
    "array array1 (REST API version {1}) has no fleets, which start with "
    "REST API version 2.17."
)
# a task, the accounts the array holds and whether the task changes something
CONTEXT_TASKS = [
    (dict(state="present", quota="1G"), (), True),
    (dict(state="present", quota="1G"), ("acme",), True),
    (dict(state="present"), ("acme",), False),
    (dict(state="absent"), ("acme",), True),
    (dict(state="absent"), (), False),
]
ACCOUNT_WRITES = (
    "post_object_store_accounts",
    "patch_object_store_accounts",
    "delete_object_store_accounts",
)


def _account_writes(blade):
    return [request[0] for request in blade.mock_calls if request[0] in ACCOUNT_WRITES]


class TestPurefbS3accContextWithoutFleets:
    """Below REST 2.17 an array has no fleets and no request carries a context.

    Every request of the task is carried out on the array that receives it.
    A context that names that array asks for just that. A context that names
    another array fails the task, whatever its state and in check mode,
    before the account is read and before anything is written.
    """

    def test_module_runs_with_the_check_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].fail_if_context_without_fleet
            is real_common.fail_if_context_without_fleet
        )

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("api", ["2.15", "2.16"])
    @pytest.mark.parametrize("context", ["array2", "array1,array2", "fleet1"])
    @pytest.mark.parametrize("task,held,changed", CONTEXT_TASKS)
    def test_context_that_names_another_array_fails_before_any_request(
        self, task, held, changed, context, api, check_mode
    ):
        blade = _array(*held)
        module, get_system = _removal(
            blade, check_mode=check_mode, api=api, context=context, **task
        )

        assert _fail_msg(module) == NO_FLEET.format(context, api)
        # the account was not read: only the name of the array
        assert blade.mock_calls == [call.get_arrays()]
        assert sorted(blade.accounts) == sorted(held)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("context", ["array1", "ARRAY1", " array1 "])
    @pytest.mark.parametrize("task,held,changed", CONTEXT_TASKS)
    def test_context_that_names_the_array_itself_is_carried_out_on_it(
        self, task, held, changed, context, check_mode
    ):
        """What the same task sends without a context, after one read of
        the name of the array."""
        blade = _array(*held)
        module, get_system = _removal(
            blade, check_mode=check_mode, api="2.16", context=context, **task
        )
        twin = _array(*held)
        plain, get_system = _removal(twin, check_mode=check_mode, api="2.16", **task)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=changed)
        assert module.exit_json.call_args == plain.exit_json.call_args
        assert blade.mock_calls == [call.get_arrays()] + twin.mock_calls
        assert twin.get_arrays.call_count == 0
        assert _account_writes(blade) == _account_writes(twin)
        assert bool(_account_writes(blade)) is (changed and not check_mode)
        for request in blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api", ["2.15", "2.16", "2.17", "2.30"])
    @pytest.mark.parametrize("task,held,changed", CONTEXT_TASKS)
    def test_task_without_a_context_does_not_read_the_name_of_the_array(
        self, task, held, changed, api
    ):
        blade = _array(*held)
        module, get_system = _removal(blade, api=api, **task)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=changed)
        assert blade.get_arrays.call_count == 0
        for request in blade.mock_calls:
            assert "context_names" not in request[2]

    @pytest.mark.parametrize("api", ["2.17", "2.24", "2.30"])
    @pytest.mark.parametrize("task,held,changed", CONTEXT_TASKS)
    def test_array_with_fleets_is_left_to_answer_for_the_context(
        self, task, held, changed, api
    ):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        blade = _array(*held)
        module, get_system = _removal(blade, api=api, context="array2", **task)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=changed)
        assert blade.get_arrays.call_count == 0
        assert blade.mock_calls
        for request in blade.mock_calls:
            assert request[2]["context_names"] == ["array2"]

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize(
        "answer,reason",
        [
            (_response(403, message=NOT_PERMITTED), NOT_PERMITTED),
            (_response(200, []), "The array returned no name."),
        ],
    )
    def test_name_of_the_array_that_cannot_be_read_fails_the_task(
        self, answer, reason, state, check_mode
    ):
        blade = _array("acme")
        blade.get_arrays.return_value = answer
        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            api="2.16",
            state=state,
            quota="1G",
            context="array2",
        )

        assert _fail_msg(module) == (
            "Failed to read the name of the array, which context array2 is "
            "compared with. Error: " + reason
        )
        assert _account_writes(blade) == []
        blade.get_object_store_accounts.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_name_that_is_no_account_is_settled_before_the_context(self, state):
        """What the name of the task alone decides comes before the array
        is contacted."""
        blade = _array("acme")
        module, get_system = _removal(
            blade, api="2.16", state=state, name="acme*", context="array2"
        )

        get_system.assert_not_called()
        assert blade.mock_calls == []
        if state == "absent":
            module.exit_json.assert_called_once_with(changed=False)
        else:
            assert _fail_msg(module) == PATTERN_NAME.format("acme*")
