# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_mgmt_auth_policy module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import fnmatch
import importlib
import multiprocessing
import ctypes
from unittest.mock import Mock, patch, MagicMock

import pytest
import yaml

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

from plugins.modules.purefb_mgmt_auth_policy import (
    DOCUMENTATION,
    EXAMPLES,
    main,
    _ctx,
    _validate_methods,
    _validate_members,
    _get_policy,
    _get_members,
    _get_member_current_policy,
    _desired_ssh_config,
    _current_ssh_config,
    _build_ssh_config,
    reconcile_members,
    create_policy,
    update_policy,
    delete_policy,
)

MOD = "plugins.modules.purefb_mgmt_auth_policy"
FQCN = "everpure.flashblade.purefb_mgmt_auth_policy"
REALM_POLICY = "realm1::ssh-mfa"
REALM_ADMIN = "realm1::alice"
# Answers of the array, as Purity//FB 4.8.8 sends them
NO_POLICY = "Management authentication policy does not exist."
NAME_RULE = (
    "Management Authentication Policy name must be between 1 and 63 "
    "characters (alphanumeric, '_' and '-') in length and begin and end "
    "with a letter or number. The name must include at least one letter."
)
NO_ADMIN = "Admin does not exist."
NOT_PERMITTED = "Operation not permitted."
NO_SERVICE_ACCOUNT = (
    "Cannot attach a management authentication policy to service-account users."
)
# admin_type the array reports for a REST-only account
SERVICE_ACCOUNT = "service-account"
WRITES = (
    "post_management_authentication_policies",
    "patch_management_authentication_policies",
    "delete_management_authentication_policies",
    "post_management_authentication_policies_members",
    "delete_management_authentication_policies_members",
)


# What the array says to a request whose context names no array of the fleet
NOT_IN_FLEET = "Cannot find array in fleet"
# The reasons the name check of the collection gives in its warning
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _base_params(**overrides):
    """Return a full params dict with sane defaults, patched by overrides."""
    params = {
        "name": "ssh-mfa",
        "state": "present",
        "enabled": None,
        "ssh_allowed_methods": None,
        "ssh_required_methods": None,
        "members": None,
        "replace_existing": False,
        "context": "",
    }
    params.update(overrides)
    return params


def _mock_module(**overrides):
    """Mock AnsibleModule with SystemExit-raising exit/fail hooks."""
    module = Mock()
    module.params = _base_params(**overrides)
    module.check_mode = False
    module.fail_json = Mock(side_effect=SystemExit)
    module.exit_json = Mock(side_effect=SystemExit)
    module.warn = Mock()
    return module


def _mock_policy(enabled=True, allowed=None, required=None):
    """Mock policy object as returned by the get endpoint (inactive mode
    reads back as an empty list, mirroring the array)."""
    policy = Mock()
    policy.name = "ssh-mfa"
    policy.enabled = enabled
    policy.ssh = Mock()
    policy.ssh.allowed_methods = allowed if allowed is not None else []
    policy.ssh.required_methods = required if required is not None else []
    return policy


def _member_item(policy_name, resource_type, member_name):
    item = Mock()
    item.policy = Mock()
    item.policy.name = policy_name
    item.member = Mock()
    item.member.resource_type = resource_type
    item.member.name = member_name
    return item


def _admin(name, admin_type):
    """An admin as GET /admins returns it. admin_type is local-user,
    remote-user or service-account; an array that does not report the field
    answers None."""
    admin = Mock()
    admin.name = name
    admin.admin_type = admin_type
    return admin


def _ok_response(items=None):
    response = Mock()
    response.status_code = 200
    response.items = items if items is not None else []
    return response


def _refused(message, status_code=400):
    """Error answer of the array: one message and, like the SDK's
    ErrorResponse, no items."""
    response = Mock(spec=["status_code", "errors"])
    response.status_code = status_code
    error = Mock()
    error.message = message
    response.errors = [error]
    return response


def _first_message(response):
    """Stand-in for get_error_message (module_utils is mocked here)."""
    return response.errors[0].message


def _run_main(module, blade, api_version="2.30"):
    """Run main() with the given module and client mocks."""
    patches = (
        patch(MOD + ".AnsibleModule", return_value=module),
        patch(MOD + ".get_system", return_value=blade),
        patch(MOD + ".get_rest_api_version", return_value=api_version),
        patch(
            MOD + ".LooseVersion",
            side_effect=lambda v: tuple(int(p) for p in v.split(".")),
        ),
        patch(MOD + ".get_error_message", side_effect=_first_message),
    )
    for item in patches:
        item.start()
    try:
        main()
    except SystemExit:
        pass
    finally:
        for item in patches:
            item.stop()


def _members_side_effect(policy_members, member_policy_map):
    """Route the shared members GET: policy_names filter returns the
    policy's members; member_names filter answers conflict lookups."""

    def _side_effect(**kwargs):
        if "policy_names" in kwargs:
            return _ok_response(list(policy_members))
        name = kwargs["member_names"][0]
        rtype = kwargs["member_types"][0]
        attached_to = member_policy_map.get(name)
        if attached_to is None:
            return _ok_response([])
        return _ok_response([_member_item(attached_to, rtype, name)])

    return _side_effect


def _members_exist(mock_blade, arrays=("fb1",)):
    """Stub the existence lookups: every admin exists, plus the given arrays."""
    mock_blade.get_admins.return_value = _ok_response([Mock()])
    items = []
    for name in arrays:
        array = Mock()
        array.name = name
        items.append(array)
    mock_blade.get_arrays.return_value = _ok_response(items)


def _stored_members(attached, elsewhere=None, policy="ssh-mfa"):
    """Members GET of an array: names are matched without regard to letter
    case and every answer carries the stored spelling.

    attached lists (resource_type, stored name) of the policy asked for;
    elsewhere maps (resource_type, stored name) to another policy.
    """
    elsewhere = elsewhere or {}

    def _side_effect(**kwargs):
        if "policy_names" in kwargs:
            return _ok_response(
                [_member_item(policy, rtype, name) for rtype, name in attached]
            )
        asked = (kwargs["member_types"][0], kwargs["member_names"][0].lower())
        for rtype, name in attached:
            if (rtype, name.lower()) == asked:
                return _ok_response([_member_item(policy, rtype, name)])
        for (rtype, name), other in elsewhere.items():
            if (rtype, name.lower()) == asked:
                return _ok_response([_member_item(other, rtype, name)])
        return _ok_response([])

    return _side_effect


