# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_local_ds module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import re
import sys
import multiprocessing
import ctypes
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

import yaml

from plugins.modules.purefb_local_ds import (
    EXAMPLES,
    main,
    _get_lds,
    _find_attached_server,
    _context_kwargs,
)


def _base_params(**overrides):
    params = {
        "name": "myserver_local",
        "state": "present",
        "domain": None,
        "context": "",
    }
    params.update(overrides)
    return params


class TestPurefbLocalDs:
    """Test cases for purefb_local_ds module"""

    # ---------------- helper-function unit tests ----------------

    def test_context_kwargs_returns_empty_without_context(self):
        """_context_kwargs returns {} when no context is set"""
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}

    def test_context_kwargs_returns_kwargs_when_set(self):
        """_context_kwargs returns context_names when a context is set"""
        module = Mock()
        module.params = {"context": "peer1"}
        assert _context_kwargs(module) == {"context_names": ["peer1"]}

    def test_get_lds_returns_first_item(self):
        """_get_lds returns the first item when present"""
        module = Mock()
        module.params = {"name": "myserver_local", "context": ""}

        lds = Mock()
        lds.name = "myserver_local"

        blade = Mock()
        response = Mock()
        response.status_code = 200
        response.items = [lds]
        blade.get_directory_services_local_directory_services.return_value = response

        assert _get_lds(module, blade) is lds
        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=["myserver_local"]
        )

    def test_get_lds_returns_none_when_empty(self):
        """_get_lds returns None when items is empty"""
        module = Mock()
        module.params = {"name": "myserver_local", "context": ""}

        blade = Mock()
        response = Mock()
        response.status_code = 200
        response.items = []
        blade.get_directory_services_local_directory_services.return_value = response

        assert _get_lds(module, blade) is None

    def test_find_attached_server_returns_name(self):
        """_find_attached_server returns server name when one is attached"""
        module = Mock()
        module.params = {"name": "myserver_local", "context": ""}

        server = Mock()
        server.name = "myserver"
        response = Mock()
        response.status_code = 200
        response.items = [server]

        blade = Mock()
        blade.get_servers.return_value = response

        assert _find_attached_server(module, blade) == "myserver"
        blade.get_servers.assert_called_once_with(
            filter="local_directory_service.name='myserver_local'"
        )

    def test_find_attached_server_returns_none_when_no_server(self):
        """_find_attached_server returns None when no server is attached"""
        module = Mock()
        module.params = {"name": "myserver_local", "context": ""}

        response = Mock()
        response.status_code = 200
        response.items = []

        blade = Mock()
        blade.get_servers.return_value = response

        assert _find_attached_server(module, blade) is None

    def test_find_attached_server_returns_none_on_error(self):
        """_find_attached_server returns None on API error"""
        module = Mock()
        module.params = {"name": "myserver_local", "context": ""}

        response = Mock()
        response.status_code = 400
        response.items = []

        blade = Mock()
        blade.get_servers.return_value = response

        assert _find_attached_server(module, blade) is None

    # ---------------- main() flows ----------------

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.LocalDirectoryServicePost")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_creates_lds_with_domain(
        self, mock_ansible_module, mock_get_system, mock_lds_post, mock_loose_version
    ):
        """Test creating a new LDS with an explicit domain"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(domain="local")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.17", "2.24"]
        mock_get_system.return_value = blade

        # LDS doesn't exist yet
        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        # Successful create
        post_response = Mock()
        post_response.status_code = 200
        post_response.items = []
        blade.post_directory_services_local_directory_services.return_value = (
            post_response
        )

        try:
            main()
        except SystemExit:
            pass

        blade.post_directory_services_local_directory_services.assert_called_once()
        call_kwargs = blade.post_directory_services_local_directory_services.call_args[
            1
        ]
        assert call_kwargs["names"] == ["myserver_local"]
        mock_lds_post.assert_called_once_with(domain="local")
        module.exit_json.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.LocalDirectoryServicePost")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_creates_lds_without_domain(
        self, mock_ansible_module, mock_get_system, mock_lds_post, mock_loose_version
    ):
        """Test creating a new LDS without a domain (array default)"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params()
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        post_response = Mock()
        post_response.status_code = 200
        post_response.items = []
        blade.post_directory_services_local_directory_services.return_value = (
            post_response
        )

        try:
            main()
        except SystemExit:
            pass

        # domain omitted → body built with no arguments
        mock_lds_post.assert_called_once_with()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_create_check_mode_skips_post(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test create reports changed but skips POST in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(domain="local")
        module.check_mode = True
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        try:
            main()
        except SystemExit:
            pass

        blade.post_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_create_fails_on_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test create surfaces API error via fail_json"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(domain="local")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        post_response = Mock()
        post_response.status_code = 400
        post_response.errors = []
        blade.post_directory_services_local_directory_services.return_value = (
            post_response
        )

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert (
            "Failed to create local directory service"
            in module.fail_json.call_args[1]["msg"]
        )

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.LocalDirectoryService")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_updates_domain(
        self, mock_ansible_module, mock_get_system, mock_lds, mock_loose_version
    ):
        """Test PATCHing the domain of an existing LDS"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(domain="corp-local")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "myserver_local"
        existing.domain = "local"
        existing.server = None
        existing.realms = []

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        patch_response = Mock()
        patch_response.status_code = 200
        patch_response.items = []
        blade.patch_directory_services_local_directory_services.return_value = (
            patch_response
        )

        try:
            main()
        except SystemExit:
            pass

        blade.patch_directory_services_local_directory_services.assert_called_once()
        mock_lds.assert_called_once_with(domain="corp-local")
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_update_idempotent_when_domain_matches(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test update is a no-op when the domain already matches"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(domain="local")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "myserver_local"
        existing.domain = "local"
        existing.server = None
        existing.realms = []

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        try:
            main()
        except SystemExit:
            pass

        blade.patch_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_update_no_domain_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test update is a no-op when domain param is omitted (never resets it)"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params()  # domain=None
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "myserver_local"
        existing.domain = "somedomain"
        existing.server = None
        existing.realms = []

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        try:
            main()
        except SystemExit:
            pass

        blade.patch_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.LocalDirectoryService")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_update_warns_when_attached(
        self, mock_ansible_module, mock_get_system, mock_lds, mock_loose_version
    ):
        """Test update warns when patching domain on an LDS that is server-attached"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.warn = Mock()
        module.params = _base_params(domain="new.domain")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        server = Mock()
        server.name = "myserver"
        existing = Mock()
        existing.name = "myserver_local"
        existing.domain = "local"
        existing.server = server
        existing.realms = []

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        patch_response = Mock()
        patch_response.status_code = 200
        patch_response.items = []
        blade.patch_directory_services_local_directory_services.return_value = (
            patch_response
        )

        try:
            main()
        except SystemExit:
            pass

        module.warn.assert_called_once()
        assert "myserver" in module.warn.call_args[0][0]
        blade.patch_directory_services_local_directory_services.assert_called_once()

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.LocalDirectoryService")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_update_fails_with_attached_context_in_message(
        self, mock_ansible_module, mock_get_system, mock_lds, mock_loose_version
    ):
        """Test update failure mentions attached server name in error message"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.warn = Mock()
        module.params = _base_params(domain="new.domain")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        server = Mock()
        server.name = "myserver"
        existing = Mock()
        existing.name = "myserver_local"
        existing.domain = "local"
        existing.server = server
        existing.realms = []

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        patch_response = Mock()
        patch_response.status_code = 400
        patch_response.errors = []
        blade.patch_directory_services_local_directory_services.return_value = (
            patch_response
        )

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "myserver" in msg
        assert "myserver_local" in msg

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_deletes_lds(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test deleting an existing, detached LDS"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "myserver_local"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        server_response = Mock()
        server_response.status_code = 200
        server_response.items = []
        blade.get_servers.return_value = server_response

        delete_response = Mock()
        delete_response.status_code = 200
        blade.delete_directory_services_local_directory_services.return_value = (
            delete_response
        )

        try:
            main()
        except SystemExit:
            pass

        blade.delete_directory_services_local_directory_services.assert_called_once_with(
            names=["myserver_local"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_delete_refused_when_attached(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test delete refuses when LDS is still attached to a server"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "myserver_local"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        server = Mock()
        server.name = "myserver"
        server_response = Mock()
        server_response.status_code = 200
        server_response.items = [server]
        blade.get_servers.return_value = server_response

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "myserver" in msg
        assert "Detach" in msg or "detach" in msg
        blade.delete_directory_services_local_directory_services.assert_not_called()

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_delete_nonexistent_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test state=absent on a nonexistent LDS reports changed=False"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent", name="ghost")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        try:
            main()
        except SystemExit:
            pass

        blade.delete_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_delete_check_mode_skips_call(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test delete reports changed but skips the DELETE call in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent")
        module.check_mode = True
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "myserver_local"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_directory_services.return_value = (
            get_response
        )

        server_response = Mock()
        server_response.status_code = 200
        server_response.items = []
        blade.get_servers.return_value = server_response

        try:
            main()
        except SystemExit:
            pass

        blade.delete_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_main_fails_on_unsupported_api_version(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test failure when the array API version is older than MIN_REQUIRED_API_VERSION"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params()
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.17", "2.18", "2.19"]
        mock_get_system.return_value = blade

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", False)
    def test_main_fails_without_sdk(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test failure when py-pure-client SDK is not installed"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params()
        module.check_mode = False
        mock_ansible_module.return_value = module

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]


# ---------------- realm names ----------------

REALM_LDS = "realm1::tenant_local"
REALM_SERVER = "realm1::tenant-srv"


def _reference(name):
    ref = Mock()
    ref.name = name
    return ref


def _lds(name, domain, server=None):
    """A local directory service as the array returns it"""
    lds = Mock()
    lds.name = name
    lds.domain = domain
    lds.server = _reference(server) if server else None
    lds.realms = [_reference(name.rpartition("::")[0])] if "::" in name else []
    return lds


def _response(items=None, status_code=200):
    res = Mock()
    res.status_code = status_code
    res.items = items if items is not None else []
    return res


@patch("plugins.modules.purefb_local_ds.LooseVersion")
@patch("plugins.modules.purefb_local_ds.LocalDirectoryService")
@patch("plugins.modules.purefb_local_ds.LocalDirectoryServicePost")
@patch("plugins.modules.purefb_local_ds.get_system")
@patch("plugins.modules.purefb_local_ds.AnsibleModule")
@patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
def _run_main(
    mock_ansible_module,
    mock_get_system,
    mock_post_model,
    mock_patch_model,
    mock_loose_version,
    params=None,
    existing=None,
    servers=None,
    check_mode=False,
    lookup=None,
):
    """Run main() against a mocked array; return module, client and models"""
    mock_loose_version.return_value.__gt__ = Mock(return_value=False)
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    mock_ansible_module.return_value = module

    blade = Mock()
    blade.get_versions.return_value.items = ["2.24"]
    if not isinstance(existing, list):
        existing = [existing] if existing else []
    blade.get_directory_services_local_directory_services.return_value = (
        lookup if lookup is not None else _response(existing)
    )
    blade.get_servers.return_value = _response(servers or [])
    blade.post_directory_services_local_directory_services.return_value = _response()
    blade.patch_directory_services_local_directory_services.return_value = _response()
    blade.delete_directory_services_local_directory_services.return_value = _response()
    mock_get_system.return_value = blade

    try:
        main()
    except SystemExit:
        pass
    return module, blade, mock_post_model, mock_patch_model


class TestPurefbLocalDsRealm:
    """A local directory service in a realm is addressed by its full name"""

    def test_get_lds_reads_the_realm_name_as_given(self):
        module = Mock()
        module.params = {"name": REALM_LDS, "context": ""}
        lds = _lds(REALM_LDS, "tenant1")
        blade = Mock()
        blade.get_directory_services_local_directory_services.return_value = _response(
            [lds]
        )

        assert _get_lds(module, blade) is lds
        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=[REALM_LDS]
        )

    def test_find_attached_server_filters_on_the_full_name(self):
        module = Mock()
        module.params = {"name": REALM_LDS, "context": ""}
        blade = Mock()
        blade.get_servers.return_value = _response([_reference(REALM_SERVER)])

        assert _find_attached_server(module, blade) == REALM_SERVER
        blade.get_servers.assert_called_once_with(
            filter="local_directory_service.name='realm1::tenant_local'"
        )

    def test_create_in_a_realm_sends_the_full_name(self):
        module, blade, post_model, _patch_model = _run_main(
            params=_base_params(name=REALM_LDS, domain="tenant1")
        )

        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=[REALM_LDS]
        )
        post = blade.post_directory_services_local_directory_services
        post.assert_called_once()
        assert post.call_args[1]["names"] == [REALM_LDS]
        post_model.assert_called_once_with(domain="tenant1")
        assert module.exit_json.call_args[1]["changed"] is True

    def test_create_in_a_realm_check_mode_sends_nothing(self):
        module, blade, _post_model, _patch_model = _run_main(
            params=_base_params(name=REALM_LDS, domain="tenant1"), check_mode=True
        )

        blade.post_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_domain_change_in_a_realm_sends_the_full_name(self):
        module, blade, _post_model, patch_model = _run_main(
            params=_base_params(name=REALM_LDS, domain="tenant2"),
            existing=_lds(REALM_LDS, "tenant1"),
        )

        patch_call = blade.patch_directory_services_local_directory_services
        patch_call.assert_called_once()
        assert patch_call.call_args[1]["names"] == [REALM_LDS]
        patch_model.assert_called_once_with(domain="tenant2")
        module.warn.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_domain_change_in_a_realm_warns_when_attached(self):
        module, blade, _post_model, _patch_model = _run_main(
            params=_base_params(name=REALM_LDS, domain="tenant2"),
            existing=_lds(REALM_LDS, "tenant1", server=REALM_SERVER),
        )

        module.warn.assert_called_once()
        assert REALM_SERVER in module.warn.call_args[0][0]
        blade.patch_directory_services_local_directory_services.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_realm_lds_unchanged_when_the_domain_matches(self):
        module, blade, _post_model, _patch_model = _run_main(
            params=_base_params(name=REALM_LDS, domain="tenant1"),
            existing=_lds(REALM_LDS, "tenant1"),
        )

        blade.patch_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_realm_lds_unchanged_when_the_domain_is_omitted(self):
        # the array defaulted the domain to the name without the realm
        module, blade, _post_model, _patch_model = _run_main(
            params=_base_params(name="realm1::tenant-local"),
            existing=_lds("realm1::tenant-local", "tenant-local"),
        )

        blade.patch_directory_services_local_directory_services.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_delete_in_a_realm_sends_the_full_name(self):
        module, blade, _post_model, _patch_model = _run_main(
            params=_base_params(name=REALM_LDS, state="absent"),
            existing=_lds(REALM_LDS, "tenant1"),
        )

        blade.get_servers.assert_called_once_with(
            filter="local_directory_service.name='realm1::tenant_local'"
        )
        blade.delete_directory_services_local_directory_services.assert_called_once_with(
            names=[REALM_LDS]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_in_a_realm_refused_while_attached(self):
        for check_mode in (False, True):
            module, blade, _post_model, _patch_model = _run_main(
                params=_base_params(name=REALM_LDS, state="absent"),
                existing=_lds(REALM_LDS, "tenant1", server=REALM_SERVER),
                servers=[_reference(REALM_SERVER)],
                check_mode=check_mode,
            )

            module.fail_json.assert_called_once()
            assert REALM_SERVER in module.fail_json.call_args[1]["msg"]
            blade.delete_directory_services_local_directory_services.assert_not_called()

    def test_bare_name_is_not_completed_with_a_realm(self):
        # the array-level namesake of a realm LDS is a different object
        module, blade, post_model, _patch_model = _run_main(
            params=_base_params(name="tenant_local", domain="tenant1")
        )

        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=["tenant_local"]
        )
        post = blade.post_directory_services_local_directory_services
        assert post.call_args[1]["names"] == ["tenant_local"]
        post_model.assert_called_once_with(domain="tenant1")
        assert module.exit_json.call_args[1]["changed"] is True


# ---------------- documented examples ----------------

# The array accepts a domain of at most 15 characters, alphanumerics and
# hyphens; without a domain it takes the first 15 characters of the name
# (without the realm) and refuses the create when they are no valid domain.
VALID_DOMAIN = re.compile(r"^[A-Za-z0-9-]{1,15}$")


def _example_tasks():
    """Arguments of every purefb_local_ds task in EXAMPLES, blocks included"""
    tasks = []
    pending = list(yaml.safe_load(EXAMPLES))
    while pending:
        task = pending.pop(0)
        pending.extend(task.get("block", []))
        if "everpure.flashblade.purefb_local_ds" in task:
            tasks.append(task["everpure.flashblade.purefb_local_ds"])
    return tasks


class TestPurefbLocalDsExamples:
    """The documented examples keep to what the array accepts"""

    def test_example_domains_are_valid(self):
        domains = [task["domain"] for task in _example_tasks() if "domain" in task]
        assert domains
        for domain in domains:
            assert VALID_DOMAIN.match(domain), domain

    def test_examples_without_a_domain_have_a_name_the_array_can_default(self):
        names = [
            task["name"]
            for task in _example_tasks()
            if "domain" not in task and task.get("state", "present") == "present"
        ]
        assert names
        for name in names:
            assert VALID_DOMAIN.match(name.rpartition("::")[2][:15]), name

    def test_examples_show_the_realm_form(self):
        realm_tasks = [task for task in _example_tasks() if "::" in task["name"]]
        assert realm_tasks
        for task in realm_tasks:
            realm, sep, leaf = task["name"].rpartition("::")
            assert realm and sep and leaf


# ---------------- one name per task ----------------


class TestPurefbLocalDsOneName:
    """The array reads a comma in a name as the separator of a list"""

    def _assert_refused(self, module, blade):
        module.fail_json.assert_called_once()
        assert "comma" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()
        blade.get_directory_services_local_directory_services.assert_not_called()
        blade.get_servers.assert_not_called()
        blade.post_directory_services_local_directory_services.assert_not_called()
        blade.patch_directory_services_local_directory_services.assert_not_called()
        blade.delete_directory_services_local_directory_services.assert_not_called()

    def test_delete_of_two_names_deletes_nothing(self):
        # the array answers the lookup with both; the server filter on the
        # text "lds-a,lds-b" matches no server although lds-a is attached
        for check_mode in (False, True):
            module, blade, _post_model, _patch_model = _run_main(
                params=_base_params(name="lds-a,lds-b", state="absent"),
                existing=[_lds("lds-a", "lds-a", server="srv-a"), _lds("lds-b", "b")],
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            module.warn.assert_called_once()
            assert "'lds-a,lds-b'" in module.warn.call_args[0][0]
            assert blade.mock_calls == []

    def test_domain_change_of_two_names_refused_before_any_request(self):
        for check_mode in (False, True):
            module, blade, _post_model, _patch_model = _run_main(
                params=_base_params(name="lds-b,lds-a", domain="corp-local"),
                existing=[_lds("lds-b", "b"), _lds("lds-a", "lds-a", server="srv-a")],
                check_mode=check_mode,
            )

            self._assert_refused(module, blade)

    def test_two_realm_names_refused_before_any_request(self):
        name = "tenant_local,{0}".format(REALM_LDS)
        module, blade, _post_model, _patch_model = _run_main(
            params=_base_params(name=name, state="present", domain="tenant1"),
            existing=[
                _lds("tenant_local", "local"),
                _lds(REALM_LDS, "tenant1", server=REALM_SERVER),
            ],
        )

        self._assert_refused(module, blade)

    def test_comma_name_refused_when_nothing_exists(self):
        module, blade, _post_model, _patch_model = _run_main(
            params=_base_params(name="lds-a,lds-b", domain="corp-local")
        )

        self._assert_refused(module, blade)

    def test_attached_domain_change_warning_does_not_say_refused(self):
        module, _blade, _post_model, _patch_model = _run_main(
            params=_base_params(name=REALM_LDS, domain="tenant2"),
            existing=_lds(REALM_LDS, "tenant1", server=REALM_SERVER),
        )

        text = module.warn.call_args[0][0]
        assert REALM_LDS in text and REALM_SERVER in text
        assert "only permitted when detached" not in text
        assert "may reject" in text


# ---------------- a lookup the array does not answer ----------------

# What the array answers for a name it does not have, for a fleet context
# that is no member of its fleet and for a blank name. All come with
# status 400.
MISSING = "Local directory service does not exist."
NOT_IN_FLEET = "Cannot find array in fleet"
BLANK_NAME = "Missing or invalid parameter."
# What the module says when the array named in context is not in the fleet.
NOT_IN_FLEET_MSG = (
    "Array array2 named in context is not in the fleet. "
    "Error: Cannot find array in fleet"
)
# Names the array answers with BLANK_NAME: empty, or blanks only.
BLANK_NAMES = ("", " ", "   ", "\t", " \n\t\r ", "\u00a0", "\u3000")


def _refused(message=None, status_code=400):
    """An error answer: a status and a list of errors, no items"""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    res.errors = [Mock(message=message)] if message else []
    return res


def _error_message(response, default="Unknown error"):
    """What get_error_message of module_utils returns for an answer"""
    errors = list(getattr(response, "errors", None) or [])
    return errors[0].message if errors else default


def _assert_nothing_written(blade):
    blade.get_servers.assert_not_called()
    blade.post_directory_services_local_directory_services.assert_not_called()
    blade.patch_directory_services_local_directory_services.assert_not_called()
    blade.delete_directory_services_local_directory_services.assert_not_called()


@patch("plugins.modules.purefb_local_ds.get_error_message", side_effect=_error_message)
class TestPurefbLocalDsLookup:
    """Only the answer that the name does not exist reads as absent"""

    def _module(self, name="lds1", context=""):
        module = Mock()
        module.params = {"name": name, "context": context}
        module.fail_json = Mock(side_effect=SystemExit)
        return module

    def _blade(self, lookup):
        blade = Mock()
        blade.get_directory_services_local_directory_services.return_value = lookup
        return blade

    def test_get_lds_missing_name_is_none(self, _mock_err):
        module = self._module()

        assert _get_lds(module, self._blade(_refused(MISSING))) is None
        module.fail_json.assert_not_called()

    def test_get_lds_missing_realm_name_is_none(self, _mock_err):
        # the array gives the same answer for a name in a realm
        module = self._module(name=REALM_LDS)
        blade = self._blade(_refused(MISSING))

        assert _get_lds(module, blade) is None
        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=[REALM_LDS]
        )
        module.fail_json.assert_not_called()

    def test_get_lds_missing_name_is_matched_without_regard_to_case(self, _mock_err):
        module = self._module()
        blade = self._blade(_refused("Local directory service DOES NOT EXIST."))

        assert _get_lds(module, blade) is None
        module.fail_json.assert_not_called()

    def test_get_lds_existing_and_empty_answers_are_unchanged(self, _mock_err):
        module = self._module()
        lds = _lds("lds1", "lds1")

        assert _get_lds(module, self._blade(_response([lds]))) is lds
        assert _get_lds(module, self._blade(_response([]))) is None
        module.fail_json.assert_not_called()

    def test_get_lds_context_that_is_not_in_the_fleet_names_the_array(self, _mock_err):
        # the array is named as the task gave it
        for context in ("array2", "Array2"):
            module = self._module(context=context)
            blade = self._blade(_refused(NOT_IN_FLEET))

            try:
                _get_lds(module, blade)
            except SystemExit:
                pass

            lookup = blade.get_directory_services_local_directory_services
            lookup.assert_called_once_with(names=["lds1"], context_names=[context])
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert msg == (
                "Array {0} named in context is not in the fleet. "
                "Error: Cannot find array in fleet".format(context)
            )

    def test_get_lds_read_refused_for_another_reason_keeps_its_message(self, _mock_err):
        # with a context too: only the answer about the fleet names the array
        for status_code in (400, 403, 500):
            module = self._module(context="array2")

            try:
                _get_lds(module, self._blade(_refused(status_code=status_code)))
            except SystemExit:
                pass

            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert msg == (
                "Failed to read local directory service lds1. Error: Unknown error"
            )

    def test_get_lds_any_other_status_fails(self, _mock_err):
        for status_code in (400, 401, 403, 404, 500, 503):
            module = self._module()

            try:
                _get_lds(module, self._blade(_refused(status_code=status_code)))
            except SystemExit:
                pass

            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "Failed to read local directory service lds1" in msg
            assert "Unknown error" in msg

    def test_absent_of_a_missing_name_is_unchanged(self, _mock_err):
        for check_mode in (False, True):
            module, blade, _post_model, _patch_model = _run_main(
                lookup=_refused(MISSING),
                params=_base_params(name="lds1", state="absent"),
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            _assert_nothing_written(blade)

    def test_present_of_a_missing_name_creates(self, _mock_err):
        module, blade, post_model, _patch_model = _run_main(
            lookup=_refused(MISSING), params=_base_params(name="lds1", domain="corp")
        )

        module.fail_json.assert_not_called()
        post = blade.post_directory_services_local_directory_services
        post.assert_called_once()
        assert post.call_args[1]["names"] == ["lds1"]
        post_model.assert_called_once_with(domain="corp")
        module.exit_json.assert_called_once_with(changed=True)

    def test_present_of_a_missing_name_check_mode_sends_nothing(self, _mock_err):
        module, blade, _post_model, _patch_model = _run_main(
            lookup=_refused(MISSING),
            params=_base_params(name="lds1", domain="corp"),
            check_mode=True,
        )

        module.fail_json.assert_not_called()
        _assert_nothing_written(blade)
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_fails_when_the_read_is_refused(self, _mock_err):
        # a refused read is no proof that there is nothing to delete
        for check_mode in (False, True):
            module, blade, _post_model, _patch_model = _run_main(
                lookup=_refused(NOT_IN_FLEET),
                params=_base_params(name="lds1", state="absent", context="array2"),
                check_mode=check_mode,
            )

            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert msg == NOT_IN_FLEET_MSG
            module.exit_json.assert_not_called()
            _assert_nothing_written(blade)

    def test_present_fails_when_the_read_is_refused(self, _mock_err):
        # no create is attempted for an LDS that may be there
        for check_mode in (False, True):
            module, blade, post_model, _patch_model = _run_main(
                lookup=_refused(NOT_IN_FLEET),
                params=_base_params(name="lds1", domain="corp", context="array2"),
                check_mode=check_mode,
            )

            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert msg == NOT_IN_FLEET_MSG
            module.exit_json.assert_not_called()
            post_model.assert_not_called()
            _assert_nothing_written(blade)

    def test_refused_read_of_a_realm_name_reports_the_full_name(self, _mock_err):
        for state in ("present", "absent"):
            module, blade, _post_model, _patch_model = _run_main(
                lookup=_refused(status_code=403),
                params=_base_params(name=REALM_LDS, state=state, domain="tenant1"),
            )

            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert msg == (
                "Failed to read local directory service realm1::tenant_local. "
                "Error: Unknown error"
            )
            module.exit_json.assert_not_called()
            _assert_nothing_written(blade)

    def test_present_of_a_blank_name_fails_with_the_answer_of_the_array(
        self, _mock_err
    ):
        # the array refuses a blank name; that is no answer about an LDS
        for name in BLANK_NAMES:
            for check_mode in (False, True):
                module, blade, post_model, _patch_model = _run_main(
                    lookup=_refused(BLANK_NAME),
                    params=_base_params(name=name, state="present"),
                    check_mode=check_mode,
                )

                module.fail_json.assert_called_once()
                msg = module.fail_json.call_args[1]["msg"]
                assert msg == (
                    "Failed to read local directory service {0}. "
                    "Error: Missing or invalid parameter.".format(name)
                )
                module.exit_json.assert_not_called()
                post_model.assert_not_called()
                _assert_nothing_written(blade)

    def test_absent_of_a_blank_name_is_unchanged_without_a_request(self, _mock_err):
        # no LDS can have a blank name: nothing to look up, nothing to delete
        for name in BLANK_NAMES:
            for check_mode in (False, True):
                module, blade, _post_model, _patch_model = _run_main(
                    lookup=_refused(BLANK_NAME),
                    params=_base_params(name=name, state="absent"),
                    check_mode=check_mode,
                )

                module.fail_json.assert_not_called()
                module.exit_json.assert_called_once_with(changed=False)
                module.warn.assert_called_once_with(
                    "name {0!r} is not the name of one object: it is empty. "
                    "Nothing was removed.".format(name)
                )
                assert blade.mock_calls == []

    def test_absent_of_a_name_with_blanks_around_it_is_looked_up(self, _mock_err):
        # only a name of nothing but blanks is decided without the array
        for name in (" lds1", "lds1 ", " realm1::lds1 ", " :: "):
            module, blade, _post_model, _patch_model = _run_main(
                lookup=_refused(MISSING),
                params=_base_params(name=name, state="absent"),
            )

            lookup = blade.get_directory_services_local_directory_services
            lookup.assert_called_once_with(names=[name])
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            _assert_nothing_written(blade)

    @patch("plugins.modules.purefb_local_ds.LooseVersion")
    @patch("plugins.modules.purefb_local_ds.get_system")
    @patch("plugins.modules.purefb_local_ds.AnsibleModule")
    @patch("plugins.modules.purefb_local_ds.HAS_PYPURECLIENT", True)
    def test_absent_of_a_blank_name_is_settled_without_the_array(
        self, mock_ansible_module, mock_get_system, mock_loose_version, _mock_err
    ):
        # the name alone decides it, whatever the array is
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(name=" ", state="absent")
        module.check_mode = False
        mock_ansible_module.return_value = module
        mock_get_system.return_value = Mock()

        try:
            main()
        except SystemExit:
            pass

        mock_get_system.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()


# ---------------- a removing task for what is not there ----------------

MOD = "plugins.modules.purefb_local_ds"
MANY_NAMES = "Cannot process more than one Local directory service at a time."
# The reasons the name check of the collection gives in its warning.
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"
# Values that no LDS can have as its name, with the reason of the warning.
NO_NAMES = [
    ("lds1,lds2", LIST_OR_PATTERN),
    ("lds1,", LIST_OR_PATTERN),
    (",lds1", LIST_OR_PATTERN),
    ("lds1*", LIST_OR_PATTERN),
    ("*", LIST_OR_PATTERN),
    ("realm1::lds1,realm1::lds2", LIST_OR_PATTERN),
    ("", EMPTY),
    ("  ", EMPTY),
    ("lds1\nlds2", CONTROL_CHARACTER),
]
WRITES = (
    "post_directory_services_local_directory_services",
    "patch_directory_services_local_directory_services",
    "delete_directory_services_local_directory_services",
)


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _version(value):
    return tuple(int(part) for part in str(value).split("."))


def _array(ldses=(), attached=None):
    """A client that answers like the array for the LDSes given.

    Names match without regard to case and to blanks around them and come
    back as stored. A comma separates names and an empty entry is dropped:
    the lookup returns every LDS named when each of them exists, the delete
    refuses more than one name. A ``*`` is no pattern. ``attached`` maps the
    name of an LDS to its server; the servers are filtered on the name of
    the LDS, which a filter matches only without blanks around it.
    """
    stored = dict((name.lower(), name) for name in ldses)
    attached = dict((name.lower(), server) for name, server in (attached or {}).items())
    blade = Mock()
    blade.get_fleets.return_value = _response([])

    def asked(names):
        return [name.strip().lower() for name in ",".join(names).split(",") if name]

    def read(names, **kwargs):
        wanted = asked(names)
        if not [name for name in wanted if name]:
            return _refused(BLANK_NAME)
        if [name for name in wanted if name not in stored]:
            return _refused(MISSING)
        return _response(
            [_lds(stored[name], "local", attached.get(name)) for name in wanted]
        )

    def servers(filter=None, **kwargs):
        owner = filter.partition("='")[2][:-1].lower()
        return _response([_reference(attached[owner])] if owner in attached else [])

    def delete(names, **kwargs):
        wanted = asked(names)
        if len(wanted) > 1:
            return _refused(MANY_NAMES)
        if not wanted or wanted[0] not in stored:
            return _refused(MISSING)
        del stored[wanted[0]]
        return _response()

    blade.get_directory_services_local_directory_services.side_effect = read
    blade.get_servers.side_effect = servers
    blade.delete_directory_services_local_directory_services.side_effect = delete
    blade.post_directory_services_local_directory_services.return_value = _response()
    blade.patch_directory_services_local_directory_services.return_value = _response()
    blade.stored = stored
    return blade


def _run(blade, check_mode=False, api_version="2.30", **overrides):
    """Run main() against the client; return the module and get_system"""
    module = Mock()
    module.params = _base_params(**overrides)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as get_system, patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(
        MOD + ".LooseVersion", side_effect=_version
    ), patch(
        MOD + ".get_error_message", side_effect=_error_message
    ), patch(
        MOD + ".LocalDirectoryServicePost", side_effect=lambda **kwargs: kwargs
    ), patch(
        MOD + ".LocalDirectoryService", side_effect=lambda **kwargs: kwargs
    ), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ):
        try:
            main()
        except SystemExit:
            pass
    return module, get_system


def _written(blade):
    """Names of the write requests sent to the array, in order"""
    return [call[0] for call in blade.method_calls if call[0] in WRITES]


class TestPurefbLocalDsAbsent:
    """state=absent reports no change for what is not, or cannot be, there"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, reason", NO_NAMES)
    def test_name_of_no_lds_ends_the_removal_unchanged(self, name, reason, check_mode):
        blade = _array(["lds1", "lds2", "realm1::lds1", "realm1::lds2"])
        module, get_system = _run(
            blade, check_mode=check_mode, state="absent", name=name
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            "name {0!r} is not the name of one object: {1}. "
            "Nothing was removed.".format(name, reason)
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []
        assert len(blade.stored) == 4

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["lds1,lds2", "lds1,", ",lds1"])
    def test_present_still_refuses_a_name_with_a_comma(self, name, check_mode):
        blade = _array(["lds1", "lds2"])
        module, get_system = _run(blade, check_mode=check_mode, name=name, domain="d")

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "name {0} is not valid: the array reads a comma as the separator "
            "of a list of names, so this would address more than one local "
            "directory service. Give one name.".format(name)
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["lds1*", "*", ""])
    def test_present_is_not_settled_by_its_name(self, name, check_mode):
        # the name goes to the array, as before
        blade = _array(["lds1"])
        module, get_system = _run(blade, check_mode=check_mode, name=name)

        module.warn.assert_not_called()
        get_system.assert_called_once()
        lookup = blade.get_directory_services_local_directory_services
        lookup.assert_called_once_with(names=[name])

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["lds9", "LDS9", " lds9 ", "realm1::lds9"])
    def test_missing_lds_is_unchanged_without_a_warning(self, name, check_mode):
        blade = _array(["lds1"])
        module, _get_system = _run(
            blade, check_mode=check_mode, state="absent", name=name
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert _written(blade) == []
        blade.get_servers.assert_not_called()

    @pytest.mark.parametrize("name", ["lds1", "LDS1", " lds1 ", "Lds1 "])
    def test_lds_is_deleted_under_the_stored_name(self, name):
        blade = _array(["lds1", "lds2"])
        module, _get_system = _run(blade, state="absent", name=name)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_servers.assert_called_once_with(
            filter="local_directory_service.name='lds1'"
        )
        blade.delete_directory_services_local_directory_services.assert_called_once_with(
            names=["lds1"]
        )
        assert list(blade.stored) == ["lds2"]

    @pytest.mark.parametrize("name", ["lds1", "LDS1", " lds1 "])
    def test_check_mode_reports_the_delete_and_sends_nothing(self, name):
        blade = _array(["lds1", "lds2"])
        module, _get_system = _run(blade, check_mode=True, state="absent", name=name)

        module.exit_json.assert_called_once_with(changed=True)
        assert _written(blade) == []
        assert len(blade.stored) == 2

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["lds1", "LDS1", " lds1 "])
    def test_attached_lds_is_refused_however_it_is_named(self, name, check_mode):
        # the servers are filtered on the stored name: a filter on the name
        # with blanks around it finds no server
        blade = _array(["lds1"], attached={"lds1": "server1"})
        module, _get_system = _run(
            blade, check_mode=check_mode, state="absent", name=name
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Local directory service '{0}' is attached to server 'server1'. "
            "Detach it via purefb_server before deleting.".format(name)
        )
        assert _written(blade) == []

    def test_refused_delete_is_reported_with_the_array_message(self):
        blade = _array(["lds1"])
        delete = blade.delete_directory_services_local_directory_services
        delete.side_effect = None
        delete.return_value = _refused("Local directory service is in use.")
        module, _get_system = _run(blade, state="absent", name="lds1")

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to delete local directory service lds1. "
            "Error: Local directory service is in use."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_still_fails(self, check_mode):
        blade = _array(["lds1"])
        lookup = blade.get_directory_services_local_directory_services
        lookup.side_effect = None
        lookup.return_value = _refused("Operation not permitted.", 403)
        module, _get_system = _run(
            blade, check_mode=check_mode, state="absent", name="lds1"
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read local directory service lds1. "
            "Error: Operation not permitted."
        )
        assert _written(blade) == []


