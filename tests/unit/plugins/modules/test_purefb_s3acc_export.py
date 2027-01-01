# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_s3acc_export module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re
import sys
import importlib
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

from plugins.modules.purefb_s3acc_export import (
    main,
    _get_export,
)
import plugins.modules.purefb_s3acc_export as s3acc_export_module
from plugins.module_utils.version import LooseVersion as RealLooseVersion


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(
        "plugins.modules.purefb_s3acc_export.context_not_in_fleet",
        common.context_not_in_fleet,
    ):
        yield


class TestPurefbS3accExport:
    """Test cases for purefb_s3acc_export module"""

    # ---------------- _get_export tests ----------------

    def test_get_export_returns_first_item(self):
        """Test _get_export returns the first export when present"""
        mock_module = Mock()
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "context": "",
        }

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = mock_response

        out = _get_export(mock_module, mock_blade)

        assert out is not None
        mock_blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'"
        )

    def test_get_export_passes_context_when_set(self):
        """Test _get_export forwards context_names when context is set"""
        mock_module = Mock()
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "context": "fleet1",
        }

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = mock_response

        _get_export(mock_module, mock_blade)

        mock_blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'",
            context_names=["fleet1"],
        )

    @patch(
        "plugins.modules.purefb_s3acc_export.get_error_message",
        return_value="Unknown attribute.",
    )
    def test_get_export_fails_on_api_error(self, mock_get_error_message):
        """A failed lookup is reported, not treated as 'no export'"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "context": "",
        }

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.items = []
        mock_blade.get_object_store_account_exports.return_value = mock_response

        try:
            _get_export(mock_module, mock_blade)
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Failed to get account export for account acme on server fb-01" in msg
        assert "Unknown attribute." in msg

    def test_get_export_returns_none_when_no_items(self):
        """Test _get_export returns None when no export matches the filter"""
        mock_module = Mock()
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "context": "",
        }

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.items = []
        mock_blade.get_object_store_account_exports.return_value = mock_response

        out = _get_export(mock_module, mock_blade)

        assert out is None

    # ---------------- main() create flows ----------------

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.Reference")
    @patch("plugins.modules.purefb_s3acc_export.ObjectStoreAccountExportPost")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_creates_export(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_post_cls,
        mock_reference_cls,
        mock_loose_version,
    ):
        """Test creating a new account export"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": "acme-export",
            "enabled": True,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        # Export does not exist
        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        # Mock successful create
        post_response = Mock()
        post_response.status_code = 200
        mock_blade.post_object_store_account_exports.return_value = post_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.post_object_store_account_exports.assert_called_once()
        call_kwargs = mock_blade.post_object_store_account_exports.call_args[1]
        assert call_kwargs["member_names"] == ["acme"]
        assert call_kwargs["policy_names"] == ["acme-export"]

        mock_module.exit_json.assert_called_once()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.Reference")
    @patch("plugins.modules.purefb_s3acc_export.ObjectStoreAccountExportPost")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_create_check_mode_skips_post(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_post_cls,
        mock_reference_cls,
        mock_loose_version,
    ):
        """Test create reports changed but skips POST in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": "acme-export",
            "enabled": True,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = True
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        # Check mode looks up the account, the server and the policy
        found = Mock()
        found.status_code = 200
        mock_blade.get_object_store_accounts.return_value = found
        mock_blade.get_servers.return_value = found
        mock_blade.get_s3_export_policies.return_value = found

        try:
            main()
        except SystemExit:
            pass

        mock_blade.post_object_store_account_exports.assert_not_called()
        mock_module.warn.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_create_without_policy_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test create fails when policy is not supplied"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "policy is required" in mock_module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.Reference")
    @patch("plugins.modules.purefb_s3acc_export.ObjectStoreAccountExportPost")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_create_failure_calls_fail_json(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_post_cls,
        mock_reference_cls,
        mock_loose_version,
    ):
        """Test SDK error on create is surfaced via fail_json"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": "acme-export",
            "enabled": True,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        post_response = Mock()
        post_response.status_code = 400
        post_err = Mock()
        post_err.message = "nope"
        post_response.errors = [post_err]
        mock_blade.post_object_store_account_exports.return_value = post_response

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "Failed to create account export"
            in mock_module.fail_json.call_args[1]["msg"]
        )

    # ---------------- main() update flows ----------------

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.Reference")
    @patch("plugins.modules.purefb_s3acc_export.ObjectStoreAccountExportPatch")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_updates_enabled_flag(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_patch_cls,
        mock_reference_cls,
        mock_loose_version,
    ):
        """Test updating the enabled flag on an existing export"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": False,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"
        existing_export.enabled = True
        existing_export.policy = Mock()
        existing_export.policy.name = "acme-export"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        patch_response = Mock()
        patch_response.status_code = 200
        mock_blade.patch_object_store_account_exports.return_value = patch_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.patch_object_store_account_exports.assert_called_once()
        call_kwargs = mock_blade.patch_object_store_account_exports.call_args[1]
        assert call_kwargs["names"] == ["acme/fb-01"]
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.Reference")
    @patch("plugins.modules.purefb_s3acc_export.ObjectStoreAccountExportPatch")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_updates_policy(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_patch_cls,
        mock_reference_cls,
        mock_loose_version,
    ):
        """Test re-pointing an export at a different policy"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": "acme-export-v2",
            "enabled": None,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"
        existing_export.enabled = True
        existing_export.policy = Mock()
        existing_export.policy.name = "acme-export"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        patch_response = Mock()
        patch_response.status_code = 200
        mock_blade.patch_object_store_account_exports.return_value = patch_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.patch_object_store_account_exports.assert_called_once()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_update_idempotent_when_matches(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test update is a no-op when desired state already matches"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": "acme-export",
            "enabled": True,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"
        existing_export.enabled = True
        existing_export.policy = Mock()
        existing_export.policy.name = "acme-export"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.patch_object_store_account_exports.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.Reference")
    @patch("plugins.modules.purefb_s3acc_export.ObjectStoreAccountExportPatch")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_update_failure_calls_fail_json(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_patch_cls,
        mock_reference_cls,
        mock_loose_version,
    ):
        """Test SDK error on update is surfaced via fail_json"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": False,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"
        existing_export.enabled = True
        existing_export.policy = Mock()
        existing_export.policy.name = "acme-export"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        patch_response = Mock()
        patch_response.status_code = 400
        patch_err = Mock()
        patch_err.message = "nope"
        patch_response.errors = [patch_err]
        mock_blade.patch_object_store_account_exports.return_value = patch_response

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "Failed to update account export"
            in mock_module.fail_json.call_args[1]["msg"]
        )

    # ---------------- main() delete flows ----------------

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_deletes_export(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test deleting an existing export"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        delete_response = Mock()
        delete_response.status_code = 200
        mock_blade.delete_object_store_account_exports.return_value = delete_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.delete_object_store_account_exports.assert_called_once()
        call_kwargs = mock_blade.delete_object_store_account_exports.call_args[1]
        assert call_kwargs["names"] == ["acme/fb-01"]
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_delete_idempotent_when_absent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test delete is a no-op when the export does not exist"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.delete_object_store_account_exports.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_delete_check_mode_skips_delete(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test delete reports changed but skips DELETE in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = True
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.delete_object_store_account_exports.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_delete_failure_calls_fail_json(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test SDK error on delete is surfaced via fail_json"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "acme/fb-01"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        delete_response = Mock()
        delete_response.status_code = 400
        delete_err = Mock()
        delete_err.message = "nope"
        delete_response.errors = [delete_err]
        mock_blade.delete_object_store_account_exports.return_value = delete_response

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "Failed to delete account export"
            in mock_module.fail_json.call_args[1]["msg"]
        )

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_delete_uses_array_name_and_context(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Delete sends the name the array reports (server::account) and the
        fleet context when the array is a fleet member"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.30"]
        mock_blade.get_fleets.return_value.status_code = 200
        mock_blade.get_fleets.return_value.items = [Mock()]
        local_array = Mock()
        local_array.name = "fb-a"
        mock_blade.get_arrays.return_value.status_code = 200
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "fb-01::acme"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        delete_response = Mock()
        delete_response.status_code = 200
        mock_blade.delete_object_store_account_exports.return_value = delete_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.delete_object_store_account_exports.assert_called_once_with(
            names=["fb-01::acme"], context_names=["fb-a"]
        )
        mock_module.fail_json.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch(
        "plugins.modules.purefb_s3acc_export.get_error_message",
        return_value="Unknown attribute.",
    )
    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_delete_fails_when_lookup_fails(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        mock_get_error_message,
    ):
        """state=absent must not report ok when the export lookup itself failed"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.30"]
        mock_blade.get_fleets.return_value.status_code = 200
        mock_blade.get_fleets.return_value.items = []
        mock_get_system.return_value = mock_blade

        get_response = Mock()
        get_response.status_code = 400
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        mock_blade.delete_object_store_account_exports.assert_not_called()
        mock_module.exit_json.assert_not_called()
        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Failed to get account export" in msg
        assert "Unknown attribute." in msg

    @patch(
        "plugins.modules.purefb_s3acc_export.get_error_message",
        return_value="Export does not exist.",
    )
    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_delete_failure_includes_array_error(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        mock_get_error_message,
    ):
        """The array's own error text is part of the delete failure message"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.30"]
        mock_blade.get_fleets.return_value.status_code = 200
        mock_blade.get_fleets.return_value.items = []
        mock_get_system.return_value = mock_blade

        existing_export = Mock()
        existing_export.member.name = "acme"
        existing_export.server.name = "fb-01"
        existing_export.name = "fb-01::acme"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing_export]
        mock_blade.get_object_store_account_exports.return_value = get_response

        delete_response = Mock()
        delete_response.status_code = 400
        mock_blade.delete_object_store_account_exports.return_value = delete_response

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Failed to delete account export for account acme on server fb-01" in msg
        assert "Export does not exist." in msg

    # ---------------- main() context defaulting ----------------

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_standalone_array_sends_no_context(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """An array that is not in a fleet must not get a default context; the
        array rejects context_names with 'Cannot find array in fleet'."""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        mock_blade.get_fleets.return_value.status_code = 200
        mock_blade.get_fleets.return_value.items = []
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        assert mock_module.params["context"] == ""
        mock_blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'"
        )

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_fleet_member_defaults_context_to_local_array(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.20"]
        mock_blade.get_fleets.return_value.status_code = 200
        mock_blade.get_fleets.return_value.items = [Mock()]
        local_array = Mock()
        local_array.name = "local-array"
        mock_blade.get_arrays.return_value.status_code = 200
        mock_blade.get_arrays.return_value.items = [local_array]
        mock_get_system.return_value = mock_blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_object_store_account_exports.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        assert mock_module.params["context"] == "local-array"
        mock_blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'",
            context_names=["local-array"],
        )

    # ---------------- main() version gating ----------------

    @patch("plugins.modules.purefb_s3acc_export.LooseVersion")
    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", True)
    def test_main_fails_when_api_version_too_old(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test failure when API version is too old"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "present",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.10", "2.15", "2.19"]
        mock_get_system.return_value = mock_blade

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "FlashBlade REST version not supported"
            in mock_module.fail_json.call_args[1]["msg"]
        )

    @patch("plugins.modules.purefb_s3acc_export.get_system")
    @patch("plugins.modules.purefb_s3acc_export.AnsibleModule")
    @patch(
        "plugins.modules.purefb_s3acc_export.PYPURECLIENT_IMPORT_ERROR",
        "Traceback (most recent call last):\n  ...\n"
        "ModuleNotFoundError: No module named 'pypureclient.flashblade'\n",
    )
    @patch("plugins.modules.purefb_s3acc_export.HAS_PYPURECLIENT", False)
    def test_main_fails_when_sdk_missing(self, mock_ansible_module, mock_get_system):
        """A missing or broken SDK fails before any array contact and the
        failure carries the import traceback"""
        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = {
            "account": "acme",
            "server": "fb-01",
            "policy": None,
            "enabled": None,
            "state": "absent",
            "context": "",
        }
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        try:
            main()
        except SystemExit:
            pass

        mock_get_system.assert_not_called()
        mock_module.fail_json.assert_called_once()
        kwargs = mock_module.fail_json.call_args[1]
        assert "py-pure-client sdk is required" in kwargs["msg"]
        assert "No module named 'pypureclient.flashblade'" in kwargs["exception"]

    def test_import_guard_records_the_import_error(self):
        """When pypureclient.flashblade cannot be imported the module records
        the traceback instead of discarding it, and recovers once it can"""
        saved = sys.modules["pypureclient.flashblade"]
        # None in sys.modules makes the import raise ImportError
        sys.modules["pypureclient.flashblade"] = None
        try:
            importlib.reload(s3acc_export_module)
            assert s3acc_export_module.HAS_PYPURECLIENT is False
            err = s3acc_export_module.PYPURECLIENT_IMPORT_ERROR
            assert err.startswith("Traceback")
            assert "pypureclient.flashblade" in err
        finally:
            sys.modules["pypureclient.flashblade"] = saved
            importlib.reload(s3acc_export_module)
        assert s3acc_export_module.HAS_PYPURECLIENT is True
        assert s3acc_export_module.PYPURECLIENT_IMPORT_ERROR is None


# ---------------- realm scopes, check mode lookups, letter case ----------------

MODULE = "plugins.modules.purefb_s3acc_export"
CREATE_FAILED = (
    "Failed to create account export for account {0} on server {1}. Error: {2}"
)
UPDATE_FAILED = (
    "Failed to update account export for account {0} on server {1}. Error: {2}"
)
NO_ACCOUNT = "Object store account does not exist."
NO_SERVER = "Server does not exist."
NO_POLICY = "S3 export policy does not exist."
BUILT_IN_POLICY = "_s3_export_allow_everything"


def _as_dict(**kwargs):
    """Stand in for an SDK model: keep the keyword arguments it was built with."""
    return kwargs


def _error_message(res):
    """What get_error_message returns: the message of the first array error."""
    return res.errors[0].message


def _named(name):
    """A reference as the array returns it."""
    item = Mock()
    item.name = name
    return item


def _found(items=None):
    """A 200 answer of the array."""
    res = Mock()
    res.status_code = 200
    res.items = items if items is not None else []
    return res


def _refused(message, status_code=400):
    """An error answer of the array."""
    res = Mock()
    res.status_code = status_code
    res.errors = [Mock(message=message)]
    return res


def _export(account, server, policy, enabled=True):
    """An account export as the array returns it, named server::account."""
    export = Mock()
    export.name = "{0}::{1}".format(server, account)
    export.enabled = enabled
    export.member = _named(account)
    export.server = _named(server)
    export.policy = _named(policy)
    realm = account.rpartition("::")[0]
    export.realms = [_named(realm)] if realm else []
    return export


def _module(check_mode=False, **params):
    """An AnsibleModule double with the options of the module."""
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.check_mode = check_mode
    module.params = {
        "account": "acme",
        "server": "fb-01",
        "policy": None,
        "enabled": None,
        "state": "present",
        "context": "",
    }
    module.params.update(params)
    return module


def _blade(export=None):
    """A standalone array that holds the given export, or none."""
    blade = Mock()
    blade.get_fleets.return_value = _found([])
    blade.get_object_store_account_exports.return_value = _found(
        [export] if export else []
    )
    blade.get_object_store_accounts.return_value = _found()
    blade.get_servers.return_value = _found()
    blade.get_s3_export_policies.return_value = _found()
    blade.post_object_store_account_exports.return_value = _found()
    blade.patch_object_store_account_exports.return_value = _found()
    blade.delete_object_store_account_exports.return_value = _found()
    return blade


def _run(module, blade):
    """Run main() for the given task against the given array.

    Returns the double of get_system, which tells whether the array was
    contacted at all.
    """
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
        get_system = stack.enter_context(
            patch(MODULE + ".get_system", return_value=blade)
        )
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        stack.enter_context(
            patch(MODULE + ".get_error_message", side_effect=_error_message)
        )
        for model in (
            "Reference",
            "ObjectStoreAccountExportPost",
            "ObjectStoreAccountExportPatch",
        ):
            stack.enter_context(patch(MODULE + "." + model, side_effect=_as_dict))
        loose_version = stack.enter_context(patch(MODULE + ".LooseVersion"))
        loose_version.return_value.__gt__ = Mock(return_value=False)
        try:
            main()
        except SystemExit:
            pass
        return get_system


def _lookups(blade):
    """The reads of the objects an export refers to."""
    return (
        blade.get_object_store_accounts,
        blade.get_servers,
        blade.get_s3_export_policies,
    )


class TestPurefbS3accExportRealm:
    """Exports of an account in a realm, and what check mode predicts"""

    # ---------------- helpers ----------------

    def test_realm_of(self):
        """The realm is the text before the last separator, empty without one"""
        realm_of = s3acc_export_module._realm_of
        assert realm_of("tenant1::acme") == "tenant1"
        assert realm_of("acme") == ""
        assert realm_of("_array_server") == ""
        assert realm_of(None) == ""

    def test_same_name(self):
        """Names are compared as the array matches them, without regard to case"""
        same_name = s3acc_export_module._same_name
        assert same_name("tenant1::acme-export", "TENANT1::Acme-Export")
        assert same_name("", None)
        assert not same_name("tenant1::acme-export", "acme-export")

    # ---------------- account and server in one scope ----------------

    def test_present_realm_account_on_array_server_is_refused(self):
        """An account in a realm is not exported on a server outside of it"""
        module = _module(
            account="tenant1::acme", server="fb-01", policy="tenant1::acme-export"
        )
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "tenant1::acme is in realm tenant1" in msg
        assert "server fb-01 is not in a realm" in msg
        assert "tenant1::<server>" in msg
        blade.get_object_store_account_exports.assert_not_called()
        blade.post_object_store_account_exports.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_mixed_scopes_is_refused_in_check_mode(self):
        """Check mode does not report a create the array always refuses"""
        module = _module(
            check_mode=True,
            account="tenant1::acme",
            server="fb-01",
            policy="tenant1::acme-export",
        )
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        assert "same realm" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()
        for lookup in _lookups(blade):
            lookup.assert_not_called()

    def test_present_array_account_on_realm_server_is_refused(self):
        """An account outside of any realm is not exported on a realm server"""
        module = _module(account="acme", server="tenant1::fb-01", policy="acme-export")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "account acme is not in a realm" in msg
        assert "server tenant1::fb-01 is in realm tenant1" in msg
        assert "tenant1::<account>" in msg
        blade.post_object_store_account_exports.assert_not_called()

    def test_present_account_and_server_of_two_realms_is_refused(self):
        """Two different realms are two different scopes"""
        module = _module(
            account="tenant1::acme",
            server="tenant2::fb-01",
            policy="tenant1::acme-export",
        )
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "is in realm tenant1" in msg
        assert "is in realm tenant2" in msg
        assert "<server>" not in msg
        blade.post_object_store_account_exports.assert_not_called()

    def test_realm_in_another_letter_case_is_the_same_realm(self):
        """The array matches the realm of a name without regard to case"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(account="TENANT1::acme", server="tenant1::fb-01")
        blade = _blade(export)

        _run(module, blade)

        module.fail_json.assert_not_called()
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='TENANT1::acme' and server.name='tenant1::fb-01'"
        )
        assert module.exit_json.call_args[1]["changed"] is False

    def test_absent_with_mixed_scopes_reports_no_change(self):
        """A task that removes an export that cannot exist reports no
        change, with a warning that says why, and reads nothing"""
        module = _module(account="tenant1::acme", server="fb-01", state="absent")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        assert "different scopes" in module.warn.call_args[0][0]
        blade.get_object_store_account_exports.assert_not_called()
        blade.delete_object_store_account_exports.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    # ---------------- one account, one server, one policy ----------------

    def test_present_list_of_accounts_is_refused(self):
        """The array reads a comma as the separator of a list of names and
        does not export more than one account at a time"""
        module = _module(account="acme,beta", policy="acme-export")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("account acme,beta is not valid")
        assert "one object store account" in msg
        blade.get_object_store_account_exports.assert_not_called()
        blade.post_object_store_account_exports.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_list_of_servers_is_refused_in_check_mode(self):
        """Check mode does not look up a list of names, which the array finds"""
        module = _module(check_mode=True, server="fb-01,fb-02", policy="acme-export")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("server fb-01,fb-02 is not valid")
        assert "one server" in msg
        for lookup in _lookups(blade):
            lookup.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_list_of_policies_is_refused(self):
        """An existing export is not re-pointed at a list of policies"""
        export = _export("acme", "fb-01", "acme-export")
        module = _module(policy="acme-export-v2,acme-export")
        blade = _blade(export)

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("policy acme-export-v2,acme-export is not valid")
        assert "one S3 export policy" in msg
        blade.patch_object_store_account_exports.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_empty_server_is_refused(self):
        """An export is never asked for without a server"""
        module = _module(server=" ", policy="acme-export")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once_with(msg="server cannot be empty.")
        blade.get_object_store_account_exports.assert_not_called()
        blade.post_object_store_account_exports.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_empty_account_is_refused_in_check_mode(self):
        """An export is never asked for without an account"""
        module = _module(check_mode=True, account="", policy="acme-export")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once_with(msg="account cannot be empty.")
        for lookup in _lookups(blade):
            lookup.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_blank_policy_is_refused(self):
        """A policy of blanks is not a policy"""
        export = _export("acme", "fb-01", "acme-export")
        module = _module(policy="  ")
        blade = _blade(export)

        _run(module, blade)

        module.fail_json.assert_called_once_with(msg="policy cannot be empty.")
        blade.patch_object_store_account_exports.assert_not_called()

    def test_present_without_policy_keeps_the_policy_of_the_export(self):
        """No policy, or an empty one, leaves the policy of the export alone"""
        export = _export("acme", "fb-01", "acme-export")
        for policy in (None, ""):
            module = _module(policy=policy, enabled=True)
            blade = _blade(export)

            _run(module, blade)

            module.fail_json.assert_not_called()
            blade.patch_object_store_account_exports.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is False

    def test_absent_takes_no_list_and_no_empty_name_to_the_lookup(self):
        """No account and no server has such a name: state=absent reports
        no change without a lookup"""
        module = _module(account="acme,beta", server="", state="absent")
        blade = _blade()

        get_system = _run(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        get_system.assert_not_called()
        blade.get_object_store_account_exports.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    # ---------------- exports in a realm ----------------

    def test_create_realm_export_sends_the_qualified_names(self):
        """A real run creates the export with the names of the task and
        leaves every answer to the array: nothing is looked up first"""
        module = _module(
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="tenant1::acme-export",
        )
        blade = _blade()

        _run(module, blade)

        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='tenant1::acme' and server.name='tenant1::fb-01'"
        )
        blade.post_object_store_account_exports.assert_called_once_with(
            member_names=["tenant1::acme"],
            policy_names=["tenant1::acme-export"],
            object_store_account_export={"server": {"name": "tenant1::fb-01"}},
        )
        for lookup in _lookups(blade):
            lookup.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_realm_export_with_the_built_in_policy(self):
        """The built-in policy is not in a realm and serves a realm export:
        the scope of the policy is left to the array"""
        module = _module(
            account="tenant1::acme", server="tenant1::fb-01", policy=BUILT_IN_POLICY
        )
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_not_called()
        kwargs = blade.post_object_store_account_exports.call_args[1]
        assert kwargs["policy_names"] == [BUILT_IN_POLICY]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_realm_export_uses_the_name_of_the_array(self):
        """The export is deleted by the name the array gave it"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(
            account="tenant1::acme", server="tenant1::fb-01", state="absent"
        )
        blade = _blade(export)

        _run(module, blade)

        blade.delete_object_store_account_exports.assert_called_once_with(
            names=["tenant1::fb-01::tenant1::acme"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- check mode, new export ----------------

    def test_check_mode_create_looks_up_account_server_and_policy(self):
        """Check mode reads what the new export refers to and sends nothing"""
        module = _module(
            check_mode=True,
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="tenant1::acme-export",
        )
        blade = _blade()

        _run(module, blade)

        blade.get_object_store_accounts.assert_called_once_with(names=["tenant1::acme"])
        blade.get_servers.assert_called_once_with(names=["tenant1::fb-01"])
        blade.get_s3_export_policies.assert_called_once_with(
            names=["tenant1::acme-export"]
        )
        blade.post_object_store_account_exports.assert_not_called()
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_create_lookups_carry_the_context(self):
        """The lookups are made on the fleet member the task names"""
        module = _module(check_mode=True, policy="acme-export", context="fb-2")
        blade = _blade()

        _run(module, blade)

        for lookup, name in zip(_lookups(blade), ("acme", "fb-01", "acme-export")):
            lookup.assert_called_once_with(names=[name], context_names=["fb-2"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_create_fails_for_a_missing_account(self):
        """Check mode fails as the real run does, with the same message"""
        module = _module(check_mode=True, policy="acme-export")
        blade = _blade()
        blade.get_object_store_accounts.return_value = _refused(NO_ACCOUNT)

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg=CREATE_FAILED.format("acme", "fb-01", NO_ACCOUNT)
        )
        blade.get_servers.assert_not_called()
        blade.post_object_store_account_exports.assert_not_called()
        module.exit_json.assert_not_called()

    def test_check_mode_create_fails_for_a_realm_that_does_not_exist(self):
        """The array does not find an account in a realm that does not exist"""
        module = _module(
            check_mode=True,
            account="nowhere::acme",
            server="nowhere::fb-01",
            policy="nowhere::acme-export",
        )
        blade = _blade()
        blade.get_object_store_accounts.return_value = _refused(NO_ACCOUNT)

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg=CREATE_FAILED.format("nowhere::acme", "nowhere::fb-01", NO_ACCOUNT)
        )
        module.exit_json.assert_not_called()

    def test_check_mode_create_fails_for_a_missing_server(self):
        """A server the array does not find fails the check mode run"""
        module = _module(check_mode=True, policy="acme-export")
        blade = _blade()
        blade.get_servers.return_value = _refused(NO_SERVER)

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg=CREATE_FAILED.format("acme", "fb-01", NO_SERVER)
        )
        blade.get_s3_export_policies.assert_not_called()
        module.exit_json.assert_not_called()

    def test_check_mode_create_fails_for_a_missing_policy(self):
        """A policy the array does not find fails the check mode run"""
        module = _module(
            check_mode=True,
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="acme-export",
        )
        blade = _blade()
        blade.get_s3_export_policies.return_value = _refused(NO_POLICY)

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg=CREATE_FAILED.format("tenant1::acme", "tenant1::fb-01", NO_POLICY)
        )
        module.exit_json.assert_not_called()

    def test_check_mode_create_warns_when_a_lookup_is_refused(self):
        """Only a definite answer fails the task: a refused read is reported
        as a warning and the prediction stands"""
        refusal = (
            "Operation not permitted. Authorization for 'read' on 'servers' "
            "is required."
        )
        module = _module(check_mode=True, policy="acme-export")
        blade = _blade()
        blade.get_servers.return_value = _refused(refusal, status_code=403)

        _run(module, blade)

        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        warning = module.warn.call_args[0][0]
        assert "server fb-01" in warning
        assert refusal in warning
        blade.get_s3_export_policies.assert_called_once_with(names=["acme-export"])
        assert module.exit_json.call_args[1]["changed"] is True

    # ---------------- existing export ----------------

    def test_update_policy_in_another_letter_case_is_unchanged(self):
        """The array returns the stored spelling of the policy: another
        letter case in the task is not a change"""
        export = _export("acme", "fb-01", "acme-export")
        module = _module(policy="ACME-Export", enabled=True)
        blade = _blade(export)

        _run(module, blade)

        blade.patch_object_store_account_exports.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_realm_policy_in_another_letter_case_is_unchanged(self):
        """The same holds for the realm of the policy"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="TENANT1::Acme-Export",
        )
        blade = _blade(export)

        _run(module, blade)

        blade.patch_object_store_account_exports.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_update_repoints_a_realm_export(self):
        """A real run re-points the export and looks nothing up first"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(
            account="tenant1::acme", server="tenant1::fb-01", policy=BUILT_IN_POLICY
        )
        blade = _blade(export)

        _run(module, blade)

        blade.patch_object_store_account_exports.assert_called_once_with(
            names=["tenant1::fb-01::tenant1::acme"],
            object_store_account_export={"policy": {"name": BUILT_IN_POLICY}},
        )
        blade.get_s3_export_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_repoint_looks_up_the_policy(self):
        """Check mode reads the policy an export is re-pointed at"""
        export = _export("tenant1::acme", "tenant1::fb-01", BUILT_IN_POLICY)
        module = _module(
            check_mode=True,
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="tenant1::acme-export",
        )
        blade = _blade(export)

        _run(module, blade)

        blade.get_s3_export_policies.assert_called_once_with(
            names=["tenant1::acme-export"]
        )
        blade.get_object_store_accounts.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.patch_object_store_account_exports.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_repoint_fails_for_a_missing_policy(self):
        """Check mode fails as the real run does, with the same message"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(
            check_mode=True,
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="acme-export-v2",
        )
        blade = _blade(export)
        blade.get_s3_export_policies.return_value = _refused(NO_POLICY)

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg=UPDATE_FAILED.format("tenant1::acme", "tenant1::fb-01", NO_POLICY)
        )
        blade.patch_object_store_account_exports.assert_not_called()
        module.exit_json.assert_not_called()

    def test_check_mode_enabled_change_looks_nothing_up(self):
        """A change that names no other object needs no lookup"""
        export = _export("acme", "fb-01", "acme-export")
        module = _module(check_mode=True, enabled=False)
        blade = _blade(export)

        _run(module, blade)

        for lookup in _lookups(blade):
            lookup.assert_not_called()
        blade.patch_object_store_account_exports.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True


