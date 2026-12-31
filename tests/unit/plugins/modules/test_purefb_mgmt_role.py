# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_mgmt_role module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import fnmatch
import importlib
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

from plugins.modules.purefb_mgmt_role import (
    main,
    _ctx,
    _normalize_resource,
    _normalize_actions,
    _validate_role_name,
    _read_named,
    _get_role,
    _get_permissions,
    _role_referenced_by_rule,
    _delete_role,
    _create_role,
    _reconcile_permissions,
    _current_attached_policy_names,
    _subject_exists,
    _handle_role,
    _handle_attach,
    RESOURCE_PREFIX,
)


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(
        "plugins.modules.purefb_mgmt_role.context_not_in_fleet",
        common.context_not_in_fleet,
    ):
        yield


def _base_params(**overrides):
    """Return a full params dict with sane defaults, patched by overrides."""
    params = {
        "object": "role",
        "state": "present",
        "name": "backup-operator",
        "description": None,
        "permissions": None,
        "admin": None,
        "ds_role": None,
        "policies": None,
        "context": "",
    }
    params.update(overrides)
    return params


GEM = "plugins.modules.purefb_mgmt_role.get_error_message"
LOOSE = "plugins.modules.purefb_mgmt_role.LooseVersion"

# Messages of the array (Purity//FB 4.8.8) for a name that does not exist,
# for a read it refuses and for a context that is not a fleet member.
ROLE_MISSING = "Management access policy role does not exist."
ADMIN_MISSING = "Admin does not exist."
DS_ROLE_MISSING = "Directory service role does not exist."
REFUSED = "Operation not permitted."
REFUSED_VERB = (
    "Operation not permitted. Authorization for 'get' on "
    "'purestorage.com/api/v2/policies/management-access/members' is required."
)
NOT_IN_FLEET = "Cannot find array in fleet"
# Messages of the array for a pattern: a lookup of admins that matches none,
# the policies of an admin pattern, and a policy named with a * on attach.
PATTERN_ADMIN = "Admin was not found."
PATTERN_MEMBER = "User was not found."
POLICY_MISSING = "Management access policy does not exist."


def _ok(items):
    """A 200 answer holding items."""
    res = Mock()
    res.status_code = 200
    res.items = items
    return res


def _err(status_code=400):
    """An error answer: like the SDK's ErrorResponse it has no items.

    The message is what the patched get_error_message returns.
    """
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    res.errors = [Mock()]
    return res


def _role_obj(name="backup-operator", role_id="role-id-1", pure_defined=False):
    """A role as GET management-access-policies/roles returns it."""
    role = Mock()
    role.name = name
    role.id = role_id
    role.pure_defined = pure_defined
    return role


def _rule(role_name="backup-operator", role_id="role-id-1"):
    """A policy rule as GET management-access-policies/rules returns it."""
    rule = Mock()
    rule.name = "tenant-a-ops.1"
    rule.role = Mock()
    rule.role.name = role_name
    rule.role.id = role_id
    return rule


def _module(check_mode=False, **overrides):
    module = Mock()
    module.params = _base_params(**overrides)
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _run(func, *args):
    try:
        func(*args)
    except SystemExit:
        pass


