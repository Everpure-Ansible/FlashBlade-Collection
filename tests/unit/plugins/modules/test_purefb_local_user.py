# Copyright: (c) 2026, Pure Storage Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_local_user module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import importlib
import re
import sys
import multiprocessing
import ctypes
from contextlib import ExitStack
from unittest.mock import DEFAULT, Mock, patch, MagicMock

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

from plugins.modules.purefb_local_user import (
    main,
    _get_user,
    _get_current_groups,
    _reconcile_memberships,
    _get_local_ds,
    _membership_plan,
    _require_groups,
)

MODULE = "plugins.modules.purefb_local_user."
REALM_LDS = "myrealm::myserver_local"
USERS_POST = "post_directory_services_local_users"
USERS_PATCH = "patch_directory_services_local_users"
USERS_DELETE = "delete_directory_services_local_users"
MEMBERS_POST = "post_directory_services_local_users_members"
MEMBERS_DELETE = "delete_directory_services_local_users_members"


def _base_params(**overrides):
    params = {
        "name": "alice",
        "state": "present",
        "local_directory_service": "myserver_local",
        "new_name": None,
        "uid": None,
        "email": None,
        "enabled": True,
        "password": "s3cret!",
        "force_password_reset": False,
        "primary_group": None,
        "groups": None,
        "context": "",
    }
    params.update(overrides)
    return params


def _ok(items):
    """A 200 answer holding ``items``"""
    response = Mock()
    response.status_code = 200
    response.items = list(items)
    return response


def _error(message, status_code=400):
    """An error answer in the shape the SDK returns it (errors[0].message)"""
    error = Mock()
    error.message = message
    response = Mock()
    response.status_code = status_code
    response.errors = [error]
    return response


def _message(response, default="Unknown error"):
    """Stand-in for module_utils.common.get_error_message, mocked away above"""
    errors = getattr(response, "errors", None)
    return errors[0].message if errors else default


def _ref(name):
    ref = Mock()
    ref.name = name
    return ref


def _lds_response(name="myserver_local"):
    """GET of a Local Directory Service that exists"""
    return _ok([_ref(name)])


def _user(name, lds, primary_group, **fields):
    """A LocalUser as GET /directory-services/local/users returns it"""
    user = Mock()
    user.name = name
    user.built_in = fields.get("built_in", False)
    user.email = fields.get("email")
    user.enabled = fields.get("enabled", False)
    user.uid = fields.get("uid", 1000)
    user.sid = "S-1-5-21-1943874365-4244124768-3581963543-1003"
    user.primary_group = _ref(primary_group)
    user.local_directory_service = _ref(lds)
    user.realms = [_ref(lds.split("::")[0])] if "::" in lds else []
    return user


def _edge(group, primary=False):
    """A LocalMember as GET /directory-services/local/users/members returns it"""
    edge = Mock()
    edge.group = _ref(group)
    edge.is_primary_group = primary
    return edge


def _array(visible_lds=(), users=(), groups=None, memberships=None):
    """A client that answers like the array for the local directory objects given.

    visible_lds names the LDSes the caller can read: the array answers "does
    not exist" for any other one, yet it lists the users of every LDS.
    groups is {lds: [group names]} and memberships is {(lds, user): [edges]}.
    Names are matched without regard to case, as the array matches them. A
    comma in a name separates names and a blank name is refused, as measured
    on the array.
    """
    groups = dict((k.lower(), v) for k, v in (groups or {}).items())
    memberships = dict(
        ((k[0].lower(), k[1].lower()), v) for k, v in (memberships or {}).items()
    )
    blade = Mock()
    blade.get_versions.return_value.items = ["2.30"]
    blade.get_fleets.return_value = _ok([])

    def lds_of(kwargs):
        return kwargs["filter"][len("local_directory_service.name='") : -1].lower()

    def asked(names):
        return [n.strip().lower() for n in names[0].split(",")]

    def get_lds(names, **kwargs):
        if not names[0].strip():
            return _error("Missing or invalid parameter.")
        found = [n for n in visible_lds if n.lower() in asked(names)]
        if found and len(found) == len(asked(names)):
            return _ok([_ref(n) for n in found])
        return _error("Local directory service does not exist.")

    def get_users(names, **kwargs):
        if not names[0].strip():
            return _error("Missing or invalid parameter.")
        found = [
            u
            for u in users
            if u.name.lower() in asked(names)
            and u.local_directory_service.name.lower() == lds_of(kwargs)
        ]
        return _ok(found) if found else _error("Local user was not found.")

    def get_groups(names, **kwargs):
        if not names[0].strip():
            return _error("Missing or invalid parameter.")
        found = [
            _ref(g) for g in groups.get(lds_of(kwargs), []) if g.lower() in asked(names)
        ]
        return _ok(found) if found else _error("Local group was not found.")

    def get_members(member_names, **kwargs):
        return _ok(memberships.get((lds_of(kwargs), member_names[0].lower()), []))

    def post_members(local_membership=None, **kwargs):
        # In the body of a request the array takes a group only under the
        # name itself: blanks around it are not ignored there, as measured.
        if isinstance(local_membership, list):
            for group in local_membership:
                if isinstance(group, str) and group != group.strip():
                    return _error("Local group was not found.")
        # otherwise the answer a test has set, or success
        return DEFAULT

    blade.get_directory_services_local_directory_services.side_effect = get_lds
    blade.get_directory_services_local_users.side_effect = get_users
    blade.get_directory_services_local_groups.side_effect = get_groups
    blade.get_directory_services_local_users_members.side_effect = get_members
    for write in (USERS_POST, USERS_PATCH, USERS_DELETE, MEMBERS_POST, MEMBERS_DELETE):
        getattr(blade, write).return_value = _ok([])
    blade.post_directory_services_local_users_members.side_effect = post_members
    return blade