class TestPurefbMgmtAuthPolicy:
    """Test cases for purefb_mgmt_auth_policy module"""

    # ==== _ctx ====

    def test_ctx_empty_when_context_unset(self):
        """Test _ctx returns {} when context is empty string"""
        mock_module = Mock()
        mock_module.params = {"context": ""}
        assert _ctx(mock_module, "2.22") == {}

    @patch("plugins.modules.purefb_mgmt_auth_policy.LooseVersion")
    def test_ctx_returns_context_names_when_supported(self, mock_loose_version):
        """Test _ctx returns context_names dict when API supports it"""
        mock_loose_version.return_value.__le__ = Mock(return_value=True)
        mock_module = Mock()
        mock_module.params = {"context": "fleet1"}
        assert _ctx(mock_module, "2.22") == {"context_names": ["fleet1"]}

    @patch("plugins.modules.purefb_mgmt_auth_policy.LooseVersion")
    def test_ctx_silently_drops_context_when_api_too_old(self, mock_loose_version):
        """Test _ctx returns {} when API is too old, even if context is set"""
        mock_loose_version.return_value.__le__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.params = {"context": "fleet1"}
        assert _ctx(mock_module, "2.16") == {}

    # ==== method validation ====
    # Choice enforcement ('default' only in allowed) and the allowed/required
    # mutual exclusion live in the argument spec, so helpers only cover the
    # rules the spec cannot express.

    def test_validate_methods_noop_when_omitted(self):
        """Test _validate_methods passes when neither method list is supplied"""
        mock_module = _mock_module()
        _validate_methods(mock_module)
        mock_module.fail_json.assert_not_called()

    def test_validate_methods_rejects_empty_list(self):
        """Test _validate_methods rejects an explicit empty method list"""
        mock_module = _mock_module(ssh_allowed_methods=[])
        try:
            _validate_methods(mock_module)
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "at least one method" in mock_module.fail_json.call_args[1]["msg"]

    def test_validate_methods_rejects_duplicates(self):
        """Test _validate_methods rejects a duplicated method"""
        mock_module = _mock_module(ssh_required_methods=["password", "password"])
        try:
            _validate_methods(mock_module)
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Duplicate method" in mock_module.fail_json.call_args[1]["msg"]

    def test_validate_methods_accepts_valid_list(self):
        """Test _validate_methods passes a valid required list"""
        mock_module = _mock_module(ssh_required_methods=["password", "key"])
        _validate_methods(mock_module)
        mock_module.fail_json.assert_not_called()

    # ==== member validation ====

    def test_validate_members_noop_when_omitted(self):
        """Test _validate_members passes when members is omitted"""
        mock_module = _mock_module()
        _validate_members(mock_module)
        mock_module.fail_json.assert_not_called()

    def test_validate_members_rejects_duplicates(self):
        """Test _validate_members rejects duplicate (name, type) entries"""
        mock_module = _mock_module(
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "alice", "type": "admin"},
            ]
        )
        try:
            _validate_members(mock_module)
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Duplicate member" in mock_module.fail_json.call_args[1]["msg"]

    def test_validate_members_rejects_multiple_arrays(self):
        """Test _validate_members rejects more than one array member"""
        mock_module = _mock_module(
            members=[
                {"name": "fb1", "type": "array"},
                {"name": "fb2", "type": "array"},
            ]
        )
        try:
            _validate_members(mock_module)
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "at most one array" in mock_module.fail_json.call_args[1]["msg"]

    def test_validate_members_rejects_protected_admins(self):
        """Test _validate_members rejects exempt users, case-insensitively"""
        for name in ("ir", "Pureeng"):
            mock_module = _mock_module(members=[{"name": name, "type": "admin"}])
            try:
                _validate_members(mock_module)
            except SystemExit:
                pass
            mock_module.fail_json.assert_called_once()
            assert "exempt" in mock_module.fail_json.call_args[1]["msg"]

    def test_validate_members_accepts_valid_list(self):
        """Test _validate_members passes admins plus one array"""
        mock_module = _mock_module(
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "fb1", "type": "array"},
            ]
        )
        _validate_members(mock_module)
        mock_module.fail_json.assert_not_called()

    # ==== ssh config helpers ====

    def test_desired_ssh_config_allowed_mode(self):
        """Test _desired_ssh_config maps the allowed list"""
        mock_module = _mock_module(ssh_allowed_methods=["password", "key"])
        assert _desired_ssh_config(mock_module) == ("allowed", {"password", "key"})

    def test_desired_ssh_config_required_mode(self):
        """Test _desired_ssh_config maps the required list"""
        mock_module = _mock_module(ssh_required_methods=["key"])
        assert _desired_ssh_config(mock_module) == ("required", {"key"})

    def test_desired_ssh_config_none_when_omitted(self):
        """Test _desired_ssh_config returns None when neither list is set"""
        mock_module = _mock_module()
        assert _desired_ssh_config(mock_module) is None

    def test_current_ssh_config_reads_modes(self):
        """Test _current_ssh_config picks the non-empty mode"""
        assert _current_ssh_config(_mock_policy(required=["key", "password"])) == (
            "required",
            {"key", "password"},
        )
        assert _current_ssh_config(_mock_policy(allowed=["default"])) == (
            "allowed",
            {"default"},
        )

    @patch(
        "plugins.modules.purefb_mgmt_auth_policy.ManagementAuthenticationPolicyConfig"
    )
    def test_build_ssh_config_clears_opposite_mode(self, mock_config_cls):
        """Test _build_ssh_config always sends the opposite list as []"""
        _build_ssh_config("allowed", {"key", "password"})
        assert mock_config_cls.call_args[1] == {
            "allowed_methods": ["key", "password"],
            "required_methods": [],
        }
        _build_ssh_config("required", {"password"})
        assert mock_config_cls.call_args[1] == {
            "allowed_methods": [],
            "required_methods": ["password"],
        }

    # ==== read helpers ====

    def test_get_policy_found(self):
        """Test _get_policy returns the policy object"""
        mock_module = _mock_module()
        policy = _mock_policy()
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies.return_value = _ok_response(
            [policy]
        )
        assert _get_policy(mock_module, mock_blade, {}) is policy

    @patch("plugins.modules.purefb_mgmt_auth_policy.get_error_message")
    def test_get_policy_not_found(self, mock_gem):
        """Test _get_policy returns None only for the not-found 400"""
        mock_gem.return_value = "Management authentication policy does not exist."
        mock_module = _mock_module()
        error = Mock()
        error.status_code = 400
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies.return_value = error
        assert _get_policy(mock_module, mock_blade, {}) is None
        mock_module.fail_json.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_auth_policy.get_error_message")
    def test_get_policy_transient_error_fails(self, mock_gem):
        """Test _get_policy fails loudly on errors other than not-found,
        instead of letting state=absent report ok on a transient error"""
        mock_gem.return_value = "Internal server error"
        mock_module = _mock_module()
        error = Mock()
        error.status_code = 500
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies.return_value = error
        try:
            _get_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Failed to read policy" in msg
        assert "Internal server error" in msg

    def test_get_members_maps_resource_types(self):
        """Test _get_members maps API resource types to module member types"""
        mock_module = _mock_module()
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies_members.return_value = (
            _ok_response(
                [
                    _member_item("ssh-mfa", "admins", "alice"),
                    _member_item("ssh-mfa", "arrays", "fb1"),
                ]
            )
        )
        assert _get_members(mock_module, mock_blade, {}) == {
            ("admin", "alice"),
            ("array", "fb1"),
        }

    def test_get_members_error_fails(self):
        """Test _get_members fails the task when the list call errors"""
        mock_module = _mock_module()
        error = Mock()
        error.status_code = 400
        error.errors = []
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies_members.return_value = error
        try:
            _get_members(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()

    def test_get_member_current_policy(self):
        """Test _get_member_current_policy returns the attached policy and
        the stored name of the member, or None"""
        mock_module = _mock_module()
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies_members.return_value = (
            _ok_response([_member_item("other-policy", "admins", "alice")])
        )
        assert _get_member_current_policy(
            mock_module, mock_blade, "admin", "ALICE", {}
        ) == ("other-policy", "alice")
        mock_blade.get_management_authentication_policies_members.return_value = (
            _ok_response([])
        )
        assert (
            _get_member_current_policy(mock_module, mock_blade, "admin", "bob", {})
            is None
        )

    def test_get_member_current_policy_lookup_error_fails(self):
        """Test a failed conflict lookup fails loudly instead of reading as
        'no conflict'"""
        mock_module = _mock_module()
        mock_blade = Mock()
        error = Mock()
        error.status_code = 400
        error.errors = []
        mock_blade.get_management_authentication_policies_members.return_value = error
        try:
            _get_member_current_policy(mock_module, mock_blade, "admin", "alice", {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert (
            "Failed to look up current policy"
            in mock_module.fail_json.call_args[1]["msg"]
        )

    # ==== reconcile_members ====

    def test_reconcile_members_noop_when_omitted(self):
        """Test reconcile_members does nothing when members is omitted"""
        mock_module = _mock_module()
        mock_blade = Mock()
        assert reconcile_members(mock_module, mock_blade, {}) is False
        mock_blade.get_management_authentication_policies_members.assert_not_called()

    def test_reconcile_members_converged(self):
        """Test reconcile_members reports no change when membership matches"""
        mock_module = _mock_module(members=[{"name": "alice", "type": "admin"}])
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect(
                [_member_item("ssh-mfa", "admins", "alice")], {"alice": "ssh-mfa"}
            )
        )
        assert reconcile_members(mock_module, mock_blade, {}) is False
        mock_blade.post_management_authentication_policies_members.assert_not_called()
        mock_blade.delete_management_authentication_policies_members.assert_not_called()

    def test_reconcile_members_attaches_missing_member(self):
        """Test reconcile_members POSTs a missing member with mapped type"""
        mock_module = _mock_module(members=[{"name": "fb1", "type": "array"}])
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        mock_blade.post_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        assert reconcile_members(mock_module, mock_blade, {}) is True
        call = mock_blade.post_management_authentication_policies_members.call_args[1]
        assert call["policy_names"] == ["ssh-mfa"]
        assert call["member_names"] == ["fb1"]
        assert call["member_types"] == ["arrays"]

    def test_reconcile_members_empty_list_detaches_all(self):
        """Test members: [] detaches every current member"""
        mock_module = _mock_module(members=[])
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect(
                [
                    _member_item("ssh-mfa", "admins", "alice"),
                    _member_item("ssh-mfa", "arrays", "fb1"),
                ],
                {},
            )
        )
        mock_blade.delete_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        assert reconcile_members(mock_module, mock_blade, {}) is True
        assert (
            mock_blade.delete_management_authentication_policies_members.call_count == 2
        )

    def test_reconcile_members_never_detaches_protected_admins(self):
        """Test exempt users are not detached even when absent from the list"""
        mock_module = _mock_module(members=[])
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([_member_item("ssh-mfa", "admins", "ir")], {})
        )
        assert reconcile_members(mock_module, mock_blade, {}) is False
        mock_blade.delete_management_authentication_policies_members.assert_not_called()

    def test_reconcile_members_conflict_fails_by_default(self):
        """Test attaching a member owned by another policy fails with its name"""
        mock_module = _mock_module(members=[{"name": "alice", "type": "admin"}])
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {"alice": "other-policy"})
        )
        try:
            reconcile_members(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "other-policy" in msg
        assert "replace_existing" in msg
        mock_blade.post_management_authentication_policies_members.assert_not_called()

    def test_reconcile_members_replace_existing_moves_member(self):
        """Test replace_existing detaches from the old policy, then attaches"""
        mock_module = _mock_module(
            members=[{"name": "alice", "type": "admin"}], replace_existing=True
        )
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {"alice": "other-policy"})
        )
        mock_blade.delete_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        mock_blade.post_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        assert reconcile_members(mock_module, mock_blade, {}) is True
        detach = mock_blade.delete_management_authentication_policies_members.call_args[
            1
        ]
        assert detach["policy_names"] == ["other-policy"]
        assert detach["member_names"] == ["alice"]
        mock_blade.post_management_authentication_policies_members.assert_called_once()
        # A successful move is silent; the orphan note appears only in the
        # failure message when the attach half fails.
        mock_module.warn.assert_not_called()

    def test_reconcile_members_move_failure_orphans_only_one_member(self):
        """Test per-member pairing: a failed move stops before touching the
        next mover and names the orphaned member"""
        mock_module = _mock_module(
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "bob", "type": "admin"},
            ],
            replace_existing=True,
        )
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {"alice": "other-policy", "bob": "other-policy"})
        )
        mock_blade.delete_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        error = Mock()
        error.status_code = 400
        error.errors = []
        mock_blade.post_management_authentication_policies_members.return_value = error
        try:
            reconcile_members(mock_module, mock_blade, {})
        except SystemExit:
            pass
        # alice (sorted first) was detached and her attach failed; bob's
        # move must not have started.
        assert (
            mock_blade.delete_management_authentication_policies_members.call_count == 1
        )
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "alice" in msg
        assert "attached to no policy" in msg

    def test_reconcile_members_check_mode_reports_without_writes(self):
        """Test check mode reports a pending change without POST/DELETE"""
        mock_module = _mock_module(members=[{"name": "alice", "type": "admin"}])
        mock_module.check_mode = True
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        assert reconcile_members(mock_module, mock_blade, {}) is True
        mock_blade.post_management_authentication_policies_members.assert_not_called()
        mock_blade.delete_management_authentication_policies_members.assert_not_called()

    def test_reconcile_members_check_mode_still_fails_on_conflict(self):
        """Test check mode fails on a conflict exactly like a real run"""
        mock_module = _mock_module(members=[{"name": "alice", "type": "admin"}])
        mock_module.check_mode = True
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {"alice": "other-policy"})
        )
        try:
            reconcile_members(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()

    def test_reconcile_members_attach_error_fails(self):
        """Test a failed attach surfaces the API error"""
        mock_module = _mock_module(members=[{"name": "alice", "type": "admin"}])
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        error = Mock()
        error.status_code = 400
        error.errors = []
        mock_blade.post_management_authentication_policies_members.return_value = error
        try:
            reconcile_members(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Failed to attach" in mock_module.fail_json.call_args[1]["msg"]

    def test_reconcile_members_fails_on_nonexistent_admin(self):
        """Test a mistyped admin name fails before any write, even in check mode"""
        mock_module = _mock_module(members=[{"name": "ghost", "type": "admin"}])
        mock_module.check_mode = True
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        error = Mock()
        error.status_code = 400
        mock_blade.get_admins.return_value = error
        try:
            reconcile_members(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "does not exist" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.post_management_authentication_policies_members.assert_not_called()

    def test_reconcile_members_fails_on_unknown_array(self):
        """Test an array member name that is not this array fails"""
        mock_module = _mock_module(members=[{"name": "fb2", "type": "array"}])
        mock_blade = Mock()
        _members_exist(mock_blade, arrays=("fb1",))
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        try:
            reconcile_members(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "does not exist" in mock_module.fail_json.call_args[1]["msg"]

    # ==== create_policy ====

    def test_create_policy_requires_a_method_mode(self):
        """Test create fails when neither method list is supplied"""
        mock_module = _mock_module()
        mock_blade = Mock()
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert (
            "ssh_allowed_methods or ssh_required_methods"
            in mock_module.fail_json.call_args[1]["msg"]
        )
        mock_blade.post_management_authentication_policies.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_auth_policy.ManagementAuthenticationPolicyPost")
    def test_create_policy_defaults_enabled_true(self, mock_post_cls):
        """Test create defaults enabled to true and POSTs the policy"""
        mock_module = _mock_module(ssh_allowed_methods=["password"])
        mock_blade = Mock()
        mock_blade.post_management_authentication_policies.return_value = _ok_response()
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        assert mock_post_cls.call_args[1]["enabled"] is True
        mock_blade.post_management_authentication_policies.assert_called_once()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_policy_check_mode_skips_post(self):
        """Test create in check mode reports changed without POSTing"""
        mock_module = _mock_module(ssh_required_methods=["password", "key"])
        mock_module.check_mode = True
        mock_blade = Mock()
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_blade.post_management_authentication_policies.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_policy_attaches_members(self):
        """Test create reconciles members after the POST"""
        mock_module = _mock_module(
            ssh_allowed_methods=["key"],
            members=[{"name": "alice", "type": "admin"}],
        )
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.post_management_authentication_policies.return_value = _ok_response()
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        mock_blade.post_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_blade.post_management_authentication_policies_members.assert_called_once()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_policy_preflights_conflict_before_post(self):
        """Test a member conflict fails create before the policy POST"""
        mock_module = _mock_module(
            ssh_allowed_methods=["key"],
            members=[{"name": "alice", "type": "admin"}],
        )
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {"alice": "other-policy"})
        )
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "other-policy" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.post_management_authentication_policies.assert_not_called()

    def test_create_policy_check_mode_fails_on_conflict(self):
        """Test check-mode create fails on a member conflict like a real run"""
        mock_module = _mock_module(
            ssh_allowed_methods=["key"],
            members=[{"name": "alice", "type": "admin"}],
        )
        mock_module.check_mode = True
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {"alice": "other-policy"})
        )
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "replace_existing" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.post_management_authentication_policies.assert_not_called()

    def test_create_policy_check_mode_fails_on_nonexistent_member(self):
        """Test check-mode create catches a nonexistent member before the POST"""
        mock_module = _mock_module(
            ssh_allowed_methods=["key"],
            members=[{"name": "ghost", "type": "admin"}],
        )
        mock_module.check_mode = True
        mock_blade = Mock()
        error = Mock()
        error.status_code = 400
        mock_blade.get_admins.return_value = error
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "does not exist" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.post_management_authentication_policies.assert_not_called()

    def test_create_policy_replace_existing_moves_member(self):
        """Test create with replace_existing moves a conflicted member"""
        mock_module = _mock_module(
            ssh_allowed_methods=["key"],
            members=[{"name": "alice", "type": "admin"}],
            replace_existing=True,
        )
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {"alice": "other-policy"})
        )
        mock_blade.post_management_authentication_policies.return_value = _ok_response()
        mock_blade.delete_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        mock_blade.post_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        detach = mock_blade.delete_management_authentication_policies_members.call_args[
            1
        ]
        assert detach["policy_names"] == ["other-policy"]
        mock_blade.post_management_authentication_policies_members.assert_called_once()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_create_policy_api_error_fails(self):
        """Test create surfaces an API failure"""
        mock_module = _mock_module(ssh_allowed_methods=["password"])
        mock_blade = Mock()
        error = Mock()
        error.status_code = 400
        error.errors = []
        mock_blade.post_management_authentication_policies.return_value = error
        try:
            create_policy(mock_module, mock_blade, {})
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Failed to create policy" in mock_module.fail_json.call_args[1]["msg"]

    # ==== update_policy ====

    def test_update_policy_no_changes(self):
        """Test update exits changed=False when nothing differs"""
        mock_module = _mock_module(ssh_allowed_methods=["password", "key"])
        mock_blade = Mock()
        existing = _mock_policy(allowed=["key", "password"])
        try:
            update_policy(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass
        mock_blade.patch_management_authentication_policies.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    def test_update_policy_enabled_change(self):
        """Test update PATCHes an enabled flip"""
        mock_module = _mock_module(enabled=False)
        mock_blade = Mock()
        mock_blade.patch_management_authentication_policies.return_value = (
            _ok_response()
        )
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        existing = _mock_policy(enabled=True, allowed=["password"])
        try:
            update_policy(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass
        mock_blade.patch_management_authentication_policies.assert_called_once()
        mock_module.exit_json.assert_called_once_with(changed=True)

    @patch(
        "plugins.modules.purefb_mgmt_auth_policy.ManagementAuthenticationPolicyConfig"
    )
    def test_update_policy_mode_switch(self, mock_config_cls):
        """Test switching allowed -> required PATCHes with the old list cleared"""
        mock_module = _mock_module(ssh_required_methods=["password", "key"])
        mock_blade = Mock()
        mock_blade.patch_management_authentication_policies.return_value = (
            _ok_response()
        )
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        existing = _mock_policy(allowed=["password"])
        try:
            update_policy(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass
        mock_blade.patch_management_authentication_policies.assert_called_once()
        assert mock_config_cls.call_args[1] == {
            "allowed_methods": [],
            "required_methods": ["key", "password"],
        }
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_update_policy_warns_when_members_attached(self):
        """Test a config change on an attached policy emits a lockout warning"""
        mock_module = _mock_module(ssh_required_methods=["key"])
        mock_blade = Mock()
        mock_blade.patch_management_authentication_policies.return_value = (
            _ok_response()
        )
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([_member_item("ssh-mfa", "admins", "alice")], {})
        )
        existing = _mock_policy(allowed=["password"])
        # members param omitted -> reconcile is a no-op; only the warning
        # path reads membership.
        try:
            update_policy(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass
        mock_module.warn.assert_called_once()
        assert "subsequent SSH logins" in mock_module.warn.call_args[0][0]

    def test_update_policy_check_mode_skips_patch(self):
        """Test check mode reports the pending update without PATCHing"""
        mock_module = _mock_module(enabled=False)
        mock_module.check_mode = True
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        existing = _mock_policy(enabled=True, allowed=["password"])
        try:
            update_policy(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass
        mock_blade.patch_management_authentication_policies.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_update_policy_api_error_fails(self):
        """Test update surfaces an API failure"""
        mock_module = _mock_module(enabled=False)
        mock_blade = Mock()
        error = Mock()
        error.status_code = 400
        error.errors = []
        mock_blade.patch_management_authentication_policies.return_value = error
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        existing = _mock_policy(enabled=True, allowed=["password"])
        try:
            update_policy(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Failed to update policy" in mock_module.fail_json.call_args[1]["msg"]

    def test_update_policy_members_only_change(self):
        """Test membership-only reconciliation reports changed without PATCH"""
        mock_module = _mock_module(members=[{"name": "alice", "type": "admin"}])
        mock_blade = Mock()
        _members_exist(mock_blade)
        mock_blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        mock_blade.post_management_authentication_policies_members.return_value = (
            _ok_response()
        )
        existing = _mock_policy(allowed=["password"])
        try:
            update_policy(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass
        mock_blade.patch_management_authentication_policies.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    # ==== delete_policy ====

    def test_delete_policy_fails_when_members_attached(self):
        """Test the client-side delete guard (the array itself would allow it)"""
        mock_module = _mock_module(state="absent")
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies_members.return_value = (
            _ok_response([_member_item("ssh-mfa", "arrays", "fb1")])
        )
        try:
            delete_policy(mock_module, mock_blade, {}, _mock_policy())
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "has attached members" in msg
        assert "Detach members first" in msg
        mock_blade.delete_management_authentication_policies.assert_not_called()

    def test_delete_policy_success(self):
        """Test delete removes an unattached policy"""
        mock_module = _mock_module(state="absent")
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies_members.return_value = (
            _ok_response([])
        )
        mock_blade.delete_management_authentication_policies.return_value = (
            _ok_response()
        )
        try:
            delete_policy(mock_module, mock_blade, {}, _mock_policy())
        except SystemExit:
            pass
        mock_blade.delete_management_authentication_policies.assert_called_once()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_delete_policy_check_mode_skips_delete(self):
        """Test check mode reports the pending delete without DELETEing"""
        mock_module = _mock_module(state="absent")
        mock_module.check_mode = True
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies_members.return_value = (
            _ok_response([])
        )
        try:
            delete_policy(mock_module, mock_blade, {}, _mock_policy())
        except SystemExit:
            pass
        mock_blade.delete_management_authentication_policies.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)

    def test_delete_policy_api_error_fails(self):
        """Test delete surfaces an API failure"""
        mock_module = _mock_module(state="absent")
        mock_blade = Mock()
        mock_blade.get_management_authentication_policies_members.return_value = (
            _ok_response([])
        )
        error = Mock()
        error.status_code = 400
        error.errors = []
        mock_blade.delete_management_authentication_policies.return_value = error
        try:
            delete_policy(mock_module, mock_blade, {}, _mock_policy())
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Failed to delete policy" in mock_module.fail_json.call_args[1]["msg"]

    # ==== main / version gating ====

    @patch("plugins.modules.purefb_mgmt_auth_policy.LooseVersion")
    @patch("plugins.modules.purefb_mgmt_auth_policy.get_rest_api_version")
    @patch("plugins.modules.purefb_mgmt_auth_policy.get_system")
    @patch("plugins.modules.purefb_mgmt_auth_policy.AnsibleModule")
    def test_main_fails_below_minimum_api_version(
        self, mock_ansible_module, mock_get_system, mock_get_version, mock_loose
    ):
        """Test main fails when the array REST version predates 2.22"""
        mock_module = _mock_module()
        mock_ansible_module.return_value = mock_module
        mock_get_system.return_value = Mock()
        mock_get_version.return_value = "2.21"
        mock_loose.side_effect = lambda v: tuple(int(p) for p in v.split("."))
        try:
            main()
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "does not support management authentication policies" in msg
        assert "2.22" in msg

    @patch("plugins.modules.purefb_mgmt_auth_policy.get_error_message")
    @patch("plugins.modules.purefb_mgmt_auth_policy.LooseVersion")
    @patch("plugins.modules.purefb_mgmt_auth_policy.get_rest_api_version")
    @patch("plugins.modules.purefb_mgmt_auth_policy.get_system")
    @patch("plugins.modules.purefb_mgmt_auth_policy.AnsibleModule")
    def test_main_absent_nonexistent_policy_no_change(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_get_version,
        mock_loose,
        mock_gem,
    ):
        """Test state=absent on a missing policy exits changed=False"""
        mock_gem.return_value = "Management authentication policy does not exist."
        mock_module = _mock_module(state="absent")
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        error = Mock()
        error.status_code = 400
        mock_blade.get_management_authentication_policies.return_value = error
        mock_get_system.return_value = mock_blade
        mock_get_version.return_value = "2.28"
        mock_loose.side_effect = lambda v: tuple(int(p) for p in v.split("."))
        try:
            main()
        except SystemExit:
            pass
        mock_module.exit_json.assert_called_once_with(changed=False)

    # ==== realms: policies and admins are array-level objects ====

    def test_documentation_says_policies_are_array_level(self):
        """The description says that a policy cannot be placed in a realm
        and who can manage policies"""
        doc = yaml.safe_load(DOCUMENTATION)
        text = " ".join(doc["description"])
        assert "array-level objects" in text
        assert "cannot be placed in a realm" in text
        assert "limited to a realm" in text
        assert "array-wide access" in text

    def test_documentation_name_has_no_realm_form(self):
        """The name option says that the array refuses realm::name"""
        doc = yaml.safe_load(DOCUMENTATION)
        text = " ".join(doc["options"]["name"]["description"])
        assert "refuses a realm-qualified name" in text
        assert "C(realm::name)" in text

    def test_documentation_member_names_have_no_realm_prefix(self):
        """The member name says that an admin is named without a realm"""
        doc = yaml.safe_load(DOCUMENTATION)
        member = doc["options"]["members"]["suboptions"]["name"]
        text = " ".join(member["description"])
        assert "without a realm prefix" in text
        assert "management access policies" in text
        assert "C(realm::name)" in text

    def test_examples_use_no_realm_qualified_name(self):
        """No example shows a name the array refuses"""
        tasks = yaml.safe_load(EXAMPLES)
        assert tasks
        for task in tasks:
            args = task[FQCN]
            assert "::" not in args["name"]
            for member in args.get("members") or []:
                assert "::" not in member["name"]

    def test_realm_qualified_name_goes_to_the_array_as_given(self):
        """A realm-qualified name is neither stripped nor completed: the
        array is asked for that very name and its name rule refuses the
        create, which is reported with the message of the array"""
        module = _mock_module(
            name=REALM_POLICY, ssh_allowed_methods=["password", "key"]
        )
        blade = Mock()
        blade.get_management_authentication_policies.return_value = _refused(NO_POLICY)
        blade.post_management_authentication_policies.return_value = _refused(NAME_RULE)
        _run_main(module, blade)
        blade.get_management_authentication_policies.assert_called_once_with(
            names=[REALM_POLICY]
        )
        post = blade.post_management_authentication_policies
        post.assert_called_once()
        assert post.call_args[1]["names"] == [REALM_POLICY]
        module.fail_json.assert_called_once_with(
            msg="Failed to create policy {0}. Error: {1}".format(
                REALM_POLICY, NAME_RULE
            )
        )
        module.exit_json.assert_not_called()
        blade.get_management_authentication_policies_members.assert_not_called()
        blade.post_management_authentication_policies_members.assert_not_called()

    def test_realm_qualified_name_absent_is_unchanged(self):
        """state=absent on a realm-qualified name: the array knows no such
        policy, so nothing is deleted and nothing changes"""
        module = _mock_module(name=REALM_POLICY, state="absent")
        blade = Mock()
        blade.get_management_authentication_policies.return_value = _refused(NO_POLICY)
        _run_main(module, blade)
        blade.get_management_authentication_policies.assert_called_once_with(
            names=[REALM_POLICY]
        )
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()
        blade.get_management_authentication_policies_members.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize(
        "name, state, check_mode",
        [
            ("ssh-mfa", "present", False),
            ("ssh-mfa", "present", True),
            ("ssh-mfa", "absent", False),
            ("ssh-mfa", "absent", True),
            (REALM_POLICY, "present", False),
            (REALM_POLICY, "present", True),
            (REALM_POLICY, "absent", False),
            (REALM_POLICY, "absent", True),
        ],
    )
    def test_refused_read_fails_with_the_answer_of_the_array(
        self, name, state, check_mode
    ):
        """An administrator whose access is limited to a realm is refused
        the read of a policy. The task fails with the message of the array
        in every state and mode, never reads that as an absent policy and
        writes nothing"""
        module = _mock_module(
            name=name,
            state=state,
            ssh_allowed_methods=["key"],
            members=[{"name": "alice", "type": "admin"}],
        )
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies.return_value = _refused(
            NOT_PERMITTED
        )
        _run_main(module, blade)
        blade.get_management_authentication_policies.assert_called_once_with(
            names=[name]
        )
        module.fail_json.assert_called_once_with(
            msg="Failed to read policy {0}. Error: {1}".format(name, NOT_PERMITTED)
        )
        module.exit_json.assert_not_called()
        blade.get_admins.assert_not_called()
        blade.get_management_authentication_policies_members.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_member_with_realm_prefix_matches_no_admin(self, check_mode):
        """Admins are array-level objects: a realm-qualified member name is
        looked up as given, the array knows no such admin and the task
        fails before any write, in check mode too"""
        module = _mock_module(members=[{"name": REALM_ADMIN, "type": "admin"}])
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        blade.get_admins.return_value = _refused(NO_ADMIN)
        with patch(MOD + ".get_error_message", side_effect=_first_message):
            try:
                reconcile_members(module, blade, {})
            except SystemExit:
                pass
        blade.get_admins.assert_called_once_with(names=[REALM_ADMIN])
        module.fail_json.assert_called_once_with(
            msg=(
                "Member admin {0} does not exist or could not be verified. "
                "Error: {1}"
            ).format(REALM_ADMIN, NO_ADMIN)
        )
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_admin_limited_to_a_realm_is_a_member_by_plain_name(self, check_mode):
        """The scope of an admin's management access policies plays no
        part: the admin is read and attached under its plain name"""
        module = _mock_module(members=[{"name": "realm1-admin", "type": "admin"}])
        module.check_mode = check_mode
        blade = Mock()
        admin = Mock()
        admin.name = "realm1-admin"
        realm_policy = Mock()
        realm_policy.name = "realm1-admins"
        admin.management_access_policies = [realm_policy]
        blade.get_admins.return_value = _ok_response([admin])
        blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect([], {})
        )
        post = blade.post_management_authentication_policies_members
        post.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        blade.get_admins.assert_called_once_with(names=["realm1-admin"])
        module.fail_json.assert_not_called()
        if check_mode:
            post.assert_not_called()
        else:
            post.assert_called_once_with(
                policy_names=["ssh-mfa"],
                member_names=["realm1-admin"],
                member_types=["admins"],
            )

    def test_attached_realm_admin_is_unchanged_on_rerun(self):
        """An attached admin whose access is limited to a realm reads back
        under its plain name, so a second run changes nothing"""
        module = _mock_module(members=[{"name": "realm1-admin", "type": "admin"}])
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _members_side_effect(
                [_member_item("ssh-mfa", "admins", "realm1-admin")],
                {"realm1-admin": "ssh-mfa"},
            )
        )
        assert reconcile_members(module, blade, {}) is False
        blade.get_admins.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    # ==== letter case: members are compared the way the array matches them ====

    def test_documentation_says_member_names_ignore_letter_case(self):
        """The member name says how names are compared"""
        doc = yaml.safe_load(DOCUMENTATION)
        member = doc["options"]["members"]["suboptions"]["name"]
        text = " ".join(member["description"])
        assert "without regard to letter case" in text

    @pytest.mark.parametrize(
        "mtype, first, second",
        [
            ("admin", "alice", "Alice"),
            ("admin", "ALICE", "alice"),
            ("array", "fb1", "FB1"),
        ],
    )
    def test_validate_members_rejects_two_spellings_of_one_member(
        self, mtype, first, second
    ):
        """One member written twice in different letter case is a duplicate
        and the message names both spellings"""
        module = _mock_module(
            members=[
                {"name": first, "type": mtype},
                {"name": second, "type": mtype},
            ]
        )
        with pytest.raises(SystemExit):
            _validate_members(module)
        module.fail_json.assert_called_once_with(
            msg=(
                "Duplicate member in members: {0} and {1} are the same {2}. "
                "Member names are compared without regard to letter case "
                "and to blanks around them."
            ).format(first, second, mtype)
        )

    @pytest.mark.parametrize("mtype, name", [("admin", "Alice"), ("array", "fb1")])
    def test_validate_members_same_spelling_twice_keeps_its_message(self, mtype, name):
        """Regression: one member written twice in the same spelling fails
        with the message it always had"""
        module = _mock_module(
            members=[{"name": name, "type": mtype}, {"name": name, "type": mtype}]
        )
        with pytest.raises(SystemExit):
            _validate_members(module)
        module.fail_json.assert_called_once_with(
            msg="Duplicate member (name={0}, type={1}) in members".format(name, mtype)
        )

    def test_validate_members_same_name_of_another_type_is_no_duplicate(self):
        """Regression: an admin and the array are different members even
        when their names differ only in letter case"""
        module = _mock_module(
            members=[
                {"name": "fb1", "type": "admin"},
                {"name": "FB1", "type": "array"},
            ]
        )
        _validate_members(module)
        module.fail_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_two_spellings_of_one_member_fail_before_the_array_is_contacted(
        self, check_mode
    ):
        """The duplicate is decided from the names alone, so check mode and
        the real run fail alike and the array is never asked"""
        module = _mock_module(
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "ALICE", "type": "admin"},
            ]
        )
        module.check_mode = check_mode
        blade = Mock()
        _run_main(module, blade)
        module.fail_json.assert_called_once_with(
            msg=(
                "Duplicate member in members: alice and ALICE are the same "
                "admin. Member names are compared without regard to letter "
                "case and to blanks around them."
            )
        )
        module.exit_json.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "mtype, rtype, task_name, stored",
        [
            ("admin", "admins", "Alice", "alice"),
            ("admin", "admins", "ALICE", "alice"),
            ("array", "arrays", "FB1", "fb1"),
        ],
    )
    def test_attached_member_in_another_letter_case_is_unchanged(
        self, mtype, rtype, task_name, stored, check_mode
    ):
        """The array answers with the stored spelling of a member. The same
        member written in another letter case is neither detached nor
        attached again, and no lookup is made for it"""
        module = _mock_module(members=[{"name": task_name, "type": mtype}])
        module.check_mode = check_mode
        blade = Mock()
        members_get = blade.get_management_authentication_policies_members
        members_get.side_effect = _stored_members([(rtype, stored)])
        assert reconcile_members(module, blade, {}) is False
        members_get.assert_called_once_with(policy_names=["ssh-mfa"])
        blade.get_admins.assert_not_called()
        blade.get_arrays.assert_not_called()
        module.fail_json.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rerun_with_members_in_another_letter_case_changes_nothing(
        self, check_mode
    ):
        """A whole run on an existing policy whose members are written in
        another letter case reports no change and writes nothing"""
        module = _mock_module(
            members=[
                {"name": "Alice", "type": "admin"},
                {"name": "FB1", "type": "array"},
            ]
        )
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies.return_value = _ok_response(
            [_mock_policy(allowed=["password"])]
        )
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "alice"), ("arrays", "fb1")])
        )
        _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=False)
        module.fail_json.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_surplus_member_is_detached_under_its_stored_spelling(self, check_mode):
        """Only the member the task does not list is detached, under the
        name the array stores. The listed member, written in another letter
        case, stays attached"""
        module = _mock_module(members=[{"name": "ALICE", "type": "admin"}])
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "alice"), ("admins", "bob")])
        )
        delete = blade.delete_management_authentication_policies_members
        delete.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        blade.get_admins.assert_not_called()
        module.fail_json.assert_not_called()
        blade.post_management_authentication_policies_members.assert_not_called()
        if check_mode:
            delete.assert_not_called()
        else:
            delete.assert_called_once_with(
                policy_names=["ssh-mfa"],
                member_names=["bob"],
                member_types=["admins"],
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_only_the_missing_member_is_attached(self, check_mode):
        """With one listed member attached under another letter case, only
        the missing member is looked up and attached, under the spelling of
        the task"""
        module = _mock_module(
            members=[
                {"name": "ALICE", "type": "admin"},
                {"name": "Carol", "type": "admin"},
            ]
        )
        module.check_mode = check_mode
        blade = Mock()
        _members_exist(blade)
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "alice")])
        )
        post = blade.post_management_authentication_policies_members
        post.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        blade.get_admins.assert_called_once_with(names=["Carol"])
        module.fail_json.assert_not_called()
        blade.delete_management_authentication_policies_members.assert_not_called()
        if check_mode:
            post.assert_not_called()
        else:
            post.assert_called_once_with(
                policy_names=["ssh-mfa"],
                member_names=["Carol"],
                member_types=["admins"],
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_member_in_another_letter_case_exists(self, check_mode):
        """The name of the array is matched without regard to letter case
        when the module verifies that the member exists"""
        module = _mock_module(members=[{"name": "FB1", "type": "array"}])
        module.check_mode = check_mode
        blade = Mock()
        _members_exist(blade, arrays=("fb1",))
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        post = blade.post_management_authentication_policies_members
        post.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        module.fail_json.assert_not_called()
        blade.delete_management_authentication_policies_members.assert_not_called()
        if check_mode:
            post.assert_not_called()
        else:
            post.assert_called_once_with(
                policy_names=["ssh-mfa"],
                member_names=["FB1"],
                member_types=["arrays"],
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_member_in_another_letter_case_reports_its_conflict(self, check_mode):
        """An array named in another letter case that is attached to another
        policy is refused with the name of that policy, before any write"""
        module = _mock_module(members=[{"name": "FB1", "type": "array"}])
        module.check_mode = check_mode
        blade = Mock()
        _members_exist(blade, arrays=("fb1",))
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([], {("arrays", "fb1"): "default-authentication-policy"})
        )
        with pytest.raises(SystemExit):
            reconcile_members(module, blade, {})
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "array FB1 (attached to default-authentication-policy)" in msg
        assert "replace_existing=true" in msg
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_and_member_in_another_letter_case_are_unchanged(self, check_mode):
        """The array answers the members of a policy named in another letter
        case. A member written in another letter case is still the attached
        one: nothing is looked up and nothing is written"""
        module = _mock_module(
            name="SSH-MFA", members=[{"name": "ALICE", "type": "admin"}]
        )
        module.check_mode = check_mode
        blade = Mock()
        members_get = blade.get_management_authentication_policies_members
        members_get.side_effect = _stored_members([("admins", "alice")])
        assert reconcile_members(module, blade, {}) is False
        members_get.assert_called_once_with(policy_names=["SSH-MFA"])
        blade.get_admins.assert_not_called()
        module.fail_json.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    def test_moved_member_is_detached_under_its_stored_spelling(self):
        """A member moved with replace_existing is detached from its policy
        under the name the array stores and attached under the spelling of
        the task"""
        module = _mock_module(
            members=[{"name": "ALICE", "type": "admin"}], replace_existing=True
        )
        blade = Mock()
        _members_exist(blade)
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([], {("admins", "alice"): "other-policy"})
        )
        delete = blade.delete_management_authentication_policies_members
        delete.return_value = _ok_response()
        post = blade.post_management_authentication_policies_members
        post.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        module.fail_json.assert_not_called()
        delete.assert_called_once_with(
            policy_names=["other-policy"],
            member_names=["alice"],
            member_types=["admins"],
        )
        post.assert_called_once_with(
            policy_names=["ssh-mfa"],
            member_names=["ALICE"],
            member_types=["admins"],
        )

    def test_member_stored_with_capitals_is_detached_as_stored(self):
        """Lower case is used to compare only. A stored name with capital
        letters is matched by a task in lower case, and a member the task
        drops is detached under its stored name, capitals included"""
        module = _mock_module(members=[{"name": "fb1", "type": "array"}])
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("arrays", "FB1"), ("admins", "Bob")])
        )
        delete = blade.delete_management_authentication_policies_members
        delete.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        blade.get_arrays.assert_not_called()
        blade.get_admins.assert_not_called()
        module.fail_json.assert_not_called()
        blade.post_management_authentication_policies_members.assert_not_called()
        delete.assert_called_once_with(
            policy_names=["ssh-mfa"],
            member_names=["Bob"],
            member_types=["admins"],
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_empty_list_detaches_every_member_under_its_stored_spelling(
        self, check_mode
    ):
        """Regression: an empty list detaches every member, each under the
        name the array stores"""
        module = _mock_module(members=[])
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "Alice"), ("arrays", "FB1")])
        )
        delete = blade.delete_management_authentication_policies_members
        delete.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        module.fail_json.assert_not_called()
        blade.post_management_authentication_policies_members.assert_not_called()
        if check_mode:
            delete.assert_not_called()
        else:
            assert [call[1] for call in delete.call_args_list] == [
                {
                    "policy_names": ["ssh-mfa"],
                    "member_names": ["Alice"],
                    "member_types": ["admins"],
                },
                {
                    "policy_names": ["ssh-mfa"],
                    "member_names": ["FB1"],
                    "member_types": ["arrays"],
                },
            ]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_qualified_member_in_another_letter_case_matches_no_admin(
        self, check_mode
    ):
        """Letter case aside, a realm-qualified name is still not the name
        of the attached admin: it is looked up as given, the array knows no
        such admin and the task fails before any write"""
        name = REALM_ADMIN.upper()
        module = _mock_module(members=[{"name": name, "type": "admin"}])
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "alice")])
        )
        blade.get_admins.return_value = _refused(NO_ADMIN)
        with patch(MOD + ".get_error_message", side_effect=_first_message):
            with pytest.raises(SystemExit):
                reconcile_members(module, blade, {})
        blade.get_admins.assert_called_once_with(names=[name])
        module.fail_json.assert_called_once_with(
            msg=(
                "Member admin {0} does not exist or could not be verified. "
                "Error: {1}"
            ).format(name, NO_ADMIN)
        )
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_member_in_its_stored_spelling_is_unchanged(self, check_mode):
        """Array-level regression: members written as the array stores them
        are left alone"""
        module = _mock_module(
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "fb1", "type": "array"},
            ]
        )
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "alice"), ("arrays", "fb1")])
        )
        assert reconcile_members(module, blade, {}) is False
        blade.get_admins.assert_not_called()
        blade.get_arrays.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    # ==== a service account cannot be a member ====

    def test_documentation_says_a_service_account_is_no_member(self):
        """The member name says that a service account is refused"""
        doc = yaml.safe_load(DOCUMENTATION)
        member = doc["options"]["members"]["suboptions"]["name"]
        text = " ".join(member["description"])
        assert "A service account cannot be a member" in text

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_service_account_member_is_refused_on_an_existing_policy(self, check_mode):
        """The array attaches no policy to a service account, so the task
        fails on the read of the admin, in check mode as in a real run, and
        nothing is sent"""
        module = _mock_module(members=[{"name": "svc-backup", "type": "admin"}])
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        blade.get_admins.return_value = _ok_response(
            [_admin("svc-backup", SERVICE_ACCOUNT)]
        )
        # What the array answers when the attach is sent all the same.
        post = blade.post_management_authentication_policies_members
        post.return_value = _refused(NO_SERVICE_ACCOUNT)
        with patch(MOD + ".get_error_message", side_effect=_first_message):
            with pytest.raises(SystemExit):
                reconcile_members(module, blade, {})
        blade.get_admins.assert_called_once_with(names=["svc-backup"])
        module.fail_json.assert_called_once_with(
            msg=(
                "Admin svc-backup is a service account. A management "
                "authentication policy cannot be attached to a service account."
            )
        )
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_service_account_member_is_refused_before_the_policy_is_created(
        self, check_mode
    ):
        """A new policy with a service account as a member is not created:
        the refusal comes before the policy is posted"""
        module = _mock_module(
            ssh_allowed_methods=["key"],
            members=[{"name": "svc-backup", "type": "admin"}],
        )
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies.return_value = _refused(NO_POLICY)
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        blade.get_admins.return_value = _ok_response(
            [_admin("svc-backup", SERVICE_ACCOUNT)]
        )
        blade.post_management_authentication_policies.return_value = _ok_response()
        post = blade.post_management_authentication_policies_members
        post.return_value = _refused(NO_SERVICE_ACCOUNT)
        _run_main(module, blade)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Admin svc-backup is a service account.")
        module.exit_json.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_service_account_in_another_letter_case_is_refused(self, check_mode):
        """The array finds the service account under any letter case, and
        the message names it as the task does"""
        module = _mock_module(members=[{"name": "SVC-Backup", "type": "admin"}])
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        blade.get_admins.return_value = _ok_response(
            [_admin("svc-backup", SERVICE_ACCOUNT)]
        )
        with pytest.raises(SystemExit):
            reconcile_members(module, blade, {})
        blade.get_admins.assert_called_once_with(names=["SVC-Backup"])
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Admin SVC-Backup is a service account.")
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_service_account_beside_a_user_attaches_and_detaches_nothing(
        self, check_mode
    ):
        """The members are read before the first write, so a service account
        on the list leaves the other members as they are"""
        module = _mock_module(
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "svc-backup", "type": "admin"},
            ]
        )
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "bob")])
        )
        types = {"alice": "local-user", "svc-backup": SERVICE_ACCOUNT}
        blade.get_admins.side_effect = lambda names: _ok_response(
            [_admin(names[0], types[names[0]])]
        )
        post = blade.post_management_authentication_policies_members
        post.return_value = _ok_response()
        delete = blade.delete_management_authentication_policies_members
        delete.return_value = _ok_response()
        with pytest.raises(SystemExit):
            reconcile_members(module, blade, {})
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Admin svc-backup is a service account.")
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("admin_type", ["local-user", "remote-user", None])
    def test_admin_that_is_no_service_account_is_attached(self, admin_type, check_mode):
        """Regression: a local user, a remote user and an admin of an array
        that reports no type are attached as before"""
        module = _mock_module(members=[{"name": "alice", "type": "admin"}])
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        blade.get_admins.return_value = _ok_response([_admin("alice", admin_type)])
        post = blade.post_management_authentication_policies_members
        post.return_value = _ok_response()
        assert reconcile_members(module, blade, {}) is True
        module.fail_json.assert_not_called()
        if check_mode:
            post.assert_not_called()
        else:
            post.assert_called_once_with(
                policy_names=["ssh-mfa"],
                member_names=["alice"],
                member_types=["admins"],
            )

    # ==== a task refused on its members leaves an existing policy as it was ====

    def test_documentation_says_members_are_checked_before_a_write(self):
        """The members option says that a refused task changes nothing"""
        doc = yaml.safe_load(DOCUMENTATION)
        text = " ".join(doc["options"]["members"]["description"])
        assert "The members are checked before anything is written" in text

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_service_account_leaves_an_existing_policy_unpatched(self, check_mode):
        """A change of enabled in the task of a refused service account is
        not sent: the member is read before the policy is patched"""
        module = _mock_module(
            enabled=False, members=[{"name": "svc-backup", "type": "admin"}]
        )
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        blade.get_admins.return_value = _ok_response(
            [_admin("svc-backup", SERVICE_ACCOUNT)]
        )
        blade.patch_management_authentication_policies.return_value = _ok_response()
        existing = _mock_policy(enabled=True, allowed=["password"])
        with pytest.raises(SystemExit):
            update_policy(module, blade, {}, existing)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Admin svc-backup is a service account.")
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    def test_missing_member_leaves_an_existing_policy_unpatched(self):
        """A change of the SSH methods in the task of a member that does not
        exist is not sent"""
        module = _mock_module(
            ssh_required_methods=["password", "key"],
            members=[{"name": "nobody", "type": "admin"}],
        )
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "alice")])
        )
        blade.get_admins.return_value = _refused(NO_ADMIN)
        blade.patch_management_authentication_policies.return_value = _ok_response()
        existing = _mock_policy(allowed=["password"])
        with patch(MOD + ".get_error_message", side_effect=_first_message):
            with pytest.raises(SystemExit):
                update_policy(module, blade, {}, existing)
        module.fail_json.assert_called_once_with(
            msg=(
                "Member admin nobody does not exist or could not be verified. "
                "Error: Admin does not exist."
            )
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    def test_member_of_another_policy_leaves_an_existing_policy_unpatched(self):
        """A change of enabled in the task of a member that another policy
        holds is not sent unless the member may be moved"""
        module = _mock_module(
            enabled=False, members=[{"name": "alice", "type": "admin"}]
        )
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([], elsewhere={("admins", "alice"): "other-policy"})
        )
        blade.get_admins.return_value = _ok_response([_admin("alice", "local-user")])
        blade.patch_management_authentication_policies.return_value = _ok_response()
        existing = _mock_policy(enabled=True, allowed=["password"])
        with pytest.raises(SystemExit):
            update_policy(module, blade, {}, existing)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "admin alice (attached to other-policy)" in msg
        module.exit_json.assert_not_called()
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    def test_members_are_read_before_the_policy_is_patched(self):
        """A task that is not refused reads its members, patches the policy
        and then attaches"""
        module = _mock_module(
            enabled=False, members=[{"name": "alice", "type": "admin"}]
        )
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        calls = []

        def _read_admin(**kwargs):
            calls.append("read admin")
            return _ok_response([_admin("alice", "local-user")])

        def _patch_policy(**kwargs):
            calls.append("patch policy")
            return _ok_response()

        def _attach(**kwargs):
            calls.append("attach member")
            return _ok_response()

        blade.get_admins.side_effect = _read_admin
        blade.patch_management_authentication_policies.side_effect = _patch_policy
        blade.post_management_authentication_policies_members.side_effect = _attach
        existing = _mock_policy(enabled=True, allowed=["password"])
        with pytest.raises(SystemExit):
            update_policy(module, blade, {}, existing)
        assert calls == ["read admin", "patch policy", "attach member"]
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_and_members_change_in_one_task(self, check_mode):
        """Regression: a change of the policy and of its members in one task
        is reported in check mode and sent in a real run, with the warning
        for the members the policy holds"""
        module = _mock_module(
            ssh_required_methods=["key"],
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "carol", "type": "admin"},
            ],
        )
        module.check_mode = check_mode
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([("admins", "alice"), ("admins", "bob")])
        )
        blade.get_admins.return_value = _ok_response([_admin("carol", "local-user")])
        blade.patch_management_authentication_policies.return_value = _ok_response()
        post = blade.post_management_authentication_policies_members
        post.return_value = _ok_response()
        delete = blade.delete_management_authentication_policies_members
        delete.return_value = _ok_response()
        existing = _mock_policy(allowed=["password"])
        with pytest.raises(SystemExit):
            update_policy(module, blade, {}, existing)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_called_once()
        blade.get_admins.assert_called_once_with(names=["carol"])
        if check_mode:
            for write in WRITES:
                getattr(blade, write).assert_not_called()
        else:
            blade.patch_management_authentication_policies.assert_called_once()
            delete.assert_called_once_with(
                policy_names=["ssh-mfa"],
                member_names=["bob"],
                member_types=["admins"],
            )
            post.assert_called_once_with(
                policy_names=["ssh-mfa"],
                member_names=["carol"],
                member_types=["admins"],
            )

    def test_members_omitted_reads_no_member_for_an_update(self):
        """Regression: without members the update reads no admin and sends
        only the patch"""
        module = _mock_module(enabled=False)
        blade = Mock()
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([])
        )
        blade.patch_management_authentication_policies.return_value = _ok_response()
        existing = _mock_policy(enabled=True, allowed=["password"])
        with pytest.raises(SystemExit):
            update_policy(module, blade, {}, existing)
        blade.get_admins.assert_not_called()
        blade.patch_management_authentication_policies.assert_called_once()
        blade.post_management_authentication_policies_members.assert_not_called()
        blade.delete_management_authentication_policies_members.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)


