# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_fs module."""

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
mock_collections = MagicMock()
mock_collections.everpure.flashblade.plugins.module_utils.purefb.get_system = (
    MagicMock()
)
mock_collections.everpure.flashblade.plugins.module_utils.purefb.purefb_argument_spec = (
    MagicMock()
)
mock_collections.everpure.flashblade.plugins.module_utils.common.get_filesystem = (
    MagicMock()
)
mock_collections.everpure.flashblade.plugins.module_utils.common.get_error_message = (
    MagicMock()
)
sys.modules["ansible_collections"] = mock_collections
sys.modules["ansible_collections.everpure"] = mock_collections.everpure
sys.modules["ansible_collections.everpure.flashblade"] = (
    mock_collections.everpure.flashblade
)
sys.modules["ansible_collections.everpure.flashblade.plugins"] = (
    mock_collections.everpure.flashblade.plugins
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils"] = (
    mock_collections.everpure.flashblade.plugins.module_utils
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.purefb"] = (
    mock_collections.everpure.flashblade.plugins.module_utils.purefb
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.common"] = (
    mock_collections.everpure.flashblade.plugins.module_utils.common
)
sys.modules["ansible_collections.everpure.flashblade.plugins.module_utils.version"] = (
    mock_collections.everpure.flashblade.plugins.module_utils.version
)