@pytest.fixture(autouse=True)
def fleet_message_of_the_collection():
    """Give the module the function that words a context outside the fleet.

    The module imports it from module_utils, which this file replaces with a
    stand-in. The function itself needs no client.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MODULE + "context_not_in_fleet", common.context_not_in_fleet):
        yield


def _version(value):
    return tuple(int(part) for part in str(value).split("."))


def _run(params, blade, check_mode=False):
    """Run main() against ``blade`` and return the module mock."""
    return _run_with_login(params, blade, check_mode=check_mode)[0]


def _run_with_login(params, blade, check_mode=False, api_version="2.30"):
    """Run main() against ``blade``; return the module mock and the login.

    The SDK models are replaced by plain data, so a request body can be
    compared as a dict (LocalUserPost, LocalUserPatch), a name
    (ReferenceWritable) or a list of group names (LocalUserMembershipPost).
    """
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + "AnsibleModule", return_value=module))
        get_system = stack.enter_context(
            patch(MODULE + "get_system", return_value=blade)
        )
        stack.enter_context(patch(MODULE + "HAS_PYPURECLIENT", True))
        stack.enter_context(
            patch(MODULE + "get_rest_api_version", return_value=api_version)
        )
        stack.enter_context(patch(MODULE + "LooseVersion", side_effect=_version))
        stack.enter_context(patch(MODULE + "get_error_message", side_effect=_message))
        stack.enter_context(
            patch(MODULE + "ReferenceWritable", side_effect=lambda name: name)
        )
        stack.enter_context(
            patch(MODULE + "LocalUserPost", side_effect=lambda **fields: fields)
        )
        stack.enter_context(
            patch(MODULE + "LocalUserPatch", side_effect=lambda **fields: fields)
        )
        stack.enter_context(
            patch(
                MODULE + "LocalUserMembershipPostGroups",
                side_effect=lambda group: group,
            )
        )
        stack.enter_context(
            patch(MODULE + "LocalUserMembershipPost", side_effect=lambda groups: groups)
        )
        try:
            main()
        except SystemExit:
            pass
    return module, get_system


def _writes(blade):
    """Names of the write requests sent to the array, in order"""
    return [
        call[0]
        for call in blade.method_calls
        if call[0].startswith(("post_", "patch_", "delete_"))
    ]


def _warnings(module):
    """The warnings the module raised, in order"""
    return [call[0][0] for call in module.warn.call_args_list]


class TestPurefbLocalUser:
    """Test cases for purefb_local_user module"""

    # ---------------- helper-function unit tests ----------------

    def test_get_user_returns_first_item(self):
        """_get_user returns the first hit"""
        module = Mock()
        module.params = {"name": "alice", "context": ""}

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        response = Mock()
        response.status_code = 200
        response.items = [existing]

        blade = Mock()
        blade.get_directory_services_local_users.return_value = response

        assert _get_user(module, blade, "myserver_local") is existing
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["alice"],
            filter="local_directory_service.name='myserver_local'",
        )

    def test_get_user_returns_none_when_empty(self):
        """_get_user returns None when items is empty"""
        module = Mock()
        module.params = {"name": "alice", "context": ""}

        response = Mock()
        response.status_code = 200
        response.items = []
        blade = Mock()
        blade.get_directory_services_local_users.return_value = response

        assert _get_user(module, blade, "myserver_local") is None

    def test_get_current_groups_extracts_names(self):
        """_get_current_groups returns the set of the user's current group names"""
        module = Mock()
        module.params = {"name": "alice", "context": ""}
        module.fail_json = Mock(side_effect=SystemExit)

        edge_a = Mock()
        edge_a.group = Mock()
        edge_a.group.name = "developers"
        edge_b = Mock()
        edge_b.group = Mock()
        edge_b.group.name = "infra"

        response = Mock()
        response.status_code = 200
        response.items = [edge_a, edge_b]
        blade = Mock()
        blade.get_directory_services_local_users_members.return_value = response

        result = _get_current_groups(module, blade, "myserver_local")
        assert result == {"developers", "infra"}

    # ---------------- _reconcile_memberships tests ----------------

    def test_reconcile_adds_missing(self):
        """_reconcile_memberships POSTs groups the user isn't in yet"""
        module = Mock()
        module.params = {
            "name": "alice",
            "groups": ["developers", "infra"],
            "context": "",
        }
        module.check_mode = False
        module.fail_json = Mock(side_effect=SystemExit)

        current_response = Mock()
        current_response.status_code = 200
        current_response.items = []
        post_response = Mock()
        post_response.status_code = 200

        blade = Mock()
        blade.get_directory_services_local_users_members.return_value = current_response
        blade.post_directory_services_local_users_members.return_value = post_response

        changed = _reconcile_memberships(module, blade, "myserver_local", "alice")
        assert changed is True
        blade.post_directory_services_local_users_members.assert_called_once()
        blade.delete_directory_services_local_users_members.assert_not_called()

    def test_reconcile_removes_extras(self):
        """_reconcile_memberships DELETEs groups the user should no longer be in"""
        module = Mock()
        module.params = {
            "name": "alice",
            "groups": ["developers"],
            "context": "",
        }
        module.check_mode = False
        module.fail_json = Mock(side_effect=SystemExit)

        keep = Mock()
        keep.group = Mock()
        keep.group.name = "developers"
        drop = Mock()
        drop.group = Mock()
        drop.group.name = "infra"

        current_response = Mock()
        current_response.status_code = 200
        current_response.items = [keep, drop]
        delete_response = Mock()
        delete_response.status_code = 200

        blade = Mock()
        blade.get_directory_services_local_users_members.return_value = current_response
        blade.delete_directory_services_local_users_members.return_value = (
            delete_response
        )

        changed = _reconcile_memberships(module, blade, "myserver_local", "alice")
        assert changed is True
        blade.delete_directory_services_local_users_members.assert_called_once_with(
            member_names=["alice"],
            group_names=["infra"],
            local_directory_service_names=["myserver_local"],
        )
        blade.post_directory_services_local_users_members.assert_not_called()

    def test_reconcile_excludes_primary_group(self):
        """_reconcile_memberships never touches the primary-group edge"""
        module = Mock()
        module.params = {
            "name": "alice",
            "groups": ["developers"],
            "context": "",
        }
        module.check_mode = False
        module.fail_json = Mock(side_effect=SystemExit)

        primary_edge = Mock()
        primary_edge.group = Mock()
        primary_edge.group.name = "alice"  # primary
        dev_edge = Mock()
        dev_edge.group = Mock()
        dev_edge.group.name = "developers"

        current_response = Mock()
        current_response.status_code = 200
        current_response.items = [primary_edge, dev_edge]

        blade = Mock()
        blade.get_directory_services_local_users_members.return_value = current_response

        changed = _reconcile_memberships(
            module, blade, "myserver_local", desired_primary_group="alice"
        )
        assert changed is False
        blade.post_directory_services_local_users_members.assert_not_called()
        blade.delete_directory_services_local_users_members.assert_not_called()

    def test_reconcile_check_mode_skips_writes(self):
        """_reconcile_memberships reports changed but skips writes in check mode"""
        module = Mock()
        module.params = {
            "name": "alice",
            "groups": ["developers"],
            "context": "",
        }
        module.check_mode = True
        module.fail_json = Mock(side_effect=SystemExit)

        current_response = Mock()
        current_response.status_code = 200
        current_response.items = []

        blade = Mock()
        blade.get_directory_services_local_users_members.return_value = current_response

        changed = _reconcile_memberships(module, blade, "myserver_local", "alice")
        assert changed is True
        blade.post_directory_services_local_users_members.assert_not_called()
        blade.delete_directory_services_local_users_members.assert_not_called()

    # ---------------- main() flows ----------------

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.ReferenceWritable")
    @patch("plugins.modules.purefb_local_user.LocalUserPost")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_creates_user(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_user_post,
        mock_reference_writable,
        mock_loose_version,
    ):
        """Test creating a new local user with primary_group and uid"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(
            uid=5001,
            email="alice@example.com",
            primary_group="alice",
        )
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_users.return_value = get_response

        created = Mock()
        created.name = "alice"
        created.uid = 5001
        created.sid = "S-1-5-21-2"
        created.enabled = True
        created.primary_group = Mock()
        created.primary_group.name = "alice"

        post_response = Mock()
        post_response.status_code = 200
        post_response.items = [created]
        blade.post_directory_services_local_users.return_value = post_response

        try:
            main()
        except SystemExit:
            pass

        blade.post_directory_services_local_users.assert_called_once()
        call_kwargs = blade.post_directory_services_local_users.call_args[1]
        assert call_kwargs["names"] == ["alice"]
        assert call_kwargs["local_directory_service_names"] == ["myserver_local"]
        mock_user_post.assert_called_once()
        mock_reference_writable.assert_any_call(name="alice")
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_create_fails_without_password_when_enabled(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test create fails when enabled=true and no password is provided"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(password=None, enabled=True)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "password" in module.fail_json.call_args[1]["msg"]
        blade.post_directory_services_local_users.assert_not_called()

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_create_check_mode_skips_post(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test create reports changed but skips POST in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(primary_group="alice")
        module.check_mode = True
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        blade.post_directory_services_local_users.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_create_fails_on_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test create surfaces API error via fail_json"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(primary_group="alice")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_users.return_value = get_response

        post_response = Mock()
        post_response.status_code = 400
        post_response.errors = []
        blade.post_directory_services_local_users.return_value = post_response

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "Failed to create local user" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.LocalUserPatch")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_updates_email(
        self, mock_ansible_module, mock_get_system, mock_user_patch, mock_loose_version
    ):
        """Test updating email on an existing user"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(
            email="new@example.com", password=None, primary_group="alice"
        )
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = "old@example.com"
        existing.enabled = True
        existing.uid = 5001
        existing.primary_group = Mock()
        existing.primary_group.name = "alice"

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        patch_response = Mock()
        patch_response.status_code = 200
        blade.patch_directory_services_local_users.return_value = patch_response

        try:
            main()
        except SystemExit:
            pass

        blade.patch_directory_services_local_users.assert_called_once()
        mock_user_patch.assert_called_once_with(email="new@example.com")
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_update_idempotent_when_no_changes(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test update is a no-op when nothing changed"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(
            uid=5001,
            email="alice@example.com",
            password=None,
        )
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = "alice@example.com"
        existing.enabled = True
        existing.uid = 5001
        existing.primary_group = None

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        blade.patch_directory_services_local_users.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.LocalUserPatch")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_renames_user(
        self, mock_ansible_module, mock_get_system, mock_user_patch, mock_loose_version
    ):
        """Test renaming an existing user via new_name"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(new_name="alice2", password=None)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = None
        existing.enabled = True
        existing.uid = 5001
        existing.primary_group = None

        # First call from _get_user, second from the rename-clash lookup
        first_response = Mock()
        first_response.status_code = 200
        first_response.items = [existing]
        clash_response = Mock()
        clash_response.status_code = 200
        clash_response.items = []
        blade.get_directory_services_local_users.side_effect = [
            first_response,
            clash_response,
        ]

        patch_response = Mock()
        patch_response.status_code = 200
        blade.patch_directory_services_local_users.return_value = patch_response

        try:
            main()
        except SystemExit:
            pass

        mock_user_patch.assert_called_once_with(name="alice2")
        blade.patch_directory_services_local_users.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_rename_fails_when_target_exists(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test rename fails cleanly when the target name already exists"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(new_name="alice2", password=None)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = None
        existing.enabled = True
        existing.uid = 5001
        existing.primary_group = None

        clash = Mock()
        clash.name = "alice2"
        clash.local_directory_service.name = "myserver_local"
        first_response = Mock()
        first_response.status_code = 200
        first_response.items = [existing]
        clash_response = Mock()
        clash_response.status_code = 200
        clash_response.items = [clash]
        blade.get_directory_services_local_users.side_effect = [
            first_response,
            clash_response,
        ]

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "target name already exists" in module.fail_json.call_args[1]["msg"]
        blade.patch_directory_services_local_users.assert_not_called()

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_refuses_to_rename_builtin(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test rename is refused on built-in users"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(
            name="Administrator", new_name="root", password=None
        )
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "Administrator"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = True
        existing.email = None
        existing.enabled = True
        existing.uid = 500
        existing.primary_group = None

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "built-in" in module.fail_json.call_args[1]["msg"]
        blade.patch_directory_services_local_users.assert_not_called()

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.LocalUserPatch")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_disables_user(
        self, mock_ansible_module, mock_get_system, mock_user_patch, mock_loose_version
    ):
        """Test disabling an existing user"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(enabled=False, password=None)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = None
        existing.enabled = True
        existing.uid = 5001
        existing.primary_group = None

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        patch_response = Mock()
        patch_response.status_code = 200
        blade.patch_directory_services_local_users.return_value = patch_response

        try:
            main()
        except SystemExit:
            pass

        blade.patch_directory_services_local_users.assert_called_once()
        mock_user_patch.assert_called_once_with(enabled=False)
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_reenable_requires_password(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test re-enabling a disabled user requires a password"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(enabled=True, password=None)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = None
        existing.enabled = False
        existing.uid = 5001
        existing.primary_group = None

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "password" in module.fail_json.call_args[1]["msg"]
        blade.patch_directory_services_local_users.assert_not_called()

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.LocalUserPatch")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_force_password_reset_patches_password(
        self, mock_ansible_module, mock_get_system, mock_user_patch, mock_loose_version
    ):
        """Test force_password_reset=true includes the password in the PATCH body"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(force_password_reset=True, password="brandnew!")
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = None
        existing.enabled = True
        existing.uid = 5001
        existing.primary_group = None

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        patch_response = Mock()
        patch_response.status_code = 200
        blade.patch_directory_services_local_users.return_value = patch_response

        try:
            main()
        except SystemExit:
            pass

        blade.patch_directory_services_local_users.assert_called_once()
        mock_user_patch.assert_called_once_with(password="brandnew!")
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_force_password_reset_requires_password(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test force_password_reset=true without a password fails cleanly"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(force_password_reset=True, password=None)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False
        existing.email = None
        existing.enabled = True
        existing.uid = 5001
        existing.primary_group = None

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "force_password_reset" in module.fail_json.call_args[1]["msg"]
        blade.patch_directory_services_local_users.assert_not_called()

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_deletes_user(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test deleting an existing user"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent", password=None)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        delete_response = Mock()
        delete_response.status_code = 200
        blade.delete_directory_services_local_users.return_value = delete_response

        try:
            main()
        except SystemExit:
            pass

        blade.delete_directory_services_local_users.assert_called_once_with(
            names=["alice"],
            local_directory_service_names=["myserver_local"],
        )
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_delete_check_mode_skips_call(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test delete reports changed but skips DELETE in check mode"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent", password=None)
        module.check_mode = True
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "alice"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = False

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        blade.delete_directory_services_local_users.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_refuses_to_delete_builtin(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test delete is refused on built-in users"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(
            state="absent", name="Administrator", password=None
        )
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        existing = Mock()
        existing.name = "Administrator"
        existing.local_directory_service.name = "myserver_local"
        existing.built_in = True

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = [existing]
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        module.fail_json.assert_called_once()
        assert "built-in" in module.fail_json.call_args[1]["msg"]
        blade.delete_directory_services_local_users.assert_not_called()

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_delete_nonexistent_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test state=absent on a nonexistent user reports changed=False"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent", name="ghost", password=None)
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_users.return_value = get_response

        try:
            main()
        except SystemExit:
            pass

        blade.delete_directory_services_local_users.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.LocalUserPost")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_create_with_groups_reconciles(
        self, mock_ansible_module, mock_get_system, mock_user_post, mock_loose_version
    ):
        """Test create-with-groups POSTs the user then reconciles memberships"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=False)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(
            primary_group="alice",
            groups=["developers", "infra"],
        )
        module.check_mode = False
        mock_ansible_module.return_value = module

        blade = Mock()
        blade.get_versions.return_value.items = ["2.24"]
        blade.get_directory_services_local_directory_services.return_value = (
            _lds_response()
        )
        mock_get_system.return_value = blade

        get_response = Mock()
        get_response.status_code = 200
        get_response.items = []
        blade.get_directory_services_local_users.return_value = get_response

        created = Mock()
        created.name = "alice"
        created.uid = 5001
        created.sid = "S-1"
        created.enabled = True
        created.primary_group = Mock()
        created.primary_group.name = "alice"

        post_response = Mock()
        post_response.status_code = 200
        post_response.items = [created]
        blade.post_directory_services_local_users.return_value = post_response

        members_current = Mock()
        members_current.status_code = 200
        members_current.items = []
        blade.get_directory_services_local_users_members.return_value = members_current

        post_members = Mock()
        post_members.status_code = 200
        blade.post_directory_services_local_users_members.return_value = post_members

        try:
            main()
        except SystemExit:
            pass

        blade.post_directory_services_local_users.assert_called_once()
        blade.post_directory_services_local_users_members.assert_called_once()
        assert module.exit_json.call_args[1]["changed"] is True

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", True)
    def test_main_fails_on_unsupported_api_version(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        """Test failure when the array API version is older than MIN_REQUIRED_API_VERSION"""
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(primary_group="alice")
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

    @patch("plugins.modules.purefb_local_user.LooseVersion")
    @patch("plugins.modules.purefb_local_user.get_system")
    @patch("plugins.modules.purefb_local_user.AnsibleModule")
    @patch("plugins.modules.purefb_local_user.HAS_PYPURECLIENT", False)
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


class TestLocalDirectoryServiceLookup:
    """The LDS is read before anything else, in a realm and at array level"""

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_get_local_ds_returns_the_lds(self, mock_message):
        """_get_local_ds returns the LDS under the realm-qualified name"""
        module = Mock()
        module.params = {"context": ""}
        blade = _array(visible_lds=[REALM_LDS])

        assert _get_local_ds(module, blade, REALM_LDS).name == REALM_LDS
        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=[REALM_LDS]
        )

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_get_local_ds_none_when_it_does_not_exist(self, mock_message):
        """_get_local_ds returns None for the array's "does not exist" answer"""
        module = Mock()
        module.params = {"context": ""}
        module.fail_json = Mock(side_effect=SystemExit)

        assert _get_local_ds(module, _array(), "myrealm::nolds") is None
        module.fail_json.assert_not_called()

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_get_local_ds_reports_a_refused_read(self, mock_message):
        """_get_local_ds fails with the array's message for any other answer"""
        module = Mock()
        module.params = {"context": ""}
        module.fail_json = Mock(side_effect=SystemExit)
        blade = Mock()
        blade.get_directory_services_local_directory_services.return_value = _error(
            "Operation not permitted.", 403
        )

        try:
            _get_local_ds(module, blade, "myserver_local")
        except SystemExit:
            pass

        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read local directory service myserver_local" in msg
        assert "Operation not permitted." in msg

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_get_user_by_another_name(self, mock_message):
        """_get_user looks up the name it is given inside the LDS"""
        module = Mock()
        module.params = {"name": "alice", "context": ""}
        blade = _array(users=[_user("alice2", REALM_LDS, "staff")])

        assert _get_user(module, blade, REALM_LDS, "alice2").name == "alice2"
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["alice2"],
            filter="local_directory_service.name='myrealm::myserver_local'",
        )
        assert _get_user(module, blade, REALM_LDS) is None

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_get_user_reports_a_refused_read(self, mock_message):
        """_get_user does not read a refused GET as "no such user" """
        module = Mock()
        module.params = {"name": "alice", "context": ""}
        module.fail_json = Mock(side_effect=SystemExit)
        blade = Mock()
        blade.get_directory_services_local_users.return_value = _error(
            "Operation not permitted. Authorization for 'get' on "
            "'directory-services/local/users' is required.",
            403,
        )

        try:
            _get_user(module, blade, "myserver_local")
        except SystemExit:
            pass

        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read local user alice" in msg
        assert "Operation not permitted." in msg

    def test_create_in_missing_lds_fails_in_both_modes(self):
        """A create in an LDS that does not exist stops before the POST"""
        for check_mode in (True, False):
            blade = _array(visible_lds=[REALM_LDS])
            module = _run(
                _base_params(
                    name="bob",
                    local_directory_service="myrealm::nolds",
                    primary_group="staff",
                    enabled=False,
                    password=None,
                ),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            msg = module.fail_json.call_args[1]["msg"]
            assert "myrealm::nolds does not exist or cannot be managed" in msg
            assert "realm::name" in msg
            assert _writes(blade) == []

    def test_update_in_hidden_lds_fails_in_both_modes(self):
        """A user the array lists from an LDS it hides is not updated"""
        for check_mode in (True, False):
            # A realm-scoped administrator: only the LDS of its realm is
            # readable, but the users of the array-level LDS are listed.
            blade = _array(
                visible_lds=[REALM_LDS],
                users=[_user("alice", "myserver_local", "staff")],
            )
            module = _run(
                _base_params(primary_group="staff", uid=2000, enabled=None),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            msg = module.fail_json.call_args[1]["msg"]
            assert "myserver_local does not exist or cannot be managed" in msg
            assert _writes(blade) == []

    def test_delete_in_hidden_lds_fails_in_both_modes(self):
        """A user the array lists from an LDS it hides is not deleted"""
        for lds in ("myserver_local", "otherrealm::myserver_local"):
            for check_mode in (True, False):
                blade = _array(
                    visible_lds=[REALM_LDS], users=[_user("alice", lds, "staff")]
                )
                module = _run(
                    _base_params(state="absent", local_directory_service=lds),
                    blade,
                    check_mode=check_mode,
                )

                module.exit_json.assert_not_called()
                msg = module.fail_json.call_args[1]["msg"]
                assert "does not exist or cannot be managed" in msg
                assert _writes(blade) == []

    def test_delete_in_missing_lds_is_noop(self):
        """Nothing is left to delete when neither the LDS nor the user exists"""
        for lds in ("myserver_local", "myrealm::nolds"):
            blade = _array(visible_lds=[REALM_LDS])
            module = _run(
                _base_params(state="absent", local_directory_service=lds), blade
            )

            module.fail_json.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is False
            assert _writes(blade) == []

    def test_refused_lds_read_is_not_absent(self):
        """A refused read of the LDS fails, also for state=absent"""
        blade = _array()
        blade.get_directory_services_local_directory_services.side_effect = None
        blade.get_directory_services_local_directory_services.return_value = _error(
            "Operation not permitted.", 403
        )
        module = _run(_base_params(state="absent"), blade)

        module.exit_json.assert_not_called()
        assert "Operation not permitted." in module.fail_json.call_args[1]["msg"]
        assert _writes(blade) == []

    def test_refused_user_read_does_not_create(self):
        """A refused read of the user is reported, not taken for "absent" """
        blade = _array(visible_lds=["myserver_local"])
        blade.get_directory_services_local_users.side_effect = None
        blade.get_directory_services_local_users.return_value = _error(
            "Operation not permitted.", 403
        )
        module = _run(_base_params(primary_group="staff"), blade)

        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read local user alice" in msg
        assert _writes(blade) == []

    def test_create_in_realm_lds(self):
        """A user of a realm LDS is created under bare user and group names"""
        blade = _array(
            visible_lds=[REALM_LDS], groups={REALM_LDS: ["staff", "developers"]}
        )
        module = _run(
            _base_params(
                name="bob",
                local_directory_service=REALM_LDS,
                primary_group="staff",
                groups=["developers"],
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == [USERS_POST, MEMBERS_POST]
        assert blade.post_directory_services_local_users.call_args[1] == {
            "names": ["bob"],
            "local_directory_service_names": [REALM_LDS],
            "local_user": {
                "enabled": True,
                "password": "s3cret!",
                "primary_group": "staff",
            },
        }
        assert blade.post_directory_services_local_users_members.call_args[1] == {
            "local_membership": ["developers"],
            "member_names": ["bob"],
            "local_directory_service_names": [REALM_LDS],
        }
        assert module.exit_json.call_args[1]["changed"] is True

    def test_delete_in_realm_lds_leaves_the_namesake_alone(self):
        """The delete names the realm LDS, not the array-level namesake"""
        blade = _array(
            visible_lds=[REALM_LDS, "myserver_local"],
            users=[
                _user("alice", REALM_LDS, "staff"),
                _user("alice", "myserver_local", "staff"),
            ],
        )
        module = _run(
            _base_params(state="absent", local_directory_service=REALM_LDS), blade
        )

        blade.delete_directory_services_local_users.assert_called_once_with(
            names=["alice"], local_directory_service_names=[REALM_LDS]
        )
        assert module.exit_json.call_args[1]["changed"] is True


class TestGroupChecks:
    """Groups that the LDS does not have stop the task before any write"""

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_require_groups_names_the_missing_group(self, mock_message):
        """_require_groups fails for a group the array does not find"""
        module = Mock()
        module.params = {"context": ""}
        module.fail_json = Mock(side_effect=SystemExit)
        blade = _array(groups={REALM_LDS: ["staff"]})

        _require_groups(module, blade, REALM_LDS, ["STAFF"])
        module.fail_json.assert_not_called()
        try:
            _require_groups(module, blade, REALM_LDS, ["staff", "myrealm::staff"])
        except SystemExit:
            pass

        msg = module.fail_json.call_args[1]["msg"]
        assert "Local group myrealm::staff does not exist" in msg
        assert "without a realm prefix" in msg

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_require_groups_leaves_a_refused_read_to_the_array(self, mock_message):
        """_require_groups only refuses on a definite "not found" """
        module = Mock()
        module.params = {"context": ""}
        module.fail_json = Mock(side_effect=SystemExit)
        blade = Mock()
        blade.get_directory_services_local_groups.return_value = _error(
            "Operation not permitted.", 403
        )

        _require_groups(module, blade, "myserver_local", ["staff"])
        module.fail_json.assert_not_called()

    def test_membership_plan_ignores_case_and_primary_groups(self):
        """_membership_plan adds the task's spelling, removes the array's"""
        module = Mock()
        module.params = {"groups": ["Developers", "infra", "STAFF", "Admins"]}

        add, remove = _membership_plan(
            module, {"developers", "staff", "old", "wheel"}, ("admins", "Wheel")
        )

        assert add == ["infra"]
        assert remove == ["old"]

    def test_create_with_missing_primary_group_fails_in_both_modes(self):
        """A create with a primary group the LDS lacks stops before the POST"""
        for check_mode in (True, False):
            blade = _array(visible_lds=[REALM_LDS], groups={REALM_LDS: ["staff"]})
            module = _run(
                _base_params(
                    local_directory_service=REALM_LDS, primary_group="myrealm::staff"
                ),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            msg = module.fail_json.call_args[1]["msg"]
            assert "Local group myrealm::staff does not exist" in msg
            assert _writes(blade) == []

    def test_create_with_missing_group_fails_before_the_post(self):
        """A create with a group the LDS lacks does not leave a user behind"""
        blade = _array(
            visible_lds=["myserver_local"], groups={"myserver_local": ["staff"]}
        )
        module = _run(_base_params(primary_group="staff", groups=["nogroup"]), blade)

        module.exit_json.assert_not_called()
        assert "Local group nogroup" in module.fail_json.call_args[1]["msg"]
        assert _writes(blade) == []

    def test_create_with_refused_group_read_is_left_to_the_array(self):
        """A group read the array refuses does not block the create"""
        blade = _array(visible_lds=["myserver_local"])
        blade.get_directory_services_local_groups.side_effect = None
        blade.get_directory_services_local_groups.return_value = _error(
            "Operation not permitted.", 403
        )
        module = _run(_base_params(primary_group="staff"), blade)

        module.fail_json.assert_not_called()
        assert _writes(blade) == [USERS_POST]

    def test_update_with_missing_group_fails_before_any_write(self):
        """An update whose groups the LDS lacks sends nothing, PATCH included"""
        for check_mode in (True, False):
            blade = _array(
                visible_lds=["myserver_local"],
                users=[_user("alice", "myserver_local", "staff")],
                groups={"myserver_local": ["staff"]},
                memberships={
                    ("myserver_local", "alice"): [_edge("staff", primary=True)]
                },
            )
            module = _run(
                _base_params(
                    primary_group="staff",
                    groups=["nogroup"],
                    email="alice@example.com",
                    enabled=None,
                ),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            assert "Local group nogroup" in module.fail_json.call_args[1]["msg"]
            assert _writes(blade) == []

    def test_groups_in_another_spelling_are_no_change(self):
        """A group named in another letter case is the membership the user has"""
        blade = _array(
            visible_lds=[REALM_LDS],
            users=[_user("alice", REALM_LDS, "staff")],
            groups={REALM_LDS: ["staff", "developers"]},
            memberships={
                (REALM_LDS, "alice"): [
                    _edge("staff", primary=True),
                    _edge("developers"),
                ]
            },
        )
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="staff",
                groups=["Developers"],
                enabled=None,
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False


class TestPrimaryGroupChange:
    """The module makes the user a member of a new primary group first"""

    def _blade(self, edges, primary_group="staff", lds=REALM_LDS):
        return _array(
            visible_lds=[lds],
            users=[_user("alice", lds, primary_group)],
            groups={lds: ["staff", "admins", "developers", "old"]},
            memberships={(lds, "alice"): edges},
        )

    def test_membership_is_added_before_the_patch(self):
        """A new primary group the user is not in is added, then set"""
        blade = self._blade([_edge("staff", primary=True)])
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="admins",
                enabled=None,
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == [MEMBERS_POST, USERS_PATCH]
        assert blade.post_directory_services_local_users_members.call_args[1] == {
            "local_membership": ["admins"],
            "member_names": ["alice"],
            "local_directory_service_names": [REALM_LDS],
        }
        assert blade.patch_directory_services_local_users.call_args[1] == {
            "names": ["alice"],
            "local_directory_service_names": [REALM_LDS],
            "local_user": {"primary_group": "admins"},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    def test_array_level_lds(self):
        """The same on an array-level LDS"""
        blade = self._blade([_edge("staff", primary=True)], lds="myserver_local")
        module = _run(_base_params(primary_group="admins", enabled=None), blade)

        assert _writes(blade) == [MEMBERS_POST, USERS_PATCH]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["local_directory_service_names"] == ["myserver_local"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_check_mode_sends_nothing(self):
        """Check mode predicts the change and sends no write"""
        blade = self._blade([_edge("staff", primary=True)])
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="admins",
                enabled=None,
            ),
            blade,
            check_mode=True,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is True

    def test_missing_group_fails_in_both_modes(self):
        """A primary group the LDS lacks is refused before any write"""
        for check_mode in (True, False):
            blade = self._blade([_edge("staff", primary=True)])
            module = _run(
                _base_params(
                    local_directory_service=REALM_LDS,
                    primary_group="nogroup",
                    enabled=None,
                ),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            assert "Local group nogroup" in module.fail_json.call_args[1]["msg"]
            assert _writes(blade) == []

    def test_existing_membership_is_not_added_again(self):
        """A new primary group the user is already in needs the PATCH only"""
        blade = self._blade([_edge("staff", primary=True), _edge("admins")])
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="admins",
                enabled=None,
            ),
            blade,
        )

        assert _writes(blade) == [USERS_PATCH]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_groups_converge_in_one_run(self):
        """With groups set, the former primary group goes in the same run"""
        blade = self._blade([_edge("staff", primary=True), _edge("old")])
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="admins",
                groups=["admins", "developers"],
                enabled=None,
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == [
            MEMBERS_POST,
            MEMBERS_DELETE,
            USERS_PATCH,
            MEMBERS_DELETE,
        ]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["local_membership"] == ["developers", "admins"]
        deletes = blade.delete_directory_services_local_users_members.call_args_list
        assert [call[1]["group_names"] for call in deletes] == [["old"], ["staff"]]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_second_run_is_unchanged(self):
        """The state the first run leaves is the state the task asks for"""
        blade = self._blade(
            [_edge("admins", primary=True), _edge("developers")],
            primary_group="admins",
        )
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="admins",
                groups=["admins", "developers"],
                enabled=None,
            ),
            blade,
        )

        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False

    def test_former_primary_group_is_kept_when_listed(self):
        """The former primary group stays when groups lists it"""
        blade = self._blade([_edge("staff", primary=True)])
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="admins",
                groups=["Staff"],
                enabled=None,
            ),
            blade,
        )

        assert _writes(blade) == [MEMBERS_POST, USERS_PATCH]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["local_membership"] == ["admins"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_former_primary_group_is_kept_without_groups(self):
        """Without groups the module leaves the former primary group alone"""
        blade = self._blade([_edge("staff", primary=True), _edge("admins")])
        _run(
            _base_params(
                local_directory_service=REALM_LDS,
                primary_group="admins",
                enabled=None,
            ),
            blade,
        )

        blade.delete_directory_services_local_users_members.assert_not_called()

    def test_another_spelling_is_no_change(self):
        """The current primary group in another letter case is not a change"""
        blade = self._blade([_edge("staff", primary=True)])
        module = _run(
            _base_params(
                local_directory_service=REALM_LDS, primary_group="STAFF", enabled=None
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False


class TestRenameIdempotency:
    """A rename that has already happened continues with the renamed user"""

    def _params(self, **overrides):
        # The form of the module's own rename example: no password, no enabled
        params = _base_params(
            new_name="alice2",
            local_directory_service=REALM_LDS,
            primary_group="staff",
            enabled=None,
            password=None,
        )
        params.update(overrides)
        return params

    def _renamed(self, **fields):
        return _array(
            visible_lds=[REALM_LDS],
            users=[_user("alice2", REALM_LDS, "staff", **fields)],
            groups={REALM_LDS: ["staff", "developers"]},
            memberships={(REALM_LDS, "alice2"): [_edge("staff", primary=True)]},
        )

    def test_second_run_is_unchanged(self):
        """The rename task run again finds the renamed user and changes nothing"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(self._params(), blade, check_mode=check_mode)

            module.fail_json.assert_not_called()
            assert _writes(blade) == []
            assert module.exit_json.call_args[1]["changed"] is False

    def test_second_run_does_not_recreate_the_old_name(self):
        """Other options are applied to the renamed user, nothing is created"""
        blade = self._renamed(enabled=True)
        module = _run(self._params(enabled=False, email="a2@example.com"), blade)

        module.fail_json.assert_not_called()
        assert _writes(blade) == [USERS_PATCH]
        assert blade.patch_directory_services_local_users.call_args[1] == {
            "names": ["alice2"],
            "local_directory_service_names": [REALM_LDS],
            "local_user": {"email": "a2@example.com", "enabled": False},
        }
        assert module.exit_json.call_args[1]["changed"] is True

    def test_second_run_reconciles_groups_of_the_renamed_user(self):
        """Memberships are read and written under the new name"""
        blade = self._renamed()
        module = _run(self._params(groups=["developers"]), blade)

        assert _writes(blade) == [MEMBERS_POST]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["member_names"] == ["alice2"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_rename_then_memberships_use_the_new_name(self):
        """The first run renames, then writes memberships under the new name"""
        blade = _array(
            visible_lds=[REALM_LDS],
            users=[_user("alice", REALM_LDS, "staff")],
            groups={REALM_LDS: ["staff", "developers"]},
            memberships={(REALM_LDS, "alice"): [_edge("staff", primary=True)]},
        )
        module = _run(self._params(groups=["developers"]), blade)

        assert _writes(blade) == [USERS_PATCH, MEMBERS_POST]
        patched = blade.patch_directory_services_local_users.call_args[1]
        assert patched["names"] == ["alice"]
        assert patched["local_user"] == {"name": "alice2"}
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["member_names"] == ["alice2"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_another_spelling_of_the_name_is_no_rename(self):
        """The array keeps the stored spelling, so the module asks for nothing"""
        blade = _array(
            visible_lds=[REALM_LDS], users=[_user("alice", REALM_LDS, "staff")]
        )
        module = _run(self._params(new_name="ALICE"), blade)

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False

    def test_both_names_exist_fails(self):
        """A rename onto another user of the LDS is refused"""
        blade = _array(
            visible_lds=[REALM_LDS],
            users=[
                _user("alice", REALM_LDS, "staff"),
                _user("alice2", REALM_LDS, "staff"),
            ],
        )
        module = _run(self._params(), blade)

        assert "target name already exists" in module.fail_json.call_args[1]["msg"]
        assert _writes(blade) == []

    def test_namesake_in_another_lds_is_not_the_renamed_user(self):
        """A user called new_name in another LDS does not end the rename"""
        blade = _array(
            visible_lds=[REALM_LDS, "myserver_local"],
            users=[
                _user("alice", REALM_LDS, "staff"),
                _user("alice2", "myserver_local", "staff"),
            ],
        )
        module = _run(self._params(), blade)

        module.fail_json.assert_not_called()
        assert _writes(blade) == [USERS_PATCH]
        patched = blade.patch_directory_services_local_users.call_args[1]
        assert patched["local_directory_service_names"] == [REALM_LDS]
        assert patched["local_user"] == {"name": "alice2"}

    def test_neither_name_exists_creates_new_name(self):
        """A user that does not exist yet is created as new_name, in one request"""
        blade = _array(visible_lds=[REALM_LDS], groups={REALM_LDS: ["staff"]})
        module = _run(self._params(enabled=False), blade)

        assert _writes(blade) == [USERS_POST]
        created = blade.post_directory_services_local_users.call_args[1]
        assert created["names"] == ["alice2"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_absent_does_not_follow_new_name(self):
        """state=absent deletes name only; the renamed user is left alone"""
        blade = self._renamed()
        module = _run(self._params(state="absent"), blade)

        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False


class TestOneNamePerTask:
    """The array reads a comma as a separator of names; a task names one object"""

    def _two_users(self):
        return _array(
            visible_lds=[REALM_LDS, "myserver_local"],
            users=[
                _user("alice", REALM_LDS, "staff"),
                _user("bob", REALM_LDS, "staff"),
            ],
            groups={REALM_LDS: ["staff", "developers"]},
            memberships={
                (REALM_LDS, "alice"): [_edge("staff", primary=True)],
                (REALM_LDS, "bob"): [_edge("staff", primary=True)],
            },
        )

    def test_name_with_a_comma_is_refused_before_any_request(self):
        """Two users are never updated through one name"""
        for check_mode in (True, False):
            blade = self._two_users()
            module = _run(
                _base_params(
                    name="alice,bob",
                    local_directory_service=REALM_LDS,
                    primary_group="staff",
                    email="both@example.com",
                ),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            msg = module.fail_json.call_args[1]["msg"]
            assert "name alice,bob is not valid" in msg
            assert "comma" in msg
            assert _writes(blade) == []
            blade.get_directory_services_local_directory_services.assert_not_called()
            blade.get_directory_services_local_users.assert_not_called()

    def test_new_name_with_a_comma_is_refused(self):
        """The users of a list of names are not taken for the renamed user"""
        for check_mode in (True, False):
            blade = self._two_users()
            module = _run(
                _base_params(
                    name="carol",
                    new_name="alice,bob",
                    local_directory_service=REALM_LDS,
                    primary_group="staff",
                    email="both@example.com",
                    enabled=None,
                    password=None,
                ),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            msg = module.fail_json.call_args[1]["msg"]
            assert "new_name alice,bob is not valid" in msg
            assert _writes(blade) == []

    def test_new_name_is_ignored_for_absent(self):
        """state=absent does not use new_name, so it is not checked either"""
        blade = self._two_users()
        module = _run(
            _base_params(
                name="alice",
                new_name="carol,dave",
                state="absent",
                local_directory_service=REALM_LDS,
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == [USERS_DELETE]
        deleted = blade.delete_directory_services_local_users.call_args[1]
        assert deleted["names"] == ["alice"]

    def test_lds_with_a_comma_is_refused(self):
        """Two LDSes are never addressed through one name"""
        blade = self._two_users()
        module = _run(
            _base_params(
                name="carol",
                local_directory_service=REALM_LDS + ",myserver_local",
                primary_group="staff",
                enabled=False,
                password=None,
            ),
            blade,
        )

        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "local_directory_service" in msg and "is not valid" in msg
        assert _writes(blade) == []
        blade.get_directory_services_local_directory_services.assert_not_called()

    def test_group_names_with_a_comma_or_empty_are_refused(self):
        """A group reference that the array cannot resolve stops both modes"""
        cases = [
            (
                dict(primary_group="staff,developers"),
                "primary_group staff,developers is not valid",
            ),
            (
                dict(primary_group="staff", groups=["developers,staff"]),
                "groups developers,staff is not valid",
            ),
            (
                dict(primary_group="staff", groups=["developers", " "]),
                "groups cannot hold an empty group name",
            ),
            (dict(primary_group=""), "primary_group cannot hold an empty group name"),
        ]
        for check_mode in (True, False):
            for overrides, expected in cases:
                blade = self._two_users()
                module = _run(
                    _base_params(
                        name="alice", local_directory_service=REALM_LDS, **overrides
                    ),
                    blade,
                    check_mode=check_mode,
                )

                module.exit_json.assert_not_called()
                assert expected in module.fail_json.call_args[1]["msg"]
                assert _writes(blade) == []

    def test_blank_name_fails_with_the_arrays_message(self):
        """The array refuses the lookup of a blank name; nothing is created"""
        blade = self._two_users()
        module = _run(
            _base_params(
                name="",
                local_directory_service=REALM_LDS,
                primary_group="staff",
                enabled=False,
                password=None,
            ),
            blade,
        )

        module.exit_json.assert_not_called()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read local user" in msg
        assert "Missing or invalid parameter." in msg
        assert _writes(blade) == []

    def test_built_in_user_is_not_taken_for_the_renamed_user(self):
        """No rename ends in a built-in user, so the task does not continue with it"""
        for check_mode in (True, False):
            blade = _array(
                visible_lds=[REALM_LDS],
                users=[
                    _user(
                        "Administrator",
                        REALM_LDS,
                        "Administrators",
                        built_in=True,
                        enabled=True,
                    )
                ],
                groups={REALM_LDS: ["Administrators", "developers"]},
                memberships={
                    (REALM_LDS, "Administrator"): [
                        _edge("Administrators", primary=True)
                    ]
                },
            )
            module = _run(
                _base_params(
                    name="carol",
                    new_name="Administrator",
                    local_directory_service=REALM_LDS,
                    primary_group="Administrators",
                    groups=["developers"],
                    enabled=None,
                    password=None,
                ),
                blade,
                check_mode=check_mode,
            )

            module.exit_json.assert_not_called()
            msg = module.fail_json.call_args[1]["msg"]
            assert "carol does not exist and Administrator is a built-in user" in msg
            assert _writes(blade) == []

    @patch(MODULE + "get_error_message", side_effect=_message)
    def test_get_user_never_picks_one_of_several(self, mock_message):
        """An answer that holds more than one user is not narrowed to the first"""
        module = Mock()
        module.params = {"name": "alice", "context": ""}
        module.fail_json = Mock(side_effect=SystemExit)
        blade = Mock()
        blade.get_directory_services_local_users.return_value = _ok(
            [_user("alice", REALM_LDS, "staff"), _user("bob", REALM_LDS, "staff")]
        )

        try:
            _get_user(module, blade, REALM_LDS)
        except SystemExit:
            pass

        msg = module.fail_json.call_args[1]["msg"]
        assert "matches 2 local users" in msg
        assert REALM_LDS in msg

    def test_absent_in_an_lds_the_array_does_not_show_says_why(self):
        """The unchanged delete names the realm form of the LDS name"""
        for check_mode in (True, False):
            blade = self._two_users()
            module = _run(
                _base_params(
                    name="alice",
                    state="absent",
                    local_directory_service="nolds",
                ),
                blade,
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            result = module.exit_json.call_args[1]
            assert result["changed"] is False
            assert "nolds does not exist or cannot be managed" in result["msg"]
            assert "realm::name" in result["msg"]
            assert _writes(blade) == []


class TestRenameRerunWarning:
    """A warning when the user taken for the renamed one is changed by the task"""

    TAKEN = (
        "Local user alice does not exist in local directory service {0}. "
        "Local user alice2 was taken for the user that an earlier run renamed, "
        "and the other options of the task apply to it."
    )
    IN_REALM = TAKEN.format(REALM_LDS)
    AT_ARRAY_LEVEL = TAKEN.format("myserver_local")

    def _params(self, lds=REALM_LDS, **overrides):
        params = _base_params(
            new_name="alice2",
            local_directory_service=lds,
            primary_group="staff",
            enabled=None,
            password=None,
        )
        params.update(overrides)
        return params

    def _renamed(self, lds=REALM_LDS, **fields):
        """Only alice2 exists, with a namesake in the other LDS"""
        other = "myserver_local" if lds == REALM_LDS else REALM_LDS
        return _array(
            visible_lds=[lds, other],
            users=[
                _user("alice2", lds, "staff", **fields),
                _user("alice2", other, "staff"),
            ],
            groups={lds: ["staff", "developers"], other: ["staff"]},
            memberships={
                (lds, "alice2"): [_edge("staff", primary=True)],
                (other, "alice2"): [_edge("staff", primary=True)],
            },
        )

    def test_second_run_that_changes_nothing_gives_no_warning(self):
        """A rename task that stays in the playbook does not warn on every run"""
        for check_mode in (True, False):
            blade = self._renamed(email="a2@example.com", uid=2000)
            module = _run(
                self._params(email="a2@example.com", uid=2000, groups=[]),
                blade,
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            assert _warnings(module) == []
            assert module.exit_json.call_args[1]["changed"] is False
            assert _writes(blade) == []

    def test_second_run_that_changes_the_user_warns(self):
        """An option applied to the user under new_name comes with the warning"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(email="a2@example.com"), blade, check_mode=check_mode
            )

            module.fail_json.assert_not_called()
            assert _warnings(module) == [self.IN_REALM]
            assert module.exit_json.call_args[1]["changed"] is True
            assert _writes(blade) == ([] if check_mode else [USERS_PATCH])

    def test_array_level_lds(self):
        """The same holds for an LDS that is not in a realm"""
        for check_mode in (True, False):
            blade = self._renamed(lds="myserver_local")
            module = _run(
                self._params(lds="myserver_local", uid=2000),
                blade,
                check_mode=check_mode,
            )

            assert _warnings(module) == [self.AT_ARRAY_LEVEL]
            assert module.exit_json.call_args[1]["changed"] is True
            if not check_mode:
                patched = blade.patch_directory_services_local_users.call_args[1]
                assert patched["names"] == ["alice2"]
                assert patched["local_directory_service_names"] == ["myserver_local"]
                assert patched["local_user"] == {"uid": 2000}

    def test_second_run_that_changes_the_memberships_warns(self):
        """Memberships and the primary group of the user under new_name follow the task"""
        cases = [
            (dict(groups=["developers"]), [MEMBERS_POST]),
            (dict(primary_group="developers"), [MEMBERS_POST, USERS_PATCH]),
        ]
        for overrides, writes in cases:
            for check_mode in (True, False):
                blade = self._renamed()
                module = _run(self._params(**overrides), blade, check_mode=check_mode)

                assert _warnings(module) == [self.IN_REALM]
                assert module.exit_json.call_args[1]["changed"] is True
                assert _writes(blade) == ([] if check_mode else writes)

    def test_warning_names_the_stored_spelling(self):
        """The user is named as the array stores it, not as the task spells it"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(name="ALICE", new_name="ALICE2", uid=2000),
                blade,
                check_mode=check_mode,
            )

            assert _warnings(module) == [
                "Local user ALICE does not exist in local directory service "
                + REALM_LDS
                + ". Local user alice2 was taken for the user that an earlier run "
                "renamed, and the other options of the task apply to it."
            ]
            assert module.exit_json.call_args[1]["changed"] is True
            assert _writes(blade) == ([] if check_mode else [USERS_PATCH])

    def test_write_the_array_refuses_gives_no_warning(self):
        """The warning follows the writes, so a refused one fails without it"""
        blade = self._renamed()
        # The membership was added by someone else after it was read
        blade.post_directory_services_local_users_members.return_value = _error(
            "Local membership already exists."
        )
        module = _run(self._params(groups=["developers"]), blade)

        assert _warnings(module) == []
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to add group memberships" in msg
        assert "for user alice2" in msg
        assert "Local membership already exists." in msg
        module.exit_json.assert_not_called()

    def test_forced_password_alone_gives_no_warning(self):
        """A password is set on every run, which is no change the task can see"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(password="s3cret!", force_password_reset=True),
                blade,
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            assert _warnings(module) == []
            assert module.exit_json.call_args[1]["changed"] is True
            assert _writes(blade) == ([] if check_mode else [USERS_PATCH])
            if not check_mode:
                patched = blade.patch_directory_services_local_users.call_args[1]
                assert patched["names"] == ["alice2"]
                assert patched["local_user"] == {"password": "s3cret!"}

    def test_forced_password_with_another_change_warns_once(self):
        """The warning comes from the option that changes the user, once"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(password="s3cret!", force_password_reset=True, uid=2000),
                blade,
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            assert _warnings(module) == [self.IN_REALM]
            assert "s3cret!" not in _warnings(module)[0]
            assert module.exit_json.call_args[1]["changed"] is True
            if not check_mode:
                patched = blade.patch_directory_services_local_users.call_args[1]
                assert patched["local_user"] == {"password": "s3cret!", "uid": 2000}

    def test_enabling_the_user_warns(self):
        """Enabling a disabled user is a change, with the password it needs"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(enabled=True, password="s3cret!"),
                blade,
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            assert _warnings(module) == [self.IN_REALM]
            assert module.exit_json.call_args[1]["changed"] is True
            if not check_mode:
                patched = blade.patch_directory_services_local_users.call_args[1]
                assert patched["local_user"] == {"enabled": True, "password": "s3cret!"}

    def test_password_without_force_changes_nothing(self):
        """A password alone is not applied to an existing user and does not warn"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(password="s3cret!"), blade, check_mode=check_mode
            )

            module.fail_json.assert_not_called()
            assert _warnings(module) == []
            assert module.exit_json.call_args[1]["changed"] is False
            assert _writes(blade) == []

    def test_enabling_without_a_password_is_refused_without_warning(self):
        """The refusal comes before any write and carries no warning"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(enabled=True, email="a2@example.com"),
                blade,
                check_mode=check_mode,
            )

            assert "'password' is required to enable local user alice2" in (
                module.fail_json.call_args[1]["msg"]
            )
            assert _warnings(module) == []
            assert _writes(blade) == []

    def test_task_that_stops_before_a_change_gives_no_warning(self):
        """A group the LDS does not have fails the task; nothing was changed"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(
                self._params(groups=["nogroup"], email="a2@example.com"),
                blade,
                check_mode=check_mode,
            )

            assert "Local group nogroup does not exist" in (
                module.fail_json.call_args[1]["msg"]
            )
            assert _warnings(module) == []
            assert _writes(blade) == []

    def test_refusals_give_no_warning(self):
        """A built-in user, or two different users, are not taken for a renamed one"""
        builtin = _array(
            visible_lds=[REALM_LDS],
            users=[_user("alice2", REALM_LDS, "staff", built_in=True)],
        )
        both = _array(
            visible_lds=[REALM_LDS],
            users=[
                _user("alice", REALM_LDS, "staff"),
                _user("alice2", REALM_LDS, "staff"),
            ],
        )
        for blade, expected in (
            (builtin, "alice2 is a built-in user"),
            (both, "target name already exists"),
        ):
            for check_mode in (True, False):
                module = _run(self._params(), blade, check_mode=check_mode)

                assert expected in module.fail_json.call_args[1]["msg"]
                assert _warnings(module) == []
                assert _writes(blade) == []

    def test_another_spelling_of_the_name_gives_no_warning(self):
        """new_name in another letter case of an existing name is no rename"""
        blade = _array(
            visible_lds=[REALM_LDS],
            users=[_user("alice", REALM_LDS, "staff")],
            memberships={(REALM_LDS, "alice"): [_edge("staff", primary=True)]},
        )
        module = _run(self._params(new_name="ALICE"), blade)

        module.fail_json.assert_not_called()
        assert _warnings(module) == []
        assert module.exit_json.call_args[1]["changed"] is False

    def test_rename_itself_gives_no_warning(self):
        """A rename with other options in the same task is the user of the task"""
        for check_mode in (True, False):
            blade = _array(
                visible_lds=[REALM_LDS],
                users=[_user("alice", REALM_LDS, "staff")],
                groups={REALM_LDS: ["staff", "developers"]},
                memberships={(REALM_LDS, "alice"): [_edge("staff", primary=True)]},
            )
            module = _run(
                self._params(email="a2@example.com", groups=["developers"]),
                blade,
                check_mode=check_mode,
            )

            module.fail_json.assert_not_called()
            assert _warnings(module) == []
            assert module.exit_json.call_args[1]["changed"] is True
            assert _writes(blade) == ([] if check_mode else [USERS_PATCH, MEMBERS_POST])

    def test_task_without_new_name_gives_no_warning(self):
        """An update, a create and a delete without new_name never warn"""
        cases = [
            (dict(name="alice2", email="a2@example.com"), [USERS_PATCH]),
            (dict(name="alice", enabled=False), [USERS_POST]),
            (dict(name="alice2", state="absent"), [USERS_DELETE]),
        ]
        for overrides, writes in cases:
            blade = self._renamed()
            module = _run(self._params(new_name=None, **overrides), blade)

            module.fail_json.assert_not_called()
            assert _warnings(module) == []
            assert _writes(blade) == writes

    def test_absent_gives_no_warning(self):
        """state=absent does not follow new_name, so no user is taken for another"""
        for check_mode in (True, False):
            blade = self._renamed()
            module = _run(self._params(state="absent"), blade, check_mode=check_mode)

            assert _warnings(module) == []
            assert module.exit_json.call_args[1]["changed"] is False
            assert _writes(blade) == []

    def test_create_under_new_name_gives_no_warning(self):
        """With neither name in the LDS the user is created as new_name"""
        blade = _array(
            visible_lds=[REALM_LDS, "myserver_local"],
            users=[_user("alice2", "myserver_local", "staff")],
            groups={REALM_LDS: ["staff"]},
        )
        module = _run(self._params(enabled=False), blade)

        assert _warnings(module) == []
        assert _writes(blade) == [USERS_POST]
        created = blade.post_directory_services_local_users.call_args[1]
        assert created["names"] == ["alice2"]


# ---------------------------------------------------------------------------
# A removing task for what is not, or cannot be, there reports no change. The
# client below keeps the users it is given and answers as the array does: a
# comma separates names and an empty entry is dropped, a * is no pattern, a
# delete of a list of users that all exist removes every one of them, names
# match without regard to case and to blanks around them, and the filter on
# the LDS matches its name only without blanks around it.
# ---------------------------------------------------------------------------

MOD = MODULE.rstrip(".")
USER_GONE = "Local user does not exist."
USER_NAME_RULE = (
    "User name is not valid. User must be between 1 and 20 characters and "
    'cannot contain /\\[]:;|=,+*?<>"@'
)
NOT_IN_FLEET = "Cannot find array in fleet"
# The reasons the name check of the collection gives in its warning.
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL_CHARACTER = "it holds a control character"
# Values that no user and no LDS can have as its name, with the reason.
NO_NAMES = [
    ("alice,bob", LIST_OR_PATTERN),
    ("alice,", LIST_OR_PATTERN),
    (",alice", LIST_OR_PATTERN),
    ("ali*", LIST_OR_PATTERN),
    ("*", LIST_OR_PATTERN),
    ("", EMPTY),
    ("  ", EMPTY),
    ("alice\nbob", CONTROL_CHARACTER),
]
NO_LDS_NAMES = [
    ("myserver_local," + REALM_LDS, LIST_OR_PATTERN),
    ("myserver_local,", LIST_OR_PATTERN),
    (",myserver_local", LIST_OR_PATTERN),
    ("myserver*", LIST_OR_PATTERN),
    ("*", LIST_OR_PATTERN),
    ("", EMPTY),
    ("  ", EMPTY),
    ("myserver_local\n" + REALM_LDS, CONTROL_CHARACTER),
]
TWO_USERS = [("myserver_local", "alice"), ("myserver_local", "bob")]


def _names(values):
    """The names a request addresses: lower case, no blanks around them"""
    return [name.strip().lower() for name in ",".join(values).split(",") if name]


def _keeping_array(lds=("myserver_local",), users=None, groups=None, hidden=()):
    """A client that keeps its users and answers a request as the array does.

    ``users`` are (LDS, user) pairs or users made with _user(), TWO_USERS
    when not given, ``groups`` is {LDS: [group names]} and ``hidden`` names
    the LDSes the array does not show to the caller although it lists their
    users. ``blade.users`` holds the users that are left.
    """
    users = TWO_USERS if users is None else users
    blade = Mock()
    blade.get_fleets.return_value = _ok([])
    known = dict((name.lower(), name) for name in lds)
    groups = dict((name.lower(), names) for name, names in (groups or {}).items())
    kept = {}
    for user in users:
        if isinstance(user, tuple):
            user = _user(user[1], user[0], "staff")
        kept[(user.local_directory_service.name.lower(), user.name.lower())] = user
    memberships = {}

    def filtered(kwargs):
        # a filter compares the name as it is written: no blanks are dropped
        return kwargs["filter"].partition("='")[2][:-1].lower()

    def get_lds(names, **kwargs):
        wanted = _names(names)
        if not wanted:
            return _error("Missing or invalid parameter.")
        if [name for name in wanted if name not in known or name in hidden]:
            return _error("Local directory service does not exist.")
        return _ok([_ref(known[name]) for name in wanted])

    def get_users(names, **kwargs):
        wanted = _names(names)
        if not wanted:
            return _error("Missing or invalid parameter.")
        found = [
            kept[(filtered(kwargs), name)]
            for name in wanted
            if (filtered(kwargs), name) in kept
        ]
        return _ok(found) if found else _error("Local user was not found.")

    def get_groups(names, **kwargs):
        found = [
            _ref(group)
            for group in groups.get(filtered(kwargs), [])
            if group.lower() in _names(names)
        ]
        return _ok(found) if found else _error("Local group was not found.")

    def get_members(member_names, **kwargs):
        key = (filtered(kwargs), _names(member_names)[0])
        return _ok([_edge(group) for group in memberships.get(key, [])])

    def post_users(names, local_directory_service_names, local_user, **kwargs):
        owner = _names(local_directory_service_names)[0]
        if "*" in names[0] or "," in names[0]:
            return _error(USER_NAME_RULE)
        if (owner, _names(names)[0]) in kept:
            return _error("Local user already exists.")
        user = _user(names[0], known[owner], local_user["primary_group"])
        kept[(owner, _names(names)[0])] = user
        return _ok([user])

    def post_members(member_names, local_directory_service_names, **kwargs):
        key = (_names(local_directory_service_names)[0], _names(member_names)[0])
        if key not in kept:
            return _error(USER_GONE)
        memberships.setdefault(key, []).extend(kwargs["local_membership"])
        return _ok([])

    def delete_users(names, local_directory_service_names, **kwargs):
        owners = _names(local_directory_service_names)
        if len(owners) != 1 or owners[0] not in known:
            return _error("Local directory service does not exist.")
        wanted = _names(names)
        if [name for name in wanted if "*" in name]:
            return _error(USER_NAME_RULE)
        if not wanted or [name for name in wanted if (owners[0], name) not in kept]:
            return _error(USER_GONE)
        for name in wanted:
            del kept[(owners[0], name)]
        return _ok([])

    blade.get_directory_services_local_directory_services.side_effect = get_lds
    blade.get_directory_services_local_users.side_effect = get_users
    blade.get_directory_services_local_groups.side_effect = get_groups
    blade.get_directory_services_local_users_members.side_effect = get_members
    blade.post_directory_services_local_users.side_effect = post_users
    blade.post_directory_services_local_users_members.side_effect = post_members
    blade.delete_directory_services_local_users.side_effect = delete_users
    for write in (USERS_PATCH, MEMBERS_DELETE):
        getattr(blade, write).return_value = _ok([])
    blade.users = kept
    blade.memberships = memberships
    return blade


def _left(blade):
    """The users the array still has, as (LDS, user) in the stored spelling"""
    return sorted(
        (user.local_directory_service.name, user.name) for user in blade.users.values()
    )


def _absent(**overrides):
    """A task that removes: nothing but the names is given"""
    params = _base_params(state="absent", enabled=None, password=None)
    params.update(overrides)
    return params


class TestAbsentNamesNoUserCanHave:
    """state=absent with a name that no user, or no LDS, can have"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "one_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, reason", NO_NAMES)
    def test_name_of_no_user_ends_the_removal_unchanged(self, name, reason, check_mode):
        blade = _keeping_array()
        module, get_system = _run_with_login(
            _absent(name=name), blade, check_mode=check_mode
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _warnings(module) == [
            "name {0!r} is not the name of one object: {1}. "
            "Nothing was removed.".format(name, reason)
        ]
        get_system.assert_not_called()
        assert blade.mock_calls == []
        assert _left(blade) == TWO_USERS

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("lds, reason", NO_LDS_NAMES)
    def test_name_of_no_lds_ends_the_removal_unchanged(self, lds, reason, check_mode):
        blade = _keeping_array(lds=["myserver_local", REALM_LDS])
        module, get_system = _run_with_login(
            _absent(local_directory_service=lds), blade, check_mode=check_mode
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _warnings(module) == [
            "local_directory_service {0!r} is not the name of one object: {1}. "
            "Nothing was removed.".format(lds, reason)
        ]
        get_system.assert_not_called()
        assert blade.mock_calls == []
        assert _left(blade) == TWO_USERS

    def test_one_warning_when_neither_value_is_a_name(self):
        blade = _keeping_array()
        module = _run(_absent(name="alice,bob", local_directory_service="*"), blade)

        module.exit_json.assert_called_once_with(changed=False)
        assert len(_warnings(module)) == 1
        assert _warnings(module)[0].startswith("local_directory_service '*'")

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("lds", ["myserver_local", REALM_LDS, "nolds"])
    @pytest.mark.parametrize("name", ["myrealm::alice", "::alice", "a::b::c"])
    def test_realm_prefix_in_name_ends_the_removal_unchanged(
        self, name, lds, check_mode
    ):
        """No user has such a name, so there is none to delete"""
        users = [("myserver_local", "alice"), (REALM_LDS, "alice")]
        blade = _keeping_array(lds=["myserver_local", REALM_LDS], users=users)
        module, get_system = _run_with_login(
            _absent(name=name, local_directory_service=lds),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _warnings(module) == [
            "name {0!r} is not the name of a local user: a local user is "
            "named without a realm prefix, the realm is part of "
            "local_directory_service. Nothing was removed.".format(name)
        ]
        get_system.assert_not_called()
        assert blade.mock_calls == []
        assert _left(blade) == sorted(users)

    @pytest.mark.parametrize(
        "name, lds, start",
        [
            ("myrealm::alice", "*", "local_directory_service '*'"),
            ("myrealm::alice,bob", REALM_LDS, "name 'myrealm::alice,bob'"),
            ("myrealm::ali*", REALM_LDS, "name 'myrealm::ali*'"),
        ],
    )
    def test_one_warning_for_a_realm_prefix_next_to_another_reason(
        self, name, lds, start
    ):
        blade = _keeping_array(lds=["myserver_local", REALM_LDS])
        module = _run(_absent(name=name, local_directory_service=lds), blade)

        module.exit_json.assert_called_once_with(changed=False)
        assert len(_warnings(module)) == 1
        assert _warnings(module)[0].startswith(start + " is not the name of one object")
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_prefix_in_name_is_left_to_the_array_when_not_removing(
        self, check_mode
    ):
        blade = _keeping_array(
            lds=["myserver_local", REALM_LDS], groups={REALM_LDS: ["staff"]}
        )
        module, get_system = _run_with_login(
            _base_params(
                name="myrealm::alice",
                local_directory_service=REALM_LDS,
                primary_group="staff",
            ),
            blade,
            check_mode=check_mode,
        )

        assert _warnings(module) == []
        get_system.assert_called_once()
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["myrealm::alice"],
            filter="local_directory_service.name='{0}'".format(REALM_LDS),
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["alice,bob", "ali*", "*", ""])
    def test_only_a_removing_task_is_settled_by_its_name(self, name, check_mode):
        blade = _keeping_array(groups={"myserver_local": ["staff"]})
        module, get_system = _run_with_login(
            _base_params(name=name, primary_group="staff"),
            blade,
            check_mode=check_mode,
        )

        assert _warnings(module) == []
        get_system.assert_called_once()
        assert _left(blade) == TWO_USERS

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_options_that_name_nothing_to_remove_are_not_looked_at(self, check_mode):
        blade = _keeping_array()
        module = _run(
            _absent(
                new_name="carol,dave*",
                primary_group="staff,developers",
                groups=["developers,staff", "*", ""],
            ),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _warnings(module) == []
        assert _left(blade) == (TWO_USERS if check_mode else TWO_USERS[1:])


class TestAbsentUser:
    """state=absent deletes the one user the task names, or nothing"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["carol", "CAROL", " carol ", "ali"])
    def test_missing_user_is_unchanged_without_a_warning(self, name, check_mode):
        blade = _keeping_array()
        module = _run(_absent(name=name), blade, check_mode=check_mode)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _warnings(module) == []
        assert _writes(blade) == []
        assert _left(blade) == TWO_USERS

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("lds", ["nolds", " nolds ", "realm1::nolds"])
    def test_missing_lds_is_unchanged_without_a_warning(self, lds, check_mode):
        blade = _keeping_array()
        module = _run(
            _absent(local_directory_service=lds), blade, check_mode=check_mode
        )

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert _warnings(module) == []
        assert _writes(blade) == []
        assert _left(blade) == TWO_USERS

    @pytest.mark.parametrize("name", ["alice", "ALICE", " alice "])
    @pytest.mark.parametrize(
        "lds", ["myserver_local", "MYSERVER_LOCAL", " myserver_local "]
    )
    def test_user_is_deleted_under_the_stored_name(self, lds, name):
        blade = _keeping_array()
        module = _run(_absent(name=name, local_directory_service=lds), blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_directory_services_local_users.assert_called_once_with(
            names=[name],
            filter="local_directory_service.name='{0}'".format(lds.strip()),
        )
        blade.delete_directory_services_local_users.assert_called_once_with(
            names=["alice"], local_directory_service_names=[lds.strip()]
        )
        assert _left(blade) == TWO_USERS[1:]

    @pytest.mark.parametrize("name", ["alice", "ALICE", " alice "])
    @pytest.mark.parametrize("lds", ["myserver_local", " myserver_local "])
    def test_check_mode_reports_the_delete_and_sends_nothing(self, lds, name):
        blade = _keeping_array()
        module = _run(
            _absent(name=name, local_directory_service=lds), blade, check_mode=True
        )

        module.exit_json.assert_called_once_with(changed=True)
        assert _writes(blade) == []
        assert _left(blade) == TWO_USERS

    def test_user_of_the_same_name_in_another_lds_is_left_alone(self):
        blade = _keeping_array(
            lds=["myserver_local", REALM_LDS],
            users=[("myserver_local", "alice"), (REALM_LDS, "alice")],
        )
        module = _run(_absent(local_directory_service=REALM_LDS), blade)

        module.exit_json.assert_called_once_with(changed=True)
        assert _left(blade) == [("myserver_local", "alice")]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_built_in_user_is_still_refused(self, check_mode):
        blade = _keeping_array(
            users=[_user("Administrator", "myserver_local", "staff", built_in=True)]
        )
        module = _run(_absent(name="administrator"), blade, check_mode=check_mode)

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Refusing to delete built-in local user administrator"
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_user_of_an_lds_the_array_hides_is_still_refused(self, check_mode):
        blade = _keeping_array(hidden=["myserver_local"])
        module = _run(_absent(), blade, check_mode=check_mode)

        module.exit_json.assert_not_called()
        assert "does not exist or cannot be managed by this user" in (
            module.fail_json.call_args[1]["msg"]
        )
        assert _writes(blade) == []
        assert _left(blade) == TWO_USERS

    def test_refused_delete_is_reported_with_the_array_message(self):
        blade = _keeping_array()
        delete = blade.delete_directory_services_local_users
        delete.side_effect = None
        delete.return_value = _error("Local user is in use.")
        module = _run(_absent(), blade)

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to delete local user alice. Error: Local user is in use."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_still_fails(self, check_mode):
        blade = _keeping_array()
        lookup = blade.get_directory_services_local_users
        lookup.side_effect = None
        lookup.return_value = _error("Operation not permitted.", 403)
        module = _run(_absent(), blade, check_mode=check_mode)

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read local user alice. Error: Operation not permitted."
        )
        assert _writes(blade) == []


class TestOlderArray:
    """An array that is older than local users holds none"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("api_version", ["2.15", "2.23"])
    def test_absent_is_unchanged(self, api_version, check_mode):
        blade = _keeping_array()
        module, get_system = _run_with_login(
            _absent(), blade, check_mode=check_mode, api_version=api_version
        )

        get_system.assert_called_once()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _warnings(module) == []
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_on_another_array_of_the_fleet_fails(self, check_mode):
        """The array of the task cannot be asked about a user of another one"""
        blade = _keeping_array()
        module, _get_system = _run_with_login(
            _absent(context="array2"), blade, check_mode=check_mode, api_version="2.23"
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "FlashBlade REST version not supported. "
            "Minimum version required: 2.24 (Purity//FB 4.6.8+)"
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_fails(self, check_mode):
        blade = _keeping_array()
        module, _get_system = _run_with_login(
            _base_params(primary_group="staff"),
            blade,
            check_mode=check_mode,
            api_version="2.23",
        )

        module.exit_json.assert_not_called()
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        assert blade.mock_calls == []

    def test_array_with_local_users_is_asked(self):
        blade = _keeping_array()
        module, _get_system = _run_with_login(_absent(), blade, api_version="2.24")

        module.exit_json.assert_called_once_with(changed=True)
        assert _left(blade) == TWO_USERS[1:]


class TestFleetContext:
    """Every request of a task goes to the array its context names"""

    CASES = [
        dict(state="absent"),
        dict(state="absent", name="carol"),
        dict(state="absent", local_directory_service="nolds"),
        dict(primary_group="staff", email="a@example.com", groups=["developers"]),
        dict(primary_group="developers", groups=[]),
        dict(name="carol", primary_group="staff", groups=["developers"]),
        dict(name="carol", new_name="dave", primary_group="staff", groups=["staff"]),
        dict(new_name="alice2", primary_group="staff"),
    ]

    @staticmethod
    def _requests(blade):
        return [
            call
            for call in blade.method_calls
            if call[0] not in ("get_fleets", "get_arrays")
        ]

    def _blade(self):
        return _keeping_array(groups={"myserver_local": ["staff", "developers"]})

    @pytest.mark.parametrize("params", CASES)
    def test_with_a_context_every_request_carries_it(self, params):
        blade = self._blade()
        module = _run(_base_params(context="array2", **params), blade)

        module.fail_json.assert_not_called()
        requests = self._requests(blade)
        assert requests
        for call in requests:
            assert call[2]["context_names"] == ["array2"], call

    @pytest.mark.parametrize("params", CASES)
    def test_without_a_context_no_request_carries_one(self, params):
        blade = self._blade()
        module = _run(_base_params(**params), blade)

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
        blade = self._blade()
        lookup = blade.get_directory_services_local_directory_services
        lookup.side_effect = None
        lookup.return_value = _error(NOT_IN_FLEET)
        module = _run(
            _base_params(state=state, primary_group="staff", context="Array2"),
            blade,
            check_mode=check_mode,
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Array Array2 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        lookup.assert_called_once_with(
            names=["myserver_local"], context_names=["Array2"]
        )
        blade.get_directory_services_local_users.assert_not_called()
        assert _writes(blade) == []
        assert _left(blade) == TWO_USERS

    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_read_refused_for_another_reason_keeps_its_message(self, state):
        blade = self._blade()
        lookup = blade.get_directory_services_local_directory_services
        lookup.side_effect = None
        lookup.return_value = _error("Operation not permitted.", 403)
        module = _run(
            _base_params(state=state, primary_group="staff", context="array2"),
            blade,
            check_mode=True,
        )

        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read local directory service myserver_local. "
            "Error: Operation not permitted."
        )


class TestNewNameOfAUserThatDoesNotExist:
    """A user that neither name finds is created under its new name"""

    def _params(self, **overrides):
        params = _base_params(
            name="carol",
            new_name="dave",
            primary_group="staff",
            enabled=False,
            password=None,
        )
        params.update(overrides)
        return params

    def _blade(self, lds="myserver_local"):
        return _keeping_array(
            lds=[lds],
            users=[(lds, "alice")],
            groups={lds: ["staff", "developers"]},
        )

    def test_user_is_created_as_new_name(self):
        blade = self._blade()
        module = _run(self._params(uid=5001), blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _writes(blade) == [USERS_POST]
        assert blade.post_directory_services_local_users.call_args[1] == {
            "names": ["dave"],
            "local_directory_service_names": ["myserver_local"],
            "local_user": {"enabled": False, "primary_group": "staff", "uid": 5001},
        }
        assert _warnings(module) == []
        assert _left(blade) == [("myserver_local", "alice"), ("myserver_local", "dave")]

    def test_check_mode_sends_nothing(self):
        blade = self._blade()
        module = _run(self._params(), blade, check_mode=True)

        module.exit_json.assert_called_once_with(changed=True)
        assert _writes(blade) == []

    def test_memberships_are_added_to_the_user_under_its_new_name(self):
        blade = self._blade()
        module = _run(self._params(groups=["developers"]), blade)

        module.fail_json.assert_not_called()
        assert _writes(blade) == [USERS_POST, MEMBERS_POST]
        members = blade.get_directory_services_local_users_members
        assert members.call_args[1]["member_names"] == ["dave"]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["member_names"] == ["dave"]
        assert post["local_membership"] == ["developers"]

    def test_user_of_a_realm_lds_is_created_under_its_new_name(self):
        blade = self._blade(lds=REALM_LDS)
        module = _run(self._params(local_directory_service=REALM_LDS), blade)

        module.exit_json.assert_called_once_with(changed=True)
        created = blade.post_directory_services_local_users.call_args[1]
        assert created["names"] == ["dave"]
        assert created["local_directory_service_names"] == [REALM_LDS]

    def test_new_name_in_another_case_is_the_name_created(self):
        blade = self._blade()
        module = _run(self._params(new_name="CAROL"), blade)

        module.exit_json.assert_called_once_with(changed=True)
        created = blade.post_directory_services_local_users.call_args[1]
        assert created["names"] == ["CAROL"]

    def test_refused_create_names_the_user_it_tried_to_create(self):
        blade = self._blade()
        post = blade.post_directory_services_local_users
        post.side_effect = None
        post.return_value = _error("User name is not valid.")
        module = _run(self._params(), blade)

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to create local user dave. Error: User name is not valid."
        )

    def test_enabled_user_is_created_under_its_new_name_with_its_password(self):
        """The one create request carries what the create of name carried"""
        blade = self._blade()
        module = _run(self._params(enabled=True, password="s3cret!"), blade)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert _writes(blade) == [USERS_POST]
        assert blade.post_directory_services_local_users.call_args[1] == {
            "names": ["dave"],
            "local_directory_service_names": ["myserver_local"],
            "local_user": {
                "enabled": True,
                "password": "s3cret!",
                "primary_group": "staff",
            },
        }
        assert _warnings(module) == []

    @pytest.mark.parametrize(
        "request_name, failure",
        [
            (
                "get_directory_services_local_users_members",
                "Failed to fetch memberships for user dave. "
                "Error: Operation not permitted.",
            ),
            (
                MEMBERS_POST,
                "Failed to add group memberships ['developers'] for user dave. "
                "Error: Operation not permitted.",
            ),
        ],
    )
    def test_refused_request_after_the_create_names_the_user_as_it_is_now(
        self, request_name, failure
    ):
        """The user exists as new_name by then; the failure holds no password"""
        blade = self._blade()
        refused = getattr(blade, request_name)
        refused.side_effect = None
        refused.return_value = _error("Operation not permitted.", 403)
        module = _run(
            self._params(enabled=True, password="s3cret!", groups=["developers"]),
            blade,
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1] == {"msg": failure}
        assert _warnings(module) == []
        assert _left(blade) == [("myserver_local", "alice"), ("myserver_local", "dave")]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_the_next_run_changes_nothing(self, check_mode):
        blade = self._blade()
        _run(self._params(), blade)
        blade.reset_mock()
        module = _run(self._params(), blade, check_mode=check_mode)

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []
        assert _warnings(module) == []

    @pytest.mark.parametrize("new_name", [None, ""])
    def test_task_without_a_new_name_creates_name(self, new_name):
        blade = self._blade()
        module = _run(self._params(new_name=new_name), blade)

        module.exit_json.assert_called_once_with(changed=True)
        created = blade.post_directory_services_local_users.call_args[1]
        assert created["names"] == ["carol"]

    def test_password_is_still_required_for_an_enabled_user(self):
        blade = self._blade()
        module = _run(self._params(enabled=True), blade)

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "'password' is required when creating an enabled local user"
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_creates_nothing(self, check_mode):
        blade = self._blade()
        module = _run(self._params(state="absent"), blade, check_mode=check_mode)

        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []

    def test_new_name_is_still_checked_before_any_request(self):
        blade = self._blade()
        module = _run(self._params(new_name="dave,erin"), blade, check_mode=True)

        module.exit_json.assert_not_called()
        assert "new_name dave,erin is not valid" in module.fail_json.call_args[1]["msg"]
        blade.get_directory_services_local_directory_services.assert_not_called()
        assert _writes(blade) == []


class TestGroupNamesWithBlanksAround:
    """The array reads a group name without the blanks around it, so a group
    the task names that way is the group the user is in: it is not added
    again, and it is never taken away"""

    def _blade(self, edges, primary_group="staff"):
        lds = "myserver_local"
        return _array(
            visible_lds=[lds],
            users=[_user("alice", lds, primary_group)],
            groups={lds: ["staff", "admins", "developers", "old"]},
            memberships={(lds, "alice"): edges},
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("primary_group", [" staff ", "staff ", "  STAFF"])
    def test_primary_group_is_no_change(self, primary_group, check_mode):
        blade = self._blade([_edge("staff", primary=True)])
        module = _run(
            _base_params(primary_group=primary_group, enabled=None),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("primary_group", ["staff", " staff "])
    @pytest.mark.parametrize(
        "groups", [[" developers "], ["developers "], ["  DEVELOPERS", "developers"]]
    )
    def test_group_of_the_user_is_no_change(self, groups, primary_group, check_mode):
        blade = self._blade([_edge("staff", primary=True), _edge("developers")])
        module = _run(
            _base_params(primary_group=primary_group, groups=groups, enabled=None),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        assert module.exit_json.call_args[1]["changed"] is False

    def test_group_of_the_user_is_kept_while_others_change(self):
        """A group that is added goes to the array without the blanks: the
        array takes a group to add only under the name itself"""
        blade = self._blade(
            [_edge("staff", primary=True), _edge("developers"), _edge("old")]
        )
        module = _run(
            _base_params(
                primary_group=" staff ",
                groups=[" developers ", " admins "],
                enabled=None,
            ),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == [MEMBERS_POST, MEMBERS_DELETE]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["local_membership"] == ["admins"]
        deletes = blade.delete_directory_services_local_users_members.call_args_list
        assert [call[1]["group_names"] for call in deletes] == [["old"]]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_former_primary_group_is_kept_when_listed(self):
        blade = self._blade([_edge("staff", primary=True)])
        module = _run(
            _base_params(primary_group="admins", groups=[" Staff "], enabled=None),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == [MEMBERS_POST, USERS_PATCH]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["local_membership"] == ["admins"]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_new_primary_group_the_user_is_in_is_not_added_again(self):
        blade = self._blade([_edge("staff", primary=True), _edge("admins")])
        module = _run(
            _base_params(primary_group=" admins ", enabled=None),
            blade,
        )

        module.fail_json.assert_not_called()
        assert _writes(blade) == [USERS_PATCH]
        patched = blade.patch_directory_services_local_users.call_args[1]
        assert patched["local_user"] == {"primary_group": "admins"}

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_new_primary_group_and_new_group_are_sent_without_the_blanks(
        self, check_mode
    ):
        blade = self._blade([_edge("staff", primary=True)])
        module = _run(
            _base_params(
                primary_group=" admins ", groups=[" developers "], enabled=None
            ),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        if check_mode:
            assert _writes(blade) == []
            return
        assert _writes(blade) == [MEMBERS_POST, USERS_PATCH, MEMBERS_DELETE]
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["local_membership"] == ["developers", "admins"]
        patched = blade.patch_directory_services_local_users.call_args[1]
        assert patched["local_user"] == {"primary_group": "admins"}
        deleted = blade.delete_directory_services_local_users_members.call_args[1]
        assert deleted["group_names"] == ["staff"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_new_user_gets_its_groups_without_the_blanks(self, check_mode):
        lds = "myserver_local"
        blade = _array(
            visible_lds=[lds], groups={lds: ["staff", "developers", "admins"]}
        )
        module = _run(
            _base_params(
                name="carol", primary_group=" Staff ", groups=[" developers ", "admins"]
            ),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _writes(blade) == []
            return
        assert _writes(blade) == [USERS_POST, MEMBERS_POST]
        created = blade.post_directory_services_local_users.call_args[1]
        assert created["local_user"]["primary_group"] == "Staff"
        post = blade.post_directory_services_local_users_members.call_args[1]
        assert post["local_membership"] == ["admins", "developers"]


class TestSecrets:
    """The password of a local user stays out of the log, the messages and
    the result"""

    def test_password_is_marked_as_a_secret(self):
        module = Mock()
        module.exit_json = Mock(side_effect=SystemExit)
        module.fail_json = Mock(side_effect=SystemExit)
        module.params = _base_params(state="absent")
        module.check_mode = True
        blade = _array(visible_lds=["myserver_local"])
        with ExitStack() as stack:
            stack.enter_context(patch(MODULE + "purefb_argument_spec", return_value={}))
            ansible_module = stack.enter_context(
                patch(MODULE + "AnsibleModule", return_value=module)
            )
            stack.enter_context(patch(MODULE + "get_system", return_value=blade))
            stack.enter_context(patch(MODULE + "HAS_PYPURECLIENT", True))
            stack.enter_context(
                patch(MODULE + "get_rest_api_version", return_value="2.30")
            )
            stack.enter_context(patch(MODULE + "LooseVersion", side_effect=_version))
            stack.enter_context(
                patch(MODULE + "get_error_message", side_effect=_message)
            )
            with pytest.raises(SystemExit):
                main()

        spec = ansible_module.call_args[0][0]
        assert spec["password"]["no_log"] is True
        assert [name for name, option in spec.items() if option.get("no_log")] == [
            "password"
        ]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("refused", [True, False])
    @pytest.mark.parametrize("exists", [True, False])
    def test_password_reaches_no_message_and_no_result(
        self, exists, refused, check_mode
    ):
        lds = "myserver_local"
        blade = _array(
            visible_lds=[lds],
            users=[_user("alice", lds, "staff", enabled=True)] if exists else [],
            groups={lds: ["staff"]},
            memberships={(lds, "alice"): [_edge("staff", primary=True)]},
        )
        if refused:
            answer = _error("The password does not meet the policy.")
            blade.post_directory_services_local_users.return_value = answer
            blade.patch_directory_services_local_users.return_value = answer
        module = _run(
            _base_params(
                primary_group="staff",
                password="p4ss-of-alice",
                force_password_reset=True,
            ),
            blade,
            check_mode=check_mode,
        )

        assert module.fail_json.call_count == (1 if refused and not check_mode else 0)
        assert _writes(blade) == (
            [] if check_mode else [USERS_PATCH if exists else USERS_POST]
        )
        said = module.fail_json.call_args_list + module.exit_json.call_args_list
        said += module.warn.call_args_list
        assert said
        assert "p4ss-of-alice" not in repr(said)


# ---------------------------------------------------------------------------
# The user is read with a filter on the LDS before the LDS is known to
# exist, so the text of that filter is any value of the task. As measured on
# Purity//FB 4.8.8 and 4.8.9, a filter quotes the name and has no escape for
# a quote, reads a * in it as a pattern and a name in parentheses as a list
# of names, and compares whatever the letter case.
# ---------------------------------------------------------------------------

SYNTAX_ERROR = "Syntax error in query."
INVALID_VALUE = "{0} is an invalid value for the specified attribute."
LDS_TERM = r"local_directory_service\.name='([^']*)'"
LDS_FILTER = re.compile("^{0}( or {0})*$".format(LDS_TERM))
VALUE_LIST = re.compile(r'^\(\s*"[^"]*"(\s*,\s*"[^"]*")*\s*\)$')
OTHER_LDS = "myserver_local2"
ALICE_TWICE = [("myserver_local", "alice"), (OTHER_LDS, "alice")]
NOT_MANAGED = (
    "Local directory service {0} does not exist or cannot be managed by this "
    "user. A local directory service in a realm is addressed as realm::name."
)


def _lds_matches(held, value):
    """An LDS name against the value of a filter term, as the array reads it"""
    if VALUE_LIST.match(value):
        return held.lower() in [
            entry.lower() for entry in re.findall(r'"([^"]*)"', value)
        ]
    pattern = ".*".join(re.escape(part) for part in value.lower().split("*"))
    return re.fullmatch(pattern, held.lower()) is not None


def _filtering_array(users=None, everything=False, **kwargs):
    """_keeping_array() whose read of the users takes a filter as the array does

    Without a filter it answers with the users of that name in every LDS.
    ``everything`` makes it answer so whatever the filter says.
    """
    users = ALICE_TWICE + [("myserver_local", "bob")] if users is None else users
    kwargs.setdefault("lds", ["myserver_local", OTHER_LDS])
    blade = _keeping_array(users=users, **kwargs)

    def get_users(names, **kwargs):
        wanted = _names(names)
        found = [user for user in blade.users.values() if user.name.lower() in wanted]
        if "filter" in kwargs and not everything:
            if not LDS_FILTER.match(kwargs["filter"]):
                return _error(SYNTAX_ERROR)
            values = re.findall(LDS_TERM, kwargs["filter"])
            for value in values:
                if value.startswith("(") and not VALUE_LIST.match(value):
                    return _error(INVALID_VALUE.format(value))
            found = [
                user
                for user in found
                if any(
                    _lds_matches(user.local_directory_service.name, value)
                    for value in values
                )
            ]
        return _ok(found) if found else _error("Local user was not found.")

    blade.get_directory_services_local_users.side_effect = get_users
    return blade


class TestLdsNameTheFilterReadsDifferently:
    """The filter on the LDS narrows the answer, it does not decide it"""

    # an LDS name with a quote: the array does not read the filter, or reads
    # what follows the quote as more of it
    WITH_A_QUOTE = [
        "myserver_local'",
        "my'lds",
        "nolds' or local_directory_service.name='myserver_local",
    ]
    # an LDS name the filter reads as a list of names, or refuses
    IN_PARENTHESES = ['("myserver_local")', "(myserver_local)", '("MYSERVER_LOCAL2")']

    def test_module_compares_names_with_the_helper_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert sys.modules[MOD].same_object_name is real_common.same_object_name

    def test_what_the_stand_in_does_with_a_filter(self):
        blade = _filtering_array()

        def owners(**kwargs):
            answer = blade.get_directory_services_local_users(names=["alice"], **kwargs)
            if answer.status_code != 200:
                return _message(answer)
            return sorted(user.local_directory_service.name for user in answer.items)

        term = "local_directory_service.name='{0}'"
        assert owners() == ["myserver_local", OTHER_LDS]
        assert owners(filter=term.format("MYSERVER_LOCAL")) == ["myserver_local"]
        assert owners(filter=term.format("myserver*")) == ["myserver_local", OTHER_LDS]
        assert owners(filter=term.format('("nolds","myserver_local2")')) == [OTHER_LDS]
        assert owners(filter=term.format("(myserver_local)")) == (
            INVALID_VALUE.format("(myserver_local)")
        )
        assert owners(filter=term.format(" myserver_local ")) == (
            "Local user was not found."
        )
        assert owners(filter=term.format("my'lds")) == SYNTAX_ERROR
        assert owners(filter=term.format("my\\'lds")) == SYNTAX_ERROR
        assert owners(filter=term.format(self.WITH_A_QUOTE[2])) == ["myserver_local"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("lds", WITH_A_QUOTE + IN_PARENTHESES)
    def test_absent_is_unchanged_for_an_lds_name_no_filter_holds(self, lds, check_mode):
        blade = _filtering_array()
        module = _run(
            _absent(local_directory_service=lds), blade, check_mode=check_mode
        )

        module.fail_json.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert "{0} does not exist or cannot be managed".format(lds) in result["msg"]
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["alice"]
        )
        assert _warnings(module) == []
        assert _writes(blade) == []
        assert _left(blade) == sorted(ALICE_TWICE + [("myserver_local", "bob")])

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("lds", WITH_A_QUOTE + IN_PARENTHESES)
    def test_present_fails_for_the_lds_and_not_for_the_filter(self, lds, check_mode):
        blade = _filtering_array(groups={"myserver_local": ["staff"]})
        module = _run(
            _base_params(local_directory_service=lds, primary_group="staff"),
            blade,
            check_mode=check_mode,
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == NOT_MANAGED.format(lds)
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["alice", "bob"])
    @pytest.mark.parametrize("lds", ["myserver*", "*", "my*local"])
    def test_present_does_not_take_a_user_of_an_lds_a_pattern_matches(
        self, lds, name, check_mode
    ):
        """alice is in two LDSes and bob in one: neither is the user of an
        LDS the task names, so the task fails for the LDS."""
        blade = _filtering_array(groups={"myserver_local": ["staff"]})
        module = _run(
            _base_params(name=name, local_directory_service=lds, primary_group="staff"),
            blade,
            check_mode=check_mode,
        )

        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == NOT_MANAGED.format(lds)
        assert _writes(blade) == []

    @pytest.mark.parametrize("lds", ["myserver_local", "MyServer_Local", OTHER_LDS])
    def test_user_of_the_named_lds_is_found_with_the_same_filter(self, lds):
        blade = _filtering_array()
        module = Mock()
        module.params = {"name": "alice", "context": ""}

        found = _get_user(module, blade, lds)

        assert found.local_directory_service.name.lower() == lds.lower()
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["alice"], filter="local_directory_service.name='{0}'".format(lds)
        )

    @pytest.mark.parametrize("lds", ["myserver_local", OTHER_LDS])
    def test_context_goes_with_a_read_without_a_filter(self, lds):
        blade = _filtering_array()
        module = Mock()
        module.params = {"name": "alice", "context": "array2"}

        assert _get_user(module, blade, lds + "'") is None
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["alice"], context_names=["array2"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("lds", ["myserver_local", OTHER_LDS])
    def test_only_the_user_of_the_named_lds_is_deleted_whatever_is_answered(
        self, lds, check_mode
    ):
        """An array that answers with the users of every LDS"""
        blade = _filtering_array(everything=True)
        module = _run(
            _absent(local_directory_service=lds), blade, check_mode=check_mode
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_directory_services_local_users.assert_called_once_with(
                names=["alice"], local_directory_service_names=[lds]
            )
            assert (lds, "alice") not in _left(blade)
            assert len(_left(blade)) == 2

    def test_a_user_without_an_lds_in_the_answer_is_not_taken(self):
        stray = Mock()
        stray.name = "alice"
        stray.local_directory_service = None
        blade = Mock()
        blade.get_directory_services_local_users.return_value = _ok([stray])
        module = Mock()
        module.params = {"name": "alice", "context": ""}

        assert _get_user(module, blade, "myserver_local") is None


class TestBlanksAroundTheLocalDirectoryService:
    """A task that creates or changes gives the LDS with blanks around it

    The array reads the name of an LDS without the blanks around it, and a
    filter compares the whole value. The user and its groups are looked up,
    and every request is sent, under the name without them, so that the task
    finds the user and the groups of the LDS it names.
    """

    SPELLINGS = [" myserver_local ", "myserver_local ", " MYSERVER_LOCAL"]
    FILTER = "local_directory_service.name='{0}'"

    def _task(self, **overrides):
        return _base_params(
            primary_group="staff", enabled=False, password=None, **overrides
        )

    def _held(self, users=(("myserver_local", "alice"),)):
        return _keeping_array(users=list(users), groups={"myserver_local": ["staff"]})

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("lds", SPELLINGS)
    def test_existing_user_is_found_and_unchanged(self, lds, check_mode):
        blade = self._held()
        module = _run(
            self._task(local_directory_service=lds), blade, check_mode=check_mode
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []
        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=[lds.strip()]
        )
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["alice"], filter=self.FILTER.format(lds.strip())
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_change_is_sent_to_the_lds_without_the_blanks(self, check_mode):
        blade = self._held()
        module = _run(
            self._task(local_directory_service=" myserver_local ", uid=4242),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _writes(blade) == []
        else:
            sent = blade.patch_directory_services_local_users.call_args[1]
            assert sent["names"] == ["alice"]
            assert sent["local_directory_service_names"] == ["myserver_local"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_new_user_is_created_in_the_lds_without_the_blanks(self, check_mode):
        blade = self._held(users=())
        module = _run(
            self._task(local_directory_service=" myserver_local "),
            blade,
            check_mode=check_mode,
        )

        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_directory_services_local_groups.assert_called_once_with(
            names=["staff"], filter=self.FILTER.format("myserver_local")
        )
        if check_mode:
            assert _writes(blade) == []
        else:
            created = blade.post_directory_services_local_users.call_args[1]
            assert created["names"] == ["alice"]
            assert created["local_directory_service_names"] == ["myserver_local"]

    def test_name_of_blanks_only_is_left_to_the_array(self):
        blade = self._held()
        module = _run(self._task(local_directory_service="   "), blade)

        module.exit_json.assert_not_called()
        assert "does not exist" in module.fail_json.call_args[1]["msg"]
        blade.get_directory_services_local_directory_services.assert_called_once_with(
            names=["   "]
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("lds", ["myserver_local", "MYSERVER_LOCAL"])
    def test_name_without_blanks_is_sent_as_given(self, lds):
        blade = self._held()
        module = _run(self._task(local_directory_service=lds, uid=4242), blade)

        module.exit_json.assert_called_once_with(changed=True)
        blade.get_directory_services_local_users.assert_called_once_with(
            names=["alice"], filter=self.FILTER.format(lds)
        )
        sent = blade.patch_directory_services_local_users.call_args[1]
        assert sent["local_directory_service_names"] == [lds]