# ---------------- a removing task for what is not there ----------------

NO_NAME = "Missing or invalid parameter."
NO_MATCH = "Management authentication policy was not found."


def _version(text):
    """Stand-in for LooseVersion: a version as a tuple of numbers."""
    return tuple(int(part) for part in text.split("."))


def _policy_named(name):
    policy = _mock_policy(allowed=["password"])
    policy.name = name
    return policy


def _reading_array(policies=("ssh-mfa", "ssh-key"), members=(), fleet=("fb1", "fb2")):
    """A client that reads names as the array does and accepts a delete.

    A name matches without regard to letter case and blanks around it are
    ignored. A comma separates the names of a list and * is a pattern, so
    the answer holds every policy that matches. A name the array does not
    know, a pattern without a match and an empty name are each refused with
    their own message, and so is a context that names no array of ``fleet``.
    """
    blade = Mock()
    stored = dict((name.lower(), _policy_named(name)) for name in policies)

    def outside_the_fleet(context_names):
        return context_names is not None and context_names[0] not in fleet

    def get_policies(names=None, context_names=None):
        if outside_the_fleet(context_names):
            return _refused(NOT_IN_FLEET)
        parts = [part.strip().lower() for name in names for part in name.split(",")]
        parts = [part for part in parts if part]
        if not parts:
            return _refused(NO_NAME)
        found = []
        for part in parts:
            if "*" in part:
                matches = [key for key in stored if fnmatch.fnmatchcase(key, part)]
                if not matches:
                    return _refused(NO_MATCH)
            elif part in stored:
                matches = [part]
            else:
                return _refused(NO_POLICY)
            found.extend(stored[key] for key in matches if stored[key] not in found)
        return _ok_response(found)

    def get_members(policy_names=None, context_names=None, **kwargs):
        if outside_the_fleet(context_names):
            return _refused(NOT_IN_FLEET)
        return _ok_response(
            [item for item in members if item.policy.name in policy_names]
        )

    blade.get_management_authentication_policies = Mock(side_effect=get_policies)
    blade.get_management_authentication_policies_members = Mock(side_effect=get_members)
    blade.delete_management_authentication_policies.return_value = _ok_response()
    return blade