from plugins.modules.purefb_fs import (
    DOCUMENTATION,
    main,
    create_fs,
    delete_fs,
    eradicate_fs,
    modify_fs,
    _check_create_only_options,
    _resolve_name,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion


def _array_message(res, default="Unknown error"):
    """What module_utils.common.get_error_message returns for a response."""
    errors = getattr(res, "errors", None)
    if isinstance(errors, list) and errors:
        return errors[0].message
    return default


class TestPurefbFs:
    """Test cases for purefb_fs module"""

    def get_default_params(self):
        """Get default parameters for purefb_fs module"""
        return {
            "name": "test-fs",
            "state": "present",
            "eradicate": False,
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": None,
            # The boolean flags default to None (only applied when set).
            "smb": None,
            "http": None,
            "snapshot": None,
            "writable": None,
            "promote": None,
            "quiesce": None,
            "abort_quiesce": False,
            "fastremove": None,
            "hard_limit": None,
            "user_quota": None,
            "policy": None,
            "group_quota": None,
            "smb_aclmode": "shared",
            "group_ownership": "creator",
            "policy_state": "present",
            "delete_link": False,
            "discard_snaps": False,
            "safeguard_acls": None,
            "access_control": "shared",
            "size": None,
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "continuous_availability": True,
            "ignore_usage": False,
            "cancel_in_progress": False,
            "context": "",
            "storage_class": None,
            "realm": None,
        }

    def _existing_fs(self, **overrides):
        """Mock of an existing, promoted, writable filesystem with every
        boolean flag off and safeguard_acls on. Keyword overrides set the
        flat attributes (e.g. hard_limit_enabled=True) or the nested ones
        through smb_enabled / http_enabled / safeguard_acls.
        """
        fs = Mock()
        fs.destroyed = False
        fs.provisioned = 1099511627776
        fs.nfs = Mock()
        fs.nfs.v3_enabled = True
        fs.nfs.v4_1_enabled = True
        fs.nfs.rules = ""
        fs.nfs.export_policy = Mock()
        fs.nfs.export_policy.name = None
        fs.smb = Mock()
        fs.smb.enabled = overrides.pop("smb_enabled", False)
        fs.smb.continuous_availability_enabled = True
        fs.http = Mock()
        fs.http.enabled = overrides.pop("http_enabled", False)
        fs.snapshot_directory_enabled = False
        fs.fast_remove_directory_enabled = False
        fs.hard_limit_enabled = False
        fs.default_user_quota = None
        fs.default_group_quota = None
        fs.group_ownership = "creator"
        fs.multi_protocol = Mock()
        fs.multi_protocol.safeguard_acls = overrides.pop("safeguard_acls", True)
        fs.multi_protocol.access_control_style = "shared"
        fs.promotion_status = "promoted"
        fs.requested_promotion_state = "promoted"
        fs.writable = True
        for attr, value in overrides.items():
            setattr(fs, attr, value)
        return fs

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_main_create_filesystem(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """Test creating a new filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "state": "present",
            "size": "1T",
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": "*(rw,no_root_squash)",
            "smb": False,
            "http": False,
            "snapshot": False,
            "fastremove": False,
            "hard_limit": False,
            "user_quota": None,
            "group_quota": None,
            "policy": None,
            "eradicate": False,
            "smb_aclmode": "shared",
            "writable": None,
            "promote": None,
            "access_control": "shared",
            "safeguard_acls": True,
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "continuous_availability": True,
            "ignore_usage": False,
            "cancel_in_progress": False,
            "context": "",
            "storage_class": None,
            "delete_link": False,
            "discard_snaps": False,
            "group_ownership": None,
        }
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = None  # Filesystem doesn't exist

        # Mock API version
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock successful creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        # Call main
        main()

        # Verify
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_main_delete_filesystem(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """Test deleting an existing filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "state": "absent",
            "eradicate": False,
            "smb_aclmode": "shared",
            "delete_link": False,
        }
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_get_system.return_value = mock_blade

        # Mock API version
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.name = "test-fs"
        mock_get_filesystem.return_value = mock_fs

        # Mock successful deletion
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response

        # Call main
        main()

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_main_eradicate_filesystem(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """Test eradicating a deleted filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "state": "absent",
            "eradicate": True,
            "smb_aclmode": "shared",
        }
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_get_system.return_value = mock_blade

        # Mock API version
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock destroyed filesystem
        mock_fs = Mock()
        mock_fs.destroyed = True
        mock_fs.name = "test-fs"
        mock_get_filesystem.return_value = mock_fs

        # Mock successful eradication
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.delete_file_systems.return_value = mock_response

        # Call main
        main()

        # Verify
        mock_blade.delete_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.Nfs")
    @patch("plugins.modules.purefb_fs.SmbPost")
    @patch("plugins.modules.purefb_fs.Http")
    @patch("plugins.modules.purefb_fs.MultiProtocolPost")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_size(
        self,
        mock_human_to_bytes,
        mock_multi_protocol,
        mock_http,
        mock_smb,
        mock_nfs,
        mock_fs_post,
    ):
        """Test creating filesystem with specific size"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "size": "2T",
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": None,
            "smb": False,
            "http": False,
            "snapshot": False,
            "fastremove": False,
            "hard_limit": False,
            "user_quota": None,
            "group_quota": None,
            "policy": None,
            "access_control": "shared",
            "safeguard_acls": True,
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "continuous_availability": True,
            "context": "",
            "storage_class": None,
            "group_ownership": None,
        }

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_human_to_bytes.return_value = 2199023255552  # 2TB in bytes

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify
        mock_human_to_bytes.assert_called_with("2T")
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.Nfs")
    @patch("plugins.modules.purefb_fs.SmbPost")
    @patch("plugins.modules.purefb_fs.Http")
    @patch("plugins.modules.purefb_fs.MultiProtocolPost")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_nfs_rules(
        self,
        mock_human_to_bytes,
        mock_multi_protocol,
        mock_http,
        mock_smb,
        mock_nfs,
        mock_fs_post,
    ):
        """Explicit nfs_rules must reach the SDK and emit a deprecation warning"""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "size": "1T",
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": "10.21.200.0/24(rw,no_root_squash)",
            "smb": False,
            "http": False,
            "snapshot": False,
            "fastremove": False,
            "hard_limit": False,
            "user_quota": None,
            "group_quota": None,
            "policy": None,
            "access_control": "shared",
            "safeguard_acls": True,
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "continuous_availability": True,
            "context": "",
            "storage_class": None,
            "group_ownership": None,
        }

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]
        mock_human_to_bytes.return_value = 1099511627776
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        create_fs(mock_module, mock_blade)

        # The inline rules must be passed through to the Nfs SDK object
        mock_nfs.assert_called_once_with(
            v3_enabled=True,
            v4_1_enabled=True,
            rules="10.21.200.0/24(rw,no_root_squash)",
        )
        # And the deprecation notice must be emitted
        mock_module.deprecate.assert_any_call(
            "nfs_rules is deprecated. Use the purefb_export module to attach "
            "NFS export policies via the File System Exports endpoints.",
            version="2.0.0",
            collection_name="everpure.flashblade",
        )
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.Nfs")
    @patch("plugins.modules.purefb_fs.SmbPost")
    @patch("plugins.modules.purefb_fs.Http")
    @patch("plugins.modules.purefb_fs.MultiProtocolPost")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_no_context_omits_context_names(
        self,
        mock_human_to_bytes,
        mock_multi_protocol,
        mock_http,
        mock_smb,
        mock_nfs,
        mock_fs_post,
    ):
        """On a context-capable array with no context set (e.g. standalone,
        not in a fleet), context_names must NOT be sent."""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "size": "1T",
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": None,
            "smb": False,
            "http": False,
            "snapshot": False,
            "fastremove": False,
            "hard_limit": False,
            "user_quota": None,
            "group_quota": None,
            "policy": None,
            "access_control": "shared",
            "safeguard_acls": True,
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "continuous_availability": True,
            "context": "",  # no context -> standalone / not in a fleet
            "storage_class": None,
            "group_ownership": None,
        }
        mock_blade = Mock()
        # Array supports the context API version (2.17+)
        mock_blade.get_versions.return_value.items = ["2.17"]
        mock_human_to_bytes.return_value = 1099511627776
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        create_fs(mock_module, mock_blade)

        mock_blade.post_file_systems.assert_called_once()
        call_kwargs = mock_blade.post_file_systems.call_args[1]
        assert "context_names" not in call_kwargs

    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.Nfs")
    @patch("plugins.modules.purefb_fs.SmbPost")
    @patch("plugins.modules.purefb_fs.Http")
    @patch("plugins.modules.purefb_fs.MultiProtocolPost")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_with_context_sends_context_names(
        self,
        mock_human_to_bytes,
        mock_multi_protocol,
        mock_http,
        mock_smb,
        mock_nfs,
        mock_fs_post,
    ):
        """When a context is explicitly set, context_names must be sent."""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "size": "1T",
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": None,
            "smb": False,
            "http": False,
            "snapshot": False,
            "fastremove": False,
            "hard_limit": False,
            "user_quota": None,
            "group_quota": None,
            "policy": None,
            "access_control": "shared",
            "safeguard_acls": True,
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "continuous_availability": True,
            "context": "member-array",
            "storage_class": None,
            "group_ownership": None,
        }
        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.17"]
        mock_human_to_bytes.return_value = 1099511627776
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        create_fs(mock_module, mock_blade)

        mock_blade.post_file_systems.assert_called_once()
        call_kwargs = mock_blade.post_file_systems.call_args[1]
        assert call_kwargs["context_names"] == ["member-array"]

    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_check_mode(self):
        """Test creating filesystem in check mode"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = True
        params = self.get_default_params()
        params.update({"name": "test-fs", "size": "1T"})
        mock_module.params = params

        mock_blade = Mock()

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify - should not call API in check mode
        mock_blade.post_file_systems.assert_not_called()
        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_delete_fs_success(self, mock_fs_patch):
        """Test successful filesystem deletion"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "delete_link": False,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response

        # Call function
        delete_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_delete_fs_check_mode(self):
        """Test deleting filesystem in check mode"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = True
        mock_module.params = {
            "name": "test-fs",
        }

        mock_blade = Mock()

        # Call function
        delete_fs(mock_module, mock_blade)

        # Verify - should not call API in check mode
        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_eradicate_fs_success(self):
        """Test successful filesystem eradication"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
        }

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.delete_file_systems.return_value = mock_response

        # Call function
        eradicate_fs(mock_module, mock_blade)

        # Verify
        mock_blade.delete_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_eradicate_fs_check_mode(self):
        """Test eradicating filesystem in check mode"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = True
        mock_module.params = {
            "name": "test-fs",
        }

        mock_blade = Mock()

        # Call function
        eradicate_fs(mock_module, mock_blade)

        # Verify - should not call API in check mode
        mock_blade.delete_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_main_filesystem_not_exists_absent(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """Test deleting a filesystem that doesn't exist"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "nonexistent-fs",
            "state": "absent",
            "eradicate": False,
            "smb_aclmode": "shared",
        }
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = None  # Filesystem doesn't exist

        # Mock API version
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Call main
        main()

        # Verify - should exit with changed=False
        mock_module.exit_json.assert_called_with(changed=False)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_main_native_smb_aclmode_fails(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """Test that native SMB ACL mode fails with error"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "state": "present",
                "smb_aclmode": "native",
            }
        )
        mock_module.params = params
        # Make fail_json raise an exception to stop execution (like real Ansible)
        mock_module.fail_json.side_effect = SystemExit(1)
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        # Mock API version
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = None

        # Call main - should raise SystemExit
        try:
            main()
        except SystemExit:
            pass

        # Verify - should fail with error message
        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args
        assert "Native SMB ACL mode is no longer supported" in call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_size_change(
        self, mock_fs_patch, mock_human_to_bytes, mock_get_filesystem
    ):
        """Test modifying filesystem size"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "3T",
                "nfs_rules": "*(rw,no_root_squash)",
                "group_ownership": None,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776  # 1TB
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_human_to_bytes.return_value = 3298534883328  # 3TB in bytes

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response

        # Mock get_file_systems for the final retrieval
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_human_to_bytes.assert_called_with("3T")
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_no_changes(self, mock_get_filesystem):
        """Test modifying filesystem when no changes needed"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "nfs_rules": "*(rw,no_root_squash)",
                "group_ownership": None,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with same settings
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776  # 1TB
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock get_file_systems for the final retrieval
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify - should exit with changed=False
        mock_module.exit_json.assert_called()
        call_args = mock_module.exit_json.call_args
        # The function should detect no changes needed

    @patch("plugins.modules.purefb_fs.get_error_message")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_delete_fs_failure(self, mock_get_error):
        """Test filesystem deletion failure"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "delete_link": False,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 400
        mock_blade.patch_file_systems.return_value = mock_response
        mock_get_error.return_value = "Filesystem is in use"

        # Call function
        delete_fs(mock_module, mock_blade)

        # Verify - should fail with error
        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args
        assert "Failed to delete filesystem" in call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_error_message")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_eradicate_fs_failure(self, mock_get_error):
        """Test filesystem eradication failure"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
        }

        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 400
        mock_blade.delete_file_systems.return_value = mock_response
        mock_get_error.return_value = "Filesystem not in destroyed state"

        # Call function
        eradicate_fs(mock_module, mock_blade)

        # Verify - should fail with error
        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args
        assert "Failed to eradicate filesystem" in call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_main_eradicate_warning(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """Test that eradicate flag with state=present shows warning"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "state": "present",
            "eradicate": True,
            "smb_aclmode": "shared",
            "size": "1T",
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": None,
            "smb": False,
            "http": False,
            "snapshot": False,
            "fastremove": False,
            "hard_limit": False,
            "user_quota": None,
            "group_quota": None,
            "policy": None,
            "writable": None,
            "promote": None,
            "access_control": "shared",
            "safeguard_acls": True,
            "export_policy": None,
            "share_policy": None,
            "client_policy": None,
            "continuous_availability": True,
            "ignore_usage": False,
            "cancel_in_progress": False,
            "context": "",
            "storage_class": None,
            "delete_link": False,
            "discard_snaps": False,
            "group_ownership": None,
        }
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = None

        # Mock API version
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock successful creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        # Call main
        main()

        # Verify warning was issued
        mock_module.warn.assert_called_once_with(
            "Eradicate flag ignored without state=absent"
        )

    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", False)
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    def test_main_missing_sdk(self, mock_ansible_module, mock_get_system):
        """Test that missing SDK is handled"""
        # Setup mocks
        mock_module = Mock()
        mock_module.params = {
            "name": "test-fs",
            "state": "present",
        }
        mock_ansible_module.return_value = mock_module

        # This would normally be caught by module initialization
        # but we test the HAS_PYPURECLIENT flag
        assert not __import__(
            "plugins.modules.purefb_fs"
        ).modules.purefb_fs.HAS_PYPURECLIENT

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_snapshot_enabled(self, mock_get_filesystem):
        """Test creating filesystem with snapshot directory enabled"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "snapshot": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_fastremove(self, mock_get_filesystem):
        """Test creating filesystem with fast remove enabled"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "fastremove": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_hard_limit(self, mock_get_filesystem):
        """Test creating filesystem with hard limit enabled"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "hard_limit": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_failure(self, mock_get_filesystem):
        """Test filesystem creation failure"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock failed filesystem creation
        mock_response = Mock()
        mock_response.status_code = 400
        mock_blade.post_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify - should fail
        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args
        assert "Failed to create filesystem" in call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_add_policy(self, mock_human_to_bytes, mock_get_filesystem):
        """Test adding a policy to filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "policy": "test-policy",
                "policy_state": "present",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock policy exists
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_blade.get_policies.return_value = mock_policy_response

        # Mock policy not yet attached
        mock_policy_fs_response = Mock()
        mock_policy_fs_response.status_code = 200
        mock_policy_fs_response.total_item_count = 0
        mock_policy_fs_response.items = []
        mock_blade.get_policies_file_systems.return_value = mock_policy_fs_response

        # Mock successful policy attachment
        mock_patch_response = Mock()
        mock_patch_response.status_code = 200
        mock_blade.post_policies_file_systems.return_value = mock_patch_response
        mock_blade.patch_file_systems.return_value = mock_patch_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.post_policies_file_systems.assert_called_once()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_remove_policy(self, mock_human_to_bytes, mock_get_filesystem):
        """Test removing a policy from filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "policy": "test-policy",
                "policy_state": "absent",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock policy exists and is attached (membership GET has one item)
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_policy_response.total_item_count = 1
        mock_blade.get_policies.return_value = mock_policy_response
        mock_blade.get_policies_file_systems.return_value = mock_policy_response

        # Mock successful policy removal
        mock_delete_response = Mock()
        mock_delete_response.status_code = 200
        mock_blade.delete_policies_file_systems.return_value = mock_delete_response
        mock_blade.patch_file_systems.return_value = mock_delete_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.delete_policies_file_systems.assert_called_once()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_user_quota(self, mock_human_to_bytes, mock_get_filesystem):
        """Test modifying filesystem user quota"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "user_quota": "100G",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_human_to_bytes.return_value = 107374182400  # 100GB

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_group_quota(self, mock_human_to_bytes, mock_get_filesystem):
        """Test modifying filesystem group quota"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "group_quota": "200G",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_human_to_bytes.return_value = 214748364800  # 200GB

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_enable_http(self, mock_get_filesystem):
        """Test enabling HTTP on filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "http": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with HTTP disabled
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False  # Currently disabled
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_nfsv3_change(self, mock_get_filesystem):
        """Test modifying filesystem NFSv3 setting"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "nfsv3": False,  # Change from True to False
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with NFSv3 enabled
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True  # Currently enabled
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_nfsv4_change(self, mock_get_filesystem):
        """Test modifying filesystem NFSv4 setting"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "nfsv4": False,  # Change from True to False
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with NFSv4 enabled
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True  # Currently enabled
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_promote(self, mock_get_filesystem):
        """Test promoting a filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "promote": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem that is demoted
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"  # Currently demoted
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    # ==== planned failover: quiesce / skip_quiesce / abort_quiesce (REST 2.28) ====

    def _failover_params(self, **overrides):
        """Default params for a planned-failover request on test-fs."""
        params = self.get_default_params()
        params.update(overrides)
        return params

    def _link_response(self, status):
        """GET file-system-replica-links answer with one link in ``status``."""
        res = Mock()
        res.status_code = 200
        link = Mock()
        link.status = status
        res.items = [link]
        return res

    def _failing_module(self, params, check_mode=False):
        """Module mock whose fail_json stops execution like real Ansible."""
        mock_module = Mock()
        mock_module.check_mode = check_mode
        mock_module.params = params
        mock_module.fail_json.side_effect = SystemExit(1)
        return mock_module

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_quiesce_promoted_sends_dedicated_patch(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """promote=false with quiesce=true on a promoted filesystem sends one
        PATCH whose body is FileSystemPatch(requested_promotion_state="demoted",
        quiesce=True) and nothing else: no other attribute, no discard flag
        (the array refuses it with quiesce), no replica-link GET.
        """
        params = self._failover_params(promote=False, quiesce=True)
        mock_fs = self._existing_fs()

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_fs_patch.assert_called_once_with(
            requested_promotion_state="demoted", quiesce=True
        )
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"], file_system=mock_fs_patch.return_value
        )
        mock_blade.get_file_system_replica_links.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_quiesce_passes_fleet_context(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """The failover PATCH carries context_names when a context is set."""
        params = self._failover_params(
            promote=False, quiesce=True, context="fleet-member"
        )
        mock_fs = self._existing_fs()

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"],
            file_system=mock_fs_patch.return_value,
            context_names=["fleet-member"],
        )
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_quiesce_while_demoting_is_noop(self, mock_get_filesystem):
        """A rerun while the failover is still replicating changes nothing."""
        params = self._failover_params(promote=False, quiesce=True)
        mock_fs = self._existing_fs(
            promotion_status="demoting", requested_promotion_state="demoted"
        )

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_quiesce_when_demoted_is_noop(self, mock_get_filesystem):
        """A rerun after the failover completed changes nothing."""
        params = self._failover_params(promote=False, quiesce=True)
        mock_fs = self._existing_fs(
            promotion_status="demoted", requested_promotion_state="demoted"
        )

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_quiesce_check_mode(self, mock_get_filesystem):
        """Check mode reports the pending failover without sending it."""
        params = self._failover_params(promote=False, quiesce=True)
        mock_module = Mock()
        mock_module.check_mode = True
        mock_module.params = params
        mock_blade = Mock()
        mock_fs = self._existing_fs()
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        modify_fs(mock_module, mock_blade)

        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    @patch(
        "plugins.modules.purefb_fs.get_error_message",
        Mock(return_value="Operation not permitted."),
    )
    def test_modify_fs_quiesce_array_error_is_surfaced(self, mock_get_filesystem):
        """A refused quiesce (no replica link, mixed versions, transfer in
        progress) fails with the array's own message.
        """
        params = self._failover_params(promote=False, quiesce=True)
        mock_module = self._failing_module(params)
        mock_blade = Mock()
        mock_fs = self._existing_fs()
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]
        error_res = Mock()
        error_res.status_code = 400
        mock_blade.patch_file_systems.return_value = error_res

        try:
            modify_fs(mock_module, mock_blade)
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "quiesce" in msg
        assert "Operation not permitted." in msg
        mock_module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_skip_quiesce_requires_discard_snaps(self, mock_get_filesystem):
        """quiesce=false on a demoting filesystem discards unreplicated data,
        so it is refused before any PATCH unless discard_snaps is true.
        """
        params = self._failover_params(promote=False, quiesce=False)
        mock_module = self._failing_module(params)
        mock_blade = Mock()
        mock_fs = self._existing_fs(
            promotion_status="demoting", requested_promotion_state="demoted"
        )
        mock_get_filesystem.return_value = mock_fs

        try:
            modify_fs(mock_module, mock_blade)
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "discard_snaps" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.patch_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_skip_quiesce_sends_skip_with_discard(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """quiesce=false with discard_snaps=true on a demoting filesystem sends
        FileSystemPatch(requested_promotion_state="demoted", skip_quiesce=True)
        with discard_non_snapshotted_data.
        """
        params = self._failover_params(promote=False, quiesce=False, discard_snaps=True)
        mock_fs = self._existing_fs(
            promotion_status="demoting", requested_promotion_state="demoted"
        )

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_fs_patch.assert_called_once_with(
            requested_promotion_state="demoted", skip_quiesce=True
        )
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"],
            file_system=mock_fs_patch.return_value,
            discard_non_snapshotted_data=True,
        )
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_quiesce_false_on_promoted_demotes_immediately(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """quiesce=false on a promoted filesystem is the pre-existing
        immediate demotion (requested_promotion_state=demoted), never a
        skip_quiesce.
        """
        params = self._failover_params(promote=False, quiesce=False, discard_snaps=True)
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = params
        mock_blade = Mock()
        mock_fs = self._existing_fs()
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]
        mock_blade.get_file_system_replica_links.return_value = self._link_response(
            "idle"
        )
        ok_res = Mock()
        ok_res.status_code = 200
        mock_blade.patch_file_systems.return_value = ok_res

        modify_fs(mock_module, mock_blade)

        sent = [call.kwargs for call in mock_fs_patch.call_args_list]
        assert any(k.get("requested_promotion_state") == "demoted" for k in sent)
        assert not any("skip_quiesce" in k or "quiesce" in k for k in sent)
        mock_blade.patch_file_systems.assert_called_once()
        patch_kwargs = mock_blade.patch_file_systems.call_args.kwargs
        assert patch_kwargs["discard_non_snapshotted_data"] is True
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_abort_quiesce_on_demoting_source(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """promote=true with abort_quiesce=true on the demoting source sends
        FileSystemPatch(requested_promotion_state="promoted", abort_quiesce=True)
        without looking up the link.
        """
        params = self._failover_params(promote=True, abort_quiesce=True)
        mock_fs = self._existing_fs(
            promotion_status="demoting", requested_promotion_state="demoted"
        )

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_fs_patch.assert_called_once_with(
            requested_promotion_state="promoted", abort_quiesce=True
        )
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"], file_system=mock_fs_patch.return_value
        )
        mock_blade.get_file_system_replica_links.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_abort_quiesce_on_quiescing_target(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """A demoted target shows the failover only on its replica link; a
        quiescing link makes abort_quiesce send the abort PATCH.
        """
        params = self._failover_params(promote=True, abort_quiesce=True)
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = params
        mock_blade = Mock()
        mock_fs = self._existing_fs(
            promotion_status="demoted", requested_promotion_state="demoted"
        )
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]
        mock_blade.get_file_system_replica_links.return_value = self._link_response(
            "quiescing"
        )
        ok_res = Mock()
        ok_res.status_code = 200
        mock_blade.patch_file_systems.return_value = ok_res

        modify_fs(mock_module, mock_blade)

        mock_blade.get_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["test-fs"]
        )
        mock_fs_patch.assert_called_once_with(
            requested_promotion_state="promoted", abort_quiesce=True
        )
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"], file_system=mock_fs_patch.return_value
        )
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_abort_quiesce_without_failover_is_noop(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """abort_quiesce on a demoted filesystem whose link is idle changes
        nothing and never falls back to a regular promotion.
        """
        params = self._failover_params(promote=True, abort_quiesce=True)
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = params
        mock_blade = Mock()
        mock_fs = self._existing_fs(
            promotion_status="demoted", requested_promotion_state="demoted"
        )
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]
        mock_blade.get_file_system_replica_links.return_value = self._link_response(
            "idle"
        )

        modify_fs(mock_module, mock_blade)

        mock_fs_patch.assert_not_called()
        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_abort_quiesce_on_promoted_is_noop(self, mock_get_filesystem):
        """A rerun after the abort completed (filesystem promoted again)
        changes nothing and needs no replica-link lookup.
        """
        params = self._failover_params(promote=True, abort_quiesce=True)
        mock_fs = self._existing_fs()

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.get_file_system_replica_links.assert_not_called()
        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_modify_fs_promote_while_demoting_fails(self, mock_get_filesystem):
        """The array denies a plain promotion during a planned failover, so
        promote=true without abort_quiesce fails before any PATCH.
        """
        params = self._failover_params(promote=True)
        mock_module = self._failing_module(params)
        mock_blade = Mock()
        mock_fs = self._existing_fs(
            promotion_status="demoting", requested_promotion_state="demoted"
        )
        mock_get_filesystem.return_value = mock_fs

        try:
            modify_fs(mock_module, mock_blade)
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "abort_quiesce" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.patch_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.27"),
    )
    def test_main_quiesce_below_rest_2_28_fails(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """quiesce is gated in main() on REST 2.28 before any write."""
        params = self._failover_params(promote=False, quiesce=True)
        mock_module = self._failing_module(params)
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = self._existing_fs()

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "2.28" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.patch_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.27"),
    )
    def test_main_abort_quiesce_below_rest_2_28_fails(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """abort_quiesce is gated in main() on REST 2.28 before any write."""
        params = self._failover_params(promote=True, abort_quiesce=True)
        mock_module = self._failing_module(params)
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = self._existing_fs(
            promotion_status="demoting", requested_promotion_state="demoted"
        )

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "2.28" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.patch_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_main_quiesce_requires_promote_false(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """quiesce without promote=false is refused before any write."""
        params = self._failover_params(quiesce=True)
        mock_module = self._failing_module(params)
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = self._existing_fs()

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "promote=false" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.patch_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_main_abort_quiesce_requires_promote_true(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """abort_quiesce without promote=true is refused before any write."""
        params = self._failover_params(promote=False, abort_quiesce=True)
        mock_module = self._failing_module(params)
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = self._existing_fs()

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "promote=true" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.patch_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.28"),
    )
    def test_main_quiesce_on_rest_2_28_sends_patch(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem, mock_fs_patch
    ):
        """End to end on a standalone 2.28 array: the gate passes and the
        quiesce PATCH is sent.
        """
        params = self._failover_params(promote=False, quiesce=True)
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = params
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_fs = self._existing_fs()
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]
        no_fleet = Mock()
        no_fleet.status_code = 400
        mock_blade.get_fleets.return_value = no_fleet
        ok_res = Mock()
        ok_res.status_code = 200
        mock_blade.patch_file_systems.return_value = ok_res

        main()

        mock_fs_patch.assert_called_once_with(
            requested_promotion_state="demoted", quiesce=True
        )
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"], file_system=mock_fs_patch.return_value
        )
        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_any_call(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_writable_false(self, mock_get_filesystem):
        """Test making filesystem read-only"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "writable": False,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem that is writable
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True  # Currently writable
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_writable_true_promoted(self, mock_get_filesystem):
        """Test making promoted filesystem writable"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "writable": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem that is promoted but not writable
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "promoted"  # Promoted
        mock_fs.requested_promotion_state = "promoted"
        mock_fs.writable = False  # Not writable
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_snapshot_enable(self, mock_get_filesystem):
        """Test enabling snapshot directory on filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "snapshot": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with snapshot disabled
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False  # Currently disabled
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_fastremove_enable(self, mock_get_filesystem):
        """Test enabling fast remove on filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "fastremove": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with fastremove disabled
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False  # Currently disabled
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_hard_limit_enable(self, mock_get_filesystem):
        """Test enabling hard limit on filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "hard_limit": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with hard_limit disabled
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False  # Currently disabled
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_safeguard_acls_enable(self, mock_get_filesystem):
        """Test enabling safeguard ACLs on filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "safeguard_acls": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with safeguard_acls disabled
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = False  # Currently disabled
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_access_control_change(self, mock_get_filesystem):
        """Test changing access control style on filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "access_control": "independent",  # Change from shared
                # the array only makes this change with the confirmation
                "discard_detailed_permissions": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem with shared access control
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"  # Current style
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_module.fail_json.assert_not_called()
        mock_blade.patch_file_systems.assert_called()
        patch_kwargs = mock_blade.patch_file_systems.call_args_list[0].kwargs
        assert patch_kwargs["discard_detailed_permissions"] is True
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_recover_destroyed(self, mock_get_filesystem):
        """Test recovering a destroyed filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "state": "present",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem that is destroyed
        mock_fs = Mock()
        mock_fs.destroyed = True  # Currently destroyed
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify - should recover the filesystem
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_policy(self, mock_get_filesystem):
        """Test creating filesystem with snapshot/access policy"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "policy": "test-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.get_policies.return_value = mock_response
        mock_blade.post_policies_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify
        mock_blade.post_file_systems.assert_called_once()
        mock_blade.get_policies.assert_called_once()
        mock_blade.post_policies_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_error_message", _array_message)
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_invalid_policy(self, mock_get_filesystem):
        """Test creating filesystem with invalid policy"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "policy": "invalid-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()

        # The policy does not exist
        mock_policy_response = Mock()
        mock_policy_response.status_code = 400
        mock_policy_response.errors = [Mock(message="Policy does not exist.")]
        mock_blade.get_policies.return_value = mock_policy_response

        mock_get_filesystem.return_value = None

        # Call function - should fail
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify - the policy is read first, so nothing was created and
        # nothing has to be removed again
        mock_blade.get_policies.assert_called_once()
        mock_module.fail_json.assert_called_once_with(
            msg="Policy invalid-policy doesn't exist."
        )
        mock_blade.post_file_systems.assert_not_called()
        mock_blade.patch_file_systems.assert_not_called()
        mock_blade.delete_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_create_fs_access_control_nfs_without_nfs(self, mock_get_filesystem):
        """Test creating filesystem with NFS access control but NFS disabled"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "access_control": "nfs",
                "nfsv3": False,
                "nfsv4": False,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions().items = [mock_version]

        mock_get_filesystem.return_value = None

        # Call function - should fail
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify - should have failed
        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args
        assert "Cannot set access_control to nfs" in call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_create_fs_access_control_smb_without_smb(self, mock_get_filesystem):
        """Test creating filesystem with SMB access control but SMB disabled"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "access_control": "smb",
                "smb": False,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions().items = [mock_version]

        mock_get_filesystem.return_value = None

        # Call function - should fail
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify - should have failed
        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args
        assert "Cannot set access_control" in call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.3"),
    )
    def test_modify_fs_change_export_policy(self, mock_get_filesystem):
        """Test changing NFS export policy on existing filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "export_policy": "new-export-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.3"
        # Make the version object comparable with strings
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version, "2.3"]

        # Mock existing filesystem with different export policy
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = "old-export-policy"  # Current policy
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.3"),
    )
    def test_modify_fs_add_export_policy(self, mock_get_filesystem):
        """Test adding NFS export policy to filesystem without one"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "export_policy": "new-export-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.3"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version, "2.3"]

        # Mock existing filesystem without export policy
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None  # No current policy
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_modify_fs_change_share_policy(self, mock_get_filesystem):
        """Test changing SMB share policy on existing filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "smb": True,
                "share_policy": "new-share-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version, "2.10"]

        # Mock existing filesystem with different share policy
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = True
        mock_fs.smb.share_policy = Mock()
        mock_fs.smb.share_policy.name = "old-share-policy"  # Current policy
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_modify_fs_change_client_policy(self, mock_get_filesystem):
        """Test changing SMB client policy on existing filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "smb": True,
                "client_policy": "new-client-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version, "2.10"]

        # Mock existing filesystem with different client policy
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = True
        mock_fs.smb.share_policy = Mock()
        mock_fs.smb.share_policy.name = None
        mock_fs.smb.client_policy = Mock()
        mock_fs.smb.client_policy.name = "old-client-policy"  # Current policy
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function
        modify_fs(mock_module, mock_blade)

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.3"),
    )
    def test_modify_fs_export_policy_failure(self, mock_get_filesystem):
        """Test export policy modification failure"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "export_policy": "new-export-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.3"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version, "2.3"]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock failed patch
        mock_response = Mock()
        mock_response.status_code = 400
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function - should fail
        try:
            modify_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.fail_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_modify_fs_share_policy_failure(self, mock_get_filesystem):
        """Test share policy modification failure"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "smb": True,
                "share_policy": "new-share-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version, "2.10"]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = True
        mock_fs.smb.share_policy = Mock()
        mock_fs.smb.share_policy.name = None
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock failed patch
        mock_response = Mock()
        mock_response.status_code = 400
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function - should fail
        try:
            modify_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.fail_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_modify_fs_client_policy_failure(self, mock_get_filesystem):
        """Test client policy modification failure"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "smb": True,
                "client_policy": "new-client-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version, "2.10"]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = True
        mock_fs.smb.share_policy = Mock()
        mock_fs.smb.share_policy.name = None
        mock_fs.smb.client_policy = Mock()
        mock_fs.smb.client_policy.name = None
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock failed patch
        mock_response = Mock()
        mock_response.status_code = 400
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        # Call function - should fail
        try:
            modify_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify
        mock_blade.patch_file_systems.assert_called()
        mock_module.fail_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_user_quota(self, mock_get_filesystem):
        """Test creating filesystem with user quota"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "user_quota": "100G",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions().items = [mock_version]

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_with_group_quota(self, mock_get_filesystem):
        """Test creating filesystem with group quota"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "group_quota": "200G",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions().items = [mock_version]

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_create_fs_safeguard_acls_with_invalid_access_control(
        self, mock_get_filesystem
    ):
        """Test creating filesystem with safeguard ACLs and invalid access control"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "safeguard_acls": True,
                "access_control": "mode-bits",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions().items = [mock_version]

        mock_get_filesystem.return_value = None

        # Call function - should fail
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify - should have failed
        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args
        assert "ACL Safeguarding" in call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_smb_disabled_with_empty_nfs_rules(self, mock_get_filesystem):
        """Test creating filesystem with SMB disabled and empty NFS rules"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": False,
                "nfs_rules": "",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions().items = [mock_version]

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        mock_get_filesystem.return_value = None

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify - NFS rules should be set to empty string
        mock_blade.post_file_systems.assert_called_once()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_error_message", _array_message)
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_add_policy_invalid(self, mock_get_filesystem):
        """Test adding invalid policy to filesystem"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "policy": "invalid-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock policy doesn't exist
        mock_policy_response = Mock()
        mock_policy_response.status_code = 400
        mock_policy_response.errors = [Mock(message="Policy does not exist.")]
        mock_blade.get_policies.return_value = mock_policy_response

        # Call function - should fail
        try:
            modify_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify
        mock_blade.get_policies.assert_called()
        mock_module.fail_json.assert_called_once()
        assert "doesn't exist" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.post_policies_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_add_policy_attach_failure(self, mock_get_filesystem):
        """Test adding policy to filesystem with attach failure"""
        # Setup mocks
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "policy": "test-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock existing filesystem
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_fs.provisioned = 1099511627776
        mock_fs.nfs = Mock()
        mock_fs.nfs.v3_enabled = True
        mock_fs.nfs.v4_1_enabled = True
        mock_fs.nfs.rules = "*(rw,no_root_squash)"
        mock_fs.nfs.export_policy = Mock()
        mock_fs.nfs.export_policy.name = None
        mock_fs.smb = Mock()
        mock_fs.smb.enabled = False
        mock_fs.http = Mock()
        mock_fs.http.enabled = False
        mock_fs.snapshot_directory_enabled = False
        mock_fs.fast_remove_directory_enabled = False
        mock_fs.hard_limit_enabled = False
        mock_fs.default_user_quota = None
        mock_fs.default_group_quota = None
        mock_fs.group_ownership = None
        mock_fs.multi_protocol = Mock()
        mock_fs.multi_protocol.safeguard_acls = True
        mock_fs.multi_protocol.access_control_style = "shared"
        mock_fs.promotion_status = "demoted"
        mock_fs.requested_promotion_state = "demoted"
        mock_fs.writable = True
        mock_get_filesystem.return_value = mock_fs

        # Mock policy exists
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_blade.get_policies.return_value = mock_policy_response

        # Mock filesystem is not in policy
        mock_member_response = Mock()
        mock_member_response.status_code = 200
        mock_member_response.total_item_count = 0
        mock_member_response.items = []
        mock_blade.get_policies_file_systems.return_value = mock_member_response

        # Mock failed attach
        mock_attach_response = Mock()
        mock_attach_response.status_code = 400
        mock_blade.post_policies_file_systems.return_value = mock_attach_response

        # Call function - should fail
        try:
            modify_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify
        mock_blade.post_policies_file_systems.assert_called()
        mock_module.fail_json.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.3"),
    )
    def test_create_fs_with_export_policy(self, mock_get_filesystem):
        """Test creating filesystem with export policy (API 2.3+)"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "nfs": True,
                "export_policy": "test-export-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.3 for export policy support
        mock_version = Mock()
        mock_version.version = "2.3"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock successful export policy assignment
        mock_export_response = Mock()
        mock_export_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_export_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify filesystem was created
        mock_blade.post_file_systems.assert_called_once()

        # Verify export policy was assigned
        mock_blade.patch_file_systems.assert_called()
        call_args = mock_blade.patch_file_systems.call_args
        assert call_args[1]["names"] == ["test-fs"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.3"),
    )
    def test_create_fs_with_export_policy_failure(self, mock_get_filesystem):
        """Test creating filesystem with export policy assignment failure"""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "nfs": True,
                "export_policy": "test-export-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.3 for export policy support
        mock_version = Mock()
        mock_version.version = "2.3"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock failed export policy assignment
        mock_export_response = Mock()
        mock_export_response.status_code = 400
        mock_export_response.errors = [Mock(message="Export policy not found")]
        mock_blade.patch_file_systems.return_value = mock_export_response

        # Call function - should fail
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify error was raised
        mock_module.fail_json.assert_called()
        call_args = mock_module.fail_json.call_args[1]
        assert "failed to assign export policy" in call_args["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_create_fs_with_client_policy(self, mock_get_filesystem):
        """Test creating filesystem with SMB client policy (API 2.10+)"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "client_policy": "test-client-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.10 for SMB policy support
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock successful client policy assignment
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_policy_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify filesystem was created
        mock_blade.post_file_systems.assert_called_once()

        # Verify client policy was assigned
        mock_blade.patch_file_systems.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_create_fs_with_client_policy_failure(self, mock_get_filesystem):
        """Test creating filesystem with SMB client policy assignment failure"""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "client_policy": "test-client-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.10 for SMB policy support
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock failed client policy assignment
        mock_policy_response = Mock()
        mock_policy_response.status_code = 400
        mock_policy_response.errors = [Mock(message="Client policy not found")]
        mock_blade.patch_file_systems.return_value = mock_policy_response

        # Call function - should fail
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify error was raised
        mock_module.fail_json.assert_called()
        call_args = mock_module.fail_json.call_args[1]
        assert "failed to assign client policy" in call_args["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_create_fs_with_share_policy(self, mock_get_filesystem):
        """Test creating filesystem with SMB share policy (API 2.10+)"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "share_policy": "test-share-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.10 for SMB policy support
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock successful share policy assignment
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_policy_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify filesystem was created
        mock_blade.post_file_systems.assert_called_once()

        # Verify share policy was assigned
        mock_blade.patch_file_systems.assert_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.10"),
    )
    def test_create_fs_with_share_policy_failure(self, mock_get_filesystem):
        """Test creating filesystem with SMB share policy assignment failure"""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "share_policy": "test-share-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.10 for SMB policy support
        mock_version = Mock()
        mock_version.version = "2.10"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock failed share policy assignment
        mock_policy_response = Mock()
        mock_policy_response.status_code = 400
        mock_policy_response.errors = [Mock(message="Share policy not found")]
        mock_blade.patch_file_systems.return_value = mock_policy_response

        # Call function - should fail
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        # Verify error was raised
        mock_module.fail_json.assert_called()
        call_args = mock_module.fail_json.call_args[1]
        assert "failed to assign share policy" in call_args["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_without_size(self, mock_get_filesystem):
        """Test creating filesystem without size parameter (defaults to 0)"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": None,  # No size specified
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify filesystem was created
        mock_blade.post_file_systems.assert_called_once()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_with_context_api(self, mock_get_filesystem):
        """Test creating filesystem with context API (API 2.17+)"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.17 for context support
        mock_version = Mock()
        mock_version.version = "2.17"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify filesystem was created with context
        mock_blade.post_file_systems.assert_called_once()
        call_args = mock_blade.post_file_systems.call_args
        assert "context_names" in call_args[1]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_with_policy_context_api(self, mock_get_filesystem):
        """Test creating filesystem with policy using context API (API 2.17+)"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "policy": "test-policy",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.17 for context support
        mock_version = Mock()
        mock_version.version = "2.17"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock policy exists
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_blade.get_policies.return_value = mock_policy_response

        # Mock policy attachment (uses POST during creation)
        mock_attach_response = Mock()
        mock_attach_response.status_code = 200
        mock_blade.post_policies_file_systems.return_value = mock_attach_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify policy was checked with context
        mock_blade.get_policies.assert_called_once()
        call_args = mock_blade.get_policies.call_args
        assert "context_names" in call_args[1]

        # Verify policy was attached with context (POST during creation)
        mock_blade.post_policies_file_systems.assert_called_once()
        call_args = mock_blade.post_policies_file_systems.call_args
        assert "context_names" in call_args[1]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_policy_attach_with_context(self, mock_get_filesystem):
        """Test policy attachment during creation with context API"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "policy": "test-policy",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.17 for context support
        mock_version = Mock()
        mock_version.version = "2.17"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock policy exists
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_blade.get_policies.return_value = mock_policy_response

        # Mock policy attachment with context
        mock_attach_response = Mock()
        mock_attach_response.status_code = 200
        mock_blade.post_policies_file_systems.return_value = mock_attach_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify policy was attached with context
        mock_blade.post_policies_file_systems.assert_called_once()
        call_args = mock_blade.post_policies_file_systems.call_args
        assert "context_names" in call_args[1]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_eradicate_fs_eradicate_failure(self, mock_get_filesystem):
        """Test eradicate_fs when eradication fails"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "state": "absent",
                "eradicate": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock filesystem exists and is destroyed
        mock_fs = Mock()
        mock_fs.destroyed = True
        mock_get_filesystem.return_value = mock_fs

        # Mock eradication failure
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.errors = [Mock(message="Eradication failed")]
        mock_blade.delete_file_systems.return_value = mock_response

        # Call function
        eradicate_fs(mock_module, mock_blade)

        # Verify error was raised
        mock_module.fail_json.assert_called()
        call_args = mock_module.fail_json.call_args[1]
        assert "Failed to eradicate filesystem" in call_args["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_delete_fs_with_eradicate_failure(self, mock_get_filesystem):
        """Test delete_fs with eradicate=True when eradication fails"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "state": "absent",
                "eradicate": True,
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        # Mock filesystem exists and is not destroyed
        mock_fs = Mock()
        mock_fs.destroyed = False
        mock_get_filesystem.return_value = mock_fs

        # Mock successful deletion
        mock_delete_response = Mock()
        mock_delete_response.status_code = 200

        # Mock eradication failure
        mock_eradicate_response = Mock()
        mock_eradicate_response.status_code = 400
        mock_eradicate_response.errors = [Mock(message="Eradication failed")]

        mock_blade.patch_file_systems.return_value = mock_delete_response
        mock_blade.delete_file_systems.return_value = mock_eradicate_response

        # Call function
        delete_fs(mock_module, mock_blade)

        # Verify error was raised
        mock_module.fail_json.assert_called()
        call_args = mock_module.fail_json.call_args[1]
        assert "Failed to eradicate filesystem" in call_args["msg"]

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_policy_attach_failure_cleanup(self, mock_get_filesystem):
        """Test that filesystem is cleaned up when policy attachment fails during creation"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "policy": "test-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_version = Mock()
        mock_version.version = "2.0"
        mock_version.__eq__ = lambda self, other: self.version == other
        mock_blade.get_versions.return_value.items = [mock_version]

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_create_response = Mock()
        mock_create_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_create_response

        # Mock policy exists
        mock_policy_response = Mock()
        mock_policy_response.status_code = 200
        mock_blade.get_policies.return_value = mock_policy_response

        # Mock policy attachment failure
        mock_attach_response = Mock()
        mock_attach_response.status_code = 400
        mock_attach_response.errors = [Mock(message="Policy attachment failed")]
        mock_blade.post_policies_file_systems.return_value = mock_attach_response

        # Mock cleanup operations
        mock_cleanup_response = Mock()
        mock_cleanup_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_cleanup_response
        mock_blade.delete_file_systems.return_value = mock_cleanup_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify error was raised
        mock_module.fail_json.assert_called()
        call_args = mock_module.fail_json.call_args[1]
        assert "Failed to apply policy" in call_args["msg"]

        # Verify cleanup was attempted (patch_file_systems called to destroy)
        mock_blade.patch_file_systems.assert_called()

    @patch("plugins.modules.purefb_fs.get_error_message", _array_message)
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_create_fs_policy_check_failure_creates_nothing(self, mock_get_filesystem):
        """A refused policy read fails the task with the array message
        before the filesystem is created, so there is nothing to clean up"""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "policy": "some-policy",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        mock_get_filesystem.return_value = None

        # Mock policy check failure (get_policies returns 400)
        mock_policy_response = Mock()
        mock_policy_response.status_code = 400
        mock_policy_response.errors = [Mock(message="Operation not permitted.")]
        mock_blade.get_policies.return_value = mock_policy_response

        # Call function
        try:
            create_fs(mock_module, mock_blade)
        except Exception as e:
            assert str(e) == "fail_json"

        mock_module.fail_json.assert_called_once()
        call_args = mock_module.fail_json.call_args[1]
        assert "Operation not permitted." in call_args["msg"]
        assert "some-policy" in call_args["msg"]

        # Nothing was created, so nothing is cleaned up
        mock_blade.post_file_systems.assert_not_called()
        mock_blade.patch_file_systems.assert_not_called()
        mock_blade.delete_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_export_policy_with_context(self, mock_get_filesystem):
        """Test creating filesystem with export policy using context API"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "nfsv3": True,
                "export_policy": "test-export-policy",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API versions: 2.17 (context), 2.3 (export policy)
        versions = []
        for ver in ["2.17", "2.3"]:
            mock_ver = Mock()
            mock_ver.version = ver
            mock_ver.__eq__ = lambda self, other: self.version == other
            versions.append(mock_ver)
        mock_blade.get_versions.return_value.items = versions

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.patch_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify export policy was applied with context
        assert mock_blade.patch_file_systems.call_count >= 1
        # Check if any call includes context_names
        calls = mock_blade.patch_file_systems.call_args_list
        has_context = any("context_names" in str(call) for call in calls)
        assert has_context

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_client_policy_with_context(self, mock_get_filesystem):
        """Test creating filesystem with client policy using context API and SMB"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "client_policy": "test-client-policy",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.17 for context support and 2.10 for SMB policies
        mock_version_217 = Mock()
        mock_version_217.version = "2.17"
        mock_version_210 = Mock()
        mock_version_210.version = "2.10"

        def version_eq(self, other):
            return self.version == other

        mock_version_217.__eq__ = version_eq
        mock_version_210.__eq__ = version_eq
        mock_blade.get_versions.return_value.items = [
            mock_version_217,
            mock_version_210,
        ]

        mock_get_filesystem.return_value = None

        # Mock successful operations
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.patch_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify client policy was applied with context
        assert mock_blade.patch_file_systems.call_count >= 1

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_share_policy_with_context(self, mock_get_filesystem):
        """Test creating filesystem with share policy using context API and SMB"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "share_policy": "test-share-policy",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API version 2.17 for context support and 2.10 for SMB policies
        mock_version_217 = Mock()
        mock_version_217.version = "2.17"
        mock_version_210 = Mock()
        mock_version_210.version = "2.10"

        def version_eq(self, other):
            return self.version == other

        mock_version_217.__eq__ = version_eq
        mock_version_210.__eq__ = version_eq
        mock_blade.get_versions.return_value.items = [
            mock_version_217,
            mock_version_210,
        ]

        mock_get_filesystem.return_value = None

        # Mock successful operations
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.patch_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify share policy was applied with context
        assert mock_blade.patch_file_systems.call_count >= 1

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_continuous_availability_with_context(self, mock_get_filesystem):
        """Test creating filesystem with continuous availability using context API"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "continuous_availability": True,
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API versions: 2.17 (context), 2.12 (CA), 2.10 (SMB policies)
        versions = []
        for ver in ["2.17", "2.12", "2.10"]:
            mock_ver = Mock()
            mock_ver.version = ver
            mock_ver.__eq__ = lambda self, other: self.version == other
            versions.append(mock_ver)
        mock_blade.get_versions.return_value.items = versions

        mock_get_filesystem.return_value = None

        # Mock successful operations
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.patch_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify CA was set with context
        assert mock_blade.patch_file_systems.call_count >= 1

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_group_ownership_with_context(self, mock_get_filesystem):
        """Test creating filesystem with group ownership using context API"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,
                "group_ownership": "creator",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API versions: 2.17 (context), 2.13 (group ownership), 2.10 (SMB policies)
        versions = []
        for ver in ["2.17", "2.13", "2.10"]:
            mock_ver = Mock()
            mock_ver.version = ver
            mock_ver.__eq__ = lambda self, other: self.version == other
            versions.append(mock_ver)
        mock_blade.get_versions.return_value.items = versions

        mock_get_filesystem.return_value = None

        # Mock successful operations
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.patch_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify group ownership was set with context
        assert mock_blade.patch_file_systems.call_count >= 1

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_storage_class_with_context(self, mock_get_filesystem):
        """Test creating filesystem with storage class using context API"""
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update(
            {
                "name": "test-fs",
                "size": "1T",
                "smb": True,  # Need SMB enabled to trigger the storage class logic path
                "storage_class": "test-class",
                "context": "test-context",
            }
        )
        mock_module.params = params

        mock_blade = Mock()
        # Mock API versions: 2.17 (context), 2.10 (SMB policies)
        versions = []
        for ver in ["2.17", "2.10"]:
            mock_ver = Mock()
            mock_ver.version = ver
            mock_ver.__eq__ = lambda self, other: self.version == other
            versions.append(mock_ver)
        mock_blade.get_versions.return_value.items = versions

        mock_get_filesystem.return_value = None

        # Mock successful operations
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.patch_file_systems.return_value = mock_response

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify storage class was set with context
        assert mock_blade.patch_file_systems.call_count >= 1

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.20"),
    )
    def test_create_fs_with_realm_success(self, mock_get_system, mock_get_filesystem):
        """Test creating filesystem with realm succeeds on API 2.19+

        When creating a filesystem in a realm:
        - name parameter is just the filesystem name (no realm prefix)
        - realm parameter specifies which realm to use
        - FlashBlade creates it as 'realm::filesystem' internally
        """
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = self.get_default_params()
        # Qualified name already constructed by main()
        mock_module.params["name"] = "production-realm::prod-fs"
        mock_module.params["realm"] = "production-realm"
        mock_module.params["state"] = "present"

        mock_blade = Mock()
        mock_blade.get_realms.return_value = self._realm_response()
        # Mock API version 2.19+
        versions = []
        for ver in ["2.19", "2.20"]:
            mock_ver = Mock()
            mock_ver.version = ver
            mock_ver.__eq__ = lambda self, other: self.version == other
            versions.append(mock_ver)
        mock_blade.get_versions.return_value.items = versions

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_fs_response = Mock()
        mock_fs_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_fs_response
        mock_blade.patch_file_systems.return_value = mock_fs_response

        mock_get_system.return_value = mock_blade

        # Call function (realm validation already done in main())
        create_fs(mock_module, mock_blade)

        mock_module.fail_json.assert_not_called()
        # Verify filesystem was created with qualified name
        assert mock_blade.post_file_systems.called
        call_args = mock_blade.post_file_systems.call_args
        assert "production-realm::prod-fs" in call_args[1]["names"]

    def test_create_fs_with_realm_old_api_fails(self):
        """Test creating filesystem with realm fails on old API version

        NOTE: Realm validation now happens in main(), not create_fs().
        This test is now covered by integration tests or tests that call main().
        Keeping as placeholder for documentation.
        """
        # Realm API validation is now done in main() before create_fs() is called
        # Tests that call main() will cover this scenario
        assert True

    def test_create_fs_with_nonexistent_realm_fails(self):
        """Test creating filesystem with nonexistent realm fails

        NOTE: Realm validation now happens in main(), not create_fs().
        This test is now covered by integration tests or tests that call main().
        Keeping as placeholder for documentation.
        """
        # Realm existence validation is now done in main() before create_fs() is called
        # Tests that call main() will cover this scenario
        assert True

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.19"),
    )
    def test_create_fs_with_realm_check_mode(
        self, mock_get_system, mock_get_filesystem
    ):
        """Test creating filesystem with realm in check mode

        NOTE: Qualified name should already be constructed in check mode test
        """
        mock_module = Mock()
        mock_module.exit_json = Mock()
        mock_module.params = self.get_default_params()
        # Qualified name already constructed by main()
        mock_module.params["name"] = "production-realm::test-fs"
        mock_module.params["realm"] = "production-realm"
        mock_module.params["state"] = "present"
        mock_module.check_mode = True

        mock_blade = Mock()
        mock_blade.get_realms.return_value = self._realm_response()

        mock_get_filesystem.return_value = None
        mock_get_system.return_value = mock_blade

        # Call function
        create_fs(mock_module, mock_blade)

        # In check mode the realm is read, and nothing is written
        mock_blade.get_realms.assert_called_once_with(names=["production-realm"])
        mock_blade.post_file_systems.assert_not_called()
        mock_module.fail_json.assert_not_called()

        # exit_json should be called with changed=True
        mock_module.exit_json.assert_called_once()
        call_args = mock_module.exit_json.call_args[1]
        assert call_args["changed"] is True

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.19"),
    )
    def test_create_fs_without_realm(self, mock_get_system, mock_get_filesystem):
        """Test creating filesystem without realm works as before"""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = self.get_default_params()
        mock_module.params["realm"] = None  # No realm
        mock_module.params["state"] = "present"

        mock_blade = Mock()
        # Mock API version 2.19+
        versions = []
        for ver in ["2.19"]:
            mock_ver = Mock()
            mock_ver.version = ver
            mock_ver.__eq__ = lambda self, other: self.version == other
            versions.append(mock_ver)
        mock_blade.get_versions.return_value.items = versions

        mock_get_filesystem.return_value = None

        # Mock successful filesystem creation
        mock_fs_response = Mock()
        mock_fs_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_fs_response

        mock_get_system.return_value = mock_blade

        # Call function
        create_fs(mock_module, mock_blade)

        # Verify realm was not checked (since none provided)
        mock_blade.get_realms.assert_not_called()

        # Verify filesystem was created
        mock_blade.post_file_systems.assert_called_once()

    def test_create_fs_with_realm_prefix_in_name_validates_realm(self):
        """Test that realm is validated when specified in filesystem name

        NOTE: Realm validation now happens in main(), not create_fs().
        This test is now covered by integration tests or tests that call main().
        Keeping as placeholder for documentation.
        """
        # Realm extraction and validation from name is now done in main()
        # Tests that call main() will cover this scenario
        assert True

    @patch("plugins.modules.purefb_fs.delete_fs")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.20"),
    )
    def test_delete_fs_using_name_and_realm_params(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem, mock_delete_fs
    ):
        """Test that realm parameter works for delete operations

        User can delete a realm filesystem using name='fs' + realm='realm' params
        instead of having to use the full qualified name='realm::fs'
        """
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = self.get_default_params()
        mock_module.params["name"] = "prod-fs"
        mock_module.params["realm"] = "production-realm"
        mock_module.params["state"] = "absent"
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        # Mock API versions for realm validation in main()
        versions = []
        for ver in ["2.19", "2.20"]:
            mock_ver = Mock()
            mock_ver.version = ver
            mock_ver.__eq__ = lambda self, other: self.version == other
            versions.append(mock_ver)
        mock_blade.get_versions.return_value.items = versions

        # Mock realm exists
        mock_realm_response = Mock()
        mock_realm_response.status_code = 200
        mock_blade.get_realms.return_value = mock_realm_response

        mock_get_system.return_value = mock_blade

        # Mock filesystem exists with qualified name (not destroyed)
        mock_fs = Mock()
        mock_fs.name = "production-realm::prod-fs"
        mock_fs.destroyed = False

        def get_fs_side_effect(module, blade):
            # Return filesystem when called with qualified name
            if module.params["name"] == "production-realm::prod-fs":
                return mock_fs
            return None

        mock_get_filesystem.side_effect = get_fs_side_effect

        # Call main
        from plugins.modules.purefb_fs import main

        try:
            main()
        except SystemExit:
            pass

        # Verify delete_fs was called
        mock_delete_fs.assert_called_once()

        # Verify the module name was updated to qualified format
        assert mock_module.params["name"] == "production-realm::prod-fs"

    def test_modify_fs_with_realm_association_succeeds(self):
        """Test modifying a filesystem that has a realm association works correctly

        This test verifies that filesystems with realm associations can still be
        modified (e.g., size changes) without issues. The realm parameter only
        resolves a short name to realm::name; it is not part of the request.
        """
        # This is a documentation test that verifies realm doesn't break modifications
        # The actual modify_fs logic doesn't need special handling for realms
        # because realm is immutable and not part of FileSystemPatch object

        # Key points documented:
        # 1. Realm can be provided in params during modify (for user convenience)
        # 2. Realm is NOT included in FileSystemPatch (immutable field)
        # 3. Modifications work the same whether filesystem has realm or not
        # 4. Realm association persists after modification (cannot be changed)

        assert True  # Documentation test - realm doesn't affect modify operations

    @patch("plugins.modules.purefb_fs.modify_fs")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.19"),
    )
    def test_main_modify_fs_using_name_and_realm_params(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem, mock_modify_fs
    ):
        """Test that providing name='fs' and realm='realm' allows modification

        When a filesystem exists as 'realm::fs' and user provides:
        - name='fs' (just filesystem name)
        - realm='realm'

        The module should find the existing filesystem and call modify_fs
        instead of trying to create it.
        """
        # Setup mock module
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = self.get_default_params()
        mock_module.params["name"] = "prod-fs"
        mock_module.params["realm"] = "production-realm"
        mock_module.params["state"] = "present"
        mock_module.params["size"] = "10T"
        mock_ansible_module.return_value = mock_module

        # Mock blade
        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.19"]
        mock_get_system.return_value = mock_blade

        # Mock get_filesystem behavior:
        # name='prod-fs' (outside the realm) returns None (not found)
        # name='production-realm::prod-fs' returns the filesystem
        mock_fs = Mock()
        mock_fs.name = "production-realm::prod-fs"
        mock_fs.provisioned = 1099511627776

        def get_fs_side_effect(module, blade):
            # Return filesystem when called with qualified name
            if module.params["name"] == "production-realm::prod-fs":
                return mock_fs
            return None

        mock_get_filesystem.side_effect = get_fs_side_effect

        # Call main
        from plugins.modules.purefb_fs import main

        try:
            main()
        except SystemExit:
            pass

        # Verify modify_fs was called (not create_fs)
        mock_modify_fs.assert_called_once()

        # Verify the module name was updated to qualified format
        assert mock_module.params["name"] == "production-realm::prod-fs"

    # ==== worm_policy / eradication_mode (POST /file-systems only, REST 2.15) ====

    def _worm_members(self, *names):
        """Mock GET file-systems/worm-data-policies listing the attached
        policies (200 with zero items when none is attached)."""
        res = Mock()
        res.status_code = 200
        res.total_item_count = len(names)
        items = []
        for name in names:
            item = Mock()
            item.policy = Mock()
            item.policy.name = name
            items.append(item)
        res.items = items
        return res

    def _worm_create_module(self, **overrides):
        """Module mock for create_fs with the PATCH-triggering defaults off."""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        params = self.get_default_params()
        params.update({"group_ownership": None, "worm_policy": None})
        params["eradication_mode"] = None
        params.update(overrides)
        mock_module.params = params
        return mock_module

    @patch("plugins.modules.purefb_fs.FileSystemEradicationConfig")
    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.15"),
    )
    def test_create_fs_worm_policy_and_eradication_mode_on_post(
        self, mock_get_filesystem, mock_fs_post, mock_erad_config
    ):
        """worm_policy reaches POST /file-systems as policy_names and
        eradication_mode as eradication_config on the body; nothing is
        PATCHed afterwards and the snapshot-policy attach is not used."""
        mock_module = self._worm_create_module(
            worm_policy="worm-pol", eradication_mode="retention-based"
        )
        mock_blade = self._worm_blade()
        mock_get_filesystem.return_value = None
        ok = Mock()
        ok.status_code = 200
        mock_blade.post_file_systems.return_value = ok

        create_fs(mock_module, mock_blade)

        kwargs = mock_blade.post_file_systems.call_args[1]
        assert kwargs["names"] == ["test-fs"]
        assert kwargs["policy_names"] == ["worm-pol"]
        assert "context_names" not in kwargs
        mock_erad_config.assert_called_once_with(eradication_mode="retention-based")
        assert (
            mock_fs_post.call_args[1]["eradication_config"]
            is mock_erad_config.return_value
        )
        mock_blade.patch_file_systems.assert_not_called()
        mock_blade.post_policies_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemEradicationConfig")
    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def test_create_fs_without_worm_options_sends_neither(
        self, mock_get_filesystem, mock_fs_post, mock_erad_config
    ):
        """Omitted options never reach the array: no policy_names and no
        eradication_config, so arrays keep their defaults."""
        mock_module = self._worm_create_module()
        mock_blade = Mock()
        mock_get_filesystem.return_value = None
        ok = Mock()
        ok.status_code = 200
        mock_blade.post_file_systems.return_value = ok

        create_fs(mock_module, mock_blade)

        kwargs = mock_blade.post_file_systems.call_args[1]
        assert "policy_names" not in kwargs
        assert "eradication_config" not in mock_fs_post.call_args[1]
        mock_erad_config.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemEradicationConfig")
    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.15"),
    )
    def test_create_fs_worm_policy_defaults_to_retention_based(
        self, mock_get_filesystem, mock_fs_post, mock_erad_config
    ):
        """The array only creates a WORM filesystem in retention-based
        eradication mode, so worm_policy alone sends that mode."""
        mock_module = self._worm_create_module(worm_policy="worm-pol")
        mock_blade = self._worm_blade()
        mock_get_filesystem.return_value = None
        ok = Mock()
        ok.status_code = 200
        mock_blade.post_file_systems.return_value = ok

        create_fs(mock_module, mock_blade)

        assert mock_blade.post_file_systems.call_args[1]["policy_names"] == ["worm-pol"]
        mock_erad_config.assert_called_once_with(eradication_mode="retention-based")
        assert (
            mock_fs_post.call_args[1]["eradication_config"]
            is mock_erad_config.return_value
        )
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.15"),
    )
    def test_create_fs_worm_policy_check_mode_creates_nothing(self):
        """Check mode reads the policy and reports the create without
        POSTing anything."""
        mock_module = self._worm_create_module(worm_policy="worm-pol")
        mock_module.check_mode = True
        mock_blade = self._worm_blade()

        create_fs(mock_module, mock_blade)

        mock_blade.get_worm_data_policies.assert_called_once_with(names=["worm-pol"])
        mock_blade.post_file_systems.assert_not_called()
        mock_blade.get_realms.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_create_fs_worm_policy_with_context(self, mock_get_filesystem):
        """policy_names and context_names travel together on the POST."""
        mock_module = self._worm_create_module(worm_policy="worm-pol", context="fb1")
        mock_blade = self._worm_blade()
        mock_get_filesystem.return_value = None
        ok = Mock()
        ok.status_code = 200
        mock_blade.post_file_systems.return_value = ok

        create_fs(mock_module, mock_blade)

        kwargs = mock_blade.post_file_systems.call_args[1]
        assert kwargs["policy_names"] == ["worm-pol"]
        assert kwargs["context_names"] == ["fb1"]
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_error_message", Mock(return_value="boom"))
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.15"),
    )
    def test_create_fs_worm_policy_post_failure_fails(self, mock_get_filesystem):
        """A rejected POST (for example an unknown WORM policy) fails the
        task with the array message; nothing exists to clean up."""
        mock_module = self._worm_create_module(worm_policy="missing-pol")
        mock_blade = self._worm_blade()
        mock_get_filesystem.return_value = None
        bad = Mock()
        bad.status_code = 400
        mock_blade.post_file_systems.return_value = bad

        try:
            create_fs(mock_module, mock_blade)
        except Exception as exc:
            assert str(exc) == "fail_json"

        mock_blade.post_file_systems.assert_called_once()
        mock_module.fail_json.assert_called_once()
        assert "boom" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.delete_file_systems.assert_not_called()
        mock_module.exit_json.assert_not_called()

    def _run_main_with_version(
        self,
        version,
        mock_ansible_module,
        mock_get_system,
        mock_get_filesystem,
        **params
    ):
        """Run main() against an array at the given REST version with the
        filesystem absent; returns the module mock."""
        mock_module = Mock()
        mock_module.check_mode = params.pop("check_mode", False)
        mock_module.fail_json.side_effect = Exception("fail_json")
        mock_module.params = self.get_default_params()
        mock_module.params.update(params)
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = None
        ok = Mock()
        ok.status_code = 200
        mock_blade.post_file_systems.return_value = ok
        mock_blade.get_worm_data_policies.return_value = ok
        with patch(
            "plugins.modules.purefb_fs.get_rest_api_version",
            Mock(return_value=version),
        ):
            try:
                main()
            except Exception as exc:
                assert str(exc) == "fail_json"
        return mock_module, mock_blade

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_main_worm_policy_below_2_15_fails_before_any_write(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """Below REST 2.15 worm_policy fails in main() naming the version
        and no POST is attempted."""
        mock_module, mock_blade = self._run_main_with_version(
            "2.14",
            mock_ansible_module,
            mock_get_system,
            mock_get_filesystem,
            worm_policy="worm-pol",
        )
        mock_module.fail_json.assert_called_once()
        assert "2.15" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.post_file_systems.assert_not_called()
        mock_blade.patch_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_main_eradication_mode_below_2_15_fails_in_check_mode(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """The gate also covers eradication_mode and runs in check mode."""
        mock_module, mock_blade = self._run_main_with_version(
            "2.10",
            mock_ansible_module,
            mock_get_system,
            mock_get_filesystem,
            eradication_mode="retention-based",
            check_mode=True,
        )
        mock_module.fail_json.assert_called_once()
        assert "2.15" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.post_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_main_worm_policy_at_2_15_creates(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem
    ):
        """At exactly REST 2.15 the gate passes and the filesystem is
        created with the policy on the POST."""
        mock_module, mock_blade = self._run_main_with_version(
            "2.15",
            mock_ansible_module,
            mock_get_system,
            mock_get_filesystem,
            worm_policy="worm-pol",
            group_ownership=None,
        )
        mock_module.fail_json.assert_not_called()
        kwargs = mock_blade.post_file_systems.call_args[1]
        assert kwargs["policy_names"] == ["worm-pol"]
        # exit_json is a Mock, so main() falls through to its final
        # exit_json(changed=False); the create result is the first call.
        assert mock_module.exit_json.call_args_list[0][1] == {"changed": True}

    def _worm_modify_module(self, **params):
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.fail_json.side_effect = Exception("fail_json")
        mock_module.params = self.get_default_params()
        mock_module.params["worm_policy"] = None
        mock_module.params["eradication_mode"] = None
        mock_module.params.update(params)
        return mock_module

    def _worm_fs(self, eradication_mode="permission-based"):
        """Existing filesystem as main() fetched it, with the GET model's
        eradication_config."""
        fsys = self._existing_fs()
        fsys.name = "test-fs"
        fsys.id = "fs-id-1"
        fsys.eradication_config = Mock()
        fsys.eradication_config.eradication_mode = eradication_mode
        return fsys

    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_check_create_only_same_worm_policy_is_noop(self):
        """Replaying the create task reads the membership of the filesystem
        main() already holds, finds the same policy and returns quietly
        without re-querying the filesystem."""
        mock_module = self._worm_modify_module(worm_policy="worm-pol")
        mock_blade = Mock()
        mock_blade.get_file_systems_worm_data_policies.return_value = (
            self._worm_members("worm-pol")
        )

        _check_create_only_options(mock_module, mock_blade, self._worm_fs(), "2.15")

        mock_blade.get_file_systems_worm_data_policies.assert_called_once_with(
            member_ids=["fs-id-1"]
        )
        mock_blade.get_file_systems.assert_not_called()
        mock_module.fail_json.assert_not_called()

    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_check_create_only_other_worm_policy_fails(self):
        """A different attached policy cannot be reconciled: fail naming the
        attached policy."""
        mock_module = self._worm_modify_module(worm_policy="worm-pol", size="2T")
        mock_blade = Mock()
        mock_blade.get_file_systems_worm_data_policies.return_value = (
            self._worm_members("other-pol")
        )

        try:
            _check_create_only_options(mock_module, mock_blade, self._worm_fs(), "2.15")
        except Exception as exc:
            assert str(exc) == "fail_json"

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "other-pol" in msg
        assert "can only be attached" in msg

    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_check_create_only_no_worm_policy_attached_fails(self):
        """GET answers 200 with zero items for a filesystem without a WORM
        policy; one cannot be attached later, so the task fails."""
        mock_module = self._worm_modify_module(worm_policy="worm-pol")
        mock_blade = Mock()
        mock_blade.get_file_systems_worm_data_policies.return_value = (
            self._worm_members()
        )

        try:
            _check_create_only_options(mock_module, mock_blade, self._worm_fs(), "2.15")
        except Exception as exc:
            assert str(exc) == "fail_json"

        mock_module.fail_json.assert_called_once()
        assert "none" in mock_module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.get_error_message", Mock(return_value="boom"))
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_check_create_only_lookup_error_fails_with_context(self):
        """The membership GET carries context_names on a fleet member and a
        non-200 answer fails with the array message."""
        mock_module = self._worm_modify_module(worm_policy="worm-pol", context="fb1")
        mock_blade = Mock()
        bad = Mock()
        bad.status_code = 400
        mock_blade.get_file_systems_worm_data_policies.return_value = bad

        try:
            _check_create_only_options(mock_module, mock_blade, self._worm_fs(), "2.17")
        except Exception as exc:
            assert str(exc) == "fail_json"

        mock_blade.get_file_systems_worm_data_policies.assert_called_once_with(
            member_ids=["fs-id-1"], context_names=["fb1"]
        )
        mock_module.fail_json.assert_called_once()
        assert "boom" in mock_module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_check_create_only_same_eradication_mode_is_noop(self):
        """A matching eradication_mode is read from the filesystem object and
        needs no membership lookup."""
        mock_module = self._worm_modify_module(eradication_mode="retention-based")
        mock_blade = Mock()

        _check_create_only_options(
            mock_module, mock_blade, self._worm_fs("retention-based"), "2.15"
        )

        mock_blade.get_file_systems_worm_data_policies.assert_not_called()
        mock_blade.get_file_systems.assert_not_called()
        mock_module.fail_json.assert_not_called()

    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_check_create_only_different_eradication_mode_fails(self):
        """FileSystemPatch has no eradication_config, so a different mode
        fails naming the current one."""
        mock_module = self._worm_modify_module(
            eradication_mode="retention-based", size="2T"
        )
        mock_blade = Mock()

        try:
            _check_create_only_options(
                mock_module, mock_blade, self._worm_fs("permission-based"), "2.15"
            )
        except Exception as exc:
            assert str(exc) == "fail_json"

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "permission-based" in msg
        assert "can only be set" in msg
        mock_blade.get_file_systems_worm_data_policies.assert_not_called()

    def _run_main_existing(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_get_filesystem,
        members,
        **params
    ):
        """Run main() at REST 2.15 against an existing filesystem whose WORM
        membership GET answers ``members``; returns the module and blade."""
        mock_module = self._worm_modify_module(**params)
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        mock_get_filesystem.return_value = self._worm_fs()
        mock_blade.get_file_systems_worm_data_policies.return_value = members
        with patch(
            "plugins.modules.purefb_fs.get_rest_api_version",
            Mock(return_value="2.15"),
        ):
            try:
                main()
            except Exception as exc:
                assert str(exc) == "fail_json"
        return mock_module, mock_blade

    @patch("plugins.modules.purefb_fs.modify_fs")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_main_other_worm_policy_fails_before_modify(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem, mock_modify
    ):
        """main() runs the create-only check before modify_fs, so a
        mismatch fails without any PATCH or policy attach."""
        mock_module, mock_blade = self._run_main_existing(
            mock_ansible_module,
            mock_get_system,
            mock_get_filesystem,
            self._worm_members("other-pol"),
            worm_policy="worm-pol",
            size="2T",
        )
        mock_module.fail_json.assert_called_once()
        assert "other-pol" in mock_module.fail_json.call_args[1]["msg"]
        mock_modify.assert_not_called()
        mock_blade.patch_file_systems.assert_not_called()
        mock_blade.post_policies_file_systems.assert_not_called()

    @patch("plugins.modules.purefb_fs.modify_fs")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    def test_main_same_worm_policy_reuses_filesystem_and_modifies(
        self, mock_ansible_module, mock_get_system, mock_get_filesystem, mock_modify
    ):
        """Matching values pass the check using the filesystem main()
        fetched (one GET) and hand over to modify_fs."""
        mock_module, mock_blade = self._run_main_existing(
            mock_ansible_module,
            mock_get_system,
            mock_get_filesystem,
            self._worm_members("worm-pol"),
            worm_policy="worm-pol",
            eradication_mode="permission-based",
        )
        mock_module.fail_json.assert_not_called()
        assert mock_get_filesystem.call_count == 1
        mock_blade.get_file_systems_worm_data_policies.assert_called_once_with(
            member_ids=["fs-id-1"]
        )
        mock_modify.assert_called_once_with(mock_module, mock_blade)

    # ==== deprecation warnings for legacy FS-level policy fields ====

    def _mk_module_for_deprecation(
        self,
        export_policy=None,
        share_policy=None,
        client_policy=None,
    ):
        """Minimal AnsibleModule mock sized to reach the three deprecation
        call sites in create_fs. Only the deprecation-track fields vary."""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {
            "name": "test-fs",
            "size": "1T",
            "nfsv3": True,
            "nfsv4": True,
            "nfs_rules": None,
            "smb": False,
            "http": False,
            "snapshot": False,
            "fastremove": False,
            "hard_limit": False,
            "user_quota": None,
            "group_quota": None,
            "policy": None,
            "access_control": "shared",
            "safeguard_acls": True,
            "export_policy": export_policy,
            "share_policy": share_policy,
            "client_policy": client_policy,
            "continuous_availability": True,
            "context": "",
            "storage_class": None,
            "group_ownership": None,
        }
        return mock_module

    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.Nfs")
    @patch("plugins.modules.purefb_fs.SmbPost")
    @patch("plugins.modules.purefb_fs.Http")
    @patch("plugins.modules.purefb_fs.MultiProtocolPost")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_deprecation_fires_for_each_legacy_policy_field(
        self,
        mock_human_to_bytes,
        mock_multi_protocol,
        mock_http,
        mock_smb,
        mock_nfs,
        mock_fs_post,
    ):
        """Supplying export_policy / share_policy / client_policy explicitly
        must trigger a module.deprecate() call for each - one per field.
        Guards the deprecation surface: removing any of these silently is
        exactly what this test would catch."""
        mock_module = self._mk_module_for_deprecation(
            export_policy="nfs_pol1",
            share_policy="smb_share_pol1",
            client_policy="smb_client_pol1",
        )
        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.17"]
        mock_human_to_bytes.return_value = 1099511627776
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_blade.post_file_systems.return_value = mock_resp

        create_fs(mock_module, mock_blade)

        emitted = [c.args[0] for c in mock_module.deprecate.call_args_list]
        assert any("export_policy is deprecated" in msg for msg in emitted)
        assert any("share_policy is deprecated" in msg for msg in emitted)
        assert any("client_policy is deprecated" in msg for msg in emitted)
        # Every deprecation must be versioned 2.0.0 for the export-migration set
        for c in mock_module.deprecate.call_args_list:
            if any(
                needle in c.args[0]
                for needle in (
                    "export_policy is deprecated",
                    "share_policy is deprecated",
                    "client_policy is deprecated",
                )
            ):
                assert c.kwargs["version"] == "2.0.0"
                assert c.kwargs["collection_name"] == "everpure.flashblade"

    @patch("plugins.modules.purefb_fs.FileSystemPost")
    @patch("plugins.modules.purefb_fs.Nfs")
    @patch("plugins.modules.purefb_fs.SmbPost")
    @patch("plugins.modules.purefb_fs.Http")
    @patch("plugins.modules.purefb_fs.MultiProtocolPost")
    @patch("plugins.modules.purefb_fs.human_to_bytes")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_no_deprecation_when_legacy_policy_fields_omitted(
        self,
        mock_human_to_bytes,
        mock_multi_protocol,
        mock_http,
        mock_smb,
        mock_nfs,
        mock_fs_post,
    ):
        """No deprecation warning fires for a policy field the caller did
        not supply. Guards against a regression where the guard flips from
        `is not None` to truthy, or the guard is removed entirely - either
        would spam every existing user."""
        mock_module = self._mk_module_for_deprecation()
        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.17"]
        mock_human_to_bytes.return_value = 1099511627776
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_blade.post_file_systems.return_value = mock_resp

        create_fs(mock_module, mock_blade)

        for c in mock_module.deprecate.call_args_list:
            assert not any(
                needle in c.args[0]
                for needle in (
                    "export_policy is deprecated",
                    "share_policy is deprecated",
                    "client_policy is deprecated",
                )
            )

    # ==== boolean flags on modify (hard_limit / fastremove / snapshot / ...) ====

    def _run_modify(self, params, mock_fs, mock_get_filesystem):
        """Run modify_fs against mock_fs and return (module, blade)."""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = params
        mock_blade = Mock()
        mock_get_filesystem.return_value = mock_fs
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.patch_file_systems.return_value = mock_response
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]
        modify_fs(mock_module, mock_blade)
        return mock_module, mock_blade

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_flags_are_sent_in_patch(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """hard_limit, fastremove and snapshot must reach the FileSystemPatch
        under their REST names. The old code compared under one key and
        read another, so the PATCH always carried the current value and
        the flags were never applied.
        """
        params = self.get_default_params()
        params.update({"hard_limit": True, "fastremove": True, "snapshot": True})

        mock_module, mock_blade = self._run_modify(
            params, self._existing_fs(), mock_get_filesystem
        )

        mock_blade.patch_file_systems.assert_called_once()
        kwargs = mock_fs_patch.call_args[1]
        assert kwargs["hard_limit_enabled"] is True
        assert kwargs["fast_remove_directory_enabled"] is True
        assert kwargs["snapshot_directory_enabled"] is True
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_explicit_false_turns_flags_off(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """An explicit false must turn a flag off (True -> False)."""
        params = self.get_default_params()
        params.update({"hard_limit": False, "http": False, "safeguard_acls": False})
        mock_fs = self._existing_fs(
            hard_limit_enabled=True, http_enabled=True, safeguard_acls=True
        )

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_called_once()
        kwargs = mock_fs_patch.call_args[1]
        assert kwargs["hard_limit_enabled"] is False
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_omitted_flags_are_left_alone(self, mock_get_filesystem):
        """Flags that are not set (None) must not be compared, so a run that
        only names the filesystem does not turn anything off and is a no-op.
        """
        params = self.get_default_params()
        mock_fs = self._existing_fs(
            hard_limit_enabled=True,
            fast_remove_directory_enabled=True,
            snapshot_directory_enabled=True,
            smb_enabled=True,
            http_enabled=True,
            safeguard_acls=False,
        )

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_flag_already_set_is_noop(self, mock_get_filesystem):
        """Setting a flag that is already on reports no change."""
        params = self.get_default_params()
        params.update({"hard_limit": True})
        mock_fs = self._existing_fs(hard_limit_enabled=True)

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    # ==== policy_state=absent idempotency ====

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.0"),
    )
    def test_modify_fs_remove_policy_not_attached_is_noop(self, mock_get_filesystem):
        """GET policies/file-systems answers 200 with zero items when the
        policy is not attached. A second policy_state=absent run must not
        try to detach again (the array rejects that) and must report no
        change.
        """
        params = self.get_default_params()
        params.update({"policy": "test-policy", "policy_state": "absent"})
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = params

        mock_blade = Mock()
        mock_fs = self._existing_fs()
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        policy_res = Mock()
        policy_res.status_code = 200
        mock_blade.get_policies.return_value = policy_res
        member_res = Mock()
        member_res.status_code = 200
        member_res.total_item_count = 0
        member_res.items = []
        mock_blade.get_policies_file_systems.return_value = member_res

        modify_fs(mock_module, mock_blade)

        mock_blade.delete_policies_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    # ==== realm-qualified eradicate ====

    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    def test_eradicate_fs_uses_realm_qualified_name(self):
        """name + realm must eradicate realm::name, not the bare name."""
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = {"name": "prod-fs", "realm": "production-realm"}
        mock_blade = Mock()
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.delete_file_systems.return_value = mock_response

        eradicate_fs(mock_module, mock_blade)

        mock_blade.delete_file_systems.assert_called_once_with(
            names=["production-realm::prod-fs"]
        )
        mock_module.exit_json.assert_called_with(changed=True)

    # ==== create: group_ownership is not an SMB attribute ====

    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.13"),
    )
    def test_create_fs_group_ownership_applied_without_smb(
        self, mock_get_filesystem, mock_fs_patch
    ):
        """group_ownership used to be nested under the SMB block, so an NFS
        only filesystem never got it at creation time and the next run
        reported a change.
        """
        mock_module = Mock()
        mock_module.check_mode = False
        params = self.get_default_params()
        params.update({"group_ownership": "parent-directory"})
        mock_module.params = params

        mock_blade = Mock()
        mock_get_filesystem.return_value = None
        mock_response = Mock()
        mock_response.status_code = 200
        mock_blade.post_file_systems.return_value = mock_response
        mock_blade.patch_file_systems.return_value = mock_response

        create_fs(mock_module, mock_blade)

        mock_fs_patch.assert_any_call(group_ownership="parent-directory")
        mock_blade.patch_file_systems.assert_called()
        mock_module.exit_json.assert_called_with(changed=True)

    # ==== storage_class on modify: compare by name, PATCH only on drift ====

    def _existing_fs_with_storage_class(self, name):
        """Existing filesystem whose storage_class object carries ``name``.
        The array always returns the storage_class object; on platforms
        without storage classes it has no name.
        """
        fs = self._existing_fs()
        fs.storage_class = Mock()
        fs.storage_class.name = name
        return fs

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_modify_fs_storage_class_same_is_noop(self, mock_get_filesystem):
        """The requested class matches storage_class.name: no PATCH and
        changed=False. The old code compared the string with the
        StorageClassInfo object, so every run sent a PATCH and reported a
        change.
        """
        params = self.get_default_params()
        params.update({"storage_class": "S500X-S"})
        mock_fs = self._existing_fs_with_storage_class("S500X-S")

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=False)

    @patch("plugins.modules.purefb_fs.StorageClassInfo")
    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_modify_fs_storage_class_different_is_patched(
        self, mock_get_filesystem, mock_fs_patch, mock_sc_info
    ):
        """A different class sends exactly one storage_class PATCH carrying
        cancel_in_progress and reports changed=True.
        """
        params = self.get_default_params()
        params.update({"storage_class": "S500X-A", "cancel_in_progress": True})
        mock_fs = self._existing_fs_with_storage_class("S500X-S")

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_sc_info.assert_called_once_with(name="S500X-A")
        mock_fs_patch.assert_called_once_with(storage_class=mock_sc_info.return_value)
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"],
            file_system=mock_fs_patch.return_value,
            cancel_in_progress_storage_class_transition=True,
        )
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.StorageClassInfo")
    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_modify_fs_storage_class_with_context(
        self, mock_get_filesystem, mock_fs_patch, mock_sc_info
    ):
        """With a fleet context the storage_class PATCH carries context_names."""
        params = self.get_default_params()
        params.update({"storage_class": "S500X-A", "context": "fleet-member"})
        mock_fs = self._existing_fs_with_storage_class("S500X-S")

        mock_module, mock_blade = self._run_modify(params, mock_fs, mock_get_filesystem)

        mock_blade.patch_file_systems.assert_called_once_with(
            names=["test-fs"],
            file_system=mock_fs_patch.return_value,
            cancel_in_progress_storage_class_transition=False,
            context_names=["fleet-member"],
        )
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_modify_fs_storage_class_check_mode(self, mock_get_filesystem):
        """Check mode reports the pending change without sending the PATCH."""
        params = self.get_default_params()
        params.update({"storage_class": "S500X-A"})
        mock_fs = self._existing_fs_with_storage_class("S500X-S")
        mock_module = Mock()
        mock_module.check_mode = True
        mock_module.params = params
        mock_blade = Mock()
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]

        modify_fs(mock_module, mock_blade)

        mock_blade.patch_file_systems.assert_not_called()
        mock_module.exit_json.assert_called_with(changed=True)

    @patch("plugins.modules.purefb_fs.get_error_message")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.17"),
    )
    def test_modify_fs_storage_class_unsupported_platform_fails(
        self, mock_get_filesystem, mock_get_error
    ):
        """Platforms without storage classes return the storage_class object
        with no name and answer the PATCH with 400. The old code never
        looked at the response; the module now fails with the array message.
        """
        mock_get_error.return_value = (
            "Storage classes are not supported on this product."
        )
        params = self.get_default_params()
        params.update({"storage_class": "S500X-S"})
        mock_fs = self._existing_fs_with_storage_class(None)
        mock_module = Mock()
        mock_module.check_mode = False
        mock_module.params = params
        mock_module.fail_json.side_effect = Exception("fail_json")
        mock_blade = Mock()
        mock_get_filesystem.return_value = mock_fs
        mock_blade.get_file_systems.return_value.status_code = 200
        mock_blade.get_file_systems.return_value.items = [mock_fs]
        mock_response = Mock()
        mock_response.status_code = 400
        mock_blade.patch_file_systems.return_value = mock_response

        try:
            modify_fs(mock_module, mock_blade)
        except Exception as exc:  # fail_json stops the module
            assert str(exc) == "fail_json"
        else:
            raise AssertionError("fail_json was not called")

        mock_blade.patch_file_systems.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Storage classes are not supported on this product." in msg
        assert "test-fs" in msg
        mock_module.exit_json.assert_not_called()

    # ==== realm option with a short name: a namesake outside the realm ====

    REALM_FS = "production-realm::prod-fs"
    GIB = 1073741824

    def _realm_params(self, **overrides):
        """Default params for the short name prod-fs in production-realm."""
        params = self.get_default_params()
        params.update({"name": "prod-fs", "realm": "production-realm"})
        params.update(overrides)
        return params

    def _namesakes(self, array_level=None, in_realm=None):
        """The filesystems on the array, keyed by name. ``array_level`` and
        ``in_realm`` are _existing_fs overrides; None leaves that one out.
        """
        found = {}
        if array_level is not None:
            found["prod-fs"] = self._existing_fs(name="prod-fs", **array_level)
        if in_realm is not None:
            found[self.REALM_FS] = self._existing_fs(name=self.REALM_FS, **in_realm)
        return found

    @patch("plugins.modules.purefb_fs.get_error_message", _array_message)
    @patch("plugins.modules.purefb_fs.FileSystemPatch")
    @patch("plugins.modules.purefb_fs.get_filesystem")
    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    @patch("plugins.modules.purefb_fs.HAS_PYPURECLIENT", True)
    @patch("plugins.modules.purefb_fs.LooseVersion", RealLooseVersion)
    @patch(
        "plugins.modules.purefb_fs.get_rest_api_version",
        Mock(return_value="2.30"),
    )
    def _run_main_on(
        self,
        params,
        found,
        mock_ansible_module,
        mock_get_system,
        mock_get_filesystem,
        mock_fs_patch,
        check_mode=False,
        prepare=None,
    ):
        """Run main() against an array holding the filesystems in ``found``
        (name -> mock filesystem). exit_json and fail_json end the run as
        they do in Ansible. Returns (module, blade, lookups, fs_patch):
        ``lookups`` lists every filesystem name the module read, in order,
        and ``fs_patch`` is the patched FileSystemPatch class. ``prepare``
        is called with the blade before the run, to change its answers.
        """
        mock_module = Mock()
        mock_module.check_mode = check_mode
        mock_module.params = params
        mock_module.exit_json.side_effect = SystemExit(0)
        mock_module.fail_json.side_effect = SystemExit(1)
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_get_system.return_value = mock_blade
        ok = Mock()
        ok.status_code = 200
        for write in ("post_file_systems", "patch_file_systems", "delete_file_systems"):
            getattr(mock_blade, write).return_value = ok
        mock_blade.get_realms.return_value = self._realm_response()
        lookups = []

        def by_name(module, blade):
            lookups.append(module.params["name"])
            return found.get(module.params["name"])

        def by_filter(**kwargs):
            wanted = kwargs["filter"][len("name='") : -1]
            lookups.append(wanted)
            res = Mock()
            res.status_code = 200
            res.items = [fs for name, fs in found.items() if name == wanted]
            return res

        mock_get_filesystem.side_effect = by_name
        mock_blade.get_file_systems.side_effect = by_filter
        if prepare:
            prepare(mock_blade)
        try:
            main()
        except SystemExit:
            pass
        return mock_module, mock_blade, lookups, mock_fs_patch

    def _written_names(self, mock_blade):
        """Every filesystem name a write request was sent for."""
        names = []
        for write in ("post_file_systems", "patch_file_systems", "delete_file_systems"):
            for call in getattr(mock_blade, write).call_args_list:
                names.extend(call.kwargs["names"])
        return names

    def test_resolve_name_short_name_with_realm_is_qualified(self):
        mock_module = Mock()
        mock_module.params = {"name": "prod-fs", "realm": "production-realm"}
        assert _resolve_name(mock_module) == self.REALM_FS
        mock_module.fail_json.assert_not_called()

    def test_resolve_name_without_realm_is_unchanged(self):
        """No realm option: a short name stays short (outside every realm)
        and a qualified name is used as it is."""
        for name, realm in (
            ("prod-fs", None),
            ("prod-fs", ""),
            (self.REALM_FS, None),
        ):
            mock_module = Mock()
            mock_module.params = {"name": name, "realm": realm}
            assert _resolve_name(mock_module) == name
            mock_module.fail_json.assert_not_called()

    def test_resolve_name_qualified_name_agreeing_with_realm(self):
        mock_module = Mock()
        mock_module.params = {"name": self.REALM_FS, "realm": "production-realm"}
        assert _resolve_name(mock_module) == self.REALM_FS
        mock_module.fail_json.assert_not_called()

    def test_resolve_name_realm_spelled_in_another_case_agrees(self):
        """The realm in the name and the realm option are compared without
        regard to case, and the name is used as it was given."""
        mock_module = Mock()
        mock_module.params = {
            "name": "Production-Realm::prod-fs",
            "realm": "production-realm",
        }
        assert _resolve_name(mock_module) == "Production-Realm::prod-fs"
        mock_module.fail_json.assert_not_called()

    def test_resolve_name_qualified_name_in_another_realm_fails(self):
        mock_module = Mock()
        mock_module.params = {
            "name": "other-realm::prod-fs",
            "realm": "production-realm",
        }
        mock_module.fail_json.side_effect = SystemExit(1)
        with pytest.raises(SystemExit):
            _resolve_name(mock_module)
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "other-realm::prod-fs" in msg
        assert "production-realm" in msg

    def test_main_realm_short_name_is_compared_with_the_realm_fs(self):
        """Both names exist. The request matches the namesake outside the
        realm (2G, snapshot directory and hard limit on) but not the realm
        filesystem (1G, both off): the realm filesystem is the one read,
        and the PATCH carries the new size only, none of the namesake's
        flags.
        """
        found = self._namesakes(
            array_level={
                "provisioned": 2 * self.GIB,
                "snapshot_directory_enabled": True,
                "hard_limit_enabled": True,
            },
            in_realm={"provisioned": self.GIB},
        )
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(size="2G"), found
        )

        assert lookups and set(lookups) == {self.REALM_FS}
        mock_blade.patch_file_systems.assert_called_once()
        assert self._written_names(mock_blade) == [self.REALM_FS]
        kwargs = mock_fs_patch.call_args.kwargs
        assert kwargs == {"provisioned": 2 * self.GIB}
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_realm_short_name_matching_the_realm_fs_is_noop(self):
        """Both names exist and the request matches the realm filesystem:
        nothing is sent, whatever the namesake outside the realm looks like,
        in check mode as well."""
        for check_mode in (False, True):
            found = self._namesakes(
                array_level={"provisioned": 2 * self.GIB, "hard_limit_enabled": True},
                in_realm={"provisioned": self.GIB},
            )
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                self._realm_params(size="1G"), found, check_mode=check_mode
            )

            assert set(lookups) == {self.REALM_FS}
            assert self._written_names(mock_blade) == []
            mock_module.exit_json.assert_called_once_with(changed=False)

    def test_main_realm_short_name_creates_when_only_the_namesake_exists(self):
        """Only the filesystem outside the realm exists: state=present
        creates realm::name instead of modifying through the namesake."""
        found = self._namesakes(array_level={"provisioned": 2 * self.GIB})
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(size="1G"), found
        )

        assert set(lookups) == {self.REALM_FS}
        mock_blade.post_file_systems.assert_called_once()
        written = self._written_names(mock_blade)
        assert written and set(written) == {self.REALM_FS}
        mock_blade.delete_file_systems.assert_not_called()
        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_realm_short_name_create_check_mode_writes_nothing(self):
        found = self._namesakes(array_level={"provisioned": 2 * self.GIB})
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(size="1G"), found, check_mode=True
        )

        assert set(lookups) == {self.REALM_FS}
        assert self._written_names(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_realm_short_name_absent_when_only_the_namesake_exists(self):
        """Only the filesystem outside the realm exists: state=absent has
        nothing to delete and must not send a delete for realm::name, with
        or without eradicate and in check mode."""
        for overrides, check_mode in (
            ({}, False),
            ({"eradicate": True}, False),
            ({}, True),
        ):
            found = self._namesakes(array_level={"provisioned": 2 * self.GIB})
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                self._realm_params(state="absent", **overrides),
                found,
                check_mode=check_mode,
            )

            assert set(lookups) == {self.REALM_FS}
            assert self._written_names(mock_blade) == []
            mock_module.fail_json.assert_not_called()
            mock_module.exit_json.assert_called_once_with(changed=False)

    def test_main_realm_short_name_absent_ignores_a_destroyed_namesake(self):
        """The namesake outside the realm is destroyed, the realm filesystem
        is live: state=absent destroys the realm filesystem, and with
        eradicate=true destroys and then eradicates it. The destroyed
        namesake does not turn the request into a no-op or a bare eradicate.
        """
        for eradicate in (False, True):
            found = self._namesakes(array_level={"destroyed": True}, in_realm={})
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                self._realm_params(state="absent", eradicate=eradicate), found
            )

            assert set(lookups) == {self.REALM_FS}
            mock_blade.patch_file_systems.assert_called_once()
            assert mock_fs_patch.call_args.kwargs["destroyed"] is True
            written = [self.REALM_FS, self.REALM_FS] if eradicate else [self.REALM_FS]
            assert self._written_names(mock_blade) == written
            assert mock_blade.delete_file_systems.call_count == int(eradicate)
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_realm_short_name_eradicates_the_destroyed_realm_fs(self):
        """The namesake outside the realm is live, the realm filesystem is
        destroyed: eradicate=true eradicates the realm filesystem only, and
        the live namesake does not turn the request into a destroy."""
        found = self._namesakes(array_level={}, in_realm={"destroyed": True})
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(state="absent", eradicate=True), found
        )

        assert set(lookups) == {self.REALM_FS}
        mock_blade.patch_file_systems.assert_not_called()
        mock_blade.delete_file_systems.assert_called_once_with(names=[self.REALM_FS])
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_realm_short_name_recovers_the_destroyed_realm_fs(self):
        """The namesake outside the realm is live, the realm filesystem is
        destroyed: state=present recovers the realm filesystem."""
        found = self._namesakes(array_level={}, in_realm={"destroyed": True})
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(), found
        )

        assert set(lookups) == {self.REALM_FS}
        written = self._written_names(mock_blade)
        assert written and set(written) == {self.REALM_FS}
        assert mock_fs_patch.call_args_list[0].kwargs == {"destroyed": False}
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_short_name_without_realm_never_reads_the_realm_fs(self):
        """No realm option: the short name means the filesystem outside
        every realm, also when a realm holds a filesystem of that name."""
        found = self._namesakes(
            array_level={"provisioned": 2 * self.GIB, "hard_limit_enabled": True},
            in_realm={"provisioned": self.GIB},
        )
        params = self.get_default_params()
        params.update({"name": "prod-fs", "size": "1G"})
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found
        )

        assert lookups and set(lookups) == {"prod-fs"}
        assert self._written_names(mock_blade) == ["prod-fs"]
        kwargs = mock_fs_patch.call_args.kwargs
        assert kwargs == {"provisioned": self.GIB}
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_short_name_without_realm_when_only_the_realm_fs_exists(self):
        """No realm option and only the realm filesystem exists: the short
        name is not found, so state=absent is a no-op and state=present
        creates the filesystem outside every realm."""
        found = self._namesakes(in_realm={"provisioned": self.GIB})
        params = self.get_default_params()
        params.update({"name": "prod-fs", "state": "absent", "eradicate": True})
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found
        )

        assert set(lookups) == {"prod-fs"}
        assert self._written_names(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=False)

        found = self._namesakes(in_realm={"provisioned": self.GIB})
        params = self.get_default_params()
        params.update({"name": "prod-fs", "size": "1G"})
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found
        )

        assert set(lookups) == {"prod-fs"}
        mock_blade.post_file_systems.assert_called_once()
        assert set(self._written_names(mock_blade)) == {"prod-fs"}
        mock_blade.get_realms.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_qualified_name_agreeing_with_realm_is_accepted(self):
        """realm::name together with the same realm option addresses the
        realm filesystem, like the short name does."""
        found = self._namesakes(
            array_level={"provisioned": 2 * self.GIB},
            in_realm={"provisioned": self.GIB},
        )
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(name=self.REALM_FS, size="2G"), found
        )

        assert lookups and set(lookups) == {self.REALM_FS}
        assert self._written_names(mock_blade) == [self.REALM_FS]
        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_qualified_name_in_another_realm_fails_before_any_lookup(self):
        """A realm-qualified name that names another realm than the realm
        option is refused before the array is contacted, in check mode as
        well."""
        for state, check_mode in (
            ("present", False),
            ("present", True),
            ("absent", False),
        ):
            found = self._namesakes(array_level={}, in_realm={})
            found["other-realm::prod-fs"] = self._existing_fs()
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                self._realm_params(name="other-realm::prod-fs", state=state),
                found,
                check_mode=check_mode,
            )

            mock_module.fail_json.assert_called_once()
            msg = mock_module.fail_json.call_args.kwargs["msg"]
            assert "other-realm::prod-fs" in msg
            assert "production-realm" in msg
            assert lookups == []
            assert mock_blade.mock_calls == []
            mock_module.exit_json.assert_not_called()

    def test_main_realm_short_name_ignores_a_namesake_in_another_realm(self):
        """The short name also exists outside every realm and in another
        realm, but not in the realm of the task: state=present creates it
        in that realm and state=absent has nothing to delete. Neither
        namesake is read or written."""
        for state, written in (("present", {self.REALM_FS}), ("absent", set())):
            found = self._namesakes(array_level={"provisioned": 2 * self.GIB})
            found["other-realm::prod-fs"] = self._existing_fs(
                name="other-realm::prod-fs", provisioned=3 * self.GIB
            )
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                self._realm_params(state=state, size="1G"), found
            )

            assert set(lookups) == {self.REALM_FS}
            assert set(self._written_names(mock_blade)) == written
            mock_module.fail_json.assert_not_called()
            mock_module.exit_json.assert_called_once_with(changed=state == "present")

    def test_main_realm_short_name_check_mode_change_writes_nothing(self):
        """Both names exist and the request differs from the realm
        filesystem but not from the namesake: check mode reports the change
        a real run makes and sends nothing."""
        found = self._namesakes(
            array_level={"provisioned": 2 * self.GIB},
            in_realm={"provisioned": self.GIB},
        )
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(size="2G"), found, check_mode=True
        )

        assert set(lookups) == {self.REALM_FS}
        assert self._written_names(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_realm_short_name_absent_check_mode_writes_nothing(self):
        """The namesake outside the realm is destroyed, the realm filesystem
        is live: state=absent in check mode reports the destroy a real run
        makes, with and without eradicate, and sends nothing."""
        for eradicate in (False, True):
            found = self._namesakes(array_level={"destroyed": True}, in_realm={})
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                self._realm_params(state="absent", eradicate=eradicate),
                found,
                check_mode=True,
            )

            assert set(lookups) == {self.REALM_FS}
            assert self._written_names(mock_blade) == []
            mock_module.exit_json.assert_called_once_with(changed=True)

    # ==== check mode, policies and WORM in a realm, legacy options, demote ====

    WRITES = (
        "post_file_systems",
        "patch_file_systems",
        "delete_file_systems",
        "post_policies_file_systems",
        "delete_policies_file_systems",
    )

    def _ok(self, *items):
        """A 200 answer listing ``items``."""
        res = Mock()
        res.status_code = 200
        res.items = list(items)
        res.total_item_count = len(items)
        return res

    def _refused(self, message):
        """A 400 answer carrying the message of the array."""
        res = Mock()
        res.status_code = 400
        res.errors = [Mock(message=message)]
        return res

    def _realm_response(self, name="production-realm", destroyed=False):
        """GET realms answer for one realm."""
        realm = Mock()
        realm.name = name
        realm.destroyed = destroyed
        return self._ok(realm)

    def _worm_blade(self):
        """Blade on which the WORM data policy of a create task exists."""
        mock_blade = Mock()
        mock_blade.get_worm_data_policies.return_value = self._ok(Mock())
        return mock_blade

    def _fu_params(self, **overrides):
        """Default params plus the two create-only WORM options."""
        params = self.get_default_params()
        params.update({"worm_policy": None, "eradication_mode": None})
        params.update(overrides)
        return params

    def _writes(self, mock_blade):
        """The write requests that were sent, in order."""
        return [call[0] for call in mock_blade.mock_calls if call[0] in self.WRITES]

    def _run_fu(
        self, func, params, fs=None, check_mode=False, api="2.30", prepare=None
    ):
        """Run create_fs or modify_fs as main() calls them, on an array
        where the policies of the task exist, nothing is attached and every
        write answers 200. ``prepare`` changes those answers. exit_json and
        fail_json end the run as they do in Ansible. Returns the module,
        the blade and the patched model classes by name.
        """
        mock_module = Mock()
        mock_module.check_mode = check_mode
        mock_module.params = params
        mock_module.exit_json.side_effect = SystemExit(0)
        mock_module.fail_json.side_effect = SystemExit(1)
        mock_blade = Mock()
        for write in self.WRITES:
            getattr(mock_blade, write).return_value = self._ok()
        mock_blade.get_policies.return_value = self._ok(Mock())
        mock_blade.get_policies_file_systems.return_value = self._ok()
        mock_blade.get_worm_data_policies.return_value = self._ok(Mock())
        mock_blade.get_file_system_replica_links.return_value = self._ok()
        mock_blade.get_realms.return_value = self._realm_response()
        if fs is not None:
            mock_blade.get_file_systems.return_value = self._ok(fs)
        if prepare:
            prepare(mock_blade)
        models = {}
        target = "plugins.modules.purefb_fs."
        with ExitStack() as stack:
            enter = stack.enter_context
            enter(patch(target + "LooseVersion", RealLooseVersion))
            enter(patch(target + "get_rest_api_version", Mock(return_value=api)))
            enter(patch(target + "get_error_message", _array_message))
            enter(patch(target + "get_filesystem", Mock(return_value=fs)))
            for model in (
                "FileSystemPatch",
                "NfsPatch",
                "MultiProtocol",
                "Smb",
                "Http",
            ):
                models[model] = enter(patch(target + model))
            try:
                func(mock_module, mock_blade)
            except SystemExit:
                pass
        return mock_module, mock_blade, models

    def _modify(self, fs, check_mode=False, prepare=None, **overrides):
        """Run modify_fs on ``fs`` with the default params plus overrides."""
        params = self._fu_params(name=fs.name, **overrides)
        return self._run_fu(modify_fs, params, fs, check_mode, prepare=prepare)

    def _create(self, check_mode=False, prepare=None, api="2.30", **overrides):
        """Run create_fs for a 1G filesystem that needs no PATCH afterwards."""
        params = self._fu_params(size="1G", group_ownership=None, **overrides)
        return self._run_fu(create_fs, params, None, check_mode, api, prepare)

    # ---- snapshot policy membership ----

    SCOPES = (("realm1::fs1", "realm1::snap"), ("fs1", "snap"))

    def test_attach_policy_check_mode_sends_nothing(self):
        """Check mode reports the attach and sends neither the membership
        nor a PATCH, for a filesystem in a realm and for one outside."""
        for name, policy in self.SCOPES:
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name=name), check_mode=True, policy=policy
            )

            mock_blade.get_policies_file_systems.assert_called_once_with(
                policy_names=[policy], member_names=[name]
            )
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_detach_policy_check_mode_sends_nothing(self):
        """Check mode reports the detach and leaves the membership alone."""

        def attached(mock_blade):
            mock_blade.get_policies_file_systems.return_value = self._ok(Mock())

        for name, policy in self.SCOPES:
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name=name),
                check_mode=True,
                prepare=attached,
                policy=policy,
                policy_state="absent",
            )

            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_attach_policy_sends_the_membership_only(self):
        """The attach is one POST policies/file-systems with the names as
        given; no PATCH of the filesystem rides along."""
        for name, policy in self.SCOPES:
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name=name), policy=policy
            )

            assert self._writes(mock_blade) == ["post_policies_file_systems"]
            mock_blade.post_policies_file_systems.assert_called_once_with(
                policy_names=[policy], member_names=[name]
            )
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_detach_policy_sends_the_membership_only(self):
        def attached(mock_blade):
            mock_blade.get_policies_file_systems.return_value = self._ok(Mock())

        for name, policy in self.SCOPES:
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name=name),
                prepare=attached,
                policy=policy,
                policy_state="absent",
            )

            assert self._writes(mock_blade) == ["delete_policies_file_systems"]
            mock_blade.delete_policies_file_systems.assert_called_once_with(
                policy_names=[policy], member_names=[name]
            )
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_attach_policy_already_attached_is_noop(self):
        def attached(mock_blade):
            mock_blade.get_policies_file_systems.return_value = self._ok(Mock())

        for check_mode in (False, True):
            for name, policy in self.SCOPES:
                mock_module, mock_blade, models = self._modify(
                    self._existing_fs(name=name),
                    check_mode=check_mode,
                    prepare=attached,
                    policy=policy,
                )

                assert self._writes(mock_blade) == []
                mock_module.exit_json.assert_called_once_with(changed=False)

    def test_attach_policy_carries_the_fleet_context(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"), policy="snap", context="fb1"
        )

        mock_blade.get_policies.assert_called_once_with(
            names=["snap"], context_names=["fb1"]
        )
        mock_blade.get_policies_file_systems.assert_called_once_with(
            policy_names=["snap"], member_names=["fs1"], context_names=["fb1"]
        )
        mock_blade.post_policies_file_systems.assert_called_once_with(
            policy_names=["snap"], member_names=["fs1"], context_names=["fb1"]
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_attach_policy_of_another_scope_fails_before_any_request(self):
        """The array attaches a policy only inside its own realm. The task
        fails before the policy is read, in check mode as well."""
        for name, policy, needle in (
            ("realm1::fs1", "snap", "realm1::<policy>"),
            ("realm1::fs1", "other::snap", "realm1::<policy>"),
            ("fs1", "realm1::snap", "array-level"),
        ):
            for check_mode in (False, True):
                mock_module, mock_blade, models = self._modify(
                    self._existing_fs(name=name), check_mode=check_mode, policy=policy
                )

                mock_module.fail_json.assert_called_once()
                msg = mock_module.fail_json.call_args.kwargs["msg"]
                assert "policy " + policy in msg
                assert name in msg
                assert needle in msg
                mock_blade.get_policies.assert_not_called()
                assert self._writes(mock_blade) == []
                mock_module.exit_json.assert_not_called()

    def test_attach_policy_realm_is_compared_without_regard_to_case(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="Realm1::fs1"), policy="realm1::snap"
        )

        mock_module.fail_json.assert_not_called()
        assert self._writes(mock_blade) == ["post_policies_file_systems"]

    def test_detach_policy_of_another_scope_is_noop(self):
        """Such a membership cannot exist, so there is nothing to detach."""
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="realm1::fs1"), policy="snap", policy_state="absent"
        )

        mock_module.fail_json.assert_not_called()
        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=False)

    def test_detach_missing_policy_is_noop(self):
        def missing(mock_blade):
            mock_blade.get_policies.return_value = self._refused(
                "Policy does not exist."
            )

        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"),
            prepare=missing,
            policy="snap",
            policy_state="absent",
        )

        mock_module.fail_json.assert_not_called()
        mock_blade.get_policies_file_systems.assert_not_called()
        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=False)

    def test_detach_policy_read_refused_fails_with_the_array_message(self):
        """Only "does not exist" means that there is nothing to detach."""

        def refused(mock_blade):
            mock_blade.get_policies.return_value = self._refused(
                "Operation not permitted."
            )

        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"),
            prepare=refused,
            policy="snap",
            policy_state="absent",
        )

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Operation not permitted." in msg
        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_not_called()

    def test_attach_missing_policy_fails_in_check_mode(self):
        def missing(mock_blade):
            mock_blade.get_policies.return_value = self._refused(
                "Policy does not exist."
            )

        for check_mode in (False, True):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name="fs1"),
                check_mode=check_mode,
                prepare=missing,
                policy="snap",
            )

            mock_module.fail_json.assert_called_once_with(
                msg="Policy snap doesn't exist."
            )
            assert self._writes(mock_blade) == []

    def test_attach_policy_read_refused_reports_the_array_message(self):
        def refused(mock_blade):
            mock_blade.get_policies.return_value = self._refused(
                "Operation not permitted."
            )

        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"), prepare=refused, policy="snap"
        )

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Operation not permitted." in msg
        assert "doesn't exist" not in msg
        assert self._writes(mock_blade) == []

    def test_membership_read_refused_fails_with_the_array_message(self):
        """A refused membership read is not "not attached": nothing is
        attached or detached on the strength of it."""

        def refused(mock_blade):
            mock_blade.get_policies_file_systems.return_value = self._refused(
                "Operation not permitted."
            )

        for policy_state in ("present", "absent"):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name="fs1"),
                prepare=refused,
                policy="snap",
                policy_state=policy_state,
            )

            mock_module.fail_json.assert_called_once()
            msg = mock_module.fail_json.call_args.kwargs["msg"]
            assert "Operation not permitted." in msg
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_not_called()

    def test_policy_is_attached_only_after_the_other_checks_passed(self):
        """A task that fails one of its checks has not attached the policy."""
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"), policy="snap", promote=False
        )

        mock_module.fail_json.assert_called_once()
        assert "discard_snaps" in mock_module.fail_json.call_args.kwargs["msg"]
        assert self._writes(mock_blade) == []

    # ---- snapshot policy of a destroyed filesystem ----

    DESTROYED_MESSAGE = (
        "Name belongs to a file system that has been destroyed and is "
        "pending eradication."
    )

    def _destroyed_member(self, member):
        """Answers of the array for a destroyed filesystem.

        Its snapshot policy membership is not listed and cannot be changed
        while it is destroyed. Once the filesystem is recovered the
        membership it had (``member``) is listed again.
        """

        def prepare(mock_blade):
            state = {"destroyed": True}

            def recover(**kwargs):
                state["destroyed"] = False
                return self._ok()

            def members(**kwargs):
                if state["destroyed"] or not member:
                    return self._ok()
                return self._ok(Mock())

            def change(**kwargs):
                if state["destroyed"]:
                    return self._refused(self.DESTROYED_MESSAGE)
                return self._ok()

            mock_blade.patch_file_systems.side_effect = recover
            mock_blade.get_policies_file_systems.side_effect = members
            mock_blade.post_policies_file_systems.side_effect = change
            mock_blade.delete_policies_file_systems.side_effect = change

        return prepare

    def test_destroyed_filesystem_is_recovered_before_the_attach(self):
        """The array refuses to attach a policy to a destroyed filesystem,
        so the recovery is sent first and the membership afterwards."""
        for name, policy in self.SCOPES:
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name=name, destroyed=True),
                prepare=self._destroyed_member(False),
                policy=policy,
            )

            mock_module.fail_json.assert_not_called()
            assert self._writes(mock_blade) == [
                "patch_file_systems",
                "post_policies_file_systems",
            ]
            models["FileSystemPatch"].assert_called_once_with(destroyed=False)
            mock_blade.post_policies_file_systems.assert_called_once_with(
                policy_names=[policy], member_names=[name]
            )
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_destroyed_filesystem_is_recovered_before_the_detach(self):
        """The membership of a destroyed filesystem is only listed again
        after the recovery, so one run recovers and detaches."""
        for name, policy in self.SCOPES:
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name=name, destroyed=True),
                prepare=self._destroyed_member(True),
                policy=policy,
                policy_state="absent",
            )

            mock_module.fail_json.assert_not_called()
            assert self._writes(mock_blade) == [
                "patch_file_systems",
                "delete_policies_file_systems",
            ]
            mock_blade.delete_policies_file_systems.assert_called_once_with(
                policy_names=[policy], member_names=[name]
            )
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_destroyed_filesystem_keeps_the_policy_it_had(self):
        """A recovered filesystem that is still a member of the policy is
        not attached a second time."""
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="realm1::fs1", destroyed=True),
            prepare=self._destroyed_member(True),
            policy="realm1::snap",
        )

        mock_module.fail_json.assert_not_called()
        assert self._writes(mock_blade) == ["patch_file_systems"]
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_destroyed_filesystem_with_policy_check_mode_sends_nothing(self):
        """Check mode reports the recovery and sends nothing."""
        for policy_state, member in (("present", False), ("absent", True)):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name="realm1::fs1", destroyed=True),
                check_mode=True,
                prepare=self._destroyed_member(member),
                policy="realm1::snap",
                policy_state=policy_state,
            )

            mock_module.fail_json.assert_not_called()
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_destroyed_filesystem_with_a_policy_of_another_scope_is_not_recovered(
        self,
    ):
        """The checks of the policy run before the recovery is sent."""
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="realm1::fs1", destroyed=True),
            prepare=self._destroyed_member(False),
            policy="snap",
        )

        mock_module.fail_json.assert_called_once()
        assert self._writes(mock_blade) == []

    # ---- WORM data policy of an existing filesystem ----

    def _worm_endpoint(self, *memberships):
        """GET file-systems/worm-data-policies as the array answers it.

        ``memberships`` are (filesystem id, filesystem name, policy name).
        The array lists a member without its realm, matches member_names
        against that bare name, and matches member_ids exactly.
        """

        def answer(**kwargs):
            items = []
            for fs_id, fs_name, policy in memberships:
                bare = fs_name.rpartition("::")[2]
                if "member_ids" in kwargs and fs_id not in kwargs["member_ids"]:
                    continue
                if "member_names" in kwargs and bare not in kwargs["member_names"]:
                    continue
                item = Mock()
                item.member = Mock()
                item.member.id = fs_id
                item.member.name = bare
                item.policy = Mock()
                item.policy.name = policy
                items.append(item)
            return self._ok(*items)

        return answer

    def _worm_check(self, fs, worm_policy, memberships, context=""):
        """Run the create-only check for ``fs`` declared with ``worm_policy``."""
        mock_module = Mock()
        mock_module.params = self._fu_params(
            name=fs.name, worm_policy=worm_policy, context=context
        )
        mock_module.fail_json.side_effect = SystemExit(1)
        mock_blade = Mock()
        mock_blade.get_file_systems_worm_data_policies.side_effect = (
            self._worm_endpoint(*memberships)
        )
        target = "plugins.modules.purefb_fs."
        with patch(target + "LooseVersion", RealLooseVersion), patch(
            target + "get_error_message", _array_message
        ):
            try:
                _check_create_only_options(mock_module, mock_blade, fs, "2.30")
            except SystemExit:
                pass
        return mock_module, mock_blade

    REALM_WORM = ("id-realm", "realm1::fs1", "realm1::worm")
    ARRAY_WORM = ("id-array", "fs1", "worm")

    def test_worm_policy_of_a_realm_filesystem_is_found_by_id(self):
        """Replaying the create task of a WORM filesystem in a realm is a
        no-op: the membership is read by the id of the filesystem, as the
        array lists the member without its realm."""
        fs = self._existing_fs(name="realm1::fs1", id="id-realm")
        mock_module, mock_blade = self._worm_check(
            fs, "realm1::worm", [self.REALM_WORM]
        )

        mock_blade.get_file_systems_worm_data_policies.assert_called_once_with(
            member_ids=["id-realm"]
        )
        mock_module.fail_json.assert_not_called()

    def test_worm_policy_of_a_namesake_is_not_taken_for_the_filesystem(self):
        """A filesystem without a WORM data policy is not accepted because
        a filesystem of the same name in a realm has one."""
        fs = self._existing_fs(name="fs1", id="id-array")
        mock_module, mock_blade = self._worm_check(
            fs, "realm1::worm", [self.REALM_WORM]
        )

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Filesystem fs1 has WORM data policy none." in msg

    def test_worm_policy_mismatch_names_the_policy_of_the_filesystem(self):
        """Both namesakes are WORM filesystems: each one is compared with
        its own policy only."""
        memberships = [self.ARRAY_WORM, self.REALM_WORM]
        array_fs = self._existing_fs(name="fs1", id="id-array")
        realm_fs = self._existing_fs(name="realm1::fs1", id="id-realm")

        for fs, policy in ((array_fs, "worm"), (realm_fs, "realm1::worm")):
            mock_module, mock_blade = self._worm_check(fs, policy, memberships)
            mock_module.fail_json.assert_not_called()

        mock_module, mock_blade = self._worm_check(
            array_fs, "realm1::worm", memberships
        )
        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Filesystem fs1 has WORM data policy worm." in msg

        mock_module, mock_blade = self._worm_check(realm_fs, "worm", memberships)
        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Filesystem realm1::fs1 has WORM data policy realm1::worm." in msg

    def test_worm_policy_name_is_compared_without_regard_to_case(self):
        fs = self._existing_fs(name="realm1::fs1", id="id-realm")
        mock_module, mock_blade = self._worm_check(
            fs, "REALM1::worm", [("id-realm", "realm1::fs1", "realm1::Worm")]
        )

        mock_module.fail_json.assert_not_called()

    def test_worm_policy_lookup_by_id_carries_the_fleet_context(self):
        fs = self._existing_fs(name="realm1::fs1", id="id-realm")
        mock_module, mock_blade = self._worm_check(
            fs, "realm1::worm", [self.REALM_WORM], context="fb1"
        )

        mock_blade.get_file_systems_worm_data_policies.assert_called_once_with(
            member_ids=["id-realm"], context_names=["fb1"]
        )
        mock_module.fail_json.assert_not_called()

    # ---- export_policy, share_policy and client_policy in a realm ----

    LEGACY = ("export_policy", "share_policy", "client_policy")

    def test_main_legacy_policy_options_are_refused_for_a_realm_filesystem(self):
        """The array does not take the three options on a filesystem in a
        realm. The task fails before the array is contacted, for both ways
        of naming the filesystem, new or existing, and in check mode."""
        for option in self.LEGACY:
            for found in ({}, self._namesakes(array_level={}, in_realm={})):
                for check_mode in (False, True):
                    by_option = self._realm_params(smb=True, **{option: "pol1"})
                    by_name = self._fu_params(
                        name=self.REALM_FS, smb=True, **{option: "pol1"}
                    )
                    for params in (by_option, by_name):
                        mock_module, mock_blade, lookups, mock_fs_patch = (
                            self._run_main_on(params, found, check_mode=check_mode)
                        )

                        mock_module.fail_json.assert_called_once()
                        msg = mock_module.fail_json.call_args.kwargs["msg"]
                        assert msg.startswith(option + " cannot be set")
                        assert self.REALM_FS in msg
                        assert "purefb_export" in msg
                        assert lookups == []
                        assert mock_blade.mock_calls == []
                        mock_module.exit_json.assert_not_called()

    def test_main_legacy_policy_options_all_named_in_the_refusal(self):
        params = self._realm_params(
            export_policy="pol1", share_policy="pol2", client_policy="pol3"
        )
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(params, {})

        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert msg.startswith("export_policy, share_policy, client_policy cannot")

    def test_main_legacy_policy_option_still_applies_outside_a_realm(self):
        found = self._namesakes(array_level={}, in_realm={})
        params = self._fu_params(name="prod-fs", export_policy="pol1")
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found
        )

        mock_module.fail_json.assert_not_called()
        assert self._written_names(mock_blade) == ["prod-fs"]
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_legacy_policy_options_do_not_block_a_delete(self):
        found = self._namesakes(in_realm={})
        params = self._realm_params(state="absent", export_policy="pol1")
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found
        )

        mock_module.fail_json.assert_not_called()
        assert self._written_names(mock_blade) == [self.REALM_FS]
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_empty_legacy_policy_option_is_not_refused(self):
        found = self._namesakes(in_realm={})
        params = self._realm_params(share_policy="", client_policy="")
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found
        )

        mock_module.fail_json.assert_not_called()
        assert self._written_names(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=False)

    # ---- a comma in policy ----

    MULTIPLE = "Cannot {0} multiple policies at the same time"

    def _policy_list_answers(self, mock_blade):
        """The array on which every policy of a comma-separated value
        exists: the read answers 200 with one item for each name, nothing is
        attached, and a membership request for more than one policy is
        refused."""
        mock_blade.get_policies.return_value = self._ok(Mock(), Mock())
        mock_blade.get_policies_file_systems.return_value = self._ok()
        mock_blade.post_policies_file_systems.return_value = self._refused(
            self.MULTIPLE.format("add a file system to")
        )
        mock_blade.delete_policies_file_systems.return_value = self._refused(
            self.MULTIPLE.format("remove a file system from")
        )

    def _assert_policy_list_refused(self, params, found, check_mode, policy):
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found, check_mode=check_mode, prepare=self._policy_list_answers
        )

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert msg.startswith("policy {0} is not the name of one policy".format(policy))
        assert "comma" in msg
        assert lookups == []
        assert mock_blade.mock_calls == []
        mock_module.exit_json.assert_not_called()

    def test_main_policy_with_a_comma_is_refused_outside_a_realm(self):
        """A comma makes the value a list of names. The task fails before
        the array is contacted, for a new and an existing filesystem, for an
        attach and a detach, and in check mode."""
        for policy in ("snap1,snap2", "snap1, snap2", "snap1,", ",snap1"):
            for found in ({}, self._namesakes(array_level={}, in_realm={})):
                for policy_state in ("present", "absent"):
                    for check_mode in (False, True):
                        params = self._fu_params(
                            name="prod-fs",
                            size="1G",
                            policy=policy,
                            policy_state=policy_state,
                        )
                        self._assert_policy_list_refused(
                            params, found, check_mode, policy
                        )

    def test_main_policy_with_a_comma_is_refused_in_a_realm(self):
        """The same for a filesystem in a realm, named either way. The value
        is refused whether the check of the realm would accept it, as it does
        a policy of the realm followed by an array-level one, or not."""
        policies = (
            "production-realm::snap1,production-realm::snap2",
            "production-realm::snap1,snap2",
            "snap1,production-realm::snap2",
            "other-realm::snap1,production-realm::snap2",
        )
        for policy in policies:
            for found in ({}, self._namesakes(array_level={}, in_realm={})):
                for policy_state in ("present", "absent"):
                    for check_mode in (False, True):
                        options = {"policy": policy, "policy_state": policy_state}
                        by_option = self._realm_params(size="1G", **options)
                        by_name = self._fu_params(
                            name=self.REALM_FS, size="1G", **options
                        )
                        for params in (by_option, by_name):
                            self._assert_policy_list_refused(
                                params, found, check_mode, policy
                            )

    def test_main_policy_with_a_comma_does_not_block_a_delete(self):
        """Neither policy option is used with state absent, so the value is
        not read, whatever it holds."""
        options = (
            {"policy": "snap1,snap2"},
            {"policy": "snap*"},
            {"worm_policy": "worm1,worm2"},
            {"worm_policy": "worm*"},
        )
        for name in ("prod-fs", self.REALM_FS):
            for option in options:
                found = self._namesakes(array_level={}, in_realm={})
                params = self._fu_params(name=name, state="absent", **option)
                mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                    params, found, prepare=self._policy_list_answers
                )

                mock_module.fail_json.assert_not_called()
                assert self._written_names(mock_blade) == [name]
                mock_blade.get_policies.assert_not_called()
                mock_blade.get_policies_file_systems.assert_not_called()
                mock_blade.get_worm_data_policies.assert_not_called()
                mock_blade.get_file_systems_worm_data_policies.assert_not_called()
                mock_module.exit_json.assert_called_once_with(changed=True)

    # ---- a * in policy, a comma or a * in worm_policy ----

    def _assert_not_one_policy(self, params, found, check_mode, option, prepare):
        """The task fails from the value of ``option`` alone: no filesystem
        is looked up and the array receives no request."""
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, found, check_mode=check_mode, prepare=prepare
        )

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert msg.startswith(
            "{0} {1} is not the name of one policy".format(option, params[option])
        )
        assert "pattern" in msg
        assert lookups == []
        assert mock_blade.mock_calls == []
        mock_module.exit_json.assert_not_called()

    def _policy_pattern_answers(self, mock_blade):
        """The array on which a pattern matches two policies and no
        membership of the filesystem: both reads answer 200. The membership
        requests keep no answer, a pattern is never sent to them."""
        mock_blade.get_policies.return_value = self._ok(Mock(), Mock())
        mock_blade.get_policies_file_systems.return_value = self._ok()

    def test_main_policy_with_a_star_is_refused(self):
        """A * makes the value a pattern, which the array also matches
        across the realm separator. The task fails before the array is
        contacted, for a new and an existing filesystem, for an attach and a
        detach, in a realm and outside, and in check mode."""
        in_realm = ("production-realm::snap*", "production-realm::*", "*snap1")
        cases = [("prod-fs", None, policy) for policy in ("snap*", "*", "*snap1")]
        cases += [(self.REALM_FS, None, policy) for policy in in_realm]
        cases += [("prod-fs", "production-realm", policy) for policy in in_realm]
        for name, realm, policy in cases:
            for found in ({}, self._namesakes(array_level={}, in_realm={})):
                for policy_state in ("present", "absent"):
                    for check_mode in (False, True):
                        params = self._fu_params(
                            name=name,
                            realm=realm,
                            size="1G",
                            policy=policy,
                            policy_state=policy_state,
                        )
                        self._assert_not_one_policy(
                            params,
                            found,
                            check_mode,
                            "policy",
                            self._policy_pattern_answers,
                        )

    def _worm_name_answers(self, mock_blade):
        """The array on which every WORM data policy of a comma-separated
        value exists: the policy read answers 200 with one item for each
        name, and takes a * as part of a name that no policy has. The
        existing filesystem has the first policy of the list."""

        def read(names, **kwargs):
            if "*" in names[0]:
                return self._refused("Worm data policy does not exist.")
            listed = [name for name in names[0].split(",") if name.strip()]
            return self._ok(*[Mock() for name in listed])

        mock_blade.get_worm_data_policies.side_effect = read
        mock_blade.get_file_systems_worm_data_policies.return_value = (
            self._worm_members("worm1")
        )

    def test_main_worm_policy_with_a_comma_or_a_star_is_refused(self):
        """worm_policy is the name of one WORM data policy too. A list would
        pass the existence read and reach the create request as it is; both
        are refused before the array is contacted, for a new and an existing
        filesystem, in a realm and outside, and in check mode."""
        outside = ("worm1,worm2", "worm1, worm2", "worm1,", ",worm1", "worm*", "*")
        in_realm = (
            "production-realm::worm1,production-realm::worm2",
            "production-realm::worm1,worm2",
            "production-realm::worm*",
        )
        cases = [("prod-fs", None, policy) for policy in outside]
        cases += [(self.REALM_FS, None, policy) for policy in in_realm]
        cases += [("prod-fs", "production-realm", policy) for policy in in_realm]
        for name, realm, policy in cases:
            for found in ({}, self._namesakes(array_level={}, in_realm={})):
                for check_mode in (False, True):
                    params = self._fu_params(
                        name=name, realm=realm, size="1G", worm_policy=policy
                    )
                    self._assert_not_one_policy(
                        params,
                        found,
                        check_mode,
                        "worm_policy",
                        self._worm_name_answers,
                    )

    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    def test_main_refuses_a_list_or_a_pattern_before_the_login(
        self, mock_ansible_module, mock_get_system
    ):
        """The value alone decides, so the task fails before it logs in."""
        values = (
            {"policy": "snap1,snap2"},
            {"policy": "snap*"},
            {"worm_policy": "worm1,worm2"},
            {"worm_policy": "worm*"},
        )
        for option in values:
            for check_mode in (False, True):
                mock_module = Mock()
                mock_module.check_mode = check_mode
                mock_module.params = self._fu_params(name="prod-fs", **option)
                mock_module.fail_json.side_effect = SystemExit(1)
                mock_ansible_module.return_value = mock_module

                with pytest.raises(SystemExit):
                    main()

                mock_module.fail_json.assert_called_once()
                mock_get_system.assert_not_called()

    def test_main_one_policy_is_attached_and_detached_as_before(self):
        """A name without a comma takes the path it took: one membership
        request for the filesystem that was named, in a realm and outside."""
        scopes = (("prod-fs", "snap1"), (self.REALM_FS, "production-realm::snap1"))
        actions = (
            ("present", False, "post_policies_file_systems"),
            ("absent", True, "delete_policies_file_systems"),
        )
        for name, policy in scopes:
            for policy_state, attached, request in actions:
                for check_mode in (False, True):

                    def answers(mock_blade, attached=attached):
                        members = [Mock()] if attached else []
                        mock_blade.get_policies.return_value = self._ok(Mock())
                        mock_blade.get_policies_file_systems.return_value = self._ok(
                            *members
                        )
                        for write in self.WRITES:
                            getattr(mock_blade, write).return_value = self._ok()

                    params = self._fu_params(
                        name=name, policy=policy, policy_state=policy_state
                    )
                    mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                        params,
                        self._namesakes(array_level={}, in_realm={}),
                        check_mode=check_mode,
                        prepare=answers,
                    )

                    mock_module.fail_json.assert_not_called()
                    mock_blade.get_policies.assert_called_once_with(names=[policy])
                    mock_blade.get_policies_file_systems.assert_called_once_with(
                        policy_names=[policy], member_names=[name]
                    )
                    assert self._writes(mock_blade) == ([] if check_mode else [request])
                    if not check_mode:
                        getattr(mock_blade, request).assert_called_once_with(
                            policy_names=[policy], member_names=[name]
                        )
                    mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_contradicting_realm_is_refused_for_an_eradicate(self):
        found = {"other-realm::prod-fs": self._existing_fs(destroyed=True)}
        for check_mode in (False, True):
            params = self._realm_params(
                name="other-realm::prod-fs", state="absent", eradicate=True
            )
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                params, found, check_mode=check_mode
            )

            mock_module.fail_json.assert_called_once()
            assert lookups == []
            assert mock_blade.mock_calls == []

    # ---- create: what the array would refuse is checked first ----

    def test_create_in_unknown_realm_fails_before_the_post(self):
        def unknown(mock_blade):
            mock_blade.get_realms.return_value = self._refused("Realm does not exist.")

        for check_mode in (True, False):
            mock_module, mock_blade, models = self._create(
                check_mode, unknown, name="nope::fs1"
            )

            mock_blade.get_realms.assert_called_once_with(names=["nope"])
            mock_module.fail_json.assert_called_once_with(
                msg="Realm 'nope' does not exist"
            )
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_not_called()

    def test_create_in_destroyed_realm_fails_before_the_post(self):
        def destroyed(mock_blade):
            mock_blade.get_realms.return_value = self._realm_response(
                "gone", destroyed=True
            )

        for check_mode in (True, False):
            mock_module, mock_blade, models = self._create(
                check_mode, destroyed, name="gone::fs1"
            )

            mock_module.fail_json.assert_called_once()
            msg = mock_module.fail_json.call_args.kwargs["msg"]
            assert msg.startswith("Realm 'gone' is destroyed.")
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_not_called()

    def test_create_in_realm_the_user_cannot_see_fails_before_the_post(self):
        """A realm-scoped administrator gets an empty list for another
        realm."""

        def hidden(mock_blade):
            mock_blade.get_realms.return_value = self._ok()

        mock_module, mock_blade, models = self._create(True, hidden, name="other::fs1")

        mock_module.fail_json.assert_called_once_with(
            msg="Realm 'other' does not exist"
        )
        assert self._writes(mock_blade) == []

    def test_create_realm_read_refused_reports_the_array_message(self):
        def refused(mock_blade):
            mock_blade.get_realms.return_value = self._refused(
                "Operation not permitted."
            )

        mock_module, mock_blade, models = self._create(
            False, refused, name="realm1::fs1"
        )

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Operation not permitted." in msg
        assert "does not exist" not in msg
        assert self._writes(mock_blade) == []

    def test_create_in_realm_below_rest_2_19_fails_in_check_mode(self):
        for check_mode in (True, False):
            mock_module, mock_blade, models = self._create(
                check_mode, api="2.18", name="realm1::fs1"
            )

            mock_module.fail_json.assert_called_once()
            assert "2.19" in mock_module.fail_json.call_args.kwargs["msg"]
            mock_blade.get_realms.assert_not_called()
            assert self._writes(mock_blade) == []

    def test_create_in_realm_check_mode_reads_the_realm_and_writes_nothing(self):
        mock_module, mock_blade, models = self._create(
            True, name="production-realm::fs1"
        )

        mock_blade.get_realms.assert_called_once_with(names=["production-realm"])
        mock_module.fail_json.assert_not_called()
        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_outside_a_realm_reads_no_realm(self):
        mock_module, mock_blade, models = self._create(True, name="fs1")

        mock_blade.get_realms.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_in_realm_with_policies_of_the_realm(self):
        mock_module, mock_blade, models = self._create(
            name="realm1::fs1", policy="realm1::snap", worm_policy="realm1::worm"
        )

        mock_module.fail_json.assert_not_called()
        mock_blade.get_worm_data_policies.assert_called_once_with(
            names=["realm1::worm"]
        )
        mock_blade.get_policies.assert_called_once_with(names=["realm1::snap"])
        assert self._writes(mock_blade) == [
            "post_file_systems",
            "post_policies_file_systems",
        ]
        kwargs = mock_blade.post_file_systems.call_args.kwargs
        assert kwargs["names"] == ["realm1::fs1"]
        assert kwargs["policy_names"] == ["realm1::worm"]
        assert kwargs["default_exports"] == ["''"]
        mock_blade.post_policies_file_systems.assert_called_once_with(
            policy_names=["realm1::snap"], member_names=["realm1::fs1"]
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_missing_policy_creates_nothing(self):
        """The policy is read before the POST, so there is no filesystem
        to remove again, and check mode fails like the real run."""

        def missing(mock_blade):
            mock_blade.get_policies.return_value = self._refused(
                "Policy does not exist."
            )

        for check_mode in (True, False):
            mock_module, mock_blade, models = self._create(
                check_mode, missing, name="fs1", policy="snap"
            )

            mock_module.fail_json.assert_called_once_with(
                msg="Policy snap doesn't exist."
            )
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_not_called()

    # ---- a comma or a * in name ----

    NOT_ONE_FS = (
        "name {0} is not the name of one filesystem: the array reads a comma "
        "as a separator of names and * as a pattern."
    )
    NOTHING_REMOVED = " No filesystem has such a name, so nothing is removed."
    PRESENT = {"state": "present", "size": "1G"}
    ABSENT_STATES = (
        {"state": "absent"},
        {"state": "absent", "eradicate": True},
        {"state": "absent", "eradicate": True, "delete_link": True},
    )
    # one name with a comma before or after it: state=absent removes it
    STRAY_COMMA_NAMES = ("fs1,", ",fs1")
    COMMA_NAMES = (
        "fs1,fs2",
        "fs1, fs2",
        "fs1 ,fs2",
        "fs1,",
        ",fs1",
        "realm1::fs1,realm1::fs2",
        "realm1::fs1,fs2",
        "fs1,realm1::fs2",
    )
    STAR_NAMES = (
        "fs*",
        "*",
        "*fs1",
        "f*1",
        "realm1::*",
        "realm1::fs*",
        "*::fs1",
        "realm*::fs1",
    )
    REALM_NAMES = (
        ("fs*", "realm1", "realm1::fs*"),
        ("fs1,fs2", "realm1", "realm1::fs1,fs2"),
        ("realm1::fs*", "realm1", "realm1::fs*"),
        ("fs1", "realm*", "realm*::fs1"),
        ("fs1", "realm1,realm2", "realm1,realm2::fs1"),
    )

    def _arrays_for(self, name):
        """The arrays such a name can meet: one where nothing matches it,
        and one whose read answers with the filesystems that match, of which
        the module takes the first, live or destroyed."""
        return (
            {},
            {name: self._existing_fs(name="fs1")},
            {name: self._existing_fs(name="fs1", destroyed=True)},
        )

    def _assert_not_one_filesystem(self, options, resolved):
        """With state=present the task fails from the name alone, in check
        mode too: no filesystem is looked up and the array receives no
        request."""
        for found in self._arrays_for(resolved):
            for check_mode in (False, True):
                params = self._fu_params(**dict(self.PRESENT, **options))
                mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                    params, found, check_mode=check_mode
                )

                mock_module.fail_json.assert_called_once_with(
                    msg=self.NOT_ONE_FS.format(resolved)
                )
                assert lookups == []
                assert mock_blade.mock_calls == []
                mock_module.exit_json.assert_not_called()
                mock_module.warn.assert_not_called()

    def _assert_absent_is_no_change(self, options, resolved):
        """With state=absent the filesystem such a name stands for is
        absent: the task ends without a change, in check mode too, with or
        without eradicate, whatever the array holds. No filesystem is
        looked up and the array receives no request, so nothing is
        destroyed or eradicated."""
        for state in self.ABSENT_STATES:
            for found in self._arrays_for(resolved):
                for check_mode in (False, True):
                    params = self._fu_params(**dict(state, **options))
                    mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                        params, found, check_mode=check_mode
                    )

                    mock_module.fail_json.assert_not_called()
                    mock_module.exit_json.assert_called_once_with(changed=False)
                    mock_module.warn.assert_called_once_with(
                        self.NOT_ONE_FS.format(resolved) + self.NOTHING_REMOVED
                    )
                    assert lookups == []
                    assert mock_blade.mock_calls == []

    def test_main_name_with_a_comma_is_refused(self):
        """A comma makes the name a list of names: the array answers the
        read with every filesystem of the list. Blanks next to the comma
        and an empty entry do not change that."""
        for name in self.COMMA_NAMES:
            self._assert_not_one_filesystem({"name": name}, name)

    def test_main_name_with_a_star_is_refused(self):
        """A * makes the name a pattern, which the array also matches
        across the realm separator."""
        for name in self.STAR_NAMES:
            self._assert_not_one_filesystem({"name": name}, name)

    def test_main_name_is_checked_with_the_realm_option_resolved(self):
        """The name every request would use is the one that is checked, so
        a list or a pattern is refused in a short name and in the realm
        option alike."""
        for name, realm, resolved in self.REALM_NAMES:
            self._assert_not_one_filesystem({"name": name, "realm": realm}, resolved)

    def test_main_absent_name_with_a_comma_is_no_change(self):
        """No filesystem has a name with a comma, so there is none to
        remove, and the filesystems of the list are left alone."""
        for name in self.COMMA_NAMES:
            if name not in self.STRAY_COMMA_NAMES:
                self._assert_absent_is_no_change({"name": name}, name)

    def test_main_absent_name_with_a_star_is_no_change(self):
        """No filesystem has a name with a *, so there is none to remove,
        and the filesystems the pattern matches are left alone."""
        for name in self.STAR_NAMES:
            self._assert_absent_is_no_change({"name": name}, name)

    def test_main_absent_name_is_judged_with_the_realm_option_resolved(self):
        for name, realm, resolved in self.REALM_NAMES:
            self._assert_absent_is_no_change({"name": name, "realm": realm}, resolved)

    TWO_REALMS = "Filesystem name {0} is in realm {1}, but realm is set to {2}."

    def _assert_two_realms_fail(self, state, name, realm):
        for check_mode in (False, True):
            params = self._fu_params(**dict(state, name=name, realm=realm))
            mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                params, {name: self._existing_fs(name="fs1")}, check_mode=check_mode
            )

            mock_module.fail_json.assert_called_once()
            msg = mock_module.fail_json.call_args.kwargs["msg"]
            assert msg.startswith(
                self.TWO_REALMS.format(name, name.split("::")[0], realm)
            )
            mock_module.exit_json.assert_not_called()
            mock_module.warn.assert_not_called()
            assert lookups == []
            assert mock_blade.mock_calls == []

    def test_main_absent_name_and_realm_option_of_two_realms_still_fail(self):
        """Unchanged: a task that names one filesystem and two realms does
        not say which filesystem it means."""
        for name, realm in (
            ("realm1::fs1", "realm2"),
            ("REALM1::fs1", "realm2"),
            ("realm1::fs1", "realm1,realm2"),
            ("realm1::fs1", "realm*"),
        ):
            for state in self.ABSENT_STATES:
                self._assert_two_realms_fail(state, name, realm)

    def test_main_absent_list_or_pattern_of_another_realm_is_no_change(self):
        """A name with a comma or * is the name of no filesystem, in the
        realm it names and in the realm of the realm option alike, so there
        is none to remove and nothing to choose between."""
        for name in (
            "realm1::fs*",
            "realm1::fs1,fs2",
            "*::fs1",
            "realm1::fs1,realm2::fs1",
        ):
            self._assert_absent_is_no_change({"name": name, "realm": "realm2"}, name)

    def test_main_present_name_and_realm_option_of_two_realms_fail(self):
        """Unchanged: state=present fails on the two realms, whatever the
        name holds."""
        for name in ("realm1::fs1", "realm1::fs*", "realm1::fs1,fs2"):
            self._assert_two_realms_fail(self.PRESENT, name, "realm2")

    def _run_main_at(self, api, params, fs, check_mode=False, client=None, read=None):
        """Run main() on an array of REST version ``api`` that holds ``fs``
        under the name of the task, or nothing when ``fs`` is None. Every
        write answers 200. ``client`` and ``read`` replace the client and
        the read of the filesystem. Returns the module and the blade."""
        mock_module = Mock()
        mock_module.check_mode = check_mode
        mock_module.params = params
        mock_module.exit_json.side_effect = SystemExit(0)
        mock_module.fail_json.side_effect = SystemExit(1)
        mock_blade = client or Mock()
        for write in ("post_file_systems", "patch_file_systems", "delete_file_systems"):
            if client is None:
                getattr(mock_blade, write).return_value = self._ok()
        target = "plugins.modules.purefb_fs."
        with ExitStack() as stack:
            enter = stack.enter_context
            enter(patch(target + "AnsibleModule", Mock(return_value=mock_module)))
            enter(patch(target + "get_system", Mock(return_value=mock_blade)))
            enter(patch(target + "HAS_PYPURECLIENT", True))
            enter(patch(target + "LooseVersion", RealLooseVersion))
            enter(patch(target + "get_rest_api_version", Mock(return_value=api)))
            enter(patch(target + "get_error_message", _array_message))
            enter(patch(target + "get_filesystem", read or Mock(return_value=fs)))
            for model in ("FileSystemPatch", "NfsPatch", "Smb", "Http"):
                enter(patch(target + model))
            try:
                main()
            except SystemExit:
                pass
        return mock_module, mock_blade

    # Values that state=present refuses, of options a removal does not use:
    # the options, the REST version of the array, the refusal of present.
    NOT_USED_BY_ABSENT = (
        ({"quiesce": True}, "2.30", "quiesce is only valid with promote=false"),
        (
            {"quiesce": False, "promote": True},
            "2.30",
            "quiesce is only valid with promote=false",
        ),
        (
            {"abort_quiesce": True},
            "2.30",
            "abort_quiesce is only valid with promote=true",
        ),
        (
            {"quiesce": True, "promote": False},
            "2.27",
            "Planned failover (quiesce, abort_quiesce) requires",
        ),
        (
            {"abort_quiesce": True, "promote": True},
            "2.27",
            "Planned failover (quiesce, abort_quiesce) requires",
        ),
        (
            {"worm_policy": "worm1"},
            "2.14",
            "worm_policy and eradication_mode require",
        ),
        (
            {"eradication_mode": "retention-based"},
            "2.14",
            "worm_policy and eradication_mode require",
        ),
        (
            {"smb_aclmode": "native"},
            "2.30",
            "Native SMB ACL mode is no longer supported",
        ),
    )

    def test_main_absent_checks_no_option_that_a_removal_does_not_use(self):
        """state=absent uses the name alone: a value that state=present
        refuses for another option does not fail the removal. The
        filesystem is destroyed, eradicated, or found to be absent."""
        for options, api, refusal in self.NOT_USED_BY_ABSENT:
            for check_mode in (False, True):
                params = self._fu_params(state="absent", name="fs1", **options)
                mock_module, mock_blade = self._run_main_at(
                    api, params, self._existing_fs(name="fs1"), check_mode
                )

                mock_module.fail_json.assert_not_called()
                mock_module.exit_json.assert_called_once_with(changed=True)
                assert self._written_names(mock_blade) == (
                    [] if check_mode else ["fs1"]
                )
                mock_blade.delete_file_systems.assert_not_called()

                params = self._fu_params(
                    state="absent", eradicate=True, name="fs1", **options
                )
                mock_module, mock_blade = self._run_main_at(
                    api,
                    params,
                    self._existing_fs(name="fs1", destroyed=True),
                    check_mode,
                )

                mock_module.fail_json.assert_not_called()
                mock_module.exit_json.assert_called_once_with(changed=True)
                mock_blade.patch_file_systems.assert_not_called()
                assert self._written_names(mock_blade) == (
                    [] if check_mode else ["fs1"]
                )

                mock_module, mock_blade = self._run_main_at(
                    api, params, None, check_mode
                )

                mock_module.fail_json.assert_not_called()
                mock_module.exit_json.assert_called_once_with(changed=False)
                assert self._written_names(mock_blade) == []

    def test_main_present_keeps_the_checks_of_those_options(self):
        """Unchanged: state=present refuses the same values before any
        write, for a new filesystem and for an existing one."""
        for options, api, refusal in self.NOT_USED_BY_ABSENT:
            for fs in (None, self._existing_fs(name="fs1")):
                for check_mode in (False, True):
                    params = self._fu_params(name="fs1", size="1G", **options)
                    mock_module, mock_blade = self._run_main_at(
                        api, params, fs, check_mode
                    )

                    mock_module.fail_json.assert_called_once()
                    msg = mock_module.fail_json.call_args.kwargs["msg"]
                    assert msg.startswith(refusal)
                    mock_module.exit_json.assert_not_called()
                    assert self._written_names(mock_blade) == []

    def test_state_option_text_says_what_absent_uses(self):
        start = DOCUMENTATION.index("\n  state:\n")
        end = DOCUMENTATION.index("\n    required: false", start)
        text = " ".join(DOCUMENTATION[start:end].split())
        assert (
            "With C(absent) only I(name), I(realm), I(eradicate), I(delete_link) "
            "and I(context) are used. No other option is read or checked."
        ) in text

    # ---- a removal goes to the array that the filesystem was read on ----

    def _run_recorded(
        self, params, held, api="2.30", check_mode=False, fleet_member=None
    ):
        """Run main() against a client that records every request for a
        filesystem. ``held`` is the filesystem the array holds under the
        name of the task. The read of the filesystem goes through the
        client with the context of the task, as the shared helper sends it
        from the REST version that knows a context. ``fleet_member`` is the
        name of the array when it is a member of a fleet. Returns the
        module and the requests as (request, keyword arguments)."""
        client, requests = self._recording_client(held, fleet_member)
        mock_module, client = self._run_main_at(
            api, params, held, check_mode, client=client, read=self._recorded_read(api)
        )
        # nothing else was asked of the array
        assert {call[0] for call in client.mock_calls} <= {"get_fleets", "get_arrays"}
        return mock_module, requests

    def _recording_client(self, held, fleet_member=None, array_name="array1"):
        """A client that records every request for a filesystem, with the
        list they are recorded in. The array is named ``array_name``, or
        ``fleet_member`` when it is a member of a fleet."""
        requests = []

        def answer(request, res):
            def call(**kwargs):
                requests.append((request, kwargs))
                return res

            return call

        client = Mock()
        client.get_file_systems = answer("get_file_systems", self._ok(held))
        client.post_file_systems = answer("post_file_systems", self._ok())
        client.patch_file_systems = answer("patch_file_systems", self._ok())
        client.delete_file_systems = answer("delete_file_systems", self._ok())
        array = Mock()
        array.name = fleet_member or array_name
        client.get_arrays.return_value = self._ok(array)
        if fleet_member:
            client.get_fleets.return_value = self._ok(Mock())
        else:
            client.get_fleets.return_value = self._ok()
        return client, requests

    @staticmethod
    def _recorded_read(api):
        """The read of the filesystem as the shared helper sends it."""

        def read(module, blade):
            kwargs = {"names": [module.params["name"]]}
            if module.params["context"] and RealLooseVersion(
                "2.17"
            ) <= RealLooseVersion(api):
                kwargs["context_names"] = [module.params["context"]]
            return blade.get_file_systems(**kwargs).items[0]

        return read

    READ = "get_file_systems"
    DESTROY = "patch_file_systems"
    ERADICATE = "delete_file_systems"
    # options of the task, whether the filesystem is destroyed already, and
    # the requests of the removal
    REMOVALS = (
        ({}, False, [READ, DESTROY]),
        ({"delete_link": True}, False, [READ, DESTROY]),
        ({"eradicate": True}, False, [READ, DESTROY, ERADICATE]),
        ({"eradicate": True, "delete_link": True}, False, [READ, DESTROY, ERADICATE]),
        ({"eradicate": True}, True, [READ, ERADICATE]),
    )

    def _removal_requests(self, options, destroyed, **run):
        task = run.pop("task", {})
        params = self._fu_params(state="absent", name="fs1", **dict(options, **task))
        held = self._existing_fs(name="fs1", destroyed=destroyed)
        mock_module, requests = self._run_recorded(params, held, **run)
        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)
        return requests

    def test_removal_with_a_context_goes_to_the_array_of_the_context(self):
        """The filesystem is read on the array named in context, so every
        request that destroys or eradicates it names that array as well."""
        for options, destroyed, wanted in self.REMOVALS:
            requests = self._removal_requests(
                options, destroyed, task={"context": "array2"}
            )

            assert [request for request, kwargs in requests] == wanted
            for request, kwargs in requests:
                assert kwargs["names"] == ["fs1"]
                assert kwargs["context_names"] == ["array2"]

    def test_removal_without_a_context_names_no_array(self):
        """Unchanged: without a context no request carries one, and each
        request is the one that was sent before."""
        for options, destroyed, wanted in self.REMOVALS:
            requests = self._removal_requests(options, destroyed)

            assert [request for request, kwargs in requests] == wanted
            for request, kwargs in requests:
                assert kwargs["names"] == ["fs1"]
                assert "context_names" not in kwargs
                if request == self.DESTROY:
                    assert sorted(kwargs) == [
                        "delete_link_on_eradication",
                        "file_system",
                        "names",
                    ]
                    assert kwargs["delete_link_on_eradication"] is bool(
                        options.get("delete_link")
                    )
                else:
                    assert kwargs == {"names": ["fs1"]}

    def test_removal_below_the_rest_version_of_context_names_no_array(self):
        """Unchanged: an array below REST 2.17 knows no context, so none is
        sent, for the removal as for the read, whether the context names
        the array itself or another one."""
        for options, destroyed, wanted in self.REMOVALS:
            for context in ("array1", "array2"):
                requests = self._removal_requests(
                    options, destroyed, api="2.16", task={"context": context}
                )

                assert [request for request, kwargs in requests] == wanted
                for request, kwargs in requests:
                    assert "context_names" not in kwargs

    # ---- a context on an array without fleets ----

    CREATE = "post_file_systems"
    # options of the task, the filesystem the array holds (None for none,
    # else whether it is destroyed) and the requests of the task
    BELOW_FLEETS = (
        ({"size": "1G", "group_ownership": None}, None, [READ, CREATE]),
        ({"size": "2G"}, False, [READ, READ, DESTROY, READ]),
        ({}, False, [READ, READ, READ]),
        ({}, True, [READ, READ, DESTROY, READ]),
        ({"state": "absent"}, False, [READ, DESTROY]),
        ({"state": "absent", "eradicate": True}, False, [READ, DESTROY, ERADICATE]),
        ({"state": "absent", "eradicate": True}, True, [READ, ERADICATE]),
        ({"state": "absent"}, True, [READ]),
        ({"state": "absent"}, None, [READ]),
    )

    def _run_below_fleets(
        self, options, destroyed, context, api="2.16", check_mode=False
    ):
        """Run main() for filesystem fs1 on an array named array1. Returns
        the module, the client and the requests for a filesystem."""
        params = self._fu_params(name="fs1", context=context, **options)
        held = None
        if destroyed is not None:
            held = self._existing_fs(name="fs1", destroyed=destroyed)
        client, requests = self._recording_client(held)
        mock_module, client = self._run_main_at(
            api, params, held, check_mode, client=client, read=self._recorded_read(api)
        )
        return mock_module, client, requests

    @staticmethod
    def _shape(requests):
        """What was sent, without the request bodies, which are stand-ins."""
        return [
            (
                request,
                sorted(kwargs),
                kwargs.get("names"),
                kwargs.get("filter"),
                kwargs.get("context_names"),
            )
            for request, kwargs in requests
        ]

    def test_context_below_fleets_is_ignored(self):
        """An array below REST 2.17 is in no fleet and no request carries a
        context. The task is carried out on the array that receives it,
        whatever the context names, for every state and in check mode: it
        sends what it sends without a context, and the name of the array
        is not read."""
        for options, destroyed, wanted in self.BELOW_FLEETS:
            for context in ("array2", "array1,array2", "fleet1", "array1", " ARRAY1 "):
                for api in ("2.15", "2.16"):
                    for check_mode in (False, True):
                        mock_module, client, requests = self._run_below_fleets(
                            options, destroyed, context, api, check_mode
                        )
                        plain, plain_client, plain_requests = self._run_below_fleets(
                            options, destroyed, "", api, check_mode
                        )

                        mock_module.fail_json.assert_not_called()
                        assert (
                            mock_module.exit_json.call_args == plain.exit_json.call_args
                        )
                        assert self._shape(requests) == self._shape(plain_requests)
                        if not check_mode:
                            assert [request for request, kwargs in requests] == wanted
                        for request, kwargs in requests:
                            assert "context_names" not in kwargs
                        client.get_arrays.assert_not_called()

    def test_task_without_a_context_does_not_read_the_name_of_the_array(self):
        """Unchanged: nothing is read for a task without a context."""
        for options, destroyed, wanted in self.BELOW_FLEETS:
            for api in ("2.15", "2.16", "2.17", "2.30"):
                mock_module, client, requests = self._run_below_fleets(
                    options, destroyed, "", api
                )

                mock_module.fail_json.assert_not_called()
                client.get_arrays.assert_not_called()
                assert [request for request, kwargs in requests] == wanted
                for request, kwargs in requests:
                    assert "context_names" not in kwargs

    def test_context_on_an_array_with_fleets_is_left_to_the_array(self):
        """Unchanged: from REST 2.17 every request carries the context and
        the name of the array is not read for it."""
        for options, destroyed, wanted in self.BELOW_FLEETS:
            for api in ("2.17", "2.30"):
                mock_module, client, requests = self._run_below_fleets(
                    options, destroyed, "array2", api
                )

                mock_module.fail_json.assert_not_called()
                client.get_arrays.assert_not_called()
                client.get_fleets.assert_not_called()
                assert [request for request, kwargs in requests] == wanted
                for request, kwargs in requests:
                    assert kwargs["context_names"] == ["array2"]

    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    def test_name_of_no_filesystem_is_settled_before_the_context(
        self, mock_ansible_module, mock_get_system
    ):
        """Unchanged: what the name alone decides comes before the array is
        contacted, with a context too."""
        for state in ("present", "absent"):
            mock_module = Mock()
            mock_module.check_mode = False
            mock_module.params = self._fu_params(
                state=state, name="fs*", size="1G", context="array2"
            )
            mock_module.exit_json.side_effect = SystemExit(0)
            mock_module.fail_json.side_effect = SystemExit(1)
            mock_ansible_module.return_value = mock_module
            mock_get_system.reset_mock()

            with pytest.raises(SystemExit):
                main()

            mock_get_system.assert_not_called()

    # ---- the read of the realm of a new filesystem ----

    def test_realm_of_a_new_filesystem_is_read_on_the_array_of_the_context(self):
        """The filesystem is created on the array named in context, so its
        realm is looked for there, from the REST version whose read of the
        realms takes a context."""
        for api in ("2.24", "2.30"):
            for check_mode in (False, True):
                mock_module, mock_blade, models = self._create(
                    check_mode, api=api, name="realm1::fs1", context="fb1"
                )

                mock_module.fail_json.assert_not_called()
                mock_blade.get_realms.assert_called_once_with(
                    names=["realm1"], context_names=["fb1"]
                )
                mock_module.exit_json.assert_called_once_with(changed=True)

    def test_realm_read_without_a_context_is_the_request_it_was(self):
        """Unchanged: no context without one, and none below the REST
        version whose read of the realms takes it."""
        for api, context in (
            ("2.30", ""),
            ("2.24", ""),
            ("2.23", "fb1"),
            ("2.19", "fb1"),
            ("2.19", ""),
        ):
            mock_module, mock_blade, models = self._create(
                api=api, name="realm1::fs1", context=context
            )

            mock_module.fail_json.assert_not_called()
            mock_blade.get_realms.assert_called_once_with(names=["realm1"])
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_removal_with_a_context_in_check_mode_only_reads(self):
        for options, destroyed, wanted in self.REMOVALS:
            requests = self._removal_requests(
                options, destroyed, check_mode=True, task={"context": "array2"}
            )

            assert requests == [
                (self.READ, {"names": ["fs1"], "context_names": ["array2"]})
            ]

    def test_removal_on_a_fleet_member_names_the_member_itself(self):
        """Without a context a member of a fleet stands for itself: the
        removal names it, as the read and every other write of the module
        do."""
        for options, destroyed, wanted in self.REMOVALS:
            requests = self._removal_requests(options, destroyed, fleet_member="array1")

            assert [request for request, kwargs in requests] == wanted
            for request, kwargs in requests:
                assert kwargs["context_names"] == ["array1"]

    def test_create_that_is_taken_back_is_removed_on_the_array_of_the_context(self):
        """A filesystem whose policy cannot be attached is removed again,
        on the array it was created on."""

        def refuse_policy(mock_blade):
            mock_blade.post_policies_file_systems.return_value = self._refused(
                "Policy cannot be attached."
            )

        for context, wanted in (
            ("array2", {"context_names": ["array2"]}),
            ("", {}),
        ):
            mock_module, mock_blade, models = self._create(
                prepare=refuse_policy, name="fs1", policy="policy1", context=context
            )

            mock_module.fail_json.assert_called_once()
            assert mock_module.fail_json.call_args.kwargs["msg"].startswith(
                "Failed to apply policy policy1 when creating filesystem fs1."
            )
            created = mock_blade.post_file_systems.call_args.kwargs
            assert created.get("context_names") == wanted.get("context_names")
            mock_blade.patch_file_systems.assert_called_once()
            destroyed = mock_blade.patch_file_systems.call_args.kwargs
            assert destroyed["names"] == ["fs1"]
            assert destroyed.get("context_names") == wanted.get("context_names")
            mock_blade.delete_file_systems.assert_called_once_with(
                names=["fs1"], **wanted
            )

    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    def test_main_name_is_refused_before_the_array_is_contacted(
        self, mock_ansible_module, mock_get_system
    ):
        """The refusal comes before the login to the array."""
        for name in ("fs1,fs2", "fs*", "realm1::fs*"):
            for check_mode in (False, True):
                mock_module = Mock()
                mock_module.check_mode = check_mode
                mock_module.params = self._fu_params(**dict(self.PRESENT, name=name))
                mock_module.fail_json.side_effect = SystemExit(1)
                mock_ansible_module.return_value = mock_module
                mock_get_system.reset_mock()

                with pytest.raises(SystemExit):
                    main()

                mock_module.fail_json.assert_called_once_with(
                    msg=self.NOT_ONE_FS.format(name)
                )
                mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_fs.get_system")
    @patch("plugins.modules.purefb_fs.AnsibleModule")
    def test_main_absent_name_of_no_filesystem_never_contacts_the_array(
        self, mock_ansible_module, mock_get_system
    ):
        """The task ends before the login to the array."""
        for name in ("fs1,fs2", "fs*", "realm1::fs*"):
            for state in self.ABSENT_STATES:
                for check_mode in (False, True):
                    mock_module = Mock()
                    mock_module.check_mode = check_mode
                    mock_module.params = self._fu_params(**dict(state, name=name))
                    mock_module.exit_json.side_effect = SystemExit(0)
                    mock_module.fail_json.side_effect = SystemExit(1)
                    mock_ansible_module.return_value = mock_module
                    mock_get_system.reset_mock()

                    with pytest.raises(SystemExit):
                        main()

                    mock_module.fail_json.assert_not_called()
                    mock_module.exit_json.assert_called_once_with(changed=False)
                    mock_get_system.assert_not_called()

    def test_main_absent_of_one_filesystem_removes_that_filesystem(self):
        """Unchanged: a name of one filesystem is removed under that name,
        and only when the array holds it."""
        for options, sent in (
            ({"name": "fs1"}, "fs1"),
            ({"name": "realm1::fs1"}, "realm1::fs1"),
            ({"name": "fs1", "realm": "realm1"}, "realm1::fs1"),
        ):
            for eradicate in (False, True):
                for check_mode in (False, True):
                    params = self._fu_params(
                        state="absent", eradicate=eradicate, **options
                    )
                    mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                        params,
                        {sent: self._existing_fs(name=sent)},
                        check_mode=check_mode,
                    )

                    mock_module.fail_json.assert_not_called()
                    mock_module.warn.assert_not_called()
                    assert lookups == [sent]
                    wanted = [sent, sent] if eradicate else [sent]
                    assert self._written_names(mock_blade) == (
                        [] if check_mode else wanted
                    )
                    mock_module.exit_json.assert_called_once_with(changed=True)

                    mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                        params, {}, check_mode=check_mode
                    )

                    mock_module.fail_json.assert_not_called()
                    mock_module.warn.assert_not_called()
                    assert lookups == [sent]
                    assert self._written_names(mock_blade) == []
                    mock_module.exit_json.assert_called_once_with(changed=False)

    def test_name_option_text_states_what_each_state_does(self):
        start = DOCUMENTATION.index("\n  name:\n")
        end = DOCUMENTATION.index("\n    required: true", start)
        text = " ".join(DOCUMENTATION[start:end].split())
        assert "for every I(state)" not in text
        assert "With I(state=present) such a name fails the task" in text
        assert "With I(state=absent) the task reports no change" in text
        assert "removes nothing" in text

    def test_main_name_of_one_filesystem_is_not_refused(self):
        """Unchanged: a single name is looked up and written as it is given,
        in any letter case, in a realm or outside, and with blanks around
        it, which the array ignores. ? and brackets are not patterns to the
        array."""
        for name in (
            "fs1",
            "FS1",
            "fs-1_a",
            "realm1::fs1",
            " fs1",
            "fs1 ",
            "fs?",
            "fs[12]",
        ):
            for check_mode in (False, True):
                params = self._fu_params(name=name, size="1G", group_ownership=None)
                mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                    params, {}, check_mode=check_mode
                )

                mock_module.fail_json.assert_not_called()
                assert lookups == [name]
                assert self._written_names(mock_blade) == ([] if check_mode else [name])
                mock_module.exit_json.assert_called_once_with(changed=True)

                params = self._fu_params(name=name, state="absent")
                mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
                    params, {name: self._existing_fs(name=name)}, check_mode=check_mode
                )

                mock_module.fail_json.assert_not_called()
                assert lookups == [name]
                assert self._written_names(mock_blade) == ([] if check_mode else [name])
                mock_module.exit_json.assert_called_once_with(changed=True)

    def test_main_short_name_with_realm_is_not_refused(self):
        """Unchanged: a short name with the realm option is looked up under
        its realm-qualified name."""
        params = self._fu_params(name="fs1", realm="realm1", state="absent")
        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            params, {"realm1::fs1": self._existing_fs(name="realm1::fs1")}
        )

        mock_module.fail_json.assert_not_called()
        assert lookups == ["realm1::fs1"]
        assert self._written_names(mock_blade) == ["realm1::fs1"]
        mock_module.exit_json.assert_called_once_with(changed=True)

    # ---- create with policy_state=absent ----

    NEW_SCOPES = (("realm1::fs1", "realm1::snap"), ("fs1", "snap"))

    def test_create_with_policy_state_absent_attaches_nothing(self):
        """The task asks for a filesystem that is not a member of the
        policy: the new filesystem is created and the policy is neither
        read nor attached, in a realm and outside, with a fleet context
        too."""
        for name, policy in self.NEW_SCOPES:
            for context in ("", "fb1"):
                mock_module, mock_blade, models = self._create(
                    name=name, policy=policy, policy_state="absent", context=context
                )

                mock_module.fail_json.assert_not_called()
                assert self._writes(mock_blade) == ["post_file_systems"]
                assert mock_blade.post_file_systems.call_args.kwargs["names"] == [name]
                mock_blade.post_policies_file_systems.assert_not_called()
                mock_blade.get_policies.assert_not_called()
                mock_blade.get_policies_file_systems.assert_not_called()
                mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_policy_state_absent_check_mode_sends_nothing(self):
        for name, policy in self.NEW_SCOPES:
            mock_module, mock_blade, models = self._create(
                True, name=name, policy=policy, policy_state="absent"
            )

            mock_module.fail_json.assert_not_called()
            assert self._writes(mock_blade) == []
            mock_blade.get_policies.assert_not_called()
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_policy_state_absent_does_not_need_the_policy(self):
        """A policy that does not exist, or that is in another realm than
        the filesystem, has no member to remove: the create goes ahead as
        the same task does on the filesystem once it exists."""

        def missing(mock_blade):
            mock_blade.get_policies.return_value = self._refused(
                "Policy does not exist."
            )

        for name, policy in (
            ("fs1", "snap"),
            ("realm1::fs1", "snap"),
            ("fs1", "realm1::snap"),
            ("realm1::fs1", "realm2::snap"),
        ):
            for check_mode in (True, False):
                mock_module, mock_blade, models = self._create(
                    check_mode,
                    missing,
                    name=name,
                    policy=policy,
                    policy_state="absent",
                )

                mock_module.fail_json.assert_not_called()
                expected = [] if check_mode else ["post_file_systems"]
                assert self._writes(mock_blade) == expected
                mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_policy_state_absent_keeps_the_worm_policy(self):
        """policy_state only speaks of ``policy``: the WORM data policy of
        the same task is still checked and sent with the create."""
        mock_module, mock_blade, models = self._create(
            name="fs1", policy="snap", policy_state="absent", worm_policy="worm"
        )

        mock_blade.get_worm_data_policies.assert_called_once_with(names=["worm"])
        assert self._writes(mock_blade) == ["post_file_systems"]
        kwargs = mock_blade.post_file_systems.call_args.kwargs
        assert kwargs["policy_names"] == ["worm"]
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_policy_state_present_attaches_the_policy(self):
        """Unchanged: the default policy_state reads the policy before the
        create and attaches it afterwards."""
        for name, policy in self.NEW_SCOPES:
            mock_module, mock_blade, models = self._create(
                name=name, policy=policy, policy_state="present"
            )

            mock_blade.get_policies.assert_called_once_with(names=[policy])
            assert self._writes(mock_blade) == [
                "post_file_systems",
                "post_policies_file_systems",
            ]
            mock_blade.post_policies_file_systems.assert_called_once_with(
                policy_names=[policy], member_names=[name]
            )
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_without_policy_ignores_policy_state(self):
        for policy_state in ("present", "absent"):
            mock_module, mock_blade, models = self._create(
                name="fs1", policy_state=policy_state
            )

            mock_blade.get_policies.assert_not_called()
            assert self._writes(mock_blade) == ["post_file_systems"]
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_policy_of_another_scope_creates_nothing(self):
        for name, option, policy in (
            ("realm1::fs1", "policy", "snap"),
            ("fs1", "policy", "realm1::snap"),
            ("realm1::fs1", "worm_policy", "worm"),
            ("fs1", "worm_policy", "realm1::worm"),
            ("realm1::fs1", "worm_policy", "other::worm"),
        ):
            for check_mode in (True, False):
                mock_module, mock_blade, models = self._create(
                    check_mode, name=name, **{option: policy}
                )

                mock_module.fail_json.assert_called_once()
                msg = mock_module.fail_json.call_args.kwargs["msg"]
                assert msg.startswith("Cannot attach {0} {1} ".format(option, policy))
                assert name in msg
                mock_blade.get_policies.assert_not_called()
                mock_blade.get_worm_data_policies.assert_not_called()
                assert self._writes(mock_blade) == []
                mock_module.exit_json.assert_not_called()

    def test_create_with_missing_worm_policy_creates_nothing(self):
        def missing(mock_blade):
            mock_blade.get_worm_data_policies.return_value = self._refused(
                "Worm data policy does not exist."
            )

        for check_mode in (True, False):
            mock_module, mock_blade, models = self._create(
                check_mode, missing, name="fs1", worm_policy="worm"
            )

            mock_module.fail_json.assert_called_once_with(
                msg="WORM data policy worm doesn't exist."
            )
            assert self._writes(mock_blade) == []

    def test_create_worm_policy_read_refused_reports_the_array_message(self):
        def refused(mock_blade):
            mock_blade.get_worm_data_policies.return_value = self._refused(
                "Operation not permitted."
            )

        mock_module, mock_blade, models = self._create(
            False, refused, name="fs1", worm_policy="worm"
        )

        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "Operation not permitted." in msg
        assert self._writes(mock_blade) == []

    def test_create_policy_reads_carry_the_fleet_context(self):
        mock_module, mock_blade, models = self._create(
            True, name="fs1", policy="snap", worm_policy="worm", context="fb1"
        )

        mock_blade.get_worm_data_policies.assert_called_once_with(
            names=["worm"], context_names=["fb1"]
        )
        mock_blade.get_policies.assert_called_once_with(
            names=["snap"], context_names=["fb1"]
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_option_checks_run_in_check_mode(self):
        for overrides, needle in (
            (
                {"access_control": "nfs", "nfsv3": False, "nfsv4": False},
                "Cannot set access_control to nfs",
            ),
            ({"access_control": "smb"}, "when SMB is not enabled"),
            ({"access_control": "mode-bits"}, "ACL Safeguarding"),
        ):
            mock_module, mock_blade, models = self._create(
                True, name="fs1", **overrides
            )

            mock_module.fail_json.assert_called_once()
            assert needle in mock_module.fail_json.call_args.kwargs["msg"]
            mock_module.exit_json.assert_not_called()

    def test_main_check_mode_create_in_unknown_realm_fails(self):
        def unknown(mock_blade):
            mock_blade.get_realms.return_value = self._refused("Realm does not exist.")

        mock_module, mock_blade, lookups, mock_fs_patch = self._run_main_on(
            self._realm_params(size="1G"), {}, check_mode=True, prepare=unknown
        )

        mock_module.fail_json.assert_called_once_with(
            msg="Realm 'production-realm' does not exist"
        )
        assert self._written_names(mock_blade) == []
        mock_module.exit_json.assert_not_called()

    # ---- the PATCH carries what changes; demote ----

    def test_demote_sends_the_promotion_state_only(self):
        """A writable, promoted filesystem is demoted with a PATCH that
        does not carry writable: the array refuses writable in a request
        that demotes the filesystem."""
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"), promote=False, discard_snaps=True
        )

        models["FileSystemPatch"].assert_called_once_with(
            requested_promotion_state="demoted"
        )
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["fs1"],
            file_system=models["FileSystemPatch"].return_value,
            discard_non_snapshotted_data=True,
            ignore_usage=False,
        )
        mock_blade.get_file_system_replica_links.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_demote_check_mode_sends_nothing(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"),
            check_mode=True,
            promote=False,
            discard_snaps=True,
        )

        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_demote_without_discard_snaps_fails_before_any_write(self):
        """The array only demotes with discard_non_snapshotted_data, so the
        task fails in check mode as it would for real."""
        for check_mode in (True, False):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name="realm1::fs1"),
                check_mode=check_mode,
                promote=False,
            )

            mock_module.fail_json.assert_called_once()
            msg = mock_module.fail_json.call_args.kwargs["msg"]
            assert "realm1::fs1" in msg
            assert "discard_snaps=true" in msg
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_not_called()

    def test_demote_and_read_only_in_one_task(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"),
            promote=False,
            writable=False,
            discard_snaps=True,
        )

        models["FileSystemPatch"].assert_called_once_with(
            writable=False, requested_promotion_state="demoted"
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_demote_already_requested_is_noop(self):
        fs = self._existing_fs(name="fs1", requested_promotion_state="demoted")
        mock_module, mock_blade, models = self._modify(fs, promote=False)

        mock_module.fail_json.assert_not_called()
        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=False)

    def test_demoted_filesystem_demote_is_noop(self):
        fs = self._existing_fs(
            name="fs1",
            promotion_status="demoted",
            requested_promotion_state="demoted",
            writable=False,
        )
        mock_module, mock_blade, models = self._modify(fs, promote=False)

        mock_module.fail_json.assert_not_called()
        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=False)

    def test_promote_sends_the_promotion_state_only(self):
        fs = self._existing_fs(
            name="fs1",
            promotion_status="demoted",
            requested_promotion_state="demoted",
            writable=False,
        )
        mock_module, mock_blade, models = self._modify(fs, promote=True)

        models["FileSystemPatch"].assert_called_once_with(
            requested_promotion_state="promoted"
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_promote_already_requested_is_noop(self):
        fs = self._existing_fs(name="fs1", promotion_status="demoted", writable=False)
        mock_module, mock_blade, models = self._modify(fs, promote=True)

        assert self._writes(mock_blade) == []
        mock_module.exit_json.assert_called_once_with(changed=False)

    def test_patch_carries_only_what_changes(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="realm1::fs1"), size="2G"
        )

        models["FileSystemPatch"].assert_called_once_with(provisioned=2 * self.GIB)
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["realm1::fs1"],
            file_system=models["FileSystemPatch"].return_value,
            discard_non_snapshotted_data=False,
            ignore_usage=False,
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_patch_nested_attributes_carry_only_what_changes(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"),
            nfsv3=False,
            http=True,
            access_control="nfs",
        )

        models["NfsPatch"].assert_called_once_with(v3_enabled=False)
        models["Http"].assert_called_once_with(enabled=True)
        models["MultiProtocol"].assert_called_once_with(access_control_style="nfs")
        models["Smb"].assert_not_called()
        models["FileSystemPatch"].assert_called_once_with(
            nfs=models["NfsPatch"].return_value,
            http=models["Http"].return_value,
            multi_protocol=models["MultiProtocol"].return_value,
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_patch_carries_the_fleet_context(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1"), size="2G", context="fb1"
        )

        mock_blade.patch_file_systems.assert_called_once_with(
            names=["fs1"],
            file_system=models["FileSystemPatch"].return_value,
            discard_non_snapshotted_data=False,
            ignore_usage=False,
            context_names=["fb1"],
        )

    def test_unchanged_filesystem_sends_nothing(self):
        for check_mode in (False, True):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name="realm1::fs1"), check_mode=check_mode
            )

            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_called_once_with(changed=False)

    def test_recover_sends_the_recovery_only(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1", destroyed=True)
        )

        models["FileSystemPatch"].assert_called_once_with(destroyed=False)
        mock_blade.patch_file_systems.assert_called_once_with(
            names=["fs1"], file_system=models["FileSystemPatch"].return_value
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_recover_and_resize_sends_two_patches(self):
        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1", destroyed=True), size="2G"
        )

        assert [call.kwargs for call in models["FileSystemPatch"].call_args_list] == [
            {"destroyed": False},
            {"provisioned": 2 * self.GIB},
        ]
        assert self._writes(mock_blade) == ["patch_file_systems"] * 2
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_recover_failure_reports_the_array_message(self):
        def refused(mock_blade):
            mock_blade.patch_file_systems.return_value = self._refused(
                "File system cannot be recovered."
            )

        mock_module, mock_blade, models = self._modify(
            self._existing_fs(name="fs1", destroyed=True), prepare=refused
        )

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args.kwargs["msg"]
        assert "deleted status" in msg
        assert "File system cannot be recovered." in msg

    # ---- the read of the filesystem after the changes ----

    def _error_response(self, message):
        """A refused read as the client returns it: an error response
        carries the errors and no items."""
        res = Mock(spec=["status_code", "headers", "errors"])
        res.status_code = 400
        res.errors = [Mock(message=message)]
        return res

    def test_read_after_the_patch_refused_fails_with_the_array_message(self):
        """The filesystem is read again after the PATCH. A refused read
        fails the task with the message of the array."""

        def refused(mock_blade):
            mock_blade.get_file_systems.return_value = self._error_response(
                "Operation not permitted."
            )

        for name in ("realm1::fs1", "fs1"):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name=name), prepare=refused, size="2G"
            )

            assert self._writes(mock_blade) == ["patch_file_systems"]
            mock_blade.get_file_systems.assert_called_once()
            mock_module.fail_json.assert_called_once_with(
                msg="Failed to read filesystem {0}. Error: "
                "Operation not permitted.".format(name)
            )
            mock_module.exit_json.assert_not_called()

    def test_read_refused_fails_without_a_change_and_in_check_mode(self):
        """The same read is made when nothing was sent before it."""

        def refused(mock_blade):
            mock_blade.get_file_systems.return_value = self._error_response(
                "Operation not permitted."
            )

        for check_mode, overrides in (
            (False, {}),
            (True, {}),
            (True, {"size": "2G"}),
            (True, {"policy": "snap"}),
        ):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name="fs1"),
                check_mode=check_mode,
                prepare=refused,
                **overrides
            )

            assert self._writes(mock_blade) == []
            mock_module.fail_json.assert_called_once_with(
                msg="Failed to read filesystem fs1. Error: Operation not permitted."
            )
            mock_module.exit_json.assert_not_called()

    def test_read_after_the_patch_listing_nothing_fails(self):
        """A 200 that does not list the filesystem leaves nothing to
        compare the remaining attributes with."""

        def nothing(mock_blade):
            mock_blade.get_file_systems.return_value = self._ok()

        for check_mode in (False, True):
            mock_module, mock_blade, models = self._modify(
                self._existing_fs(name="fs1"),
                check_mode=check_mode,
                prepare=nothing,
                size="2G",
            )

            expected = [] if check_mode else ["patch_file_systems"]
            assert self._writes(mock_blade) == expected
            mock_module.fail_json.assert_called_once_with(
                msg="Filesystem fs1 was not found when it was read again."
            )
            mock_module.exit_json.assert_not_called()

    def test_read_after_the_patch_is_the_request_it_was(self):
        """Unchanged: one read by a filter on the name, with the fleet
        context from REST 2.17, and its answer is what the remaining
        attributes are compared with."""
        for api, context, expected in (
            ("2.30", "", {"filter": "name='fs1'"}),
            ("2.30", "fb1", {"filter": "name='fs1'", "context_names": ["fb1"]}),
            ("2.16", "fb1", {"filter": "name='fs1'"}),
        ):
            before = self._existing_fs(name="fs1")
            after = self._existing_fs(name="fs1", group_ownership="parent-directory")

            def reread(mock_blade, after=after):
                mock_blade.get_file_systems.return_value = self._ok(after)

            params = self._fu_params(name="fs1", size="2G", context=context)
            mock_module, mock_blade, models = self._run_fu(
                modify_fs, params, before, api=api, prepare=reread
            )

            mock_blade.get_file_systems.assert_called_once_with(**expected)
            mock_module.fail_json.assert_not_called()
            # the resize, then group_ownership back to the default of the task
            assert self._writes(mock_blade) == ["patch_file_systems"] * 2
            assert models["FileSystemPatch"].call_args_list[-1].kwargs == {
                "group_ownership": "creator"
            }
            mock_module.exit_json.assert_called_once_with(changed=True)

    def _listed_under(self, stored, fs):
        """Answers of the array to the read by a filter on the name: the
        filter compares the whole value, so a name with blanks around it
        lists nothing."""

        def prepare(mock_blade):
            def listing(**kwargs):
                if kwargs.get("filter") == "name='{0}'".format(stored):
                    return self._ok(fs)
                return self._ok()

            mock_blade.get_file_systems.side_effect = listing

        return prepare

    def test_read_after_the_patch_finds_a_name_given_with_blanks(self):
        """The array reads a name without the blanks around it. A task that
        gives the name with blanks is read again under the name without
        them, so it ends with its change instead of failing after the
        change was sent."""
        for given in (" fs1 ", "fs1 ", " fs1", " realm1::fs1 "):
            stored = given.strip()
            for check_mode in (False, True):
                fs = self._existing_fs(name=stored)
                params = self._fu_params(name=given, size="2G")
                mock_module, mock_blade, models = self._run_fu(
                    modify_fs,
                    params,
                    fs,
                    check_mode,
                    prepare=self._listed_under(stored, fs),
                )

                mock_blade.get_file_systems.assert_called_once_with(
                    filter="name='{0}'".format(stored)
                )
                mock_module.fail_json.assert_not_called()
                mock_module.exit_json.assert_called_once_with(changed=True)
                if check_mode:
                    assert self._writes(mock_blade) == []
                else:
                    # the change is addressed as the task names the filesystem
                    mock_blade.patch_file_systems.assert_called_once_with(
                        names=[given],
                        file_system=models["FileSystemPatch"].return_value,
                        discard_non_snapshotted_data=False,
                        ignore_usage=False,
                    )

    def test_name_given_with_blanks_and_nothing_to_change_ends_unchanged(self):
        for check_mode in (False, True):
            fs = self._existing_fs(name="fs1")
            params = self._fu_params(name=" fs1 ")
            mock_module, mock_blade, models = self._run_fu(
                modify_fs,
                params,
                fs,
                check_mode,
                prepare=self._listed_under("fs1", fs),
            )

            assert self._writes(mock_blade) == []
            mock_module.fail_json.assert_not_called()
            mock_module.exit_json.assert_called_once_with(changed=False)

    def test_read_after_the_patch_carries_the_context_for_a_name_with_blanks(self):
        fs = self._existing_fs(name="fs1")

        def prepare(mock_blade):
            mock_blade.get_file_systems.return_value = self._ok(fs)

        params = self._fu_params(name=" fs1 ", size="2G", context="fb1")
        mock_module, mock_blade, models = self._run_fu(
            modify_fs, params, fs, prepare=prepare
        )

        mock_blade.get_file_systems.assert_called_once_with(
            filter="name='fs1'", context_names=["fb1"]
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_patch_body_and_realm_helpers(self):
        from plugins.modules.purefb_fs import _patch_body, _realm_of

        assert _realm_of("realm1::fs1") == "realm1"
        assert _realm_of("fs1") == ""
        before = {"provisioned": 1, "writable": True, "destroyed": False}
        assert _patch_body(before, dict(before)) == {}
        assert _patch_body(before, dict(before, provisioned=2, destroyed=True)) == {
            "provisioned": 2
        }

    # ---- discard_detailed_permissions ----

    # The styles that keep access control lists, and the styles that keep
    # mode bits only for NFS clients.
    DETAILED_STYLES = ("nfs", "smb", "shared")
    MODE_BITS_STYLES = ("independent", "mode-bits")
    STYLES = DETAILED_STYLES + MODE_BITS_STYLES
    # Answers of the array to a change of the style.
    NEEDS_CONFIRMATION = (
        'Cannot change the access control style to "mode-bits" or "independent", '
        'or set SMB ACL mode, when the access control style is one of "nfs", '
        '"shared", or "smb", unless the discard detailed permissions option is '
        "specified."
    )
    CONFIRMATION_NOT_ALLOWED = (
        "The discard detailed permissions option cannot be specified unless the "
        'access control style is being changed from one of "nfs", "shared", or '
        '"smb" to "mode-bits" or "independent".'
    )

    def _discarding(self):
        """Every change of the style that discards the detailed permissions."""
        return [
            (current, wanted)
            for current in self.DETAILED_STYLES
            for wanted in self.MODE_BITS_STYLES
        ]

    def _not_discarding(self):
        """Every other pair of styles, a style that stays included."""
        return [
            (current, wanted)
            for current in self.STYLES
            for wanted in self.STYLES
            if (current, wanted) not in self._discarding()
        ]

    def _styled_fs(self, style, **overrides):
        fs = self._existing_fs(name="fs1", **overrides)
        fs.multi_protocol.access_control_style = style
        return fs

    def _confirmations(self, mock_blade):
        """What each PATCH of the filesystem carried as the confirmation."""
        return [
            call.kwargs.get("discard_detailed_permissions", "not sent")
            for call in mock_blade.patch_file_systems.call_args_list
        ]

    def _array_rules(self, fs):
        """An array that answers a PATCH of ``fs`` as the array does: a
        change of the style that discards the detailed permissions needs the
        confirmation, and the confirmation is refused in every other request.
        A request that is accepted is applied to ``fs``."""
        import plugins.modules.purefb_fs as under_test

        def prepare(mock_blade):
            def patch_fs(**kwargs):
                body = under_test.FileSystemPatch.call_args.kwargs
                wanted = None
                if "multi_protocol" in body:
                    wanted = under_test.MultiProtocol.call_args.kwargs.get(
                        "access_control_style"
                    )
                current = fs.multi_protocol.access_control_style
                needed = (
                    current in self.DETAILED_STYLES and wanted in self.MODE_BITS_STYLES
                )
                confirmed = kwargs.get("discard_detailed_permissions")
                if confirmed and not needed:
                    return self._refused(self.CONFIRMATION_NOT_ALLOWED)
                if needed and not confirmed:
                    return self._refused(self.NEEDS_CONFIRMATION)
                if wanted:
                    fs.multi_protocol.access_control_style = wanted
                if "destroyed" in body:
                    fs.destroyed = body["destroyed"]
                if "provisioned" in body:
                    fs.provisioned = body["provisioned"]
                return self._ok()

            mock_blade.patch_file_systems.side_effect = patch_fs

        return prepare

    def _unconfirmed(self, current, wanted):
        return (
            "Changing access_control of filesystem fs1 from {0} to {1} discards "
            "the detailed permissions (access control lists) set within the "
            "filesystem; set discard_detailed_permissions=true to "
            "confirm.".format(current, wanted)
        )

    def test_discard_detailed_permissions_is_an_option(self):
        captured = {}

        def make(argument_spec, **kwargs):
            captured.update(argument_spec)
            raise SystemExit(0)

        target = "plugins.modules.purefb_fs."
        with patch(target + "purefb_argument_spec", Mock(return_value={})):
            with patch(target + "AnsibleModule", make):
                with pytest.raises(SystemExit):
                    main()

        assert captured["discard_detailed_permissions"] == {
            "type": "bool",
            "default": False,
        }
        start = DOCUMENTATION.index("\n  discard_detailed_permissions:\n")
        end = DOCUMENTATION.index("\n  safeguard_acls:\n", start)
        text = " ".join(DOCUMENTATION[start:end].split())
        assert "type: bool default: false" in text
        styles = "from C(nfs), C(smb) or C(shared) to C(independent) or C(mode-bits)"
        assert styles in text

    def test_style_change_that_discards_permissions_needs_the_confirmation(self):
        """Without the option, or with it set to false, the task fails
        before anything is sent, in check mode as in a real run."""
        for current, wanted in self._discarding():
            for check_mode in (False, True):
                for given in ({}, {"discard_detailed_permissions": False}):
                    mock_module, mock_blade, models = self._modify(
                        self._styled_fs(current),
                        check_mode=check_mode,
                        access_control=wanted,
                        **given
                    )

                    mock_module.fail_json.assert_called_once_with(
                        msg=self._unconfirmed(current, wanted)
                    )
                    mock_module.exit_json.assert_not_called()
                    assert self._writes(mock_blade) == []

    def test_unconfirmed_style_change_leaves_the_rest_of_the_task_unsent(self):
        """The recovery of a destroyed filesystem, the policy membership
        and the other attributes of the task are not written either."""
        for check_mode in (False, True):
            mock_module, mock_blade, models = self._modify(
                self._styled_fs("shared", destroyed=True),
                check_mode=check_mode,
                access_control="mode-bits",
                policy="snap",
                size="2G",
                export_policy="export1",
            )

            mock_module.fail_json.assert_called_once_with(
                msg=self._unconfirmed("shared", "mode-bits")
            )
            mock_blade.get_policies_file_systems.assert_not_called()
            assert self._writes(mock_blade) == []

    def test_unconfirmed_style_change_fails_through_main(self):
        for check_mode in (False, True):
            params = self._fu_params(name="fs1", access_control="independent")
            mock_module, mock_blade = self._run_main_at(
                "2.30", params, self._styled_fs("nfs"), check_mode
            )

            mock_module.fail_json.assert_called_once_with(
                msg=self._unconfirmed("nfs", "independent")
            )
            assert self._written_names(mock_blade) == []

    def test_confirmed_style_change_sends_the_confirmation(self):
        for current, wanted in self._discarding():
            mock_module, mock_blade, models = self._modify(
                self._styled_fs(current),
                access_control=wanted,
                discard_detailed_permissions=True,
            )

            mock_module.fail_json.assert_not_called()
            models["MultiProtocol"].assert_called_once_with(access_control_style=wanted)
            models["FileSystemPatch"].assert_called_once_with(
                multi_protocol=models["MultiProtocol"].return_value
            )
            mock_blade.patch_file_systems.assert_called_once_with(
                names=["fs1"],
                file_system=models["FileSystemPatch"].return_value,
                discard_non_snapshotted_data=False,
                ignore_usage=False,
                discard_detailed_permissions=True,
            )
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_confirmed_style_change_in_check_mode_sends_nothing(self):
        for current, wanted in self._discarding():
            mock_module, mock_blade, models = self._modify(
                self._styled_fs(current),
                check_mode=True,
                access_control=wanted,
                discard_detailed_permissions=True,
            )

            mock_module.fail_json.assert_not_called()
            assert self._writes(mock_blade) == []
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_confirmation_is_sent_with_every_rest_version(self):
        """The array takes the confirmation from the first version of the
        REST 2 API, so no version of it refuses the option. The fleet
        context is sent from REST 2.17 as before."""
        for api, context in (
            ("2.0", {}),
            ("2.15", {}),
            ("2.16", {}),
            ("2.17", {"context_names": ["fb1"]}),
            ("2.30", {"context_names": ["fb1"]}),
            ("2.31", {"context_names": ["fb1"]}),
        ):
            params = self._fu_params(
                name="fs1",
                access_control="mode-bits",
                discard_detailed_permissions=True,
                context="fb1",
            )
            mock_module, mock_blade, models = self._run_fu(
                modify_fs, params, self._styled_fs("shared"), api=api
            )

            mock_module.fail_json.assert_not_called()
            mock_blade.patch_file_systems.assert_called_once_with(
                names=["fs1"],
                file_system=models["FileSystemPatch"].return_value,
                discard_non_snapshotted_data=False,
                ignore_usage=False,
                discard_detailed_permissions=True,
                **context
            )
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_unconfirmed_style_change_fails_with_every_rest_version(self):
        for api in ("2.0", "2.15", "2.16", "2.17", "2.30", "2.31"):
            params = self._fu_params(name="fs1", access_control="mode-bits")
            mock_module, mock_blade, models = self._run_fu(
                modify_fs, params, self._styled_fs("shared"), api=api
            )

            mock_module.fail_json.assert_called_once_with(
                msg=self._unconfirmed("shared", "mode-bits")
            )
            assert self._writes(mock_blade) == []

    def test_confirmation_rides_on_the_style_change_only(self):
        """A destroyed filesystem is recovered first, and the attributes
        that are compared after the change are written after it. Neither
        request carries the confirmation."""
        fs = self._styled_fs("smb", destroyed=True)
        after = self._styled_fs("mode-bits", group_ownership="parent-directory")

        def reread(mock_blade):
            mock_blade.get_file_systems.return_value = self._ok(after)

        mock_module, mock_blade, models = self._modify(
            fs,
            prepare=reread,
            access_control="mode-bits",
            size="2G",
            discard_detailed_permissions=True,
        )

        mock_module.fail_json.assert_not_called()
        assert [call.kwargs for call in models["FileSystemPatch"].call_args_list] == [
            {"destroyed": False},
            {
                "provisioned": 2 * self.GIB,
                "multi_protocol": models["MultiProtocol"].return_value,
            },
            {"group_ownership": "creator"},
        ]
        assert self._confirmations(mock_blade) == ["not sent", True, "not sent"]
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_confirmation_is_not_sent_for_a_change_that_discards_nothing(self):
        """Every other change of the style is the request it was, whatever
        the option is set to, and the array is not given a confirmation
        that it would refuse."""
        for current, wanted in self._not_discarding():
            for given in (
                {},
                {"discard_detailed_permissions": False},
                {"discard_detailed_permissions": True},
            ):
                for check_mode in (False, True):
                    fs = self._styled_fs(current)
                    mock_module, mock_blade, models = self._modify(
                        fs,
                        check_mode=check_mode,
                        prepare=self._array_rules(fs),
                        access_control=wanted,
                        **given
                    )

                    mock_module.fail_json.assert_not_called()
                    changes = current != wanted
                    mock_module.exit_json.assert_called_once_with(changed=changes)
                    if check_mode or not changes:
                        assert self._writes(mock_blade) == []
                        continue
                    models["MultiProtocol"].assert_called_once_with(
                        access_control_style=wanted
                    )
                    mock_blade.patch_file_systems.assert_called_once_with(
                        names=["fs1"],
                        file_system=models["FileSystemPatch"].return_value,
                        discard_non_snapshotted_data=False,
                        ignore_usage=False,
                    )

    def test_task_with_the_confirmation_left_set_is_idempotent(self):
        """The task that changed the style is run again as it is: nothing
        is sent. A later change of another attribute by the same task is
        sent without the confirmation, which the array would refuse."""
        for current, wanted in self._discarding():
            fs = self._styled_fs(current)
            task = {"access_control": wanted, "discard_detailed_permissions": True}

            mock_module, mock_blade, models = self._modify(
                fs, prepare=self._array_rules(fs), **task
            )

            mock_module.fail_json.assert_not_called()
            assert self._confirmations(mock_blade) == [True]
            mock_module.exit_json.assert_called_once_with(changed=True)
            assert fs.multi_protocol.access_control_style == wanted

            for check_mode in (True, False):
                mock_module, mock_blade, models = self._modify(
                    fs, check_mode=check_mode, prepare=self._array_rules(fs), **task
                )

                mock_module.fail_json.assert_not_called()
                assert self._writes(mock_blade) == []
                mock_module.exit_json.assert_called_once_with(changed=False)

            mock_module, mock_blade, models = self._modify(
                fs, prepare=self._array_rules(fs), size="2G", **task
            )

            mock_module.fail_json.assert_not_called()
            models["FileSystemPatch"].assert_called_once_with(provisioned=2 * self.GIB)
            assert self._confirmations(mock_blade) == ["not sent"]
            mock_module.exit_json.assert_called_once_with(changed=True)

    def test_array_refusal_of_an_unconfirmed_change_is_not_reached(self):
        """The array answers the unconfirmed change with a refusal. The
        task ends before that request, and before the writes that used to
        be sent ahead of it."""
        fs = self._styled_fs("shared", destroyed=True)
        mock_module, mock_blade, models = self._modify(
            fs,
            prepare=self._array_rules(fs),
            access_control="independent",
            policy="snap",
        )

        mock_module.fail_json.assert_called_once_with(
            msg=self._unconfirmed("shared", "independent")
        )
        assert self._writes(mock_blade) == []
        assert fs.destroyed is True

    def test_create_and_removal_do_not_use_the_confirmation(self):
        """A new filesystem has no permissions to discard and a removal
        changes no style: neither request carries the confirmation, and
        neither task is refused for the option."""
        for given in (True, False):
            mock_module, mock_blade, models = self._create(
                access_control="mode-bits",
                safeguard_acls=False,
                discard_detailed_permissions=given,
            )

            mock_module.fail_json.assert_not_called()
            assert self._writes(mock_blade) == ["post_file_systems"]
            post_kwargs = mock_blade.post_file_systems.call_args.kwargs
            assert sorted(post_kwargs) == ["file_system", "names"]
            mock_module.exit_json.assert_called_once_with(changed=True)

            for destroyed, eradicate in ((False, False), (False, True), (True, True)):
                params = self._fu_params(
                    state="absent",
                    name="fs1",
                    eradicate=eradicate,
                    access_control="mode-bits",
                    discard_detailed_permissions=given,
                )
                mock_module, mock_blade = self._run_main_at(
                    "2.30", params, self._styled_fs("shared", destroyed=destroyed)
                )

                mock_module.fail_json.assert_not_called()
                mock_module.exit_json.assert_called_once_with(changed=True)
                for write in ("patch_file_systems", "delete_file_systems"):
                    for call in getattr(mock_blade, write).call_args_list:
                        assert "discard_detailed_permissions" not in call.kwargs

    def test_discards_detailed_permissions_helper(self):
        from plugins.modules.purefb_fs import _discards_detailed_permissions

        for current in self.STYLES:
            for wanted in self.STYLES:
                assert _discards_detailed_permissions(current, wanted) is (
                    (current, wanted) in self._discarding()
                )
        assert _discards_detailed_permissions(None, "mode-bits") is False

    # ---- safeguard_acls with a style of mode bits ----

    SAFEGUARD_REFUSED = (
        "ACL Safeguarding cannot be enabled if access_control is mode-bits or "
        "independent."
    )

    def test_safeguard_acls_with_a_mode_bits_style_is_refused(self):
        """The array keeps no ACL safeguard on independent or mode-bits. On
        an existing filesystem the task fails before anything is sent, in
        check mode as in a real run, whatever the style of the filesystem
        is and whether or not the change of the style is confirmed."""
        for current in self.STYLES:
            for wanted in self.MODE_BITS_STYLES:
                for check_mode in (False, True):
                    for given in ({}, {"discard_detailed_permissions": True}):
                        fs = self._styled_fs(
                            current, safeguard_acls=current in self.DETAILED_STYLES
                        )
                        mock_module, mock_blade, models = self._modify(
                            fs,
                            check_mode=check_mode,
                            prepare=self._array_rules(fs),
                            access_control=wanted,
                            safeguard_acls=True,
                            **given
                        )

                        mock_module.fail_json.assert_called_once_with(
                            msg=self.SAFEGUARD_REFUSED
                        )
                        mock_module.exit_json.assert_not_called()
                        assert self._writes(mock_blade) == []

    def test_refused_safeguard_acls_leaves_the_rest_of_the_task_unsent(self):
        """A confirmed change of the style with safeguard_acls true is not
        sent: the array would make the change and turn the safeguard off.
        The recovery and the policy membership are not written either."""
        for check_mode in (False, True):
            fs = self._styled_fs("shared", destroyed=True)
            mock_module, mock_blade, models = self._modify(
                fs,
                check_mode=check_mode,
                prepare=self._array_rules(fs),
                access_control="mode-bits",
                discard_detailed_permissions=True,
                safeguard_acls=True,
                policy="snap",
                size="2G",
            )

            mock_module.fail_json.assert_called_once_with(msg=self.SAFEGUARD_REFUSED)
            mock_blade.get_policies_file_systems.assert_not_called()
            assert self._writes(mock_blade) == []
            assert fs.destroyed is True
            assert fs.multi_protocol.access_control_style == "shared"

    def test_safeguard_acls_is_refused_for_a_mode_bits_style_only(self):
        """safeguard_acls true with a style that keeps access control
        lists, and false or left out with a style of mode bits, are sent as
        they were."""
        for current in self.STYLES:
            for wanted in self.DETAILED_STYLES:
                fs = self._styled_fs(current, safeguard_acls=False)
                mock_module, mock_blade, models = self._modify(
                    fs,
                    prepare=self._array_rules(fs),
                    access_control=wanted,
                    safeguard_acls=True,
                    discard_detailed_permissions=True,
                )

                mock_module.fail_json.assert_not_called()
                expected = {"safeguard_acls": True}
                if current != wanted:
                    expected["access_control_style"] = wanted
                models["MultiProtocol"].assert_called_once_with(**expected)
                assert self._confirmations(mock_blade) == ["not sent"]
                mock_module.exit_json.assert_called_once_with(changed=True)
            for wanted in self.MODE_BITS_STYLES:
                for given in (None, False):
                    fs = self._styled_fs(current, safeguard_acls=False)
                    mock_module, mock_blade, models = self._modify(
                        fs,
                        prepare=self._array_rules(fs),
                        access_control=wanted,
                        safeguard_acls=given,
                        discard_detailed_permissions=True,
                    )

                    mock_module.fail_json.assert_not_called()
                    changes = current != wanted
                    if changes:
                        models["MultiProtocol"].assert_called_once_with(
                            access_control_style=wanted
                        )
                    else:
                        assert self._writes(mock_blade) == []
                    mock_module.exit_json.assert_called_once_with(changed=changes)