class TestPurefbMgmtRole:
    """Tests for purefb_mgmt_role module."""

    # ================ pure-function helpers ================

    # ---------------- _ctx ----------------

    def test_ctx_empty_when_context_unset(self):
        """Test _ctx returns {} when context is empty string"""
        mock_module = Mock()
        mock_module.params = {"context": ""}
        assert _ctx(mock_module, "2.19") == {}

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_ctx_returns_context_names_when_supported(self, mock_loose_version):
        """Test _ctx returns context_names when API supports it"""
        mock_loose_version.return_value.__le__ = Mock(return_value=True)
        mock_module = Mock()
        mock_module.params = {"context": "fleet1"}
        assert _ctx(mock_module, "2.19") == {"context_names": ["fleet1"]}

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_ctx_drops_context_when_api_too_old(self, mock_loose_version):
        """Test _ctx returns {} when API is too old, even if context is set"""
        mock_loose_version.return_value.__le__ = Mock(return_value=False)
        mock_module = Mock()
        mock_module.params = {"context": "fleet1"}
        assert _ctx(mock_module, "2.16") == {}

    # ---------------- _normalize_resource ----------------

    def test_normalize_resource_prefixes_short_name(self):
        """Test _normalize_resource prefixes a short resource name"""
        assert _normalize_resource("file-system-snapshots") == (
            RESOURCE_PREFIX + "file-system-snapshots"
        )

    def test_normalize_resource_leaves_fully_qualified_alone(self):
        """Test _normalize_resource does not double-prefix a FQ resource"""
        fq = RESOURCE_PREFIX + "file-systems"
        assert _normalize_resource(fq) == fq

    # ---------------- _normalize_actions ----------------

    def test_normalize_actions_sorts_lowercases(self):
        """Test _normalize_actions returns a sorted list of lowercased verbs"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        out = _normalize_actions(mock_module, ["POST", "GET", "delete"])
        assert out == ["delete", "get", "post"]
        mock_module.fail_json.assert_not_called()

    def test_normalize_actions_rejects_duplicates(self):
        """Test _normalize_actions calls fail_json when the same verb appears twice"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        try:
            _normalize_actions(mock_module, ["get", "GET"])
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Duplicate action" in mock_module.fail_json.call_args[1]["msg"]

    def test_normalize_actions_rejects_all_with_specific(self):
        """Test _normalize_actions calls fail_json when 'all' is mixed with specific verbs"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        try:
            _normalize_actions(mock_module, ["all", "get"])
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "'all' cannot be combined" in mock_module.fail_json.call_args[1]["msg"]

    def test_normalize_actions_rejects_invalid_verb(self):
        """Test _normalize_actions calls fail_json on an unrecognized verb"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        try:
            _normalize_actions(mock_module, ["get", "options"])
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "Invalid action(s)" in mock_module.fail_json.call_args[1]["msg"]

    def test_normalize_actions_accepts_all_alone(self):
        """Test _normalize_actions accepts the sentinel 'all' on its own"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        out = _normalize_actions(mock_module, ["all"])
        assert out == ["all"]
        mock_module.fail_json.assert_not_called()

    # ---------------- _validate_role_name ----------------

    def test_validate_role_name_accepts_valid(self):
        """Test _validate_role_name is a no-op on a valid name"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        _validate_role_name(mock_module, "backup-operator")
        mock_module.fail_json.assert_not_called()

    def test_validate_role_name_rejects_too_long(self):
        """Test _validate_role_name fails on a >63-character name"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        try:
            _validate_role_name(mock_module, "x" * 64)
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "63 characters" in mock_module.fail_json.call_args[1]["msg"]

    def test_validate_role_name_rejects_leading_underscore(self):
        """Test _validate_role_name fails on a name starting with '_'"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        try:
            _validate_role_name(mock_module, "_reserved")
        except SystemExit:
            pass
        mock_module.fail_json.assert_called_once()
        assert "reserved" in mock_module.fail_json.call_args[1]["msg"]

    # ---------------- _get_role ----------------

    def test_get_role_returns_first_item(self):
        """Test _get_role returns the first role when present"""
        mock_module = Mock()
        mock_module.params = _base_params()

        existing = Mock()
        mock_blade = Mock()
        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        mock_blade.get_management_access_policies_roles.return_value = get_response

        assert _get_role(mock_module, mock_blade, {}) is existing
        mock_blade.get_management_access_policies_roles.assert_called_once_with(
            names=["backup-operator"]
        )

    def test_get_role_returns_none_when_empty(self):
        """Test _get_role returns None when items list is empty"""
        mock_module = Mock()
        mock_module.params = _base_params()

        mock_blade = Mock()
        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        mock_blade.get_management_access_policies_roles.return_value = get_response

        assert _get_role(mock_module, mock_blade, {}) is None

    @patch(GEM, return_value=ROLE_MISSING)
    def test_get_role_returns_none_when_array_says_missing(self, mock_gem):
        """Test _get_role returns None on the array's 400 for an unknown name"""
        mock_module = _module()

        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        assert _get_role(mock_module, mock_blade, {}) is None
        mock_module.fail_json.assert_not_called()

    # ---------------- _get_permissions ----------------

    def test_get_permissions_returns_items(self):
        """Test _get_permissions returns permission list on 200"""
        mock_module = Mock()
        mock_module.params = _base_params()

        perm = Mock()
        mock_blade = Mock()
        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [perm]
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_response
        )

        assert _get_permissions(mock_module, mock_blade, {}) == [perm]
        mock_blade.get_management_access_policies_roles_permissions.assert_called_once_with(
            role_names=["backup-operator"]
        )

    def test_get_permissions_fails_on_error(self):
        """Test _get_permissions calls fail_json on non-200"""
        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        get_response = Mock()
        get_response.status_code = 400
        get_response.items = []
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_response
        )

        try:
            _get_permissions(mock_module, mock_blade, {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "Failed to list permissions for role"
            in mock_module.fail_json.call_args[1]["msg"]
        )

    # ---------------- _role_referenced_by_rule ----------------

    def test_role_referenced_by_rule_true_when_match(self):
        """Test _role_referenced_by_rule returns True when a rule grants the role"""
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok([_rule()])

        assert _role_referenced_by_rule(_module(), mock_blade, _role_obj(), {}) is True

    def test_role_referenced_by_rule_false_when_no_match(self):
        """Test _role_referenced_by_rule returns False when no rule references the role"""
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok(
            [_rule(role_name="some-other-role", role_id="role-id-2")]
        )

        assert _role_referenced_by_rule(_module(), mock_blade, _role_obj(), {}) is False

    @patch(GEM, return_value=REFUSED)
    def test_role_referenced_by_rule_fails_on_error(self, mock_gem):
        """Test _role_referenced_by_rule fails when the rules cannot be listed"""
        mock_module = _module()
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _err()

        _run(_role_referenced_by_rule, mock_module, mock_blade, _role_obj(), {})

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Failed to list management access policy rules" in msg
        assert "role backup-operator" in msg
        assert msg.endswith("Error: Operation not permitted.")

    # ================ _delete_role ================

    def test_delete_role_refuses_builtin(self):
        """Test _delete_role fails when the role is pure_defined"""
        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        existing = Mock()
        existing.pure_defined = True

        mock_blade = Mock()

        try:
            _delete_role(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "Built-in role backup-operator cannot be deleted"
            in mock_module.fail_json.call_args[1]["msg"]
        )
        mock_blade.delete_management_access_policies_roles.assert_not_called()

    def test_delete_role_refuses_when_referenced_by_rule(self):
        """Test _delete_role fails when a policy rule still references the role"""
        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        existing = _role_obj()

        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok([_rule()])

        try:
            _delete_role(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "is referenced by one or more policy rules" in msg
        assert "purefb_mgmt_policy" in msg
        mock_blade.delete_management_access_policies_roles.assert_not_called()

    def test_delete_role_success(self):
        """Test _delete_role DELETEs when not built-in and not referenced"""
        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        existing = Mock()
        existing.pure_defined = False

        rules_res = Mock()
        rules_res.status_code = 200
        rules_res.items = []

        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = rules_res
        delete_res = Mock()
        delete_res.status_code = 200
        mock_blade.delete_management_access_policies_roles.return_value = delete_res

        try:
            _delete_role(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass

        mock_blade.delete_management_access_policies_roles.assert_called_once_with(
            names=["backup-operator"]
        )
        assert mock_module.exit_json.call_args[1]["changed"] is True

    def test_delete_role_check_mode_skips_delete(self):
        """Test _delete_role reports changed but skips DELETE in check mode"""
        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.check_mode = True
        mock_module.exit_json = Mock(side_effect=SystemExit)

        existing = Mock()
        existing.pure_defined = False

        rules_res = Mock()
        rules_res.status_code = 200
        rules_res.items = []

        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = rules_res

        try:
            _delete_role(mock_module, mock_blade, {}, existing)
        except SystemExit:
            pass

        mock_blade.delete_management_access_policies_roles.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    # ================ _create_role ================

    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePost")
    def test_create_role_without_description(self, mock_post_cls):
        """Test _create_role omits description from POST body when not provided"""
        mock_module = Mock()
        mock_module.params = _base_params(description=None)
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        post_res = Mock()
        post_res.status_code = 200
        mock_blade.post_management_access_policies_roles.return_value = post_res

        try:
            _create_role(mock_module, mock_blade, {})
        except SystemExit:
            pass

        mock_post_cls.assert_called_once_with()
        mock_blade.post_management_access_policies_roles.assert_called_once()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePost")
    def test_create_role_with_description(self, mock_post_cls):
        """Test _create_role passes description when the caller provides one"""
        mock_module = Mock()
        mock_module.params = _base_params(description="Does snapshot restore")
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        post_res = Mock()
        post_res.status_code = 200
        mock_blade.post_management_access_policies_roles.return_value = post_res

        try:
            _create_role(mock_module, mock_blade, {})
        except SystemExit:
            pass

        mock_post_cls.assert_called_once_with(description="Does snapshot restore")

    def test_create_role_check_mode_skips_post(self):
        """Test _create_role reports changed but skips POST in check mode"""
        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.check_mode = True
        mock_module.exit_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        try:
            _create_role(mock_module, mock_blade, {})
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_roles.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePermissionPost")
    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePost")
    def test_create_role_posts_permissions(self, mock_post_cls, mock_perm_post_cls):
        """Test _create_role POSTs one permission per entry after the role is created"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[
                {
                    "resource": "file-system-snapshots",
                    "actions": ["get", "post"],
                },
                {
                    "resource": "file-systems",
                    "actions": ["get"],
                },
            ]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_roles.return_value = ok
        mock_blade.post_management_access_policies_roles_permissions.return_value = ok

        try:
            _create_role(mock_module, mock_blade, {})
        except SystemExit:
            pass

        assert (
            mock_blade.post_management_access_policies_roles_permissions.call_count == 2
        )
        assert mock_perm_post_cls.call_count == 2
        # The resource passed to the SDK must be fully-qualified.
        for call in mock_perm_post_cls.call_args_list:
            assert call[1]["resource"].startswith(RESOURCE_PREFIX)
        assert mock_module.exit_json.call_args[1]["changed"] is True

    def test_create_role_validates_permissions_before_post(self):
        """Test _create_role rejects invalid permissions before creating the role"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[
                {"resource": "file-systems", "actions": ["all", "get"]},
            ]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        try:
            _create_role(mock_module, mock_blade, {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        # A rejected create must be side-effect free on the array.
        mock_blade.post_management_access_policies_roles.assert_not_called()
        mock_blade.post_management_access_policies_roles_permissions.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePost")
    def test_create_role_failure_calls_fail_json(self, mock_post_cls):
        """Test _create_role surfaces backend errors via fail_json"""
        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        post_res = Mock()
        post_res.status_code = 400
        post_res.errors = []
        mock_blade.post_management_access_policies_roles.return_value = post_res

        try:
            _create_role(mock_module, mock_blade, {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "Failed to create role" in mock_module.fail_json.call_args[1]["msg"]

    # ================ _reconcile_permissions ================

    def test_reconcile_none_returns_false(self):
        """Test _reconcile_permissions returns False (untouched) when permissions is None"""
        mock_module = Mock()
        mock_module.params = _base_params(permissions=None)
        mock_module.check_mode = False

        mock_blade = Mock()
        assert _reconcile_permissions(mock_module, mock_blade, {}) is False
        mock_blade.get_management_access_policies_roles_permissions.assert_not_called()

    def test_reconcile_rejects_duplicate_resource(self):
        """Test _reconcile_permissions fails when the input has duplicate resources"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[
                {"resource": "file-systems", "actions": ["get"]},
                {"resource": "file-systems", "actions": ["get"]},
            ]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        try:
            _reconcile_permissions(mock_module, mock_blade, {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "Duplicate resource" in mock_module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePermissionPost")
    def test_reconcile_adds_missing_permission(self, mock_perm_post_cls):
        """Test _reconcile_permissions POSTs permissions that are absent on the blade"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[{"resource": "file-systems", "actions": ["get"]}]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = []
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_res
        )

        post_res = Mock()
        post_res.status_code = 200
        mock_blade.post_management_access_policies_roles_permissions.return_value = (
            post_res
        )

        changed = _reconcile_permissions(mock_module, mock_blade, {})

        assert changed is True
        mock_blade.post_management_access_policies_roles_permissions.assert_called_once()
        mock_blade.delete_management_access_policies_roles_permissions.assert_not_called()
        mock_blade.patch_management_access_policies_roles_permissions.assert_not_called()

    def test_reconcile_removes_orphan_permission(self):
        """Test _reconcile_permissions DELETEs permissions not in desired"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[
                {"resource": "file-systems", "actions": ["get"]},
            ]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        keep = Mock()
        keep.name = "perm-keep"
        keep.resource = RESOURCE_PREFIX + "file-systems"
        keep.actions = ["get"]

        drop = Mock()
        drop.name = "perm-drop"
        drop.resource = RESOURCE_PREFIX + "orphan-resource"
        drop.actions = ["get"]

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [keep, drop]
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_res
        )

        del_res = Mock()
        del_res.status_code = 200
        mock_blade.delete_management_access_policies_roles_permissions.return_value = (
            del_res
        )

        changed = _reconcile_permissions(mock_module, mock_blade, {})

        assert changed is True
        mock_blade.delete_management_access_policies_roles_permissions.assert_called_once()
        call_kwargs = (
            mock_blade.delete_management_access_policies_roles_permissions.call_args[1]
        )
        assert call_kwargs["names"] == ["perm-drop"]
        # Permission names are globally unique; the delete endpoint takes
        # no role_names parameter (SDK rejects it).
        assert "role_names" not in call_kwargs

    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePermissionPatch")
    def test_reconcile_patches_changed_actions(self, mock_patch_cls):
        """Test _reconcile_permissions PATCHes when actions differ on the same resource"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[
                {"resource": "file-systems", "actions": ["get", "post"]},
            ]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        current = Mock()
        current.name = "perm-fs"
        current.resource = RESOURCE_PREFIX + "file-systems"
        current.actions = ["get"]

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [current]
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_res
        )

        patch_res = Mock()
        patch_res.status_code = 200
        mock_blade.patch_management_access_policies_roles_permissions.return_value = (
            patch_res
        )

        changed = _reconcile_permissions(mock_module, mock_blade, {})

        assert changed is True
        mock_blade.patch_management_access_policies_roles_permissions.assert_called_once()
        assert mock_patch_cls.call_args[1]["actions"] == ["get", "post"]

    def test_reconcile_idempotent_when_match(self):
        """Test _reconcile_permissions is a no-op when actions and resources match"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[{"resource": "file-systems", "actions": ["get"]}]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        current = Mock()
        current.name = "perm-fs"
        current.resource = RESOURCE_PREFIX + "file-systems"
        current.actions = ["get"]

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [current]
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_res
        )

        changed = _reconcile_permissions(mock_module, mock_blade, {})

        assert changed is False
        mock_blade.post_management_access_policies_roles_permissions.assert_not_called()
        mock_blade.delete_management_access_policies_roles_permissions.assert_not_called()
        mock_blade.patch_management_access_policies_roles_permissions.assert_not_called()

    def test_reconcile_short_and_fq_resource_are_equivalent(self):
        """Test _reconcile_permissions treats short and fully-qualified resource names as identical"""
        mock_module = Mock()
        mock_module.params = _base_params(
            # Short form on input
            permissions=[{"resource": "file-systems", "actions": ["get"]}]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        # Fully-qualified on the blade
        current = Mock()
        current.name = "perm-fs"
        current.resource = RESOURCE_PREFIX + "file-systems"
        current.actions = ["get"]

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [current]
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_res
        )

        changed = _reconcile_permissions(mock_module, mock_blade, {})
        assert changed is False

    def test_reconcile_check_mode_skips_writes(self):
        """Test _reconcile_permissions reports changed but skips writes in check mode"""
        mock_module = Mock()
        mock_module.params = _base_params(
            permissions=[{"resource": "file-systems", "actions": ["get"]}]
        )
        mock_module.check_mode = True
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = []
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_res
        )

        changed = _reconcile_permissions(mock_module, mock_blade, {})

        assert changed is True
        mock_blade.post_management_access_policies_roles_permissions.assert_not_called()

    def test_reconcile_empty_desired_removes_all(self):
        """Test _reconcile_permissions with permissions=[] removes every current permission"""
        mock_module = Mock()
        mock_module.params = _base_params(permissions=[])
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        current = Mock()
        current.name = "perm-fs"
        current.resource = RESOURCE_PREFIX + "file-systems"
        current.actions = ["get"]

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [current]
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_res
        )

        del_res = Mock()
        del_res.status_code = 200
        mock_blade.delete_management_access_policies_roles_permissions.return_value = (
            del_res
        )

        changed = _reconcile_permissions(mock_module, mock_blade, {})
        assert changed is True
        mock_blade.delete_management_access_policies_roles_permissions.assert_called_once()

    # ===== attachment helpers: _current_attached_policy_names / _subject_exists =====

    def test_current_attached_admin_returns_policy_names(self):
        """Test _current_attached_policy_names collects attached policy names for admin kind"""
        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach", admin="pureuser", policies=["p1"]
        )
        mock_module.fail_json = Mock(side_effect=SystemExit)

        m1 = Mock()
        m1.policy = Mock()
        m1.policy.name = "p1"
        m2 = Mock()
        m2.policy = Mock()
        m2.policy.name = "p2"

        mock_blade = Mock()
        res = Mock()
        res.status_code = 200
        res.items = [m1, m2]
        mock_blade.get_management_access_policies_admins.return_value = res

        out = _current_attached_policy_names(mock_module, mock_blade, "admin", {})
        assert out == {"p1", "p2"}
        mock_blade.get_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"]
        )

    def test_current_attached_ds_returns_policy_names(self):
        """Test _current_attached_policy_names uses the DS endpoint for ds_role kind"""
        mock_module = Mock()
        mock_module.params = _base_params(
            object="ds_attach", ds_role="tenant-a-admins", policies=["p1"]
        )
        mock_module.fail_json = Mock(side_effect=SystemExit)

        m1 = Mock()
        m1.policy = Mock()
        m1.policy.name = "p1"

        mock_blade = Mock()
        res = Mock()
        res.status_code = 200
        res.items = [m1]
        mock_blade.get_management_access_policies_directory_services_roles.return_value = (
            res
        )

        out = _current_attached_policy_names(mock_module, mock_blade, "ds_role", {})
        assert out == {"p1"}
        mock_blade.get_management_access_policies_directory_services_roles.assert_called_once_with(
            member_names=["tenant-a-admins"]
        )

    def test_current_attached_fails_on_error(self):
        """Test _current_attached_policy_names fails on non-200 status"""
        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach", admin="pureuser", policies=["p1"]
        )
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        res = Mock()
        res.status_code = 400
        res.items = []
        mock_blade.get_management_access_policies_admins.return_value = res

        try:
            _current_attached_policy_names(mock_module, mock_blade, "admin", {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()

    def test_subject_exists_true_for_admin(self):
        """Test _subject_exists returns True when the admin exists"""
        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach", admin="pureuser", policies=["p1"]
        )

        mock_blade = Mock()
        res = Mock()
        res.status_code = 200
        res.items = [Mock()]
        mock_blade.get_admins.return_value = res

        assert _subject_exists(mock_module, mock_blade, "admin", {}) is True
        mock_blade.get_admins.assert_called_once_with(names=["pureuser"])
        mock_blade.get_directory_services_roles.assert_not_called()

    def test_subject_exists_true_for_ds_role(self):
        """Test _subject_exists returns True when the DS role mapping exists"""
        mock_module = Mock()
        mock_module.params = _base_params(
            object="ds_attach", ds_role="tenant-a-admins", policies=["p1"]
        )

        mock_blade = Mock()
        res = Mock()
        res.status_code = 200
        res.items = [Mock()]
        mock_blade.get_directory_services_roles.return_value = res

        assert _subject_exists(mock_module, mock_blade, "ds_role", {}) is True
        mock_blade.get_directory_services_roles.assert_called_once_with(
            names=["tenant-a-admins"]
        )
        mock_blade.get_admins.assert_not_called()

    def test_subject_exists_false_when_missing(self):
        """Test _subject_exists returns False when the admin is not found"""
        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach", admin="ghost", policies=["p1"]
        )

        mock_blade = Mock()
        res = Mock()
        res.status_code = 200
        res.items = []
        mock_blade.get_admins.return_value = res

        assert _subject_exists(mock_module, mock_blade, "admin", {}) is False

    @patch(GEM, return_value=ADMIN_MISSING)
    def test_subject_exists_false_when_array_says_missing(self, mock_gem):
        """Test _subject_exists returns False on the array's 400 for an unknown admin"""
        mock_module = _module(object="admin_attach", admin="ghost", policies=["p1"])

        mock_blade = Mock()
        mock_blade.get_admins.return_value = _err()

        assert _subject_exists(mock_module, mock_blade, "admin", {}) is False
        mock_module.fail_json.assert_not_called()

    # ================ _handle_role dispatcher ================

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_role_fails_when_api_too_old(self, mock_loose_version):
        """Test _handle_role fails when the API is too old for custom roles"""
        # role gate: LooseVersion(MIN_ROLE_API_VERSION) > LooseVersion(api_version) → True
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)

        mock_module = Mock()
        mock_module.params = _base_params()
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        try:
            _handle_role(mock_module, mock_blade, "2.19", {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "does not support custom roles and permissions" in msg
        assert "2.26+" in msg

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_role_absent_noop_when_missing(self, mock_loose_version):
        """Test _handle_role state=absent is a no-op when the role doesn't exist"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(state="absent")
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = []
        mock_blade.get_management_access_policies_roles.return_value = get_res

        try:
            _handle_role(mock_module, mock_blade, "2.26", {})
        except SystemExit:
            pass

        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_role_reconciles_permissions_on_existing(self, mock_loose_version):
        """Test _handle_role reconciles permissions when the role already exists"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(permissions=None)
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        existing = Mock()

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [existing]
        mock_blade.get_management_access_policies_roles.return_value = get_res

        try:
            _handle_role(mock_module, mock_blade, "2.26", {})
        except SystemExit:
            pass

        # permissions=None → no reconcile activity, changed=False
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_role_refuses_builtin_permissions_rewrite(self, mock_loose_version):
        """Test _handle_role fails fast when permissions target a built-in role"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(name="viewer", permissions=[])
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        existing = Mock()
        existing.pure_defined = True

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [existing]
        mock_blade.get_management_access_policies_roles.return_value = get_res

        try:
            _handle_role(mock_module, mock_blade, "2.26", {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "Built-in role viewer cannot be modified"
            in mock_module.fail_json.call_args[1]["msg"]
        )
        # The guard must fire before any reconcile read or write.
        mock_blade.get_management_access_policies_roles_permissions.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_role_builtin_existence_check_is_noop(self, mock_loose_version):
        """Test _handle_role without permissions is a changed=False no-op on a built-in role"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(name="viewer", permissions=None)
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        existing = Mock()
        existing.pure_defined = True

        mock_blade = Mock()
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [existing]
        mock_blade.get_management_access_policies_roles.return_value = get_res

        try:
            _handle_role(mock_module, mock_blade, "2.26", {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_role_builtin_guard_ignores_custom_roles(self, mock_loose_version):
        """Test the built-in guard lets permissions reconcile proceed on a custom role"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(name="backup-operator", permissions=[])
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        existing = Mock()
        existing.pure_defined = False

        perm = Mock()
        perm.name = "backup-operator.1"
        perm.resource = RESOURCE_PREFIX + "file-systems"
        perm.actions = ["get"]

        mock_blade = Mock()
        get_role_res = Mock()
        get_role_res.status_code = 200
        get_role_res.items = [existing]
        mock_blade.get_management_access_policies_roles.return_value = get_role_res

        get_perm_res = Mock()
        get_perm_res.status_code = 200
        get_perm_res.items = [perm]
        mock_blade.get_management_access_policies_roles_permissions.return_value = (
            get_perm_res
        )

        del_res = Mock()
        del_res.status_code = 200
        mock_blade.delete_management_access_policies_roles_permissions.return_value = (
            del_res
        )

        try:
            _handle_role(mock_module, mock_blade, "2.26", {})
        except SystemExit:
            pass

        mock_module.fail_json.assert_not_called()
        mock_blade.delete_management_access_policies_roles_permissions.assert_called_once()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    # ================ _handle_attach ================

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_fails_when_api_too_old(self, mock_loose_version):
        """Test _handle_attach fails when the API is older than the attach version"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach", admin="pureuser", policies=["p1"]
        )
        mock_module.check_mode = False
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        try:
            _handle_attach(mock_module, mock_blade, "2.18", {}, "admin")
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "does not support management access policy attachment" in msg
        assert "2.19+" in msg

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_present_fails_when_subject_missing(self, mock_loose_version):
        """Test _handle_attach state=present fails when the admin does not exist"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="ghost",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = []
        mock_blade.get_admins.return_value = admins_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert "admin ghost does not exist" in mock_module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_absent_noop_when_subject_missing(self, mock_loose_version):
        """Test _handle_attach state=absent is an idempotent no-op on a missing admin"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="absent",
            admin="ghost",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = []
        mock_blade.get_admins.return_value = admins_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_module.fail_json.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False
        # Nothing can be attached to a missing subject — no policy calls.
        mock_blade.get_management_access_policies_admins.assert_not_called()
        mock_blade.delete_management_access_policies_admins.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_present_case_variant_is_noop(self, mock_loose_version):
        """Test _handle_attach state=present matches attached policies case-insensitively"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["TENANT-A-OPS"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "Tenant-A-Ops"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_blade.delete_management_access_policies_admins.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_absent_case_variant_detaches_canonical(
        self, mock_loose_version
    ):
        """Test _handle_attach state=absent detaches a case variant using the array's spelling"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="absent",
            admin="pureuser",
            policies=["TENANT-A-OPS"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "Tenant-A-Ops"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        ok = Mock()
        ok.status_code = 200
        mock_blade.delete_management_access_policies_admins.return_value = ok

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.delete_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"], policy_names=["Tenant-A-Ops"]
        )
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_dedupes_case_variant_requests(self, mock_loose_version):
        """Test _handle_attach collapses case-variant duplicates in the policies list"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["p1", "P1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_admins.return_value = current_res

        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_admins.return_value = ok

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        # One POST with a single spelling (first occurrence wins).
        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"], policy_names=["p1"]
        )
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_present_fails_when_ds_role_missing(self, mock_loose_version):
        """Test _handle_attach state=present fails when the DS role mapping does not exist"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="ds_attach",
            state="present",
            ds_role="ghost-mapping",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        ds_res = Mock()
        ds_res.status_code = 200
        ds_res.items = []
        mock_blade.get_directory_services_roles.return_value = ds_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "ds_role")
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "ds_role ghost-mapping does not exist"
            in mock_module.fail_json.call_args[1]["msg"]
        )

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_absent_noop_when_ds_role_missing(self, mock_loose_version):
        """Test _handle_attach state=absent is an idempotent no-op on a missing DS role"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="ds_attach",
            state="absent",
            ds_role="ghost-mapping",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()
        ds_res = Mock()
        ds_res.status_code = 200
        ds_res.items = []
        mock_blade.get_directory_services_roles.return_value = ds_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "ds_role")
        except SystemExit:
            pass

        mock_module.fail_json.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False
        mock_blade.get_management_access_policies_directory_services_roles.assert_not_called()
        mock_blade.delete_management_access_policies_directory_services_roles.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_check_mode_case_variant_is_noop(self, mock_loose_version):
        """Test check_mode reports changed=False when the request is already satisfied case-insensitively"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["TENANT-A-OPS"],
        )
        mock_module.check_mode = True
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "Tenant-A-Ops"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        # The empty-diff exit must win over the check_mode changed=True exit.
        assert mock_module.exit_json.call_args[1]["changed"] is False
        mock_blade.post_management_access_policies_admins.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_mixed_list_posts_only_new_with_user_spelling(
        self, mock_loose_version
    ):
        """Test a case-variant match is excluded from the POST while a new policy keeps the user's spelling"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["TENANT-A-OPS", "New-Pol"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "Tenant-A-Ops"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_admins.return_value = ok

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        # Only the genuinely new policy, in the user's spelling — neither the
        # matched variant nor any lowercased key may leak into the POST.
        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"], policy_names=["New-Pol"]
        )
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_ds_absent_detaches_canonical(self, mock_loose_version):
        """Test ds_attach state=absent detaches via the DS endpoint using the array's spelling"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="ds_attach",
            state="absent",
            ds_role="tenant-a-admins",
            policies=["TENANT-A-OPS"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        ds_res = Mock()
        ds_res.status_code = 200
        ds_res.items = [Mock()]
        mock_blade.get_directory_services_roles.return_value = ds_res

        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "Tenant-A-Ops"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_directory_services_roles.return_value = (
            current_res
        )

        ok = Mock()
        ok.status_code = 200
        mock_blade.delete_management_access_policies_directory_services_roles.return_value = (
            ok
        )

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "ds_role")
        except SystemExit:
            pass

        mock_blade.delete_management_access_policies_directory_services_roles.assert_called_once_with(
            member_names=["tenant-a-admins"], policy_names=["Tenant-A-Ops"]
        )
        mock_blade.post_management_access_policies_directory_services_roles.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_post_failure_calls_fail_json(self, mock_loose_version):
        """Test a non-200 attach POST surfaces as 'Failed to attach policies'"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_admins.return_value = current_res

        bad = Mock()
        bad.status_code = 400
        bad.errors = []
        mock_blade.post_management_access_policies_admins.return_value = bad

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Failed to attach policies" in msg
        assert "['p1']" in msg
        assert "admin pureuser" in msg

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_delete_failure_calls_fail_json(self, mock_loose_version):
        """Test a non-200 detach DELETE surfaces as 'Failed to detach policies'"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="absent",
            admin="pureuser",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "p1"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        bad = Mock()
        bad.status_code = 400
        bad.errors = []
        mock_blade.delete_management_access_policies_admins.return_value = bad

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Failed to detach policies" in msg
        assert "['p1']" in msg
        assert "admin pureuser" in msg

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_attaches_new_policy(self, mock_loose_version):
        """Test _handle_attach POSTs the diff of desired-vs-current when state=present"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["p1", "p2"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        # p1 already attached; p2 not attached → we should only add p2
        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "p1"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_admins.return_value = ok

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"], policy_names=["p2"]
        )
        mock_blade.delete_management_access_policies_admins.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_present_noop_when_all_attached(self, mock_loose_version):
        """Test _handle_attach state=present is a no-op when everything requested is already attached"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        existing = Mock()
        existing.policy = Mock()
        existing.policy.name = "p1"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [existing]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_blade.delete_management_access_policies_admins.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_absent_detaches_intersection(self, mock_loose_version):
        """Test _handle_attach state=absent DELETEs only the intersection of requested and current"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="absent",
            admin="pureuser",
            policies=["p1", "p3"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        # Current: p1 and p2. Requested detach: p1 and p3.
        # Only p1 should be detached.
        e1 = Mock()
        e1.policy = Mock()
        e1.policy.name = "p1"
        e2 = Mock()
        e2.policy = Mock()
        e2.policy.name = "p2"
        current_res = Mock()
        current_res.status_code = 200
        current_res.items = [e1, e2]
        mock_blade.get_management_access_policies_admins.return_value = current_res

        ok = Mock()
        ok.status_code = 200
        mock_blade.delete_management_access_policies_admins.return_value = ok

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.delete_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"], policy_names=["p1"]
        )
        mock_blade.post_management_access_policies_admins.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_absent_noop_when_not_attached(self, mock_loose_version):
        """Test _handle_attach state=absent is a no-op when nothing requested is currently attached"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="absent",
            admin="pureuser",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_admins.return_value = current_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_blade.delete_management_access_policies_admins.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_ds_role_uses_ds_endpoint(self, mock_loose_version):
        """Test _handle_attach on ds_role kind hits the DS-role endpoints"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="ds_attach",
            state="present",
            ds_role="tenant-a-admins",
            policies=["p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        ds_res = Mock()
        ds_res.status_code = 200
        ds_res.items = [Mock()]
        mock_blade.get_directory_services_roles.return_value = ds_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_directory_services_roles.return_value = (
            current_res
        )

        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_directory_services_roles.return_value = (
            ok
        )

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "ds_role")
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_directory_services_roles.assert_called_once_with(
            member_names=["tenant-a-admins"], policy_names=["p1"]
        )
        mock_blade.post_management_access_policies_admins.assert_not_called()

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_check_mode_skips_writes(self, mock_loose_version):
        """Test _handle_attach reports changed but skips writes in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["p1"],
        )
        mock_module.check_mode = True
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_admins.return_value = current_res

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_admins.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    def test_handle_attach_deduplicates_policies(self, mock_loose_version):
        """Test _handle_attach silently deduplicates a repeated policy name"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            admin="pureuser",
            policies=["p1", "p1"],
        )
        mock_module.check_mode = False
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)

        mock_blade = Mock()

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_admins.return_value = current_res

        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_admins.return_value = ok

        try:
            _handle_attach(mock_module, mock_blade, "2.26", {}, "admin")
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"], policy_names=["p1"]
        )

    # ================ end-to-end main() ================

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    @patch("plugins.modules.purefb_mgmt_role.ManagementAccessPolicyRolePost")
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_creates_role(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_post_cls,
        mock_loose_version,
    ):
        """Test main creates a new custom role"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = _base_params()
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.26"]
        mock_get_system.return_value = mock_blade

        # Role doesn't exist
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = []
        mock_blade.get_management_access_policies_roles.return_value = get_res

        # Create succeeds
        post_res = Mock()
        post_res.status_code = 200
        mock_blade.post_management_access_policies_roles.return_value = post_res

        try:
            main()
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_roles.assert_called_once()
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_absent_role_when_missing_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main is a no-op when state=absent and the role doesn't exist"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = _base_params(state="absent")
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.26"]
        mock_get_system.return_value = mock_blade

        get_res = Mock()
        get_res.status_code = 200
        get_res.items = []
        mock_blade.get_management_access_policies_roles.return_value = get_res

        try:
            main()
        except SystemExit:
            pass

        mock_blade.delete_management_access_policies_roles.assert_not_called()
        assert mock_module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_deletes_existing_role(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main deletes an existing custom role when nothing references it"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = _base_params(state="absent")
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.26"]
        mock_get_system.return_value = mock_blade

        existing = Mock()
        existing.pure_defined = False
        get_res = Mock()
        get_res.status_code = 200
        get_res.items = [existing]
        mock_blade.get_management_access_policies_roles.return_value = get_res

        rules_res = Mock()
        rules_res.status_code = 200
        rules_res.items = []
        mock_blade.get_management_access_policies_rules.return_value = rules_res

        delete_res = Mock()
        delete_res.status_code = 200
        mock_blade.delete_management_access_policies_roles.return_value = delete_res

        try:
            main()
        except SystemExit:
            pass

        mock_blade.delete_management_access_policies_roles.assert_called_once_with(
            names=["backup-operator"]
        )
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_admin_attach_uses_admin_endpoint(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main dispatches object=admin_attach to the admin endpoints"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = _base_params(
            object="admin_attach",
            state="present",
            name=None,
            admin="pureuser",
            policies=["tenant-a-ops"],
        )
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.26"]
        mock_get_system.return_value = mock_blade

        admins_res = Mock()
        admins_res.status_code = 200
        admins_res.items = [Mock()]
        mock_blade.get_admins.return_value = admins_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_admins.return_value = current_res

        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_admins.return_value = ok

        try:
            main()
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["pureuser"], policy_names=["tenant-a-ops"]
        )
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.LooseVersion")
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_ds_attach_uses_ds_endpoint(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main dispatches object=ds_attach to the directory-service endpoints"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)

        mock_module = Mock()
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.params = _base_params(
            object="ds_attach",
            state="present",
            name=None,
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops"],
        )
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        mock_blade = Mock()
        mock_blade.get_versions.return_value.items = ["2.26"]
        mock_get_system.return_value = mock_blade

        ds_res = Mock()
        ds_res.status_code = 200
        ds_res.items = [Mock()]
        mock_blade.get_directory_services_roles.return_value = ds_res

        current_res = Mock()
        current_res.status_code = 200
        current_res.items = []
        mock_blade.get_management_access_policies_directory_services_roles.return_value = (
            current_res
        )

        ok = Mock()
        ok.status_code = 200
        mock_blade.post_management_access_policies_directory_services_roles.return_value = (
            ok
        )

        try:
            main()
        except SystemExit:
            pass

        mock_blade.post_management_access_policies_directory_services_roles.assert_called_once_with(
            member_names=["tenant-a-admins"], policy_names=["tenant-a-ops"]
        )
        assert mock_module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", False)
    def test_main_fails_when_sdk_missing(self, mock_ansible_module, mock_get_system):
        """Test main fails clearly when py-pure-client is not installed"""
        mock_module = Mock()
        mock_module.fail_json = Mock(side_effect=SystemExit)
        mock_module.exit_json = Mock(side_effect=SystemExit)
        mock_module.params = _base_params()
        mock_module.check_mode = False
        mock_ansible_module.return_value = mock_module

        try:
            main()
        except SystemExit:
            pass

        mock_module.fail_json.assert_called_once()
        assert (
            "py-pure-client sdk is required"
            in mock_module.fail_json.call_args[1]["msg"]
        )


class TestPurefbMgmtRoleRefusedReads:
    """A read the array does not answer is reported, never read as absent."""

    # ---------------- _read_named ----------------

    def test_read_named_returns_items_on_200(self):
        """Test _read_named returns the items of a 200 answer"""
        mock_module = _module()
        item = Mock()
        assert _read_named(mock_module, _ok([item]), "role x") == [item]
        mock_module.fail_json.assert_not_called()

    @patch(GEM, return_value=ROLE_MISSING)
    def test_read_named_empty_when_array_says_missing(self, mock_gem):
        """Test _read_named reads only the array's does-not-exist as absent"""
        mock_module = _module()
        assert _read_named(mock_module, _err(), "role x") == []
        mock_module.fail_json.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    def test_read_named_fails_on_refused_read(self, mock_gem):
        """Test _read_named fails with the array's message on a refused read"""
        mock_module = _module()
        _run(_read_named, mock_module, _err(), "role x")
        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read role x. Error: Operation not permitted."
        )

    @patch(GEM, return_value="Unknown error")
    def test_read_named_fails_on_server_error(self, mock_gem):
        """Test _read_named fails on an answer that carries no usable message"""
        mock_module = _module()
        _run(_read_named, mock_module, _err(500), "admin x")
        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read admin x. Error: Unknown error"
        )

    # ---------------- _get_role ----------------

    @patch(GEM, return_value=ROLE_MISSING)
    def test_get_role_realm_style_name_reads_as_missing(self, mock_gem):
        """Test a realm-style role name gets the same does-not-exist answer"""
        mock_module = _module(name="tenant1::backup-operator")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        assert _get_role(mock_module, mock_blade, {}) is None
        mock_blade.get_management_access_policies_roles.assert_called_once_with(
            names=["tenant1::backup-operator"]
        )
        mock_module.fail_json.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    def test_get_role_fails_on_refused_read(self, mock_gem):
        """Test _get_role fails when the array refuses the read"""
        mock_module = _module()
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_get_role, mock_module, mock_blade, {})

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read role backup-operator. Error: Operation not permitted."
        )

    @patch(GEM, return_value=REFUSED_VERB)
    def test_get_role_fails_on_refusal_naming_the_verb(self, mock_gem):
        """Test the longer refusal text of a custom role is not read as absent"""
        mock_module = _module()
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_get_role, mock_module, mock_blade, {})

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Failed to read role backup-operator. Error: ")
        assert msg.endswith(REFUSED_VERB)

    @patch(GEM, return_value=NOT_IN_FLEET)
    def test_get_role_fails_on_unknown_context(self, mock_gem):
        """Test a context that is not a fleet member is reported, not absent"""
        mock_module = _module(context="other-array")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_get_role, mock_module, mock_blade, {"context_names": ["other-array"]})

        mock_blade.get_management_access_policies_roles.assert_called_once_with(
            names=["backup-operator"], context_names=["other-array"]
        )
        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read role backup-operator. Error: Cannot find array in fleet"
        )

    # ---------------- _subject_exists ----------------

    @patch(GEM, return_value=DS_ROLE_MISSING)
    def test_subject_exists_false_when_mapping_missing(self, mock_gem):
        """Test a role mapping the array does not know reads as missing"""
        mock_module = _module(
            object="ds_attach", ds_role="tenant-a-admins", policies=["p1"]
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _err()

        assert _subject_exists(mock_module, mock_blade, "ds_role", {}) is False
        mock_module.fail_json.assert_not_called()

    @patch(GEM, return_value=ADMIN_MISSING)
    def test_subject_exists_false_for_realm_style_admin(self, mock_gem):
        """Test a realm-style admin name gets the same does-not-exist answer"""
        mock_module = _module(
            object="admin_attach", admin="tenant1::svc-automation", policies=["p1"]
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _err()

        assert _subject_exists(mock_module, mock_blade, "admin", {}) is False
        mock_blade.get_admins.assert_called_once_with(names=["tenant1::svc-automation"])
        mock_module.fail_json.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    def test_subject_exists_fails_on_refused_mapping_read(self, mock_gem):
        """Test a refused read of the role mapping fails the task"""
        mock_module = _module(
            object="ds_attach", ds_role="tenant-a-admins", policies=["p1"]
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _err()

        _run(_subject_exists, mock_module, mock_blade, "ds_role", {})

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read ds_role tenant-a-admins. Error: Operation not permitted."
        )

    @patch(GEM, return_value=NOT_IN_FLEET)
    def test_subject_exists_fails_on_refused_admin_read(self, mock_gem):
        """Test a failed read of the admin fails the task"""
        mock_module = _module(
            object="admin_attach", admin="svc-automation", policies=["p1"]
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _err()

        _run(_subject_exists, mock_module, mock_blade, "admin", {})

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read admin svc-automation. Error: Cannot find array in fleet"
        )

    # ---------------- _handle_role ----------------

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    def test_handle_role_present_refused_read_sends_no_create(
        self, mock_loose_version, mock_gem
    ):
        """Test an existing role the caller may not read is not created again"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module()
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read role backup-operator. Error: Operation not permitted."
        )
        mock_blade.post_management_access_policies_roles.assert_not_called()
        mock_module.exit_json.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    def test_handle_role_present_refused_read_check_mode(
        self, mock_loose_version, mock_gem
    ):
        """Test check mode reports the refused read instead of a change"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(check_mode=True)
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_called_once()
        assert "Failed to read role" in mock_module.fail_json.call_args[1]["msg"]
        mock_module.exit_json.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    def test_handle_role_absent_refused_read_is_not_ok(
        self, mock_loose_version, mock_gem
    ):
        """Test state=absent does not report ok when the role cannot be read"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read role backup-operator. Error: Operation not permitted."
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.delete_management_access_policies_roles.assert_not_called()

    @patch(GEM, return_value=ROLE_MISSING)
    @patch(LOOSE)
    def test_handle_role_absent_realm_style_name_is_noop(
        self, mock_loose_version, mock_gem
    ):
        """Test state=absent on a realm-style name the array does not know is ok"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(state="absent", name="tenant1::backup-operator")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @patch(GEM, return_value=ROLE_MISSING)
    @patch(LOOSE)
    def test_handle_role_absent_missing_role_is_noop(
        self, mock_loose_version, mock_gem
    ):
        """Test state=absent on an array-level role that does not exist is ok"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)
        mock_blade.get_management_access_policies_rules.assert_not_called()

    @patch(GEM, return_value=ROLE_MISSING)
    @patch(LOOSE)
    def test_handle_role_present_missing_role_check_mode_creates(
        self, mock_loose_version, mock_gem
    ):
        """Test a role the array does not know is still created (check mode)"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(check_mode=True)
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)
        mock_blade.post_management_access_policies_roles.assert_not_called()

    # ---------------- _handle_attach ----------------

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    def test_handle_attach_present_refused_mapping_read(
        self, mock_loose_version, mock_gem
    ):
        """Test ds_attach reports the refused read, not a missing mapping"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=True,
            object="ds_attach",
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "ds_role")

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read ds_role tenant-a-admins. Error: Operation not permitted."
        )
        mock_module.exit_json.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    def test_handle_attach_absent_refused_mapping_read_is_not_ok(
        self, mock_loose_version, mock_gem
    ):
        """Test a detach does not report ok when the mapping cannot be read"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="ds_attach",
            state="absent",
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "ds_role")

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read ds_role tenant-a-admins. Error: Operation not permitted."
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.delete_management_access_policies_directory_services_roles.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    def test_handle_attach_absent_refused_admin_read_is_not_ok(
        self, mock_loose_version, mock_gem
    ):
        """Test an admin detach does not report ok when the admin cannot be read"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            state="absent",
            admin="svc-automation",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read admin svc-automation. Error: Operation not permitted."
        )
        mock_module.exit_json.assert_not_called()

    @patch(GEM, return_value=ADMIN_MISSING)
    @patch(LOOSE)
    def test_handle_attach_realm_style_admin_does_not_exist(
        self, mock_loose_version, mock_gem
    ):
        """Test attaching to a realm-style admin name fails as a missing admin"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="tenant1::svc-automation",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once_with(
            msg="admin tenant1::svc-automation does not exist"
        )
        mock_blade.post_management_access_policies_admins.assert_not_called()

    @patch(GEM, return_value=DS_ROLE_MISSING)
    @patch(LOOSE)
    def test_handle_attach_absent_missing_mapping_is_noop(
        self, mock_loose_version, mock_gem
    ):
        """Test detaching from a mapping the array does not know stays a no-op"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="ds_attach",
            state="absent",
            ds_role="tenant1::tenant-a-admins",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "ds_role")

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @patch(LOOSE)
    def test_handle_attach_realm_scoped_policy_uses_bare_name(self, mock_loose_version):
        """Test a realm-scoped policy is attached to an admin under its bare name"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach", admin="svc-automation", policies=["tenant-a-ops"]
        )
        attached = Mock()
        attached.policy = Mock()
        attached.policy.name = "readonly"
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([attached])
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["svc-automation"], policy_names=["tenant-a-ops"]
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    # ---------------- main ----------------

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_role_absent_refused_read_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version, mock_gem
    ):
        """Test main does not report ok for state=absent on a refused read"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(state="absent")
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _err()
        mock_get_system.return_value = mock_blade

        _run(main)

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read role backup-operator. Error: Operation not permitted."
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.delete_management_access_policies_roles.assert_not_called()

    @patch(GEM, return_value=REFUSED)
    @patch(LOOSE)
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_ds_attach_refused_read_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version, mock_gem
    ):
        """Test main reports a refused mapping read for object=ds_attach"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="ds_attach", ds_role="tenant-a-admins", policies=["tenant-a-ops"]
        )
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _err()
        mock_get_system.return_value = mock_blade

        _run(main)

        mock_module.fail_json.assert_called_once_with(
            msg="Failed to read ds_role tenant-a-admins. Error: Operation not permitted."
        )
        mock_blade.post_management_access_policies_directory_services_roles.assert_not_called()