def _removal(blade, api_version="2.30", check_mode=False, **params):
    """Run main() for a task; returns the module and the login stand-in."""
    module = _mock_module(**params)
    module.check_mode = check_mode
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as get_system, patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(
        MOD + ".LooseVersion", side_effect=_version
    ), patch(
        MOD + ".get_error_message", side_effect=_first_message
    ):
        try:
            main()
        except SystemExit:
            pass
    return module, get_system


class TestRemovalOfWhatIsNotThere:
    """state=absent reports ok for a policy that is not there or cannot be
    there, and removes nothing the task does not name exactly."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert (
            sys.modules[MOD].absent_unless_one_object_name
            is real_common.absent_unless_one_object_name
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name, reason",
        [
            ("ssh-mfa,ssh-key", LIST_OR_PATTERN),
            ("ssh-mfa,", LIST_OR_PATTERN),
            (",ssh-mfa", LIST_OR_PATTERN),
            ("ssh-mfa*", LIST_OR_PATTERN),
            ("*", LIST_OR_PATTERN),
            ("zz*", LIST_OR_PATTERN),
            ("", EMPTY),
            ("   ", EMPTY),
            ("ssh-mfa\nssh-key", "it holds a control character"),
        ],
    )
    def test_name_of_no_policy_ends_the_removal_unchanged(
        self, check_mode, name, reason
    ):
        """Decided from the task alone: no login, no read, one warning"""
        blade = _reading_array()

        module, get_system = _removal(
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

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_only_a_removing_task_is_settled_by_its_name(self, check_mode):
        """state=present with such a name is not ended as a removal is: it is
        refused, see TestOneNameWhenChanging"""
        blade = _reading_array()

        module, get_system = _removal(
            blade, check_mode=check_mode, state="present", name="ssh-mfa,ssh*"
        )

        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name", ["nosuch", "_ssh", "a" * 80, "ssh mfa", REALM_POLICY]
    )
    def test_missing_policy_is_absent_without_a_warning(self, check_mode, name):
        blade = _reading_array()

        module, get_system = _removal(
            blade, check_mode=check_mode, state="absent", name=name
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        blade.get_management_authentication_policies_members.assert_not_called()
        blade.delete_management_authentication_policies.assert_not_called()

    @pytest.mark.parametrize("name", ["ssh-*", "ssh-mfa,", "*"])
    def test_pattern_or_list_with_one_match_removes_nothing(self, name):
        """The read would answer with the one policy that matches"""
        blade = _reading_array(policies=("ssh-mfa",))

        module, get_system = _removal(blade, state="absent", name=name)

        module.exit_json.assert_called_once_with(changed=False)
        blade.get_management_authentication_policies.assert_not_called()
        blade.delete_management_authentication_policies.assert_not_called()

    @pytest.mark.parametrize("name", ["SSH-MFA", "  ssh-mfa ", "Ssh-Mfa"])
    def test_policy_is_removed_under_the_stored_name(self, name):
        """The members are read and the policy is deleted as the array holds it"""
        blade = _reading_array()

        module, get_system = _removal(blade, state="absent", name=name)

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_management_authentication_policies_members.assert_called_once_with(
            policy_names=["ssh-mfa"]
        )
        blade.delete_management_authentication_policies.assert_called_once_with(
            names=["ssh-mfa"]
        )

    def test_removal_in_check_mode_sends_no_delete(self):
        blade = _reading_array()

        module, get_system = _removal(
            blade, check_mode=True, state="absent", name="SSH-MFA"
        )

        module.exit_json.assert_called_once_with(changed=True)
        blade.delete_management_authentication_policies.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_attached_policy_in_another_case_is_still_refused(self, check_mode):
        """The guard reads the members of the stored policy"""
        blade = _reading_array(members=[_member_item("ssh-mfa", "admins", "alice")])

        module, get_system = _removal(
            blade, check_mode=check_mode, state="absent", name="SSH-MFA"
        )

        module.fail_json.assert_called_once()
        assert "has attached members" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()
        blade.delete_management_authentication_policies.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["ssh-mfa", "nosuch"])
    def test_array_without_such_policies_has_none_to_remove(self, check_mode, name):
        """Below REST 2.22 the removal is ok and no policy request is sent"""
        blade = _reading_array()

        module, get_system = _removal(
            blade, api_version="2.21", check_mode=check_mode, state="absent", name=name
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert blade.mock_calls == []

    def test_old_array_with_a_context_cannot_say_what_another_array_holds(self):
        blade = _reading_array()

        module, get_system = _removal(
            blade, api_version="2.21", state="absent", name="ssh-mfa", context="fb2"
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert "requires 2.22+" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []

    def test_old_array_still_refuses_state_present(self):
        blade = _reading_array()

        module, get_system = _removal(
            blade, api_version="2.21", name="ssh-mfa", ssh_allowed_methods=["key"]
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert "requires 2.22+" in module.fail_json.call_args[1]["msg"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize("name", ["ssh-mfa", "nosuch"])
    def test_context_outside_the_fleet_fails_with_its_own_message(
        self, check_mode, state, name
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state=state,
            name=name,
            context="fb9",
            ssh_allowed_methods=["key"],
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Array fb9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        for write in WRITES:
            getattr(blade, write).assert_not_called()

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_another_refused_read_keeps_its_message(self, state):
        blade = _reading_array()
        blade.get_management_authentication_policies = Mock(
            return_value=_refused(NOT_PERMITTED)
        )

        module, get_system = _removal(blade, state=state, name="ssh-mfa", context="fb2")

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read policy ssh-mfa. Error: Operation not permitted."
        )

    def test_removal_with_a_context_sends_every_request_to_that_array(self):
        blade = _reading_array()

        module, get_system = _removal(
            blade, state="absent", name="Ssh-Mfa", context="fb2"
        )

        module.exit_json.assert_called_once_with(changed=True)
        assert [call[0] for call in blade.mock_calls] == [
            "get_management_authentication_policies",
            "get_management_authentication_policies_members",
            "delete_management_authentication_policies",
        ]
        for call in blade.mock_calls:
            assert call[2]["context_names"] == ["fb2"]
        blade.delete_management_authentication_policies.assert_called_once_with(
            names=["ssh-mfa"], context_names=["fb2"]
        )

    def test_removal_without_a_context_names_no_array(self):
        blade = _reading_array()

        module, get_system = _removal(blade, state="absent", name="ssh-mfa")

        module.exit_json.assert_called_once_with(changed=True)
        assert len(blade.mock_calls) == 3
        for call in blade.mock_calls:
            assert "context_names" not in call[2]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removal_checks_no_option_it_does_not_use(self, check_mode):
        """Methods and members decide nothing for a removal"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="absent",
            name="nosuch",
            ssh_allowed_methods=[],
            members=[
                {"name": "alice", "type": "admin"},
                {"name": "alice", "type": "admin"},
                {"name": "pureeng", "type": "admin"},
            ],
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