class TestPurefbS3accExportOneExport:
    """Names that are not the name of one object, and blanks around a name"""

    # ---------------- only the export the task names ----------------

    def test_get_export_ignores_the_export_of_another_account(self):
        """The filter of the lookup matches a pattern, so its answer can hold
        the export of another account: that export is not the one named"""
        module = _module(account="acm*", state="absent")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        assert _get_export(module, blade) is None
        module.fail_json.assert_not_called()

    def test_get_export_ignores_the_export_on_another_server(self):
        """The same holds for the server"""
        module = _module(server="*")
        blade = _blade(_export("acme", "fb-02", "acme-export"))

        assert _get_export(module, blade) is None

    def test_get_export_takes_the_named_export_among_several(self):
        """Of several exports in the answer only the named one is taken"""
        named = _export("acme", "fb-01", "acme-export")
        blade = _blade()
        blade.get_object_store_account_exports.return_value = _found(
            [
                _export("acme-two", "fb-01", "acme-export"),
                _export("acme", "fb-02", "acme-export"),
                named,
            ]
        )

        assert _get_export(_module(), blade) is named

    def test_get_export_matches_the_names_without_regard_to_case(self):
        """The array returns the stored spelling of the account and server"""
        named = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(account="Tenant1::ACME", server="TENANT1::fb-01")

        assert _get_export(module, _blade(named)) is named

    def test_absent_with_a_pattern_does_not_delete_another_export(self):
        """state=absent with a pattern as account removes no export"""
        module = _module(account="acm*", state="absent")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        blade.delete_object_store_account_exports.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_absent_with_a_quote_reports_no_change_in_check_mode(self):
        """A quote ends the quoted text of the filter: the export the rest of
        the name selects is not reported as one to remove"""
        module = _module(
            check_mode=True, account="x' or member.name='acme", state="absent"
        )
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        blade.delete_object_store_account_exports.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_present_with_a_quote_does_not_change_another_export(self):
        """state=present does not disable the export the filter answered with"""
        module = _module(account="x' or member.name='acme", enabled=False)
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        blade.patch_object_store_account_exports.assert_not_called()
        blade.post_object_store_account_exports.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="policy is required when creating a new account export."
        )

    # ---------------- a pattern is not one name ----------------

    def test_present_pattern_as_account_is_refused(self):
        """The array reads an asterisk as a pattern: the export it selects is
        not disabled, and no export is asked for"""
        module = _module(account="acm*", enabled=False)
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("account acm* is not valid")
        assert "pattern" in msg
        assert "one object store account" in msg
        blade.get_object_store_account_exports.assert_not_called()
        blade.patch_object_store_account_exports.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_pattern_as_account_is_refused_in_check_mode(self):
        """Check mode does not look up a pattern, which the array finds when
        an account fits it, and so does not report a create the array
        refuses"""
        module = _module(check_mode=True, account="acm*", policy="acme-export")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"].startswith(
            "account acm* is not valid"
        )
        for lookup in _lookups(blade):
            lookup.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_pattern_as_server_is_refused(self):
        """A server is one server"""
        module = _module(server="tenant1::fb-*", account="tenant1::acme")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("server tenant1::fb-* is not valid")
        assert "one server" in msg
        blade.post_object_store_account_exports.assert_not_called()

    def test_present_pattern_as_policy_is_refused(self):
        """An existing export is not re-pointed at a pattern"""
        module = _module(policy="acme-*")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("policy acme-* is not valid")
        assert "one S3 export policy" in msg
        blade.patch_object_store_account_exports.assert_not_called()

    # ---------------- blanks around a name ----------------

    def test_create_sends_the_names_without_blanks(self):
        """The array ignores blanks around a name: the export is looked up
        and created under the name without them"""
        module = _module(account="acme ", server=" fb-01", policy=" acme-export ")
        blade = _blade()

        _run(module, blade)

        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'"
        )
        blade.post_object_store_account_exports.assert_called_once_with(
            member_names=["acme"],
            policy_names=["acme-export"],
            object_store_account_export={"server": {"name": "fb-01"}},
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_second_run_with_a_blank_after_the_name_is_unchanged(self):
        """The export created by the first run is found by the second"""
        module = _module(account="acme ", server="fb-01 ", policy="acme-export ")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'"
        )
        blade.post_object_store_account_exports.assert_not_called()
        blade.patch_object_store_account_exports.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_absent_with_a_blank_after_the_name_removes_the_export(self):
        """state=absent finds the export of the name without the blank"""
        module = _module(account="acme ", state="absent")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'"
        )
        blade.delete_object_store_account_exports.assert_called_once_with(
            names=["fb-01::acme"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_looks_up_the_names_without_blanks(self):
        """The lookups of check mode use the names the real run sends"""
        module = _module(
            check_mode=True, account=" acme", server="fb-01 ", policy="acme-export "
        )
        blade = _blade()

        _run(module, blade)

        blade.get_object_store_accounts.assert_called_once_with(names=["acme"])
        blade.get_servers.assert_called_once_with(names=["fb-01"])
        blade.get_s3_export_policies.assert_called_once_with(names=["acme-export"])
        assert module.exit_json.call_args[1]["changed"] is True

    def test_a_name_of_blanks_stays_an_empty_name(self):
        """Blanks alone are no name: state=present refuses them and
        state=absent finds no export"""
        module = _module(account="  ", policy="acme-export")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_called_once_with(msg="account cannot be empty.")

        module = _module(account="  ", state="absent")
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_not_called()
        blade.delete_object_store_account_exports.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False


def _refusal(**params):
    """Run a task that is expected to be refused from its names alone.

    Returns the message of the refusal, after checking that it is the only
    outcome of the task and that the array was not contacted.
    """
    module = _module(**params)
    blade = _blade(_export("acme", "fb-01", "acme-export"))

    get_system = _run(module, blade)

    module.fail_json.assert_called_once()
    module.exit_json.assert_not_called()
    get_system.assert_not_called()
    assert not blade.method_calls
    return module.fail_json.call_args[1]["msg"]


def _not_there(**params):
    """Run a removing task that names an export that cannot be there.

    Returns the one warning of the task, after checking that the task
    reported no change and that the array was not contacted.
    """
    module = _module(state="absent", **params)
    blade = _blade(_export("acme", "fb-01", "acme-export"))

    get_system = _run(module, blade)

    module.fail_json.assert_not_called()
    module.exit_json.assert_called_once_with(changed=False)
    get_system.assert_not_called()
    assert not blade.method_calls
    module.warn.assert_called_once()
    return module.warn.call_args[0][0]


class TestPurefbS3accExportScopes:
    """Scopes of the account, the server and the policy, decided from the
    names before the array is contacted"""

    # ---------------- account and server, state=absent ----------------

    def test_absent_realm_account_on_array_server_reports_no_change(self):
        """An export of a realm account on a server outside of the realm
        cannot exist: there is nothing to remove"""
        warning = _not_there(account="tenant1::acme", server="fb-01")

        assert warning == (
            "Object store account tenant1::acme is in realm tenant1 and server "
            "fb-01 is not in a realm: no account export has an account and a "
            "server of different scopes. Nothing was removed."
        )

    def test_absent_realm_account_on_the_default_server_reports_no_change(self):
        """The default server is not in a realm"""
        warning = _not_there(account="tenant1::acme", server="_array_server")

        assert "server _array_server is not in a realm" in warning

    def test_absent_array_account_on_realm_server_reports_no_change(self):
        """An account outside of any realm has no export on a realm server"""
        warning = _not_there(account="acme", server="tenant1::fb-01")

        assert "account acme is not in a realm" in warning
        assert "server tenant1::fb-01 is in realm tenant1" in warning

    def test_absent_account_and_server_of_two_realms_reports_no_change(self):
        """Two different realms are two different scopes"""
        warning = _not_there(account="tenant1::acme", server="tenant2::fb-01")

        assert "is in realm tenant1" in warning
        assert "is in realm tenant2" in warning

    def test_mixed_scopes_get_one_answer_in_both_modes(self):
        """Check mode and a real run agree, for each of the two states"""
        names = dict(account="tenant1::acme", server="fb-01")
        refusals = set(
            _refusal(check_mode=check_mode, policy="tenant1::acme-export", **names)
            for check_mode in (True, False)
        )
        warnings = set(
            _not_there(check_mode=check_mode, policy="tenant1::acme-export", **names)
            for check_mode in (True, False)
        )

        assert len(refusals) == 1
        assert len(warnings) == 1

    def test_absent_mixed_scopes_with_a_pattern_is_no_name_first(self):
        """A name that no object can have is told before the scopes"""
        warning = _not_there(account="tenant1::acm*", server="fb-01")

        assert warning.startswith("account 'acm*' is not the name of one object")

    def test_absent_mixed_scopes_are_judged_without_the_blanks(self):
        """Blanks around a name are not part of it"""
        warning = _not_there(account=" tenant1::acme ", server="fb-01 ")

        assert warning.startswith(
            "Object store account tenant1::acme is in realm tenant1 and "
            "server fb-01 is not in a realm:"
        )

    def test_absent_same_realm_in_another_letter_case_is_removed(self):
        """The array matches the realm of a name without regard to case"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(
            account="TENANT1::acme", server="tenant1::fb-01", state="absent"
        )
        blade = _blade(export)

        _run(module, blade)

        module.fail_json.assert_not_called()
        blade.delete_object_store_account_exports.assert_called_once_with(
            names=["tenant1::fb-01::tenant1::acme"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_absent_in_one_scope_still_reports_no_change_without_an_export(self):
        """An export that is not there is absent, in a realm and outside"""
        for account, server in (
            ("acme", "fb-01"),
            ("acme", "_array_server"),
            ("tenant1::acme", "tenant1::fb-01"),
        ):
            for check_mode in (True, False):
                module = _module(
                    check_mode=check_mode,
                    account=account,
                    server=server,
                    state="absent",
                )
                blade = _blade()

                get_system = _run(module, blade)

                module.fail_json.assert_not_called()
                get_system.assert_called_once_with(module)
                blade.get_object_store_account_exports.assert_called_once_with(
                    filter="member.name='{0}' and server.name='{1}'".format(
                        account, server
                    )
                )
                blade.delete_object_store_account_exports.assert_not_called()
                module.exit_json.assert_called_once_with(changed=False)

    # ---------------- names are judged before the array is contacted ----------------

    def test_present_refusals_are_made_before_the_array_is_contacted(self):
        """An empty name, a list, a pattern and mixed scopes need no array"""
        for params in (
            {"account": "tenant1::acme", "server": "fb-01", "policy": "acme-export"},
            {"account": "acme", "server": "tenant1::fb-01", "policy": "acme-export"},
            {"account": "acme,beta", "policy": "acme-export"},
            {"server": "fb-*", "policy": "acme-export"},
            {"server": " ", "policy": "acme-export"},
            {"policy": "  "},
        ):
            for check_mode in (True, False):
                _refusal(check_mode=check_mode, **params)

    # ---------------- policy named with a realm ----------------

    def test_present_policy_of_another_realm_is_refused(self):
        """An export in a realm does not use the policy of another realm"""
        msg = _refusal(
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="tenant2::acme-export",
        )

        assert msg == (
            "policy tenant2::acme-export is a policy of realm tenant2. "
            "The export is in realm tenant1: use a policy of that realm, named "
            "tenant1::<policy>, or the built-in policy _s3_export_allow_everything."
        )

    def test_present_realm_policy_for_an_array_level_account_is_refused(self):
        """An export outside of any realm does not use a realm policy"""
        msg = _refusal(account="acme", server="fb-01", policy="tenant1::acme-export")

        assert msg == (
            "policy tenant1::acme-export is a policy of realm tenant1. "
            "The export is not in a realm: use a policy that is not in a realm either."
        )

    def test_present_realm_policy_on_the_default_server_is_refused(self):
        """The default export of an account is not re-pointed at a realm
        policy"""
        msg = _refusal(
            account="acme", server="_array_server", policy="tenant1::acme-export"
        )

        assert msg.endswith(
            "The export is not in a realm: use a policy that is not in a realm either."
        )

    def test_refusal_names_the_realm_of_the_export_as_the_task_gives_it(self):
        """The realm of the export is the realm of the account, in the
        spelling of the task"""
        msg = _refusal(
            account="Tenant1::acme",
            server="tenant1::fb-01",
            policy="tenant2::acme-export",
        )

        assert "The export is in realm Tenant1: " in msg
        assert "named Tenant1::<policy>" in msg

    def test_policy_of_another_realm_gets_one_message_in_both_modes(self):
        """Check mode does not report a change the array refuses"""
        for params in (
            {
                "account": "tenant1::acme",
                "server": "tenant1::fb-01",
                "policy": "tenant2::acme-export",
            },
            {"policy": "tenant1::acme-export"},
            {"policy": "tenant1::acme-export", "enabled": False},
        ):
            messages = {
                _refusal(check_mode=check_mode, **params)
                for check_mode in (True, False)
            }

            assert len(messages) == 1
            assert " is a policy of realm " in messages.pop()

    def test_repoint_at_the_policy_of_another_realm_is_refused(self):
        """An existing export is not re-pointed either: nothing is read or
        sent, so the export keeps its policy and its state"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        for check_mode in (True, False):
            module = _module(
                check_mode=check_mode,
                account="tenant1::acme",
                server="tenant1::fb-01",
                policy="tenant2::acme-export",
                enabled=False,
            )
            blade = _blade(export)

            get_system = _run(module, blade)

            module.fail_json.assert_called_once()
            assert "tenant2::acme-export is a policy of realm tenant2" in (
                module.fail_json.call_args[1]["msg"]
            )
            get_system.assert_not_called()
            blade.get_s3_export_policies.assert_not_called()
            blade.patch_object_store_account_exports.assert_not_called()
            module.exit_json.assert_not_called()

    def test_policy_realm_is_judged_without_the_blanks(self):
        """Blanks around the policy name are not part of it"""
        msg = _refusal(policy=" tenant1::acme-export ")

        assert msg.startswith(
            "policy tenant1::acme-export is a policy of realm tenant1."
        )

    def test_account_and_server_are_judged_before_the_policy(self):
        """A task that mixes the scopes of account and server is told so"""
        msg = _refusal(
            account="tenant1::acme", server="fb-01", policy="tenant2::acme-export"
        )

        assert msg.startswith("Object store account tenant1::acme is in realm")

    def test_policy_that_is_a_list_is_told_so_first(self):
        """A list of policies is refused as a list, whatever its realms"""
        msg = _refusal(policy="tenant1::acme-export,tenant2::acme-export")

        assert msg.startswith(
            "policy tenant1::acme-export,tenant2::acme-export is not valid: a comma"
        )

    def test_policy_of_the_realm_in_another_letter_case_is_sent(self):
        """The array matches the realm of a name without regard to case"""
        module = _module(
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="TENANT1::acme-export",
        )
        blade = _blade()

        _run(module, blade)

        module.fail_json.assert_not_called()
        blade.post_object_store_account_exports.assert_called_once_with(
            member_names=["tenant1::acme"],
            policy_names=["TENANT1::acme-export"],
            object_store_account_export={"server": {"name": "tenant1::fb-01"}},
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_policy_without_a_realm_is_left_to_the_array(self):
        """A bare policy name tells no scope: a real run sends it and check
        mode looks it up, for an export in a realm and for one outside"""
        for account, server in (
            ("tenant1::acme", "tenant1::fb-01"),
            ("acme", "fb-01"),
        ):
            for policy in ("acme-export", BUILT_IN_POLICY):
                module = _module(account=account, server=server, policy=policy)
                blade = _blade()

                _run(module, blade)

                module.fail_json.assert_not_called()
                blade.post_object_store_account_exports.assert_called_once_with(
                    member_names=[account],
                    policy_names=[policy],
                    object_store_account_export={"server": {"name": server}},
                )
                assert module.exit_json.call_args[1]["changed"] is True

                module = _module(
                    check_mode=True, account=account, server=server, policy=policy
                )
                blade = _blade()

                _run(module, blade)

                module.fail_json.assert_not_called()
                blade.get_s3_export_policies.assert_called_once_with(names=[policy])
                blade.post_object_store_account_exports.assert_not_called()
                assert module.exit_json.call_args[1]["changed"] is True

    def test_repoint_at_the_built_in_policy_whatever_the_scope(self):
        """The built-in policy is not in a realm and serves every export"""
        for account, server, policy in (
            ("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export"),
            ("acme", "fb-01", "acme-export"),
        ):
            export = _export(account, server, policy)
            module = _module(account=account, server=server, policy=BUILT_IN_POLICY)
            blade = _blade(export)

            _run(module, blade)

            module.fail_json.assert_not_called()
            blade.patch_object_store_account_exports.assert_called_once_with(
                names=[export.name],
                object_store_account_export={"policy": {"name": BUILT_IN_POLICY}},
            )
            assert module.exit_json.call_args[1]["changed"] is True

    def test_absent_does_not_judge_the_policy(self):
        """state=absent uses no policy: the export is removed whatever the
        task gives as one"""
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(
            account="tenant1::acme",
            server="tenant1::fb-01",
            policy="tenant2::acme-export",
            state="absent",
        )
        blade = _blade(export)

        _run(module, blade)

        module.fail_json.assert_not_called()
        blade.delete_object_store_account_exports.assert_called_once_with(
            names=["tenant1::fb-01::tenant1::acme"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_policy_scope(self):
        """Only a policy named with another realm than the account fails"""
        check = s3acc_export_module._check_policy_scope
        for account, policy in (
            ("acme", None),
            ("acme", ""),
            ("acme", "acme-export"),
            ("acme", BUILT_IN_POLICY),
            ("tenant1::acme", None),
            ("tenant1::acme", "acme-export"),
            ("tenant1::acme", BUILT_IN_POLICY),
            ("tenant1::acme", "tenant1::acme-export"),
            ("tenant1::acme", "Tenant1::acme-export"),
        ):
            module = _module(account=account, policy=policy)

            check(module)

            module.fail_json.assert_not_called()
        for account, policy in (
            ("acme", "tenant1::acme-export"),
            ("tenant1::acme", "tenant2::acme-export"),
            ("tenant1::acme", "tenant2::" + BUILT_IN_POLICY),
        ):
            module = _module(account=account, policy=policy)
            try:
                check(module)
            except SystemExit:
                pass

            module.fail_json.assert_called_once()


# What the array says to a request whose context names no array of the fleet.
NOT_IN_FLEET = "Cannot find array in fleet"
# The reasons the name check of the collection gives in its warning.
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"
TOO_OLD = "FlashBlade REST version not supported. Minimum version required: 2.20"


def _run_on(module, blade, api_version):
    """Run main() against an array of the given REST version.

    Returns the double of get_system, as _run() does.
    """
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + ".AnsibleModule", return_value=module))
        get_system = stack.enter_context(
            patch(MODULE + ".get_system", return_value=blade)
        )
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        stack.enter_context(
            patch(MODULE + ".get_error_message", side_effect=_error_message)
        )
        stack.enter_context(
            patch(MODULE + ".get_rest_api_version", return_value=api_version)
        )
        stack.enter_context(patch(MODULE + ".LooseVersion", RealLooseVersion))
        for model in (
            "Reference",
            "ObjectStoreAccountExportPost",
            "ObjectStoreAccountExportPatch",
        ):
            stack.enter_context(patch(MODULE + "." + model, side_effect=_as_dict))
        try:
            main()
        except SystemExit:
            pass
        return get_system


class TestPurefbS3accExportAbsent:
    """state=absent reports no change for an export that is not there or
    cannot be there"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    def test_name_parts(self):
        parts = s3acc_export_module._name_parts
        assert parts(_module()) == {"account": "acme", "server": "fb-01"}
        assert parts(_module(account="tenant1::acme", server="tenant1::fb-01")) == {
            "realm in account": "tenant1",
            "account": "acme",
            "realm in server": "tenant1",
            "server": "fb-01",
        }
        assert parts(_module(account="tenant1::", server="::fb-01")) == {
            "realm in account": "tenant1",
            "account": "",
            "realm in server": "",
            "server": "fb-01",
        }

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,server,label,shown,reason",
        [
            ("acme,beta", "fb-01", "account", "'acme,beta'", LIST_OR_PATTERN),
            ("acme,", "fb-01", "account", "'acme,'", LIST_OR_PATTERN),
            (",acme", "fb-01", "account", "',acme'", LIST_OR_PATTERN),
            ("acm*", "fb-01", "account", "'acm*'", LIST_OR_PATTERN),
            ("acme*", "fb-01", "account", "'acme*'", LIST_OR_PATTERN),
            ("*", "fb-01", "account", "'*'", LIST_OR_PATTERN),
            ("", "fb-01", "account", "''", EMPTY),
            ("  ", "fb-01", "account", "'  '", EMPTY),
            ("acme\tbeta", "fb-01", "account", "'acme\\tbeta'", CONTROL_CHARACTER),
            ("acme", "fb-01,fb-02", "server", "'fb-01,fb-02'", LIST_OR_PATTERN),
            ("acme", "fb-01,", "server", "'fb-01,'", LIST_OR_PATTERN),
            ("acme", "fb-*", "server", "'fb-*'", LIST_OR_PATTERN),
            ("acme", "", "server", "''", EMPTY),
            ("tenant1::", "tenant1::fb-01", "account", "''", EMPTY),
            ("::acme", "fb-01", "realm in account", "''", EMPTY),
            ("tenant1::acme", "tenant1::", "server", "''", EMPTY),
            (
                "tenant*::acme",
                "fb-01",
                "realm in account",
                "'tenant*'",
                LIST_OR_PATTERN,
            ),
        ],
    )
    def test_name_of_no_object_ends_the_removal_unchanged(
        self, account, server, label, shown, reason, check_mode
    ):
        warning = _not_there(check_mode=check_mode, account=account, server=server)

        assert warning == (
            "{0} {1} is not the name of one object: {2}. Nothing was "
            "removed.".format(label, shown, reason)
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "account,server,label,shown",
        [
            ("acme'", "fb-01", "account", '"acme\'"'),
            (
                "x' or member.name='acme",
                "fb-01",
                "account",
                "\"x' or member.name='acme\"",
            ),
            ("acme", "fb-01' or server.name='fb-02", "server", None),
            ("acme\\", "fb-01", "account", "'acme\\\\'"),
        ],
    )
    def test_name_that_ends_the_filter_ends_the_removal_unchanged(
        self, account, server, label, shown, check_mode
    ):
        """A quote or a backslash cannot stand in the filter of the lookup,
        and no account or server has one in its name"""
        warning = _not_there(check_mode=check_mode, account=account, server=server)

        assert warning.startswith(label + " ")
        if shown:
            assert warning.startswith(label + " " + shown + " is not the name")
        assert warning.endswith(
            "is not the name of one object: it holds a quote or a backslash. "
            "Nothing was removed."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "names",
        [
            dict(account="acme,beta"),
            dict(account="acm*"),
            dict(server=""),
            dict(account="tenant1::acme", server="fb-01"),
        ],
    )
    def test_only_a_removing_task_is_settled_by_its_names(self, names, check_mode):
        """state=present refuses what state=absent finds not to be there"""
        _refusal(check_mode=check_mode, policy="acme-export", **names)

    def test_present_with_a_quote_is_left_to_the_create(self):
        """The name is left out of the filter, no export has it, and the
        array answers the create"""
        module = _module(account="acme'", policy="acme-export")
        blade = _blade()
        blade.post_object_store_account_exports.return_value = _refused(NO_ACCOUNT)

        _run(module, blade)

        module.warn.assert_not_called()
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="server.name='fb-01'"
        )
        module.fail_json.assert_called_once_with(
            msg=CREATE_FAILED.format("acme'", "fb-01", NO_ACCOUNT)
        )

    def test_policy_is_no_name_of_a_removal(self):
        """state=absent does not use the policy: it settles nothing"""
        export = _export("acme", "fb-01", "acme-export")
        for policy in ("acme-*", "a,b", "", "  ", "tenant1::acme-export"):
            module = _module(state="absent", policy=policy)
            blade = _blade(export)

            _run(module, blade)

            module.warn.assert_not_called()
            module.fail_json.assert_not_called()
            blade.delete_object_store_account_exports.assert_called_once_with(
                names=["fb-01::acme"]
            )
            module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_export_in_another_letter_case_is_removed_under_its_stored_name(
        self, check_mode
    ):
        export = _export("tenant1::acme", "tenant1::fb-01", "tenant1::acme-export")
        module = _module(
            check_mode=check_mode,
            account=" Tenant1::ACME ",
            server="TENANT1::FB-01",
            state="absent",
        )
        blade = _blade(export)

        _run(module, blade)

        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            blade.delete_object_store_account_exports.assert_not_called()
        else:
            blade.delete_object_store_account_exports.assert_called_once_with(
                names=["tenant1::fb-01::tenant1::acme"]
            )

    # ---------------- an array older than account exports ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("api_version", ["2.15", "2.19"])
    def test_absent_on_an_array_older_than_account_exports(
        self, api_version, check_mode
    ):
        """Such an array holds no account export: nothing to remove"""
        module = _module(check_mode=check_mode, state="absent")
        blade = _blade()

        get_system = _run_on(module, blade, api_version)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_called_once_with(module)
        assert not blade.method_calls

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_with_a_context_on_an_older_array_still_fails(self, check_mode):
        """The export is on another array, which this one cannot ask"""
        module = _module(check_mode=check_mode, state="absent", context="array2")
        blade = _blade()

        _run_on(module, blade, "2.19")

        module.fail_json.assert_called_once_with(msg=TOO_OLD)
        module.exit_json.assert_not_called()
        assert not blade.method_calls

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_on_an_older_array_still_fails(self, check_mode):
        module = _module(check_mode=check_mode, policy="acme-export")
        blade = _blade()

        _run_on(module, blade, "2.19")

        module.fail_json.assert_called_once_with(msg=TOO_OLD)
        module.exit_json.assert_not_called()

    def test_absent_from_rest_2_20_reads_the_export(self):
        module = _module(state="absent")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run_on(module, blade, "2.20")

        blade.delete_object_store_account_exports.assert_called_once_with(
            names=["fb-01::acme"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    # ---------------- context ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet_fails_as_that(self, state, check_mode):
        module = _module(
            check_mode=check_mode, state=state, policy="acme-export", context="array9"
        )
        blade = _blade()
        blade.get_object_store_account_exports.return_value = _refused(NOT_IN_FLEET)

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Array array9 named in context is not in the fleet. Error: "
            "Cannot find array in fleet"
        )
        module.exit_json.assert_not_called()
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='acme' and server.name='fb-01'",
            context_names=["array9"],
        )
        blade.delete_object_store_account_exports.assert_not_called()
        blade.post_object_store_account_exports.assert_not_called()

    def test_another_refusal_with_a_context_keeps_its_message(self):
        module = _module(state="absent", context="array2")
        blade = _blade()
        blade.get_object_store_account_exports.return_value = _refused(
            "Operation not permitted.", 403
        )

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg="Failed to get account export for account acme on server fb-01. "
            "Error: Operation not permitted."
        )

    def test_names_of_no_object_are_settled_before_the_context(self):
        warning = _not_there(account="acm*", context="array9")

        assert warning.startswith("account 'acm*' is not the name of one object")

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removal_with_a_context_sends_it_with_every_request(self, check_mode):
        module = _module(check_mode=check_mode, state="absent", context="array2")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        assert blade.method_calls
        for request in blade.method_calls:
            assert request[2]["context_names"] == ["array2"]
        module.exit_json.assert_called_once_with(changed=True)

    def test_removal_without_a_context_sends_none(self):
        module = _module(state="absent")
        blade = _blade(_export("acme", "fb-01", "acme-export"))

        _run(module, blade)

        for request in blade.method_calls:
            assert "context_names" not in request[2]
        blade.delete_object_store_account_exports.assert_called_once_with(
            names=["fb-01::acme"]
        )


EXPORT_TERM = r"(member|server)\.name='([^']*)'"
EXPORT_FILTER = re.compile("^{0}( and {0})*$".format(EXPORT_TERM))


def _filtered_exports(exports):
    """The read of the account exports as the array serves a filter

    Terms are joined with and; a value is quoted, compared whatever the
    letter case and ends at the next quote, so a filter with a quote left
    over is answered "Syntax error in query.".
    """

    def read(**kwargs):
        found = list(exports)
        if "filter" in kwargs:
            if not EXPORT_FILTER.match(kwargs["filter"]):
                return _refused("Syntax error in query.")
            for side, value in re.findall(EXPORT_TERM, kwargs["filter"]):
                found = [
                    export
                    for export in found
                    if getattr(export, side).name.lower() == value.lower()
                ]
        return _found(found)

    return Mock(side_effect=read)


class TestPurefbS3accExportQuoteInAName:
    """state=present with a quote in the account or the server

    A quote ends the quoted text of a filter and the array has no escape
    for it, so the name is left out of the filter of the lookup and compared
    in the module only. No export has such a name: the create is sent and
    the array decides.
    """

    HELD = [
        ("acme", "fb-01"),
        ("acme", "fb-02"),
        ("beta", "fb-01"),
    ]

    def _array(self):
        blade = _blade()
        blade.get_object_store_account_exports = _filtered_exports(
            [_export(account, server, "acme-export") for account, server in self.HELD]
        )
        return blade

    def test_what_the_stand_in_does_with_a_quote(self):
        blade = self._array()
        read = blade.get_object_store_account_exports

        assert read(filter="member.name='acme''").errors[0].message == (
            "Syntax error in query."
        )
        assert len(read(filter="member.name='ACME'").items) == 2
        assert len(read(filter="member.name='acme' and server.name='fb-02'").items) == 1
        assert len(read().items) == 3

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "names, sent",
        [
            (dict(account="acme'"), dict(filter="server.name='fb-01'")),
            (dict(account="o'brien"), dict(filter="server.name='fb-01'")),
            (dict(server="fb-01'"), dict(filter="member.name='acme'")),
            (dict(account="'acme", server="fb'01"), dict()),
            (dict(account='("acme")'), dict(filter="server.name='fb-01'")),
            (dict(account="(acme)"), dict(filter="server.name='fb-01'")),
            (dict(server="(fb-01)"), dict(filter="member.name='acme'")),
        ],
    )
    def test_lookup_is_answered_and_finds_no_export(self, names, sent, check_mode):
        module = _module(check_mode=check_mode, policy="acme-export", **names)
        blade = self._array()

        _run(module, blade)

        blade.get_object_store_account_exports.assert_called_once_with(**sent)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.patch_object_store_account_exports.assert_not_called()
        blade.delete_object_store_account_exports.assert_not_called()
        if check_mode:
            blade.post_object_store_account_exports.assert_not_called()
        else:
            create = blade.post_object_store_account_exports.call_args[1]
            assert create["member_names"] == [module.params["account"]]
            assert create["object_store_account_export"]["server"] == {
                "name": module.params["server"]
            }

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("account", ['("acme")', "(acme)"])
    def test_absent_with_a_name_in_parentheses_removes_nothing(
        self, account, check_mode
    ):
        module = _module(check_mode=check_mode, account=account, state="absent")
        blade = self._array()

        _run(module, blade)

        blade.get_object_store_account_exports.assert_called_once_with(
            filter="server.name='fb-01'"
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_object_store_account_exports.assert_not_called()

    def test_refusal_of_the_create_is_reported(self):
        module = _module(account="acme'", policy="acme-export")
        blade = self._array()
        blade.post_object_store_account_exports.return_value = _refused(NO_ACCOUNT)

        _run(module, blade)

        module.fail_json.assert_called_once_with(
            msg=CREATE_FAILED.format("acme'", "fb-01", NO_ACCOUNT)
        )

    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize(
        "account, server", [("acme", "fb-01"), ("ACME", "FB-01"), ("beta", "fb-01")]
    )
    def test_names_without_a_quote_are_looked_up_with_the_same_filter(
        self, account, server, state
    ):
        module = _module(account=account, server=server, state=state)
        blade = self._array()

        found = _get_export(module, blade)

        assert found.name == "{0}::{1}".format(server, account).lower()
        blade.get_object_store_account_exports.assert_called_once_with(
            filter="member.name='{0}' and server.name='{1}'".format(account, server)
        )

    def test_context_goes_with_a_lookup_without_a_filter(self):
        module = _module(account="'acme", server="fb'01", context="array2")
        blade = self._array()

        assert _get_export(module, blade) is None
        blade.get_object_store_account_exports.assert_called_once_with(
            context_names=["array2"]
        )