class TestPurefbMgmtRoleDeleteGuardCase:
    """The delete guard holds whatever letter case the task uses."""

    # ---------------- _role_referenced_by_rule ----------------

    def test_referenced_by_id_under_case_variant(self):
        """Test a rule matches the stored role when the task uses another case"""
        mock_module = _module(name="BACKUP-Operator", state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok(
            [_rule(role_name="other", role_id="role-id-9"), _rule()]
        )

        assert (
            _role_referenced_by_rule(mock_module, mock_blade, _role_obj(), {}) is True
        )

    def test_referenced_by_lowercased_name_without_ids(self):
        """Test names are compared lower-cased when a reference has no id"""
        mock_module = _module(name="backup-operator", state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok(
            [_rule(role_name="backup-operator", role_id=None)]
        )
        stored = _role_obj(name="Backup-Operator", role_id=None)

        assert _role_referenced_by_rule(mock_module, mock_blade, stored, {}) is True

    def test_referenced_by_id_when_reference_has_no_name(self):
        """Test the id alone identifies the role"""
        mock_module = _module(state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok(
            [_rule(role_name=None, role_id="role-id-1")]
        )

        assert (
            _role_referenced_by_rule(mock_module, mock_blade, _role_obj(), {}) is True
        )

    def test_rule_without_role_is_skipped(self):
        """Test a rule that carries no role reference does not match or crash"""
        mock_module = _module(state="absent")
        orphan = Mock()
        orphan.role = None
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok(
            [orphan, _rule(role_name="viewer", role_id="role-id-2")]
        )

        assert (
            _role_referenced_by_rule(mock_module, mock_blade, _role_obj(), {}) is False
        )

    def test_rules_listing_uses_the_context(self):
        """Test the rule listing is read in the context of the task"""
        mock_module = _module(state="absent", context="other-array")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok([])

        assert (
            _role_referenced_by_rule(
                mock_module,
                mock_blade,
                _role_obj(),
                {"context_names": ["other-array"]},
            )
            is False
        )
        mock_blade.get_management_access_policies_rules.assert_called_once_with(
            context_names=["other-array"]
        )

    # ---------------- _delete_role ----------------

    def test_delete_refused_under_case_variant(self):
        """Test no DELETE is sent for a granted role named in another case"""
        mock_module = _module(name="BACKUP-OPERATOR", state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok([_rule()])

        _run(_delete_role, mock_module, mock_blade, {}, _role_obj())

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert "Role BACKUP-OPERATOR is referenced by one or more policy rules" in msg
        mock_blade.delete_management_access_policies_roles.assert_not_called()
        mock_module.exit_json.assert_not_called()

    def test_delete_refused_under_case_variant_check_mode(self):
        """Test check mode predicts the refusal instead of a change"""
        mock_module = _module(check_mode=True, name="BACKUP-OPERATOR", state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok([_rule()])

        _run(_delete_role, mock_module, mock_blade, {}, _role_obj())

        mock_module.fail_json.assert_called_once()
        assert "is referenced by" in mock_module.fail_json.call_args[1]["msg"]
        mock_module.exit_json.assert_not_called()
        mock_blade.delete_management_access_policies_roles.assert_not_called()

    @patch(GEM, return_value=REFUSED_VERB)
    def test_delete_not_sent_when_rules_cannot_be_listed(self, mock_gem):
        """Test no DELETE is sent when the guard cannot be evaluated"""
        mock_module = _module(state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _err()

        _run(_delete_role, mock_module, mock_blade, {}, _role_obj())

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Failed to list management access policy rules")
        assert msg.endswith(REFUSED_VERB)
        mock_blade.delete_management_access_policies_roles.assert_not_called()
        mock_module.exit_json.assert_not_called()

    def test_delete_unreferenced_role_under_case_variant(self):
        """Test a role no rule grants is deleted under the stored spelling"""
        mock_module = _module(name="BACKUP-OPERATOR", state="absent")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_rules.return_value = _ok(
            [_rule(role_name="viewer", role_id="role-id-2")]
        )
        mock_blade.delete_management_access_policies_roles.return_value = _ok([])

        _run(_delete_role, mock_module, mock_blade, {}, _role_obj())

        mock_module.fail_json.assert_not_called()
        mock_blade.delete_management_access_policies_roles.assert_called_once_with(
            names=["backup-operator"]
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    # ---------------- main ----------------

    @patch(LOOSE)
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_delete_refused_under_case_variant(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main refuses to delete a granted role named in another case"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(name="Backup-Operator", state="absent")
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _ok(
            [_role_obj()]
        )
        mock_blade.get_management_access_policies_rules.return_value = _ok(
            [_rule(role_name="admin", role_id="role-id-0"), _rule()]
        )
        mock_get_system.return_value = mock_blade

        _run(main)

        mock_blade.get_management_access_policies_roles.assert_called_once_with(
            names=["Backup-Operator"]
        )
        mock_module.fail_json.assert_called_once()
        assert "is referenced by" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.delete_management_access_policies_roles.assert_not_called()


def _attached(policy_name):
    """A policy membership as GET management-access-policies/admins returns it."""
    member = Mock()
    member.policy = Mock()
    member.policy.name = policy_name
    return member


def _ds_roles_get(names=None):
    """Like the SDK's get_directory_services_roles: it takes no context_names."""
    return _ok([Mock()])


class TestPurefbMgmtRoleOneName:
    """A task manages one role, one admin or one role mapping."""

    # ---------------- _validate_role_name ----------------

    def test_validate_role_name_rejects_list_of_names(self):
        """Test a comma, which the array reads as a separator of names, is refused"""
        mock_module = _module()

        _run(_validate_role_name, mock_module, "backup-operator,viewer")

        mock_module.fail_json.assert_called_once_with(
            msg=(
                "Role name backup-operator,viewer must be the name of one role: "
                "the array reads a comma as a separator of names and * as a "
                "pattern."
            )
        )

    def test_validate_role_name_rejects_pattern(self):
        """Test a *, which the array reads as a pattern, is refused"""
        mock_module = _module()

        _run(_validate_role_name, mock_module, "backup-*")

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Role name backup-* must be the name of one role")

    def test_validate_role_name_accepts_every_legal_character(self):
        """Test letters, digits, hyphen and underscore pass"""
        mock_module = _module()

        _validate_role_name(mock_module, "Backup_operator-2")

        mock_module.fail_json.assert_not_called()

    # ---------------- _handle_role ----------------

    @patch(LOOSE)
    def test_handle_role_absent_list_is_not_deleted_on_its_first_role(
        self, mock_loose_version
    ):
        """Test a list whose second role a rule grants sends no DELETE"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(state="absent", name="free-role,backup-operator")
        mock_blade = Mock()
        # The array answers a list of names with every role on it.
        mock_blade.get_management_access_policies_roles.return_value = _ok(
            [_role_obj(name="free-role", role_id="role-id-7"), _role_obj()]
        )
        mock_blade.get_management_access_policies_rules.return_value = _ok([_rule()])
        mock_blade.delete_management_access_policies_roles.return_value = _ok([])

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)
        assert mock_blade.method_calls == []

    @patch(LOOSE)
    def test_handle_role_absent_pattern_check_mode_predicts_no_change(
        self, mock_loose_version
    ):
        """Test check mode reads no pattern and predicts no delete"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(check_mode=True, state="absent", name="backup-*")
        mock_blade = Mock()
        # The array answers a pattern with every role that matches it.
        mock_blade.get_management_access_policies_roles.return_value = _ok(
            [_role_obj(name="backup-free", role_id="role-id-7"), _role_obj()]
        )
        mock_blade.get_management_access_policies_rules.return_value = _ok([_rule()])

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)
        assert mock_blade.method_calls == []

    @patch(LOOSE)
    def test_handle_role_absent_list_with_builtin_role_is_not_read(
        self, mock_loose_version
    ):
        """Test a built-in role behind a custom one on a list is not addressed"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(state="absent", name="free-role,viewer")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _ok(
            [
                _role_obj(name="free-role", role_id="role-id-7"),
                _role_obj(name="viewer", role_id="role-id-8", pure_defined=True),
            ]
        )
        mock_blade.get_management_access_policies_rules.return_value = _ok([])
        mock_blade.delete_management_access_policies_roles.return_value = _ok([])

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)
        assert mock_blade.method_calls == []

    @patch(LOOSE)
    def test_handle_role_present_pattern_is_not_an_existing_role(
        self, mock_loose_version
    ):
        """Test a pattern that matches a role does not report that role as present"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(name="backup-*")
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _ok(
            [_role_obj()]
        )

        _run(_handle_role, mock_module, mock_blade, "2.30", {})

        mock_module.fail_json.assert_called_once()
        mock_module.exit_json.assert_not_called()
        mock_blade.get_management_access_policies_roles.assert_not_called()

    # ---------------- _handle_attach ----------------

    @patch(LOOSE)
    def test_handle_attach_admin_list_is_not_read_as_one_admin(
        self, mock_loose_version
    ):
        """Test a policy one admin of a list holds does not count for the other"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach", admin="svc-a,svc-b", policies=["tenant-a-ops"]
        )
        mock_blade = Mock()
        # The array answers a list of members with the policies of all of them.
        mock_blade.get_admins.return_value = _ok([Mock(), Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops")]
        )

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once_with(
            msg=(
                "admin svc-a,svc-b must be the name of one admin: the array "
                "reads a comma as a separator of names."
            )
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.get_admins.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()

    @patch(LOOSE)
    def test_handle_attach_admin_list_detach_sends_nothing(self, mock_loose_version):
        """Test a detach from a list of admins is refused before any request"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            state="absent",
            admin="svc-a,svc-b",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock(), Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops")]
        )
        mock_blade.delete_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once()
        assert (
            "must be the name of one admin" in mock_module.fail_json.call_args[1]["msg"]
        )
        mock_blade.delete_management_access_policies_admins.assert_not_called()
        mock_module.exit_json.assert_not_called()

    @patch(LOOSE)
    def test_handle_attach_mapping_list_is_not_read_as_one_mapping(
        self, mock_loose_version
    ):
        """Test a list of role mappings is refused, check mode included"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=True,
            object="ds_attach",
            ds_role="tenant-a-admins,tenant-b-admins",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _ok([Mock(), Mock()])
        mock_blade.get_management_access_policies_directory_services_roles.return_value = _ok(
            [_attached("tenant-a-ops")]
        )

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "ds_role")

        mock_module.fail_json.assert_called_once_with(
            msg=(
                "ds_role tenant-a-admins,tenant-b-admins must be the name of one "
                "role mapping: the array reads a comma as a separator of names."
            )
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.get_directory_services_roles.assert_not_called()

    # ---------------- admin with a pattern ----------------

    @patch(GEM)
    @patch(LOOSE)
    def test_handle_attach_admin_pattern_is_not_read_as_one_admin(
        self, mock_loose_version, mock_gem
    ):
        """Test an admin name with a * is refused before the array is asked"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_gem.return_value = PATTERN_MEMBER
        mock_module = _module(
            object="admin_attach", admin="svc-*", policies=["tenant-a-ops"]
        )
        mock_blade = Mock()
        # The array answers a pattern with every admin that matches it and
        # refuses to list the policies of a pattern.
        mock_blade.get_admins.return_value = _ok([Mock(), Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once_with(
            msg=(
                "admin svc-* must be the name of one admin: the array reads * "
                "as a pattern."
            )
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.get_admins.assert_not_called()
        mock_blade.get_management_access_policies_admins.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()

    @patch(GEM)
    @patch(LOOSE)
    def test_handle_attach_admin_pattern_detach_check_mode(
        self, mock_loose_version, mock_gem
    ):
        """Test the refusal comes in check mode and for a detach as well"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_gem.return_value = PATTERN_MEMBER
        mock_module = _module(
            check_mode=True,
            object="admin_attach",
            state="absent",
            admin="svc-*",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock(), Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert msg.startswith("admin svc-* must be the name of one admin")
        mock_module.exit_json.assert_not_called()
        mock_blade.get_admins.assert_not_called()
        mock_blade.delete_management_access_policies_admins.assert_not_called()

    @patch(GEM)
    @patch(LOOSE)
    def test_handle_attach_admin_pattern_that_matches_nothing(
        self, mock_loose_version, mock_gem
    ):
        """Test a pattern no admin matches gets the same refusal"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_gem.return_value = PATTERN_ADMIN
        mock_module = _module(
            object="admin_attach",
            state="absent",
            admin="unused-*",
            policies=["tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once_with(
            msg=(
                "admin unused-* must be the name of one admin: the array reads "
                "* as a pattern."
            )
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.get_admins.assert_not_called()

    @patch(LOOSE)
    def test_handle_attach_admin_list_message_is_unchanged(self, mock_loose_version):
        """Test a name with a comma and a * keeps the message for a list"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach", admin="svc-a,svc-*", policies=["tenant-a-ops"]
        )
        mock_blade = Mock()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once_with(
            msg=(
                "admin svc-a,svc-* must be the name of one admin: the array "
                "reads a comma as a separator of names."
            )
        )
        mock_blade.get_admins.assert_not_called()

    @patch(GEM)
    @patch(LOOSE)
    def test_handle_attach_mapping_with_star_is_a_missing_mapping(
        self, mock_loose_version, mock_gem
    ):
        """Test a role mapping name with a * is looked up as it is written"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        # The array reads no pattern in the name of a role mapping.
        mock_gem.return_value = DS_ROLE_MISSING
        mock_module = _module(
            object="ds_attach", ds_role="tenant-*", policies=["tenant-a-ops"]
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "ds_role")

        mock_blade.get_directory_services_roles.assert_called_once_with(
            names=["tenant-*"]
        )
        mock_module.fail_json.assert_called_once_with(
            msg="ds_role tenant-* does not exist"
        )
        mock_blade.post_management_access_policies_directory_services_roles.assert_not_called()

    # ---------------- an entry of policies as the array reads it ----------------

    @pytest.mark.parametrize(
        "entry",
        [
            "tenant-a-ops,tenant-a-readonly",
            "tenant-a-ops, tenant-a-readonly",
            " tenant-a-ops ,tenant-a-readonly ",
            "tenant-a-ops,,tenant-a-readonly",
            "tenant-a-ops,tenant-a-readonly,",
        ],
    )
    @patch(LOOSE)
    def test_handle_attach_reads_an_entry_as_the_array_does(
        self, mock_loose_version, entry
    ):
        """Test a comma separates names, blanks and empty names are dropped"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach", admin="svc-automation", policies=[entry]
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["svc-automation"],
            policy_names=["tenant-a-ops", "tenant-a-readonly"],
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    @patch(LOOSE)
    def test_handle_attach_plain_entries_are_the_names_they_were(
        self, mock_loose_version
    ):
        """Test entries without a comma or a blank go out as they are written"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="svc-automation",
            policies=["tenant-b", "Tenant-A", "tenant_c.1"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["svc-automation"],
            policy_names=["Tenant-A", "tenant-b", "tenant_c.1"],
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    @patch(LOOSE)
    def test_handle_attach_policy_list_entry_attaches_each_policy(
        self, mock_loose_version
    ):
        """Test an entry with a comma goes out as the policies it names"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="svc-automation",
            policies=["tenant-a-readonly,tenant-a-ops"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["svc-automation"],
            policy_names=["tenant-a-ops", "tenant-a-readonly"],
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @patch(LOOSE)
    def test_handle_attach_policy_list_entry_is_unchanged_when_attached(
        self, mock_loose_version, check_mode
    ):
        """Test a second run of an entry with a comma sends nothing"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=check_mode,
            object="admin_attach",
            admin="svc-automation",
            policies=["Tenant-A-Ops, tenant-a-readonly"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        # Both policies of the entry are attached already.
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops"), _attached("tenant-a-readonly")]
        )
        # What the array answers when the attach is sent all the same.
        mock_blade.post_management_access_policies_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @patch(LOOSE)
    def test_handle_attach_policy_list_entry_attaches_only_what_is_missing(
        self, mock_loose_version, check_mode
    ):
        """Test the policy of the entry that the admin holds is not sent again"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=check_mode,
            object="admin_attach",
            admin="svc-automation",
            policies=["tenant-a-ops,tenant-a-readonly"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops")]
        )
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            mock_blade.post_management_access_policies_admins.assert_not_called()
        else:
            mock_blade.post_management_access_policies_admins.assert_called_once_with(
                member_names=["svc-automation"], policy_names=["tenant-a-readonly"]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @patch(LOOSE)
    def test_handle_attach_policy_list_entry_detaches_each_policy(
        self, mock_loose_version, check_mode
    ):
        """Test a detach of an entry with a comma is no silent no-op"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=check_mode,
            object="admin_attach",
            state="absent",
            admin="svc-automation",
            policies=["tenant-a-ops,TENANT-A-READONLY"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [
                _attached("tenant-a-ops"),
                _attached("tenant-a-readonly"),
                _attached("readonly"),
            ]
        )
        mock_blade.delete_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            mock_blade.delete_management_access_policies_admins.assert_not_called()
        else:
            mock_blade.delete_management_access_policies_admins.assert_called_once_with(
                member_names=["svc-automation"],
                policy_names=["tenant-a-ops", "tenant-a-readonly"],
            )

    @patch(LOOSE)
    def test_handle_attach_policy_named_twice_is_sent_once(self, mock_loose_version):
        """Test a policy named by an entry of its own and inside a list goes out once"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="svc-automation",
            policies=["readonly", "tenant-a-ops,Readonly"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["svc-automation"],
            policy_names=["readonly", "tenant-a-ops"],
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @patch(LOOSE)
    def test_handle_attach_entry_with_blanks_is_unchanged_when_attached(
        self, mock_loose_version, check_mode
    ):
        """Test blanks around a name do not make an attached policy a new one"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=check_mode,
            object="admin_attach",
            admin="svc-automation",
            policies=[" tenant-a-ops "],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops")]
        )
        mock_blade.post_management_access_policies_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("entries", [[","], [""], [" ", ", ,"]])
    @patch(LOOSE)
    def test_handle_attach_entries_that_name_no_policy_fail(
        self, mock_loose_version, entries, check_mode
    ):
        """Test an attach that names no policy fails as it does on the array"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=check_mode,
            object="admin_attach",
            admin="svc-automation",
            policies=entries,
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_called_once_with(
            msg="policies names no management access policy: every entry is empty."
        )
        mock_module.exit_json.assert_not_called()
        mock_blade.get_admins.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()

    @patch(LOOSE)
    def test_handle_attach_empty_name_beside_a_policy_is_skipped(
        self, mock_loose_version
    ):
        """Test an empty entry beside a policy is skipped, as the array skips it"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="svc-automation",
            policies=["tenant-a-ops", ""],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops")]
        )
        mock_blade.post_management_access_policies_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("entries", [[","], [""], []])
    @patch(LOOSE)
    def test_handle_attach_detach_of_no_policy_is_unchanged(
        self, mock_loose_version, entries
    ):
        """Test a detach that names no policy stays the no-op it was"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            state="absent",
            admin="svc-automation",
            policies=entries,
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops")]
        )

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.delete_management_access_policies_admins.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @patch(LOOSE)
    def test_handle_attach_empty_list_is_unchanged(self, mock_loose_version):
        """Test an attach of an empty list stays the no-op it was"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach", admin="svc-automation", policies=[]
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @patch(LOOSE)
    def test_handle_attach_mapping_policy_list_entry_is_unchanged_when_attached(
        self, mock_loose_version, check_mode
    ):
        """Test the entry is read the same way for a role mapping"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=check_mode,
            object="ds_attach",
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops,tenant-a-readonly"],
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _ok([Mock()])
        members_get = mock_blade.get_management_access_policies_directory_services_roles
        members_get.return_value = _ok(
            [_attached("tenant-a-ops"), _attached("tenant-a-readonly")]
        )
        members_post = (
            mock_blade.post_management_access_policies_directory_services_roles
        )
        members_post.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "ds_role")

        mock_module.fail_json.assert_not_called()
        members_post.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)

    @patch(LOOSE)
    def test_handle_attach_mapping_policy_list_entry_detaches_each_policy(
        self, mock_loose_version
    ):
        """Test a detach of the entry from a role mapping names each policy"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="ds_attach",
            state="absent",
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops,tenant-a-readonly"],
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles.return_value = _ok([Mock()])
        members_get = mock_blade.get_management_access_policies_directory_services_roles
        members_get.return_value = _ok(
            [_attached("tenant-a-ops"), _attached("tenant-a-readonly")]
        )
        members_delete = (
            mock_blade.delete_management_access_policies_directory_services_roles
        )
        members_delete.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "ds_role")

        mock_module.fail_json.assert_not_called()
        members_delete.assert_called_once_with(
            member_names=["tenant-a-admins"],
            policy_names=["tenant-a-ops", "tenant-a-readonly"],
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    @patch(LOOSE)
    def test_handle_attach_separate_entries_are_attached_together(
        self, mock_loose_version
    ):
        """Test two policies given as two entries go out in one request"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="svc-automation",
            policies=["tenant-a-ops", "tenant-a-readonly"],
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["svc-automation"],
            policy_names=["tenant-a-ops", "tenant-a-readonly"],
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    @patch(GEM)
    @patch(LOOSE)
    def test_handle_attach_policy_with_star_is_not_attached(
        self, mock_loose_version, mock_gem
    ):
        """Test an entry with a * that reaches the attach is not sent when
        the array answers that no such policy exists. main() refuses the
        entry before the array is contacted."""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        # The array reads no pattern in a policy name on attach.
        mock_gem.return_value = POLICY_MISSING
        mock_module = _module(
            object="admin_attach", admin="svc-automation", policies=["tenant-*"]
        )
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_blade.get_management_access_policies.return_value = _err()
        mock_blade.post_management_access_policies_admins.return_value = _err()

        _run(_handle_attach, mock_module, mock_blade, "2.30", {}, "admin")

        mock_blade.get_management_access_policies.assert_called_once_with(
            names=["tenant-*"]
        )
        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_module.fail_json.assert_called_once_with(
            msg=(
                "Cannot attach management access policy tenant-* to admin "
                "svc-automation: the policy does not exist."
            )
        )

    # ---------------- ds_attach and a fleet context ----------------

    @patch(LOOSE)
    def test_handle_attach_mapping_with_context_fails_with_a_message(
        self, mock_loose_version
    ):
        """Test ds_attach with a context is refused, not passed to the SDK"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="ds_attach",
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops"],
            context="other-array",
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles = Mock(side_effect=_ds_roles_get)

        _run(
            _handle_attach,
            mock_module,
            mock_blade,
            "2.30",
            {"context_names": ["other-array"]},
            "ds_role",
        )

        mock_module.fail_json.assert_called_once_with(
            msg=(
                "context is not supported with object=ds_attach: the REST API "
                "offers no fleet context for directory-service role mappings."
            )
        )
        mock_blade.get_directory_services_roles.assert_not_called()
        mock_module.exit_json.assert_not_called()

    @patch(LOOSE)
    def test_handle_attach_mapping_detach_with_context_check_mode(
        self, mock_loose_version
    ):
        """Test the refusal comes in check mode and for a detach as well"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=True,
            object="ds_attach",
            state="absent",
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops"],
            context="other-array",
        )
        mock_blade = Mock()
        mock_blade.get_directory_services_roles = Mock(side_effect=_ds_roles_get)

        _run(
            _handle_attach,
            mock_module,
            mock_blade,
            "2.30",
            {"context_names": ["other-array"]},
            "ds_role",
        )

        mock_module.fail_json.assert_called_once()
        assert "context is not supported" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.get_directory_services_roles.assert_not_called()
        mock_module.exit_json.assert_not_called()

    @patch(LOOSE)
    def test_handle_attach_admin_with_context_still_uses_it(self, mock_loose_version):
        """Test admin_attach keeps sending the context with every call"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="svc-automation",
            policies=["tenant-a-ops"],
            context="other-array",
        )
        ctx = {"context_names": ["other-array"]}
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_blade.post_management_access_policies_admins.return_value = _ok([])

        _run(_handle_attach, mock_module, mock_blade, "2.30", ctx, "admin")

        mock_module.fail_json.assert_not_called()
        mock_blade.get_admins.assert_called_once_with(
            names=["svc-automation"], context_names=["other-array"]
        )
        mock_blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["svc-automation"],
            policy_names=["tenant-a-ops"],
            context_names=["other-array"],
        )
        mock_module.exit_json.assert_called_once_with(changed=True)

    # ---------------- main ----------------

    @patch(LOOSE)
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_role_absent_list_sends_no_delete(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main ends a removal of a list of roles before the array is asked"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(state="absent", name="free-role,backup-operator")
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_blade.get_management_access_policies_roles.return_value = _ok(
            [_role_obj(name="free-role", role_id="role-id-7"), _role_obj()]
        )
        mock_blade.get_management_access_policies_rules.return_value = _ok([_rule()])
        mock_blade.delete_management_access_policies_roles.return_value = _ok([])
        mock_get_system.return_value = mock_blade

        _run(main)

        mock_module.fail_json.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)
        mock_module.warn.assert_called_once()
        mock_get_system.assert_not_called()
        assert mock_blade.method_calls == []

    @patch(LOOSE)
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_ds_attach_with_context_fails_with_a_message(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main reports that ds_attach takes no context"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_loose_version.return_value.__le__ = Mock(return_value=True)
        mock_module = _module(
            object="ds_attach",
            ds_role="tenant-a-admins",
            policies=["tenant-a-ops"],
            context="other-array",
        )
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_blade.get_directory_services_roles = Mock(side_effect=_ds_roles_get)
        mock_get_system.return_value = mock_blade

        _run(main)

        mock_module.fail_json.assert_called_once()
        assert "context is not supported" in mock_module.fail_json.call_args[1]["msg"]
        mock_blade.get_directory_services_roles.assert_not_called()
        mock_blade.post_management_access_policies_directory_services_roles.assert_not_called()

    @patch(LOOSE)
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_admin_attach_pattern_reads_no_admin(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main refuses an admin pattern before any admin is read"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            check_mode=True,
            object="admin_attach",
            admin="svc-*",
            policies=["tenant-a-ops"],
        )
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock(), Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok([])
        mock_get_system.return_value = mock_blade

        _run(main)

        mock_module.fail_json.assert_called_once()
        msg = mock_module.fail_json.call_args[1]["msg"]
        assert msg.startswith("admin svc-* must be the name of one admin")
        mock_blade.get_admins.assert_not_called()
        mock_module.exit_json.assert_not_called()

    @patch(LOOSE)
    @patch("plugins.modules.purefb_mgmt_role.get_system")
    @patch("plugins.modules.purefb_mgmt_role.AnsibleModule")
    @patch("plugins.modules.purefb_mgmt_role.HAS_PYPURECLIENT", True)
    def test_main_admin_attach_policy_list_entry_is_unchanged_when_attached(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test main reports no change for an entry whose policies are attached"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        mock_module = _module(
            object="admin_attach",
            admin="svc-automation",
            policies=["tenant-a-ops,tenant-a-readonly"],
        )
        mock_ansible_module.return_value = mock_module
        mock_blade = Mock()
        mock_blade.get_admins.return_value = _ok([Mock()])
        mock_blade.get_management_access_policies_admins.return_value = _ok(
            [_attached("tenant-a-ops"), _attached("tenant-a-readonly")]
        )
        mock_blade.post_management_access_policies_admins.return_value = _err()
        mock_get_system.return_value = mock_blade

        _run(main)

        mock_module.fail_json.assert_not_called()
        mock_blade.post_management_access_policies_admins.assert_not_called()
        mock_module.exit_json.assert_called_once_with(changed=False)


# ---------------- a removing task for what is not there ----------------

MOD = "plugins.modules.purefb_mgmt_role"
NO_NAME = "Missing or invalid parameter."
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
NO_NAME_WARNING = "{0} {1!r} is not the name of one object: {2}. Nothing was removed."
LEFT_OUT_WARNING = (
    "policies entries left out, none is the name of one object: {0}. "
    "Nothing was removed for them."
)
FLEET_FAILURE = (
    "Array fb9 named in context is not in the fleet. Error: Cannot find array in fleet"
)
ATTACHED = ("tenant-a-ops", "tenant-b-ops", "tenant-c-ops")


def _refused(message):
    """An error answer of the array: a status and the errors, no items."""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = 400
    res.errors = [Mock(message=message)]
    return res


def _array_message(response, default="Unknown error"):
    """What module_utils.common.get_error_message returns for a response."""
    errors = getattr(response, "errors", None)
    return errors[0].message if errors else default


def _named(name):
    item = Mock()
    item.name = name
    return item


def _reading_array(
    roles=("backup-operator", "restore-operator"),
    admins=("alice", "bob"),
    ds_roles=("tenant-a-admins", "tenant-b-admins"),
    attached=ATTACHED,
    rules=(),
    fleet=("fb1", "fb2"),
    policies=ATTACHED + ("tenant-d-ops", "tenant-e-ops"),
):
    """A client that reads names as the array does and accepts every removal.

    A name matches without regard to letter case and blanks around it are
    ignored. A comma separates the names of a list and * is a pattern, so
    the answer holds everything that matches. Role mappings know no
    pattern, and the policies of a pattern of admins cannot be read. A name
    the array does not know, a pattern without a match and an empty name
    are each refused with their own message, and so is a context that names
    no array of ``fleet``. Every admin and role mapping holds ``attached``.
    The array has the management access policies ``policies``.
    """
    blade = Mock()
    stored_roles = dict((name.lower(), _role_obj(name, "id-" + name)) for name in roles)
    stored_roles["viewer"] = _role_obj("viewer", "id-viewer", pure_defined=True)
    stored_admins = dict((name.lower(), _named(name)) for name in admins)
    stored_ds_roles = dict((name.lower(), _named(name)) for name in ds_roles)
    stored_policies = dict((name.lower(), _named(name)) for name in policies)

    def read(stored, missing, no_match, pattern=True):
        def get(names=None, context_names=None):
            if context_names is not None and context_names[0] not in fleet:
                return _refused(NOT_IN_FLEET)
            parts = [part.strip().lower() for name in names for part in name.split(",")]
            parts = [part for part in parts if part]
            if not parts:
                return _refused(NO_NAME)
            found = []
            for part in parts:
                if "*" in part and pattern:
                    matches = [key for key in stored if fnmatch.fnmatchcase(key, part)]
                    if not matches:
                        return _refused(no_match)
                elif part in stored:
                    matches = [part]
                else:
                    return _refused(missing)
                found.extend(stored[key] for key in matches if stored[key] not in found)
            return _ok(found)

        return Mock(side_effect=get)

    def policies_of(stored, missing):
        def get(member_names=None, context_names=None):
            if context_names is not None and context_names[0] not in fleet:
                return _refused(NOT_IN_FLEET)
            name = member_names[0].strip().lower()
            if "*" in name or "," in name:
                return _refused(PATTERN_MEMBER)
            if name not in stored:
                return _refused(missing)
            return _ok([_attached(policy) for policy in attached])

        return Mock(side_effect=get)

    def get_rules(context_names=None):
        if context_names is not None and context_names[0] not in fleet:
            return _refused(NOT_IN_FLEET)
        return _ok(list(rules))

    blade.get_management_access_policies_roles = read(
        stored_roles, ROLE_MISSING, "Management access policy role was not found."
    )
    blade.get_management_access_policies_rules = Mock(side_effect=get_rules)
    blade.get_management_access_policies = read(
        stored_policies, POLICY_MISSING, "Management access policy was not found."
    )
    blade.get_admins = read(stored_admins, ADMIN_MISSING, PATTERN_ADMIN)
    blade.get_directory_services_roles = read(
        stored_ds_roles, DS_ROLE_MISSING, DS_ROLE_MISSING, pattern=False
    )
    blade.get_management_access_policies_admins = policies_of(
        stored_admins, "User does not exist."
    )
    blade.get_management_access_policies_directory_services_roles = policies_of(
        stored_ds_roles, DS_ROLE_MISSING
    )
    for write in (
        "delete_management_access_policies_roles",
        "post_management_access_policies_admins",
        "delete_management_access_policies_admins",
        "post_management_access_policies_directory_services_roles",
        "delete_management_access_policies_directory_services_roles",
    ):
        getattr(blade, write).return_value = _ok([])
    return blade


def _writes(blade):
    """Names of the write calls a blade received."""
    return sorted(
        call[0]
        for call in blade.mock_calls
        if call[0].split("_")[0] in ("post", "patch", "delete")
    )


def _removal(blade, api_version="2.30", check_mode=False, **params):
    """Run main() for a task; returns the module and the login stand-in."""
    module = _module(check_mode=check_mode, **params)
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as get_system, patch(
        MOD + ".get_rest_api_version", return_value=api_version
    ), patch(
        LOOSE, side_effect=lambda v: tuple(int(p) for p in str(v).split("."))
    ), patch(
        GEM, side_effect=_array_message
    ), patch(
        MOD + ".HAS_PYPURECLIENT", True
    ):
        _run(main)
    return module, get_system


NO_NAMES = [
    ("{0},{1}", LIST_OR_PATTERN),
    ("{0},", LIST_OR_PATTERN),
    (",{0}", LIST_OR_PATTERN),
    ("{0}*", LIST_OR_PATTERN),
    ("*", LIST_OR_PATTERN),
    ("zz*", LIST_OR_PATTERN),
    ("", EMPTY),
    ("   ", EMPTY),
    ("{0}\n{1}", "it holds a control character"),
]
SUBJECTS = [
    ("role", "name", "backup-operator", "restore-operator"),
    ("admin_attach", "admin", "alice", "bob"),
    ("ds_attach", "ds_role", "tenant-a-admins", "tenant-b-admins"),
]


def _task(obj, option, value, **params):
    task = {"object": obj, option: value}
    if obj != "role":
        task["policies"] = ["tenant-a-ops"]
    task.update(params)
    return task


class TestRemovalOfWhatIsNotThere:
    """state=absent reports ok for what is not there or cannot be there, and
    removes nothing the task does not name exactly."""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "drop_unless_one_object_name",
            "one_object_name",
        ):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    # ----- a name that is not the name of one object

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("template, reason", NO_NAMES)
    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS)
    def test_name_of_no_object_ends_the_removal_unchanged(
        self, obj, option, first, second, template, reason, check_mode
    ):
        """Decided from the task alone: no login, no read, one warning"""
        blade = _reading_array()
        value = template.format(first, second)

        module, get_system = _removal(
            blade, check_mode=check_mode, **_task(obj, option, value, state="absent")
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            NO_NAME_WARNING.format(option, value, reason)
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("template", ["{0},{1}", "{0},"])
    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS)
    def test_only_a_removing_task_is_settled_by_its_name(
        self, obj, option, first, second, template, check_mode
    ):
        """state=present with a list is refused as before"""
        blade = _reading_array()
        value = template.format(first, second)

        module, get_system = _removal(
            blade, check_mode=check_mode, **_task(obj, option, value)
        )

        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert "must be the name of one" in module.fail_json.call_args[1]["msg"]
        assert _writes(blade) == []

    @pytest.mark.parametrize("template", ["{0}*", "{0},", "*"])
    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS)
    def test_pattern_or_list_with_one_match_removes_nothing(
        self, obj, option, first, second, template
    ):
        """The read would answer with the one object that matches"""
        blade = _reading_array(roles=(first,), admins=(first,), ds_roles=(first,))

        module, get_system = _removal(
            blade, **_task(obj, option, template.format(first), state="absent")
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert blade.mock_calls == []

    def test_handle_role_reads_no_name_that_is_not_one_role(self):
        """The check is repeated where the role is read"""
        for name in ("backup-*", "backup-operator,", "", "*"):
            blade = _reading_array()
            module = _module(state="absent", name=name)

            with patch(
                LOOSE, side_effect=lambda v: tuple(int(p) for p in v.split("."))
            ):
                _run(_handle_role, module, blade, "2.30", {})

            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            assert blade.mock_calls == []

    # ----- a role

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["nosuch", "_reserved", "a" * 80, "realm1::role"])
    def test_missing_role_is_absent_whatever_its_name(self, check_mode, name):
        """The rules for the name of a new role do not fail a removal"""
        blade = _reading_array()

        module, get_system = _removal(
            blade, check_mode=check_mode, object="role", name=name, state="absent"
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        blade.get_management_access_policies_roles.assert_called_once_with(names=[name])
        assert _writes(blade) == []

    @pytest.mark.parametrize("name", ["_reserved", "a" * 80])
    def test_name_of_a_new_role_is_still_checked(self, name):
        blade = _reading_array()

        module, get_system = _removal(blade, object="role", name=name)

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "name", ["BACKUP-OPERATOR", "  backup-operator ", "Backup-Operator"]
    )
    def test_role_is_removed_under_the_stored_name(self, name):
        blade = _reading_array()

        module, get_system = _removal(blade, object="role", name=name, state="absent")

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.delete_management_access_policies_roles.assert_called_once_with(
            names=["backup-operator"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_builtin_role_in_another_case_is_still_refused(self, check_mode):
        blade = _reading_array()

        module, get_system = _removal(
            blade, check_mode=check_mode, object="role", name=" Viewer ", state="absent"
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert "Built-in role" in module.fail_json.call_args[1]["msg"]
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_role_a_rule_grants_is_still_refused(self, check_mode):
        blade = _reading_array(rules=[_rule("backup-operator", "id-backup-operator")])

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            object="role",
            name="Backup-Operator",
            state="absent",
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert "is referenced by one or more policy rules" in (
            module.fail_json.call_args[1]["msg"]
        )
        assert _writes(blade) == []

    # ----- an array without the objects

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["backup-operator", "nosuch", "viewer"])
    def test_array_without_custom_roles_has_none_to_remove(self, check_mode, name):
        """Below REST 2.26 the removal is ok and no role request is sent"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            api_version="2.25",
            check_mode=check_mode,
            object="role",
            name=name,
            state="absent",
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("api_version", ["2.15", "2.18"])
    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS[1:])
    def test_array_without_policies_has_none_to_detach(
        self, obj, option, first, second, api_version, check_mode
    ):
        """Below REST 2.19 the detach is ok and no request is sent"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            api_version=api_version,
            check_mode=check_mode,
            **_task(obj, option, first, state="absent")
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "api_version, obj, option, first, required",
        [
            ("2.25", "role", "name", "backup-operator", "requires 2.26+"),
            ("2.18", "admin_attach", "admin", "alice", "requires 2.19+"),
            ("2.18", "ds_attach", "ds_role", "tenant-a-admins", "requires 2.19+"),
        ],
    )
    def test_old_array_with_a_context_cannot_say_what_another_array_holds(
        self, api_version, obj, option, first, required
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            api_version=api_version,
            **_task(obj, option, first, state="absent", context="fb2")
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert required in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []

    @pytest.mark.parametrize(
        "api_version, obj, option, first, required",
        [
            ("2.25", "role", "name", "backup-operator", "requires 2.26+"),
            ("2.18", "admin_attach", "admin", "alice", "requires 2.19+"),
            ("2.18", "ds_attach", "ds_role", "tenant-a-admins", "requires 2.19+"),
        ],
    )
    def test_old_array_still_refuses_state_present(
        self, api_version, obj, option, first, required
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade, api_version=api_version, **_task(obj, option, first)
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert required in module.fail_json.call_args[1]["msg"]

    # ----- the fleet

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    @pytest.mark.parametrize(
        "obj, option, value",
        [
            ("role", "name", "backup-operator"),
            ("role", "name", "nosuch"),
            ("admin_attach", "admin", "alice"),
            ("admin_attach", "admin", "nosuch"),
        ],
    )
    def test_context_outside_the_fleet_fails_with_its_own_message(
        self, obj, option, value, state, check_mode
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(obj, option, value, state=state, context="fb9")
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(msg=FLEET_FAILURE)
        assert _writes(blade) == []

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_another_refused_read_keeps_its_message(self, state):
        blade = _reading_array()
        blade.get_management_access_policies_roles = Mock(
            return_value=_refused(REFUSED)
        )

        module, get_system = _removal(
            blade, object="role", name="backup-operator", state=state, context="fb2"
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read role backup-operator. Error: Operation not permitted."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_role_mapping_with_a_context_is_still_refused(self, check_mode):
        """No request for a role mapping takes a context"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(
                "ds_attach", "ds_role", "tenant-a-admins", state="absent", context="fb2"
            )
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert "context is not supported with object=ds_attach" in (
            module.fail_json.call_args[1]["msg"]
        )
        assert blade.mock_calls == []

    def test_removals_with_a_context_send_every_request_to_that_array(self):
        for task, requests in (
            (
                _task("role", "name", "Backup-Operator", state="absent", context="fb2"),
                [
                    "get_management_access_policies_roles",
                    "get_management_access_policies_rules",
                    "delete_management_access_policies_roles",
                ],
            ),
            (
                _task("admin_attach", "admin", "Alice", state="absent", context="fb2"),
                [
                    "get_admins",
                    "get_management_access_policies_admins",
                    "delete_management_access_policies_admins",
                ],
            ),
        ):
            blade = _reading_array()

            module, get_system = _removal(blade, **task)

            module.exit_json.assert_called_once_with(changed=True)
            assert [call[0] for call in blade.mock_calls] == requests
            for call in blade.mock_calls:
                assert call[2]["context_names"] == ["fb2"]

    def test_removals_without_a_context_name_no_array(self):
        for task in (
            _task("role", "name", "backup-operator", state="absent"),
            _task("admin_attach", "admin", "alice", state="absent"),
            _task("ds_attach", "ds_role", "tenant-a-admins", state="absent"),
        ):
            blade = _reading_array()

            module, get_system = _removal(blade, **task)

            module.exit_json.assert_called_once_with(changed=True)
            assert len(blade.mock_calls) == 3
            for call in blade.mock_calls:
                assert "context_names" not in call[2]

    # ----- detach

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS[1:])
    def test_missing_subject_holds_nothing_to_detach(
        self, obj, option, first, second, check_mode
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade, check_mode=check_mode, **_task(obj, option, "nosuch", state="absent")
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize(
        "obj, option, value, stored, read, delete",
        [
            (
                "admin_attach",
                "admin",
                " ALICE ",
                "alice",
                "get_management_access_policies_admins",
                "delete_management_access_policies_admins",
            ),
            (
                "ds_attach",
                "ds_role",
                "Tenant-A-Admins",
                "tenant-a-admins",
                "get_management_access_policies_directory_services_roles",
                "delete_management_access_policies_directory_services_roles",
            ),
        ],
    )
    def test_policies_are_detached_under_the_stored_names(
        self, obj, option, value, stored, read, delete
    ):
        """Subject and policies go out as the array holds them"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            **_task(obj, option, value, state="absent", policies=[" TENANT-A-OPS "])
        )

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        getattr(blade, read).assert_called_once_with(member_names=[stored])
        getattr(blade, delete).assert_called_once_with(
            member_names=[stored], policy_names=["tenant-a-ops"]
        )

    def test_policies_are_attached_under_the_name_of_the_task(self):
        """state=present sends the subject as the task names it, as before"""
        blade = _reading_array()

        module, get_system = _removal(
            blade, **_task("admin_attach", "admin", "ALICE", policies=["tenant-d-ops"])
        )

        module.exit_json.assert_called_once_with(changed=True)
        blade.get_management_access_policies_admins.assert_called_once_with(
            member_names=["ALICE"]
        )
        blade.post_management_access_policies_admins.assert_called_once_with(
            member_names=["ALICE"], policy_names=["tenant-d-ops"]
        )

    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS[1:])
    def test_comma_entry_of_policies_still_names_several_policies(
        self, obj, option, first, second
    ):
        """A comma separates the policies of an entry, for a detach too"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            **_task(
                obj,
                option,
                first,
                state="absent",
                policies=["tenant-a-ops, tenant-b-ops,", "nosuch"],
            )
        )

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        delete = [call for call in blade.mock_calls if call[0].startswith("delete_")]
        assert len(delete) == 1
        assert delete[0][2] == {
            "member_names": [first],
            "policy_names": ["tenant-a-ops", "tenant-b-ops"],
        }

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "policies, left_out",
        [
            (["tenant-a-ops", "tenant-*"], "'tenant-*'"),
            (["tenant-a-ops,*"], "'*'"),
            (["tenant-*,tenant-a-ops", "*-ops"], "'tenant-*', '*-ops'"),
        ],
    )
    def test_pattern_in_policies_is_left_out_of_a_detach(
        self, policies, left_out, check_mode
    ):
        """No policy has such a name: one warning, the named policy goes"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task("admin_attach", "admin", "alice", state="absent", policies=policies)
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_called_once_with(
            LEFT_OUT_WARNING.format("{0} ({1})".format(left_out, LIST_OR_PATTERN))
        )
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_management_access_policies_admins.assert_called_once_with(
                member_names=["alice"], policy_names=["tenant-a-ops"]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "policies, warnings",
        [(["tenant-*"], 1), (["*", "t*"], 1), ([""], 0), ([" ", ","], 0), ([], 0)],
    )
    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS[1:])
    def test_detach_that_names_no_policy_has_nothing_to_do(
        self, obj, option, first, second, policies, warnings, check_mode
    ):
        """Settled before the array is contacted"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(obj, option, first, state="absent", policies=policies)
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert module.warn.call_count == warnings
        get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_attach_that_names_no_policy_is_still_refused(self):
        blade = _reading_array()

        module, get_system = _removal(
            blade, **_task("admin_attach", "admin", "alice", policies=[" ", ","])
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="policies names no management access policy: every entry is empty."
        )


# ---------------- an attach names one policy each ----------------

ONE_POLICY = (
    "policies entry {0} must be the name of one management access policy: "
    "the array reads * as a pattern."
)


class TestAttachNamesOnePolicyEach:
    """state=present attaches the policies the task names. A name with a *
    is refused before the array is contacted."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "policies, refused",
        [
            (["tenant-*"], "tenant-*"),
            (["*"], "*"),
            (["tenant-d-ops", "tenant-*"], "tenant-*"),
            (["tenant-d-ops, t*"], "t*"),
            (["tenant-a-ops", " * "], "*"),
        ],
    )
    @pytest.mark.parametrize("obj, option, first, second", SUBJECTS[1:])
    def test_pattern_in_policies_is_refused_before_the_array_is_contacted(
        self, obj, option, first, second, policies, refused, check_mode
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(obj, option, first, state="present", policies=policies)
        )

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.fail_json.assert_called_once_with(msg=ONE_POLICY.format(refused))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "obj, option, first, post",
        [
            (
                "admin_attach",
                "admin",
                "alice",
                "post_management_access_policies_admins",
            ),
            (
                "ds_attach",
                "ds_role",
                "tenant-a-admins",
                "post_management_access_policies_directory_services_roles",
            ),
        ],
    )
    def test_named_policies_are_attached_as_before(
        self, obj, option, first, post, check_mode
    ):
        """A comma still separates the policies of an entry"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(
                obj,
                option,
                first,
                state="present",
                policies=["tenant-d-ops, tenant-e-ops", "TENANT-A-OPS"],
            )
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _writes(blade) == []
        else:
            getattr(blade, post).assert_called_once_with(
                member_names=[first], policy_names=["tenant-d-ops", "tenant-e-ops"]
            )

    def test_role_task_does_not_look_at_policies(self):
        """policies is no option of object=role"""
        blade = _reading_array()

        module, get_system = _removal(
            blade, **_task("role", "name", "backup-operator", policies=["tenant-*"])
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


# ---------------- permissions of an existing role ----------------

INVALID_RESOURCE = (
    "Invalid resource format. Expected format is a fully qualified resource "
    "path starting with 'purestorage.com', followed by a version number and a "
    "resource type (e.g., 'purestorage.com/v2/file-systems')"
)
PERMISSION_WRITES = (
    "post_management_access_policies_roles_permissions",
    "patch_management_access_policies_roles_permissions",
    "delete_management_access_policies_roles_permissions",
)


def _permission(resource, actions=("get",)):
    """A permission as the array stores it: the fully-qualified resource in
    lower case, under a name of its own."""
    perm = Mock()
    perm.name = "backup-operator." + resource
    perm.resource = RESOURCE_PREFIX + resource
    perm.actions = list(actions)
    return perm


def _role_array(held, refused=()):
    """The reading array whose role holds the permissions ``held``.

    A permission is added for a resource of the array, in any letter case,
    and refused for any other, as for one in ``refused`` or with blanks."""
    blade = _reading_array()
    blade.get_management_access_policies_roles_permissions.return_value = _ok(
        list(held)
    )

    def post(permission=None, role_names=None, **kwargs):
        resource = permission["resource"]
        if resource != resource.strip() or resource.lower() in refused:
            return _refused(INVALID_RESOURCE)
        return _ok([])

    blade.post_management_access_policies_roles_permissions = Mock(side_effect=post)
    blade.patch_management_access_policies_roles_permissions.return_value = _ok([])
    blade.delete_management_access_policies_roles_permissions.return_value = _ok([])
    return blade


def _role_task(blade, permissions, check_mode=False):
    """Run main() for object=role with a permissions list."""
    with patch(
        MOD + ".ManagementAccessPolicyRolePermissionPost",
        side_effect=lambda **kwargs: kwargs,
    ), patch(
        MOD + ".ManagementAccessPolicyRolePermissionPatch",
        side_effect=lambda **kwargs: kwargs,
    ):
        return _removal(
            blade,
            check_mode=check_mode,
            **_task("role", "name", "backup-operator", permissions=permissions)
        )[0]


def _permission_writes(blade):
    """The permission writes a blade received, in order: the verb and the
    resource or the permission name it carries."""
    sent = []
    for name, _args, kwargs in blade.mock_calls:
        if name not in PERMISSION_WRITES:
            continue
        verb = name.split("_")[0]
        if verb == "post":
            sent.append((verb, kwargs["permission"]["resource"]))
        else:
            sent.append((verb, kwargs["names"][0]))
    return sent


class TestPermissionsOfTheRoleAsTheArrayStoresThem:
    """A permission the task lists in another spelling is the one the role
    holds: it is neither removed nor added."""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "resource",
        [
            "File-Systems",
            "FILE-SYSTEMS",
            " file-systems ",
            "file-systems\n",
            "purestorage.com/v2/File-Systems",
            " PureStorage.com/V2/file-systems ",
        ],
    )
    def test_held_permission_in_another_spelling_is_no_change(
        self, resource, check_mode
    ):
        blade = _role_array([_permission("file-systems")])

        module = _role_task(
            blade, [{"resource": resource, "actions": ["get"]}], check_mode
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _permission_writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("resource", ["File-Systems", " file-systems "])
    def test_actions_of_a_held_permission_are_changed_in_place(
        self, resource, check_mode
    ):
        blade = _role_array([_permission("file-systems")])

        module = _role_task(
            blade, [{"resource": resource, "actions": ["get", "post"]}], check_mode
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _permission_writes(blade) == (
            [] if check_mode else [("patch", "backup-operator.file-systems")]
        )

    def test_refused_permission_does_not_cost_a_held_one_in_another_spelling(self):
        """The permission the task lists in another spelling is the one the
        role holds: it is not removed, so a refused addition cannot lose it"""
        resource = RESOURCE_PREFIX + "no-such-resource"
        blade = _role_array([_permission("file-systems")], refused=[resource])

        module = _role_task(
            blade,
            [
                {"resource": " File-Systems ", "actions": ["get"]},
                {"resource": "no-such-resource", "actions": ["get"]},
            ],
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to add permission on {0} to role backup-operator. "
            "Error: {1}".format(resource, INVALID_RESOURCE)
        )
        assert _permission_writes(blade) == [("post", resource)]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "resource, sent",
        [
            (" file-systems ", RESOURCE_PREFIX + "file-systems"),
            ("File-Systems\n", RESOURCE_PREFIX + "File-Systems"),
            (
                " PureStorage.com/v2/file-systems ",
                "PureStorage.com/v2/file-systems",
            ),
        ],
    )
    @pytest.mark.parametrize("role", ["backup-operator", "new-role"])
    def test_new_permission_is_sent_without_the_blanks_around_it(
        self, role, resource, sent, check_mode
    ):
        """For a role that exists and for a new one, in check mode as for real"""
        blade = _role_array([_permission("arrays")])
        blade.post_management_access_policies_roles.return_value = _ok([])
        task = _task(
            "role",
            "name",
            role,
            permissions=[
                {"resource": "arrays", "actions": ["get"]},
                {"resource": resource, "actions": ["get"]},
            ],
        )

        with patch(
            MOD + ".ManagementAccessPolicyRolePermissionPost",
            side_effect=lambda **kwargs: kwargs,
        ):
            module, get_system = _removal(blade, check_mode=check_mode, **task)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _writes(blade) == []
        else:
            assert _permission_writes(blade)[-1] == ("post", sent)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "resources",
        [["file-systems", "File-Systems"], ["file-systems", " file-systems "]],
    )
    def test_one_resource_written_twice_is_a_duplicate_for_a_new_role(
        self, resources, check_mode
    ):
        blade = _role_array([])

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(
                "role",
                "name",
                "new-role",
                permissions=[
                    {"resource": resource, "actions": ["get"]} for resource in resources
                ],
            )
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"].startswith(
            "Duplicate resource {0}".format(_normalize_resource(resources[1]))
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "resources",
        [
            ["file-systems", "File-Systems"],
            ["file-systems", " file-systems "],
            ["File-Systems", "purestorage.com/v2/file-systems"],
        ],
    )
    def test_one_resource_written_twice_is_a_duplicate(self, resources, check_mode):
        blade = _role_array([_permission("file-systems")])

        module = _role_task(
            blade,
            [{"resource": resource, "actions": ["get"]} for resource in resources],
            check_mode,
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert module.fail_json.call_args[1]["msg"].startswith(
            "Duplicate resource {0}".format(_normalize_resource(resources[1]))
        )
        assert _permission_writes(blade) == []

    def test_new_permission_is_sent_as_the_task_gives_it(self):
        blade = _role_array([_permission("arrays")])

        module = _role_task(
            blade,
            [
                {"resource": "arrays", "actions": ["get"]},
                {"resource": "File-System-Snapshots", "actions": ["GET"]},
            ],
        )

        module.fail_json.assert_not_called()
        blade.post_management_access_policies_roles_permissions.assert_called_once_with(
            permission={
                "actions": ["get"],
                "resource": RESOURCE_PREFIX + "File-System-Snapshots",
            },
            role_names=["backup-operator"],
        )
        assert _permission_writes(blade) == [
            ("post", RESOURCE_PREFIX + "File-System-Snapshots")
        ]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_empty_list_removes_the_permissions_of_the_named_role(self, check_mode):
        blade = _role_array([_permission("arrays"), _permission("buckets")])

        module = _role_task(blade, [], check_mode)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert sorted(_permission_writes(blade)) == (
            []
            if check_mode
            else [
                ("delete", "backup-operator.arrays"),
                ("delete", "backup-operator.buckets"),
            ]
        )
        blade.get_management_access_policies_roles_permissions.assert_called_once_with(
            role_names=["backup-operator"]
        )


# ---------------- an attach names policies the array has ----------------

NO_SUCH_POLICY = (
    "Cannot attach management access policy {0} to {1} {2}: the policy does "
    "not exist."
)
ATTACH_SUBJECTS = [
    (
        "admin_attach",
        "admin",
        "alice",
        "post_management_access_policies_admins",
    ),
    (
        "ds_attach",
        "ds_role",
        "tenant-a-admins",
        "post_management_access_policies_directory_services_roles",
    ),
]


ONE_POLICY_MISSING = (
    "Management access policy {0} does not exist. The attach to {1} {2} fails "
    "in a real run unless the policy exists by then."
)
POLICIES_MISSING = (
    "Management access policies {0} do not exist. The attach to {1} {2} fails "
    "in a real run unless they exist by then."
)


class TestAttachOfAPolicyTheArrayDoesNotHave:
    """state=present attaches policies that exist. One that the array does
    not have fails a real run before the attach. Check mode, where an
    earlier task has not created the policy yet, reports the change with
    one warning."""

    @pytest.mark.parametrize(
        "policies, missing",
        [
            (["no-such-policy"], "no-such-policy"),
            (["tenant-d-ops", "no-such-policy"], "no-such-policy"),
            (["tenant-a-ops", "tenant-d-ops, no-such-policy"], "no-such-policy"),
            (["zz-missing", "aa-missing"], "aa-missing"),
        ],
    )
    @pytest.mark.parametrize("obj, option, subject, post", ATTACH_SUBJECTS)
    def test_missing_policy_fails_a_real_run_before_the_attach(
        self, obj, option, subject, post, policies, missing
    ):
        """No policy of the task is attached, the ones that exist included"""
        blade = _reading_array()

        module, get_system = _removal(
            blade, **_task(obj, option, subject, state="present", policies=policies)
        )

        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=NO_SUCH_POLICY.format(missing, option, subject)
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize(
        "policies, read, warning",
        [
            (["no-such-policy"], ["no-such-policy"], ONE_POLICY_MISSING),
            (
                ["tenant-d-ops", "no-such-policy"],
                ["no-such-policy", "tenant-d-ops"],
                ONE_POLICY_MISSING,
            ),
            (
                ["tenant-a-ops", "tenant-d-ops, no-such-policy"],
                ["no-such-policy", "tenant-d-ops"],
                ONE_POLICY_MISSING,
            ),
        ],
    )
    @pytest.mark.parametrize("obj, option, subject, post", ATTACH_SUBJECTS)
    def test_missing_policy_is_a_change_with_one_warning_in_check_mode(
        self, obj, option, subject, post, policies, read, warning
    ):
        """The policy may be created by an earlier task of the same run,
        which has created nothing in check mode"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=True,
            **_task(obj, option, subject, state="present", policies=policies)
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_called_once_with(
            warning.format("no-such-policy", option, subject)
        )
        assert blade.get_management_access_policies.call_args_list == [
            ((), {"names": [name]}) for name in read
        ]
        assert _writes(blade) == []

    @pytest.mark.parametrize("obj, option, subject, post", ATTACH_SUBJECTS)
    def test_several_missing_policies_share_the_one_warning(
        self, obj, option, subject, post
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=True,
            **_task(
                obj,
                option,
                subject,
                state="present",
                policies=["zz-missing", "tenant-d-ops", "aa-missing"],
            )
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_called_once_with(
            POLICIES_MISSING.format("aa-missing, zz-missing", option, subject)
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("obj, option, subject, post", ATTACH_SUBJECTS)
    def test_policies_that_exist_give_no_warning(
        self, obj, option, subject, post, check_mode
    ):
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(obj, option, subject, state="present", policies=["tenant-d-ops"])
        )

        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("obj, option, subject, post", ATTACH_SUBJECTS)
    def test_policies_to_attach_are_read_one_by_one(
        self, obj, option, subject, post, check_mode
    ):
        """Only the policies the subject does not hold are read"""
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(
                obj,
                option,
                subject,
                state="present",
                policies=["tenant-e-ops", "TENANT-A-OPS", " Tenant-D-Ops "],
            )
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.get_management_access_policies.call_args_list == [
            ((), {"names": ["Tenant-D-Ops"]}),
            ((), {"names": ["tenant-e-ops"]}),
        ]
        if check_mode:
            assert _writes(blade) == []
        else:
            getattr(blade, post).assert_called_once_with(
                member_names=[subject], policy_names=["Tenant-D-Ops", "tenant-e-ops"]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_is_read_on_the_array_of_the_context(self, check_mode):
        blade = _reading_array()

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(
                "admin_attach",
                "admin",
                "alice",
                state="present",
                policies=["no-such-policy"],
                context="fb2",
            )
        )

        blade.get_management_access_policies.assert_called_once_with(
            names=["no-such-policy"], context_names=["fb2"]
        )
        if check_mode:
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=True)
            module.warn.assert_called_once_with(
                ONE_POLICY_MISSING.format("no-such-policy", "admin", "alice")
            )
        else:
            module.exit_json.assert_not_called()
            module.fail_json.assert_called_once_with(
                msg=NO_SUCH_POLICY.format("no-such-policy", "admin", "alice")
            )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("obj, option, subject, post", ATTACH_SUBJECTS)
    def test_refused_policy_read_leaves_the_answer_to_the_array(
        self, obj, option, subject, post, check_mode
    ):
        """A read that the array refuses says nothing about the policy"""
        blade = _reading_array()
        blade.get_management_access_policies = Mock(return_value=_refused(REFUSED))

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(obj, option, subject, state="present", policies=["tenant-d-ops"])
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _writes(blade) == []
        else:
            getattr(blade, post).assert_called_once_with(
                member_names=[subject], policy_names=["tenant-d-ops"]
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["present", "absent"])
    @pytest.mark.parametrize("obj, option, subject, post", ATTACH_SUBJECTS)
    def test_no_policy_is_read_when_nothing_is_attached(
        self, obj, option, subject, post, state, check_mode
    ):
        """A policy the subject holds, and a detach, need no such read"""
        blade = _reading_array()
        policies = ["tenant-a-ops"]
        if state == "absent":
            policies.append("no-such-policy")

        module, get_system = _removal(
            blade,
            check_mode=check_mode,
            **_task(obj, option, subject, state=state, policies=policies)
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=state == "absent")
        blade.get_management_access_policies.assert_not_called()


# ---------------- the order of the permission requests ----------------


def _refusing(blade, verb, at=1):
    """Make the ``at``-th request of a kind (post, patch or delete of a
    permission) of ``blade`` an answer the array refuses; the others stay."""
    name = verb + "_management_access_policies_roles_permissions"
    inner = getattr(blade, name)
    seen = []

    def call(**kwargs):
        seen.append(kwargs)
        if len(seen) == at:
            return _refused(REFUSED)
        if inner.side_effect is not None:
            return inner.side_effect(**kwargs)
        return inner.return_value

    setattr(blade, name, Mock(side_effect=call))
    return blade


class TestPermissionsAreRemovedFirst:
    """The permissions the list leaves out are removed, then the missing
    ones are added, then the actions of the others are changed. A task that
    the array refuses part-way ends there, so the role is left with less
    than the list names and never with the permissions of both lists."""

    HELD = ("arrays", "buckets", "certificates")
    TASK = [
        {"resource": "buckets", "actions": ["get", "post"]},
        {"resource": "file-systems", "actions": ["get"]},
        {"resource": "nfs-export-policies", "actions": ["get"]},
    ]
    ORDER = [
        ("delete", "backup-operator.arrays"),
        ("delete", "backup-operator.certificates"),
        ("post", RESOURCE_PREFIX + "file-systems"),
        ("post", RESOURCE_PREFIX + "nfs-export-policies"),
        ("patch", "backup-operator.buckets"),
    ]

    def _array(self):
        return _role_array([_permission(resource) for resource in self.HELD])

    def test_removals_come_before_additions_and_changes(self):
        blade = self._array()

        module = _role_task(blade, self.TASK)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _permission_writes(blade) == self.ORDER

    def test_check_mode_sends_none_of_them(self):
        blade = self._array()

        module = _role_task(blade, self.TASK, check_mode=True)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _permission_writes(blade) == []

    @pytest.mark.parametrize(
        "verb, at, sent, message",
        [
            (
                "delete",
                1,
                1,
                "Failed to remove permission backup-operator.arrays from role "
                "backup-operator. Error: " + REFUSED,
            ),
            (
                "delete",
                2,
                2,
                "Failed to remove permission backup-operator.certificates from "
                "role backup-operator. Error: " + REFUSED,
            ),
            (
                "post",
                1,
                3,
                "Failed to add permission on purestorage.com/v2/file-systems to "
                "role backup-operator. Error: " + REFUSED,
            ),
            (
                "post",
                2,
                4,
                "Failed to add permission on purestorage.com/v2/nfs-export-policies "
                "to role backup-operator. Error: " + REFUSED,
            ),
            (
                "patch",
                1,
                5,
                "Failed to update permission backup-operator.buckets on role "
                "backup-operator. Error: " + REFUSED,
            ),
        ],
    )
    def test_refused_request_ends_the_task_where_it_stands(
        self, verb, at, sent, message
    ):
        """Nothing is sent after the refused request: a refused removal adds
        nothing, a refused addition changes nothing"""
        blade = _refusing(self._array(), verb, at)

        module = _role_task(blade, self.TASK)

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(msg=message)
        assert _permission_writes(blade) == self.ORDER[:sent]

    def test_resource_the_array_does_not_know_fails_after_the_removals(self):
        """The array alone knows its resources, so the addition is refused
        once it is sent, after the permissions the list leaves out are gone"""
        resource = RESOURCE_PREFIX + "no-such-resource"
        blade = _role_array(
            [_permission("arrays"), _permission("buckets")], refused=[resource]
        )

        module = _role_task(
            blade,
            [
                {"resource": "buckets", "actions": ["get", "post"]},
                {"resource": "no-such-resource", "actions": ["get"]},
            ],
        )

        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to add permission on {0} to role backup-operator. "
            "Error: {1}".format(resource, INVALID_RESOURCE)
        )
        assert _permission_writes(blade) == [
            ("delete", "backup-operator.arrays"),
            ("post", resource),
        ]

    def test_held_permission_in_another_spelling_is_kept_through_a_reconcile(self):
        blade = _role_array([_permission("arrays"), _permission("file-systems")])

        module = _role_task(
            blade,
            [
                {"resource": " File-Systems ", "actions": ["get"]},
                {"resource": "Buckets", "actions": ["get"]},
            ],
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _permission_writes(blade) == [
            ("delete", "backup-operator.arrays"),
            ("post", RESOURCE_PREFIX + "Buckets"),
        ]

    def test_option_text_names_the_order(self):
        text = " ".join(sys.modules[MOD].DOCUMENTATION.split())
        assert "are removed first" in text
        assert "added and changed before others are removed" not in text