# ---------------- a task that creates or changes names one policy ----------------

ONE_POLICY = (
    "Policy name {0} is not the name of one policy: the array reads a comma "
    "as the separator of a list of names and * as a wildcard. A task manages "
    "one policy."
)
ONE_MEMBER = (
    "Member name {0} is not the name of one {1}: the array reads a comma as "
    "the separator of a list of names and * as a wildcard."
)


def _changing_array():
    """The reading array with two policies that have a member each, which
    accepts every write."""
    blade = _reading_array(
        members=[
            _member_item("ssh-mfa", "admins", "alice"),
            _member_item("ssh-key", "admins", "bob"),
        ]
    )
    blade.get_admins.return_value = _ok_response([_admin("carol", "local-user")])
    for write in WRITES:
        getattr(blade, write).return_value = _ok_response()
    return blade


class TestOneNameWhenChanging:
    """state=present changes the policy and the members the task names. A
    name that the array reads as a list or a pattern is refused before the
    array is contacted, so nothing is read, changed or detached for it."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name", ["ssh-mfa,ssh-key", "ssh-mfa,", ",ssh-mfa", "ssh-*", "*", "zz*"]
    )
    @pytest.mark.parametrize(
        "change",
        [
            {},
            {"enabled": False},
            {"ssh_allowed_methods": ["key"]},
            {"members": []},
            {"members": [{"name": "carol", "type": "admin"}], "replace_existing": True},
        ],
    )
    def test_list_or_pattern_as_policy_name_is_refused_before_contact(
        self, change, name, check_mode
    ):
        blade = _changing_array()

        module, get_system = _removal(
            blade, check_mode=check_mode, state="present", name=name, **change
        )

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.fail_json.assert_called_once_with(msg=ONE_POLICY.format(name))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "member, member_type",
        [
            ("carol,dave", "admin"),
            ("carol,", "admin"),
            (",carol", "admin"),
            ("car*", "admin"),
            ("*", "admin"),
            ("*", "array"),
            ("fb1,", "array"),
        ],
    )
    def test_list_or_pattern_as_member_name_is_refused_before_contact(
        self, member, member_type, check_mode
    ):
        blade = _changing_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            name="ssh-mfa",
            members=[
                {"name": "alice", "type": "admin"},
                {"name": member, "type": member_type},
            ],
            replace_existing=True,
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=ONE_MEMBER.format(member, member_type)
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("member", [" ir ", "IR ", "\tpureeng", " PureEng  "])
    def test_blanks_are_no_way_around_the_exempt_admins(self, member, check_mode):
        """The array ignores blanks around a name"""
        blade = _changing_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            name="ssh-mfa",
            members=[{"name": member, "type": "admin"}],
            replace_existing=True,
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "is exempt from management authentication policies" in msg
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_one_name_is_changed_as_before(self, check_mode):
        """A plain name in another letter case with blanks goes to the array"""
        blade = _changing_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            name=" SSH-MFA ",
            enabled=False,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        get_system.assert_called_once()
        if check_mode:
            blade.patch_management_authentication_policies.assert_not_called()
        else:
            blade.patch_management_authentication_policies.assert_called_once()
            sent = blade.patch_management_authentication_policies.call_args[1]
            assert sent["names"] == [" SSH-MFA "]


# ---------------- members are compared as the array reads their names ----------------


def _array_with_members(attached, elsewhere=None, policy="ssh-mfa"):
    """The reading array with members, which accepts every write.

    The members GET matches a policy and a member without regard to letter
    case and to blanks around the name, and every answer carries the stored
    spelling. ``attached`` lists (resource_type, stored name) of ``policy``;
    ``elsewhere`` maps (resource_type, stored name) to another policy.
    """
    elsewhere = elsewhere or {}
    blade = _reading_array()

    def get_members(policy_names=None, member_names=None, member_types=None, **kwargs):
        if policy_names is not None:
            if policy_names[0].strip().lower() != policy:
                return _ok_response([])
            return _ok_response(
                [_member_item(policy, rtype, name) for rtype, name in attached]
            )
        asked = (member_types[0], member_names[0].strip().lower())
        for rtype, name in attached:
            if (rtype, name.lower()) == asked:
                return _ok_response([_member_item(policy, rtype, name)])
        for (rtype, name), other in elsewhere.items():
            if (rtype, name.lower()) == asked:
                return _ok_response([_member_item(other, rtype, name)])
        return _ok_response([])

    def get_admins(names=None, **kwargs):
        return _ok_response([_admin(names[0].strip().lower(), "local-user")])

    array = Mock()
    array.name = "fb1"
    blade.get_management_authentication_policies_members = Mock(side_effect=get_members)
    blade.get_admins = Mock(side_effect=get_admins)
    blade.get_arrays.return_value = _ok_response([array])
    for write in WRITES:
        getattr(blade, write).return_value = _ok_response()
    return blade


def _sent(blade):
    """The writes a blade received, in order."""
    return [entry for entry in blade.mock_calls if entry[0] in WRITES]


class TestMembersWrittenWithBlanks:
    """A member the task writes with blanks around its name is the member
    the array stores: it is not detached and attached again."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name", [" alice ", "alice ", "\talice", " ALICE ", "alice\n"]
    )
    def test_attached_admin_written_with_blanks_is_no_change(self, name, check_mode):
        blade = _array_with_members([("admins", "alice")])

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            members=[{"name": name, "type": "admin"}],
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _sent(blade) == []
        blade.get_admins.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [" fb1 ", " FB1", "fb1\n"])
    def test_attached_array_written_with_blanks_is_no_change(self, name, check_mode):
        blade = _array_with_members([("arrays", "fb1")])

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            members=[{"name": name, "type": "array"}],
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _sent(blade) == []

    def test_only_the_member_the_list_leaves_out_is_detached(self):
        blade = _array_with_members([("admins", "alice"), ("admins", "bob")])

        module, get_system = _removal(
            blade,
            state="present",
            members=[
                {"name": " Alice ", "type": "admin"},
                {"name": " carol ", "type": "admin"},
            ],
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert [(entry[0], entry[2]["member_names"]) for entry in _sent(blade)] == [
            ("delete_management_authentication_policies_members", ["bob"]),
            ("post_management_authentication_policies_members", [" carol "]),
        ]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "names", [["alice", " alice "], [" ALICE", "alice\n"], ["alice ", "alice"]]
    )
    def test_one_member_written_twice_is_a_duplicate(self, names, check_mode):
        blade = _array_with_members([("admins", "alice")])

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            members=[{"name": name, "type": "admin"} for name in names],
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"].startswith(
            "Duplicate member in members: "
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("policy", [" ssh-mfa ", "SSH-MFA", " Ssh-Mfa"])
    def test_member_of_the_policy_of_the_task_is_no_member_of_another_policy(
        self, policy, check_mode
    ):
        """The policy is found by the array in any letter case and with
        blanks, so a member that the array reports on it is not moved"""
        blade = _array_with_members([("admins", "alice")])
        # the members of the policy are read without carol, who is attached
        # to it by the time carol is looked up
        blade.get_management_authentication_policies_members.side_effect = (
            _stored_members([], elsewhere={("admins", "carol"): "ssh-mfa"})
        )

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            name=policy,
            members=[{"name": "carol", "type": "admin"}],
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert [entry[0] for entry in _sent(blade)] == (
            [] if check_mode else ["post_management_authentication_policies_members"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_member_of_another_policy_is_still_refused(self, check_mode):
        blade = _array_with_members(
            [("admins", "alice")], elsewhere={("admins", "carol"): "ssh-key"}
        )

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            state="present",
            name=" SSH-MFA ",
            members=[
                {"name": " alice ", "type": "admin"},
                {"name": "carol", "type": "admin"},
            ],
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=(
                "Cannot attach members already attached to another management "
                "authentication policy: admin carol (attached to ssh-key). Set "
                "replace_existing=true to move them."
            )
        )
        assert _sent(blade) == []

    def test_module_compares_names_with_the_helper_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert sys.modules[MOD].same_object_name is real_common.same_object_name