class TestPurefbLocalDsOlderArray:
    """An array that is older than local directory services holds none"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("api_version", ["2.15", "2.23"])
    def test_absent_is_unchanged(self, api_version, check_mode):
        blade = _array()
        module, get_system = _run(
            blade,
            check_mode=check_mode,
            api_version=api_version,
            state="absent",
            name="lds1",
        )

        get_system.assert_called_once()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_on_another_array_of_the_fleet_fails(self, check_mode):
        # the array of the task cannot be asked about the LDS of another one
        blade = _array()
        module, _get_system = _run(
            blade,
            check_mode=check_mode,
            api_version="2.23",
            state="absent",
            name="lds1",
            context="array2",
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "FlashBlade REST version not supported. "
            "Minimum version required: 2.24 (Purity//FB 4.6.8+)"
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_fails(self, check_mode):
        blade = _array()
        module, _get_system = _run(
            blade, check_mode=check_mode, api_version="2.23", name="lds1"
        )

        module.exit_json.assert_not_called()
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []

    def test_array_with_local_directory_services_is_asked(self):
        blade = _array(["lds1"])
        module, _get_system = _run(
            blade, api_version="2.24", state="absent", name="lds1"
        )

        module.exit_json.assert_called_once_with(changed=True)
        assert _written(blade) == ["delete_directory_services_local_directory_services"]


class TestPurefbLocalDsContext:
    """Every request of a task goes to the array its context names"""

    CASES = [
        (dict(state="absent", name="lds1"), ["lds1"]),
        (dict(state="absent", name="lds9"), ["lds1"]),
        (dict(state="present", name="lds1", domain="other"), ["lds1"]),
        (dict(state="present", name="lds9", domain="other"), ["lds1"]),
    ]

    @staticmethod
    def _requests(blade):
        return [
            call
            for call in blade.method_calls
            if call[0] not in ("get_fleets", "get_arrays")
        ]

    @pytest.mark.parametrize("params, ldses", CASES)
    def test_with_a_context_every_request_carries_it(self, params, ldses):
        blade = _array(ldses)
        module, _get_system = _run(blade, context="array2", **params)

        module.fail_json.assert_not_called()
        requests = self._requests(blade)
        assert requests
        for call in requests:
            assert call[2]["context_names"] == ["array2"], call

    @pytest.mark.parametrize("params, ldses", CASES)
    def test_without_a_context_no_request_carries_one(self, params, ldses):
        blade = _array(ldses)
        module, _get_system = _run(blade, **params)

        module.fail_json.assert_not_called()
        requests = self._requests(blade)
        assert requests
        for call in requests:
            assert "context_names" not in call[2], call

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet_fails_and_names_the_array(
        self, state, check_mode
    ):
        blade = _array(["lds1"])
        lookup = blade.get_directory_services_local_directory_services
        lookup.side_effect = None
        lookup.return_value = _refused(NOT_IN_FLEET)
        module, _get_system = _run(
            blade, check_mode=check_mode, state=state, name="lds1", context="Array2"
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Array Array2 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        assert _written(blade) == []
