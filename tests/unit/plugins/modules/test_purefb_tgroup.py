# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_tgroup module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import fnmatch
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

from plugins.modules.purefb_tgroup import (
    main,
    _build_members_payload,
    _context_kwargs,
    _error_text,
    _extract_members,
    _is_not_found,
    _missing_names,
    check_fleet_membership,
    fail_on_error,
    get_tgroup,
)

# What the module says about a fleet context is the collection's own text.
from plugins.module_utils.common import (
    context_not_in_fleet as real_context_not_in_fleet,
)

LOCAL = "fb-a"
PEER = "fa-b"
CONTEXT_REFUSED = "Parameter context_names is not supported in the target version."
NOT_IN_FLEET = "Cannot find array in fleet"


@pytest.fixture(autouse=True)
def _context_helper():
    """The module runs with context_not_in_fleet() of the collection."""
    with patch(
        "plugins.modules.purefb_tgroup.context_not_in_fleet",
        real_context_not_in_fleet,
        create=True,
    ):
        yield


def _base_params(**overrides):
    params = {
        "name": "app-stack",
        "state": "present",
        "rename": None,
        "parent": None,
        "array": None,
        "tgroup": None,
        "context": "",
    }
    params.update(overrides)
    return params


def _resp(status=200, items=None, errors=None):
    res = Mock()
    res.status_code = status
    res.items = items if items is not None else []
    res.errors = errors if errors is not None else []
    return res


def _err(message=None, context=None):
    err = Mock()
    err.message = message
    err.context = context
    return err


def _ref(name, resource_type=None):
    ref = Mock()
    ref.name = name
    ref.resource_type = resource_type
    return ref


def _tgroup(name, parent=None):
    tgroup = Mock()
    tgroup.name = name
    tgroup.parent_topology_group = _ref(parent, "topology-groups") if parent else None
    return tgroup


def _member(name, resource_type):
    member = Mock()
    member.member = _ref(name, resource_type)
    member.status = "joined"
    return member


def _module(**overrides):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.warn = Mock()
    module.params = _base_params(**overrides)
    module.check_mode = False
    return module


def _blade(tgroups=None, members=None, remote_arrays=None, in_fleet=True):
    """Build a blade mock.

    tgroups: {name: tgroup mock}; members: {tgroup name: [member mocks]};
    remote_arrays: names returned by get_remote_arrays(current_fleet_only=True).
    """
    tgroups = tgroups or {}
    members = members or {}
    blade = Mock()
    blade.get_versions.return_value.items = ["2.17", "2.26"]
    blade.get_fleets.return_value = _resp(items=[_ref("fleet1")] if in_fleet else [])

    def get_tgroups(names=None, **kwargs):
        found = [tgroups[n] for n in names if n in tgroups]
        if len(found) != len(names):
            return _resp(400, errors=[_err("Topology group does not exist.")])
        return _resp(items=found)

    def get_members(topology_group_names=None, **kwargs):
        return _resp(items=list(members.get(topology_group_names[0], [])))

    blade.get_topology_groups.side_effect = get_tgroups
    blade.get_topology_groups_members.side_effect = get_members
    blade.get_remote_arrays.return_value = _resp(
        items=[_ref(name, "remote-arrays") for name in (remote_arrays or [])]
    )
    for method in (
        "post_topology_groups",
        "patch_topology_groups",
        "delete_topology_groups",
        "post_topology_groups_members",
        "delete_topology_groups_members",
    ):
        getattr(blade, method).return_value = _resp()
    return blade


def _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version):
    mock_loose_version.return_value.__gt__ = Mock(return_value=False)
    mock_ansible_module.return_value = module
    mock_get_system.return_value = blade
    try:
        main()
    except SystemExit:
        pass


class TestPurefbTgroupHelpers:
    """Helper-function unit tests"""

    def test_context_kwargs_returns_empty_without_context(self):
        module = Mock()
        module.params = {"context": ""}
        assert _context_kwargs(module) == {}

    def test_context_kwargs_returns_kwargs_when_set(self):
        module = Mock()
        module.params = {"context": "fleet1"}
        assert _context_kwargs(module) == {"context_names": ["fleet1"]}

    def test_extract_members_filters_by_resource_type(self):
        members = [
            _member(LOCAL, "remote-arrays"),
            _member("child", "topology-groups"),
            _member(PEER, "remote-arrays"),
        ]
        assert _extract_members(members, "remote-arrays") == [LOCAL, PEER]
        assert _extract_members(members, "topology-groups") == ["child"]

    def test_extract_members_skips_incomplete_entries(self):
        nameless = Mock()
        nameless.member = _ref(None, "remote-arrays")
        memberless = Mock()
        memberless.member = None
        assert _extract_members([nameless, memberless], "remote-arrays") == []

    def test_missing_names_reports_sorted_difference(self):
        items = [_ref("b"), _ref(None), _ref("a")]
        assert _missing_names(["c", "a", "d"], items) == ["c", "d"]
        assert _missing_names(None, items) == []

    def test_error_text_renders_message_and_context(self):
        res = _resp(400, errors=[_err("bad", "ctx"), _err(None, "only ctx")])
        assert _error_text(res) == "bad (ctx); only ctx"

    def test_error_text_without_errors_reports_status(self):
        assert _error_text(_resp(500)) == "HTTP 500 with no error detail"

    def test_fail_on_error_ignores_success(self):
        module = Mock()
        fail_on_error(_resp(200), module, "op")
        module.fail_json.assert_not_called()

    def test_fail_on_error_reports_operation_and_error(self):
        module = Mock()
        module.params = _base_params()
        fail_on_error(_resp(400, errors=[_err("nope")]), module, "Create failed")
        module.fail_json.assert_called_once()
        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == "Create failed. Error: nope"
        assert kwargs["status_code"] == 400
        assert "directory-backed" not in kwargs["msg"]

    def test_fail_on_error_adds_permission_hint_on_403(self):
        module = Mock()
        module.params = _base_params()
        fail_on_error(_resp(403, errors=[_err("Forbidden")]), module, "Create failed")
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Create failed. Error: Forbidden")
        assert "directory-backed" in msg
        assert "local users and API clients" in msg

    def test_fail_on_error_adds_permission_hint_on_not_permitted(self):
        # Purity//FB answers a local identity with 400 "Operation not permitted."
        module = Mock()
        module.params = _base_params()
        fail_on_error(
            _resp(400, errors=[_err("Operation not permitted.")]),
            module,
            "Create failed",
        )
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Create failed. Error: Operation not permitted.")
        assert "directory-backed" in msg
        assert module.fail_json.call_args[1]["status_code"] == 400

    def test_fail_on_error_adds_context_hint_when_context_refused(self):
        # Purity//FB refuses context_names on /topology-groups
        module = Mock()
        module.params = _base_params(context="fb-b")
        fail_on_error(_resp(400, errors=[_err(CONTEXT_REFUSED)]), module, "Read failed")
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Read failed. Error: " + CONTEXT_REFUSED)
        assert "retry without the context option" in msg
        assert "directory-backed" not in msg

    def test_fail_on_error_names_a_context_that_is_not_in_the_fleet(self):
        module = Mock()
        module.params = _base_params(context="fb-b")
        fail_on_error(_resp(400, errors=[_err(NOT_IN_FLEET)]), module, "Read failed")
        module.fail_json.assert_called_once_with(
            msg="Array fb-b named in context is not in the fleet. "
            "Error: Cannot find array in fleet",
            status_code=400,
            changed=False,
        )

    def test_fail_on_error_keeps_that_answer_without_a_context(self):
        module = Mock()
        module.params = _base_params()
        fail_on_error(_resp(400, errors=[_err(NOT_IN_FLEET)]), module, "Read failed")
        module.fail_json.assert_called_once_with(
            msg="Read failed. Error: Cannot find array in fleet",
            status_code=400,
            changed=False,
        )

    def test_is_not_found_recognises_missing_object_text(self):
        assert _is_not_found(
            _resp(400, errors=[_err("Topology group does not exist.")])
        )
        assert _is_not_found(_resp(400, errors=[_err(None, "Group not found")]))
        assert not _is_not_found(_resp(400, errors=[_err(CONTEXT_REFUSED)]))
        assert not _is_not_found(_resp(400, errors=[_err("Syntax error in query")]))
        assert not _is_not_found(_resp(400))

    def test_get_tgroup_returns_none_on_empty_200(self):
        # Purity//FB shape for an unknown name
        module = Mock()
        module.params = _base_params()
        blade = Mock()
        blade.get_topology_groups.return_value = _resp(items=[])
        assert get_tgroup(module, blade) is None
        blade.get_topology_groups.assert_called_once_with(names=["app-stack"])
        module.fail_json.assert_not_called()

    def test_get_tgroup_returns_none_on_does_not_exist_400(self):
        # FlashArray shape for an unknown name
        module = Mock()
        module.params = _base_params()
        blade = Mock()
        blade.get_topology_groups.return_value = _resp(
            400, errors=[_err("Topology group does not exist.")]
        )
        assert get_tgroup(module, blade, "ghost") is None
        blade.get_topology_groups.assert_called_once_with(names=["ghost"])
        module.fail_json.assert_not_called()

    def test_get_tgroup_fails_on_unexpected_400(self):
        module = Mock()
        module.params = _base_params()
        module.fail_json = Mock(side_effect=SystemExit)
        blade = Mock()
        blade.get_topology_groups.return_value = _resp(
            400, errors=[_err("Syntax error in query")]
        )
        try:
            get_tgroup(module, blade)
        except SystemExit:
            pass
        kwargs = module.fail_json.call_args[1]
        assert kwargs["msg"] == (
            "Failed to read topology group app-stack. Error: Syntax error in query"
        )
        assert kwargs["status_code"] == 400

    def test_check_fleet_membership_passes_inside_fleet(self):
        module = _module()
        blade = Mock()
        blade.get_fleets.return_value = _resp(items=[_ref("fleet1")])
        check_fleet_membership(module, blade)
        module.fail_json.assert_not_called()

    def test_check_fleet_membership_fails_outside_fleet(self):
        module = _module()
        blade = Mock()
        blade.get_fleets.return_value = _resp(items=[])
        try:
            check_fleet_membership(module, blade)
        except SystemExit:
            pass
        assert "member of a fleet" in module.fail_json.call_args[1]["msg"]

    def test_check_fleet_membership_fails_when_fusion_disabled(self):
        module = _module()
        blade = Mock()
        blade.get_fleets.return_value = _resp(404)
        try:
            check_fleet_membership(module, blade)
        except SystemExit:
            pass
        assert "Fusion is not enabled" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_tgroup.TgroupMembersPost")
    @patch("plugins.modules.purefb_tgroup.TgroupMembersPostMember")
    @patch("plugins.modules.purefb_tgroup.ReferenceWritable")
    def test_build_members_payload_types_members(
        self, mock_reference, mock_post_member, mock_members_post
    ):
        _build_members_payload([PEER, LOCAL, LOCAL], ["child"])
        reference_calls = [c[1] for c in mock_reference.call_args_list]
        # arrays first (sorted, de-duplicated), then child groups
        assert reference_calls == [
            {"name": PEER, "resource_type": "remote-arrays"},
            {"name": LOCAL, "resource_type": "remote-arrays"},
            {"name": "child", "resource_type": "topology-groups"},
        ]
        assert mock_post_member.call_count == 3
        mock_members_post.assert_called_once()
        assert len(mock_members_post.call_args[1]["members"]) == 3


class TestPurefbTgroupMain:
    """main() flows"""

    # ---------------- create ----------------

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_creates_tgroup(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        blade = _blade()
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups.assert_called_once_with(names=["app-stack"])
        blade.post_topology_groups_members.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.TgroupMembersPost")
    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_creates_tgroup_with_parent_and_members(
        self, mock_ansible_module, mock_get_system, mock_loose_version, mock_payload
    ):
        module = _module(parent="root", array=[LOCAL], tgroup=["child"])
        blade = _blade(
            tgroups={"root": _tgroup("root"), "child": _tgroup("child")},
            remote_arrays=[LOCAL],
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups.assert_called_once_with(
            names=["app-stack"], parent_topology_group_names=["root"]
        )
        blade.get_remote_arrays.assert_called_once_with(current_fleet_only=True)
        blade.post_topology_groups_members.assert_called_once()
        kwargs = blade.post_topology_groups_members.call_args[1]
        assert kwargs["topology_group_names"] == ["app-stack"]
        assert kwargs["members"] is mock_payload.return_value
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_create_check_mode_skips_post(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(array=[LOCAL])
        module.check_mode = True
        blade = _blade(remote_arrays=[LOCAL])
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups.assert_not_called()
        blade.post_topology_groups_members.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_create_fails_on_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        blade = _blade()
        blade.post_topology_groups.return_value = _resp(
            400, errors=[_err(None, "Invalid name")]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert msg == "Failed to create topology group app-stack. Error: Invalid name"
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_create_forbidden_explains_identity(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        blade = _blade()
        blade.post_topology_groups.return_value = _resp(403, errors=[])
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert "HTTP 403" in msg
        assert "directory-backed" in msg

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_create_with_rename_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(rename="other")
        blade = _blade()
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups.assert_not_called()
        assert "rename failed" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rename_already_done_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(rename="app-stack-qa")
        blade = _blade(tgroups={"app-stack-qa": _tgroup("app-stack-qa")})
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups.assert_not_called()
        blade.patch_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    # ---------------- update ----------------

    @patch("plugins.modules.purefb_tgroup.NewName")
    @patch("plugins.modules.purefb_tgroup.TgroupPatch")
    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_renames_tgroup(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        mock_patch,
        mock_new_name,
    ):
        module = _module(rename="app-stack-qa")
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        mock_new_name.assert_called_once_with(name="app-stack-qa")
        mock_patch.assert_called_once_with(topology_group=mock_new_name.return_value)
        blade.patch_topology_groups.assert_called_once_with(
            names=["app-stack"], topology_group=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rename_to_existing_name_warns(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(rename="taken")
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "taken": _tgroup("taken")}
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        module.warn.assert_called_once()
        assert "taken" in module.warn.call_args[0][0]
        blade.patch_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch("plugins.modules.purefb_tgroup.TgroupPatch")
    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_moves_tgroup_under_parent(
        self, mock_ansible_module, mock_get_system, mock_loose_version, mock_patch
    ):
        module = _module(parent="root")
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "root": _tgroup("root")}
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        mock_patch.assert_called_once_with()
        blade.patch_topology_groups.assert_called_once_with(
            names=["app-stack"],
            topology_group=mock_patch.return_value,
            to_parent_topology_group_names=["root"],
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.NewName")
    @patch("plugins.modules.purefb_tgroup.TgroupPatch")
    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rename_and_move_are_separate_patches(
        self,
        mock_ansible_module,
        mock_get_system,
        mock_loose_version,
        mock_patch,
        mock_new_name,
    ):
        module = _module(rename="app-stack-qa", parent="root")
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "root": _tgroup("root")}
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert blade.patch_topology_groups.call_count == 2
        rename_call, move_call = blade.patch_topology_groups.call_args_list
        assert rename_call[1]["names"] == ["app-stack"]
        assert "to_parent_topology_group_names" not in rename_call[1]
        # the move addresses the group by its new name
        assert move_call[1]["names"] == ["app-stack-qa"]
        assert move_call[1]["to_parent_topology_group_names"] == ["root"]
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_parent_already_set_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(parent="root")
        blade = _blade(
            tgroups={
                "app-stack": _tgroup("app-stack", parent="root"),
                "root": _tgroup("root"),
            }
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.patch_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch("plugins.modules.purefb_tgroup.TgroupMembersPost")
    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_adds_missing_members_only(
        self, mock_ansible_module, mock_get_system, mock_loose_version, mock_payload
    ):
        module = _module(array=[LOCAL, PEER], tgroup=["child"])
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "child": _tgroup("child")},
            members={"app-stack": [_member(LOCAL, "remote-arrays")]},
            remote_arrays=[LOCAL, PEER],
        )
        with patch(
            "plugins.modules.purefb_tgroup._build_members_payload",
            return_value=mock_payload,
        ) as mock_build:
            _run(
                module, blade, mock_ansible_module, mock_get_system, mock_loose_version
            )

        mock_build.assert_called_once_with([PEER], ["child"])
        blade.post_topology_groups_members.assert_called_once_with(
            topology_group_names=["app-stack"], members=mock_payload
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_members_present_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(array=[LOCAL], tgroup=["child"])
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "child": _tgroup("child")},
            members={
                "app-stack": [
                    _member(LOCAL, "remote-arrays"),
                    _member("child", "topology-groups"),
                ]
            },
            remote_arrays=[LOCAL],
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups_members.assert_not_called()
        blade.patch_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_add_members_check_mode(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(array=[PEER])
        module.check_mode = True
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack")}, remote_arrays=[PEER]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups_members.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_add_members_fails_on_api_error(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(array=[PEER])
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack")}, remote_arrays=[PEER]
        )
        blade.post_topology_groups_members.return_value = _resp(
            400, errors=[_err("Array is already a member of another group")]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Failed to add members to topology group app-stack")
        assert "another group" in msg

    # ---------------- absent ----------------

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_absent_removes_listed_members_only(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent", array=[LOCAL, PEER], tgroup=["child"])
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "child": _tgroup("child")},
            members={
                "app-stack": [
                    _member(LOCAL, "remote-arrays"),
                    _member("child", "topology-groups"),
                ]
            },
            remote_arrays=[LOCAL, PEER],
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.delete_topology_groups_members.assert_called_once_with(
            topology_group_names=["app-stack"], member_names=[LOCAL, "child"]
        )
        blade.delete_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_absent_members_already_gone_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent", array=[PEER])
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack")},
            members={"app-stack": [_member(LOCAL, "remote-arrays")]},
            remote_arrays=[LOCAL, PEER],
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.delete_topology_groups_members.assert_not_called()
        blade.delete_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_deletes_tgroup(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent")
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.delete_topology_groups.assert_called_once_with(names=["app-stack"])
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_delete_surfaces_error_context(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent")
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        blade.delete_topology_groups.return_value = _resp(
            400, errors=[_err(None, "Topology group is referenced by preset p1")]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert msg == (
            "Failed to delete topology group app-stack. "
            "Error: Topology group is referenced by preset p1"
        )

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_delete_check_mode_skips_call(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent")
        module.check_mode = True
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.delete_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_delete_nonexistent_is_noop(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent")
        blade = _blade()
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.delete_topology_groups.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    # ---------------- validation ----------------

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rejects_self_as_parent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(parent="app-stack")
        blade = _blade()
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert "its own parent" in module.fail_json.call_args[1]["msg"]
        blade.post_topology_groups.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rejects_parent_that_is_also_child(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(parent="root", tgroup=["root"])
        blade = _blade(tgroups={"root": _tgroup("root")})
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert "both parent and child" in module.fail_json.call_args[1]["msg"]

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rejects_missing_parent(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(parent="ghost")
        blade = _blade()
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert (
            module.fail_json.call_args[1]["msg"]
            == "Parent topology group ghost does not exist."
        )

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rejects_move_under_direct_child(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(parent="child")
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "child": _tgroup("child")},
            members={"app-stack": [_member("child", "topology-groups")]},
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert "direct child" in module.fail_json.call_args[1]["msg"]
        blade.patch_topology_groups.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rejects_missing_child(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(tgroup=["ghost"])
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert "Child topology group not found" in module.fail_json.call_args[1]["msg"]
        blade.post_topology_groups_members.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rejects_array_outside_fleet(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(array=[LOCAL, "stranger"])
        blade = _blade(remote_arrays=[LOCAL])
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert module.fail_json.call_args[1]["msg"] == "Array not found: stranger"
        blade.post_topology_groups.assert_not_called()

    # ---------------- preconditions ----------------

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_fails_on_unsupported_api_version(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=True)
        module = _module()
        blade = _blade()
        blade.get_versions.return_value.items = ["2.17", "2.25"]
        mock_ansible_module.return_value = module
        mock_get_system.return_value = blade
        try:
            main()
        except SystemExit:
            pass

        msg = module.fail_json.call_args[1]["msg"]
        assert "REST version not supported" in msg
        assert "2.26" in msg
        blade.get_fleets.assert_not_called()
        blade.get_topology_groups.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_fails_outside_fleet_before_any_write(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        blade = _blade(in_fleet=False)
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        assert "member of a fleet" in module.fail_json.call_args[1]["msg"]
        blade.get_topology_groups.assert_not_called()
        blade.post_topology_groups.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", False)
    def test_main_fails_without_sdk(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        _run(module, Mock(), mock_ansible_module, mock_get_system, mock_loose_version)

        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]
        mock_get_system.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_passes_context_to_every_tgroup_call(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent", context="fleet1")
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.get_topology_groups.assert_called_once_with(
            names=["app-stack"], context_names=["fleet1"]
        )
        blade.get_topology_groups_members.assert_called_once_with(
            topology_group_names=["app-stack"], context_names=["fleet1"]
        )
        blade.delete_topology_groups.assert_called_once_with(
            names=["app-stack"], context_names=["fleet1"]
        )
        # fleet membership is a local question, never context-scoped
        blade.get_fleets.assert_called_once_with()

    # ---------------- convergence and read failures ----------------

    @patch("plugins.modules.purefb_tgroup.TgroupPatch")
    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_rename_already_done_converges_parent_and_members(
        self, mock_ansible_module, mock_get_system, mock_loose_version, mock_patch
    ):
        # An earlier run renamed the group; parent and members still converge
        module = _module(rename="app-stack-qa", parent="root", array=[PEER])
        blade = _blade(
            tgroups={"app-stack-qa": _tgroup("app-stack-qa"), "root": _tgroup("root")},
            remote_arrays=[PEER],
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups.assert_not_called()
        blade.get_topology_groups_members.assert_called_once_with(
            topology_group_names=["app-stack-qa"]
        )
        blade.patch_topology_groups.assert_called_once_with(
            names=["app-stack-qa"],
            topology_group=mock_patch.return_value,
            to_parent_topology_group_names=["root"],
        )
        kwargs = blade.post_topology_groups_members.call_args[1]
        assert kwargs["topology_group_names"] == ["app-stack-qa"]
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_read_forbidden_explains_identity(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        blade = _blade()
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(403, errors=[])
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Failed to read topology group app-stack")
        assert "directory-backed" in msg
        blade.post_topology_groups.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_read_not_permitted_explains_identity(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        blade = _blade()
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(
            400, errors=[_err("Operation not permitted.")]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Failed to read topology group app-stack")
        assert "directory-backed" in msg
        blade.post_topology_groups.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_absent_with_refused_context_fails_instead_of_ok(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        # The array refuses context_names on /topology-groups: that is a
        # failed read, not "group already gone"
        module = _module(state="absent", context="fleet1")
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(
            400, errors=[_err(CONTEXT_REFUSED)]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.get_topology_groups.assert_called_once_with(
            names=["app-stack"], context_names=["fleet1"]
        )
        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith(
            "Failed to read topology group app-stack. Error: " + CONTEXT_REFUSED
        )
        assert "retry without the context option" in msg
        blade.delete_topology_groups.assert_not_called()
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_present_with_refused_context_does_not_create(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(parent="root", context="fleet1")
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(
            400, errors=[_err(CONTEXT_REFUSED)]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert msg.startswith("Failed to read topology group app-stack")
        assert "retry without the context option" in msg
        # neither a misleading "parent does not exist" nor a create attempt
        blade.get_topology_groups.assert_called_once()
        blade.post_topology_groups.assert_not_called()
        blade.patch_topology_groups.assert_not_called()
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_read_unexpected_error_does_not_create(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module()
        blade = _blade()
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(
            400, errors=[_err("Syntax error in query")]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert msg == (
            "Failed to read topology group app-stack. Error: Syntax error in query"
        )
        blade.post_topology_groups.assert_not_called()
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_creates_when_read_returns_empty_200(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        # Purity//FB answers an unknown name with 200 and no items
        module = _module()
        blade = _blade()
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(items=[])
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.post_topology_groups.assert_called_once_with(names=["app-stack"])
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_members_read_error_fails(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(state="absent", array=[LOCAL])
        blade = _blade(tgroups={"app-stack": _tgroup("app-stack")})
        blade.get_topology_groups_members.side_effect = None
        blade.get_topology_groups_members.return_value = _resp(
            500, errors=[_err("Internal error")]
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        msg = module.fail_json.call_args[1]["msg"]
        assert msg == (
            "Failed to read members of topology group app-stack. "
            "Error: Internal error"
        )
        blade.delete_topology_groups_members.assert_not_called()
        module.exit_json.assert_not_called()

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_absent_removes_stale_member_without_fleet_lookup(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        # PEER has left the fleet but is still listed as a member
        module = _module(state="absent", array=[PEER])
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack")},
            members={"app-stack": [_member(PEER, "remote-arrays")]},
            remote_arrays=[LOCAL],
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.get_remote_arrays.assert_not_called()
        blade.delete_topology_groups_members.assert_called_once_with(
            topology_group_names=["app-stack"], member_names=[PEER]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch("plugins.modules.purefb_tgroup.LooseVersion")
    @patch("plugins.modules.purefb_tgroup.get_system")
    @patch("plugins.modules.purefb_tgroup.AnsibleModule")
    @patch("plugins.modules.purefb_tgroup.HAS_PYPURECLIENT", True)
    def test_main_present_skips_lookup_for_existing_members(
        self, mock_ansible_module, mock_get_system, mock_loose_version
    ):
        module = _module(array=[LOCAL], tgroup=["child"])
        blade = _blade(
            tgroups={"app-stack": _tgroup("app-stack"), "child": _tgroup("child")},
            members={
                "app-stack": [
                    _member(LOCAL, "remote-arrays"),
                    _member("child", "topology-groups"),
                ]
            },
        )
        _run(module, blade, mock_ansible_module, mock_get_system, mock_loose_version)

        blade.get_remote_arrays.assert_not_called()
        blade.get_topology_groups.assert_called_once_with(names=["app-stack"])
        module.exit_json.assert_called_once_with(changed=False)


MOD = "plugins.modules.purefb_tgroup"
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
NO_NAMES = [
    ("tg1,tg2", LIST_OR_PATTERN),
    ("tg1,tg9", LIST_OR_PATTERN),
    ("tg1,", LIST_OR_PATTERN),
    (",tg1", LIST_OR_PATTERN),
    ("tg*", LIST_OR_PATTERN),
    ("*", LIST_OR_PATTERN),
    ("", "it is empty"),
    ("  ", "it is empty"),
    ("tg1\ntg2", "it holds a control character"),
]
WRITES = (
    "post_topology_groups",
    "patch_topology_groups",
    "delete_topology_groups",
    "post_topology_groups_members",
    "delete_topology_groups_members",
)


def _array(tgroups=(), members=None, in_fleet=True):
    """An array that reads the names of topology groups as a list or a pattern.

    A read takes a comma as a separator of names and * as a pattern, matches
    without regard to letter case and to the blanks around a name, and
    answers a name that is not there with 200 and no item. A name that is
    empty is refused. Every write is answered with 200.
    """
    stored = dict((name, _tgroup(name)) for name in tgroups)
    blade = _blade(tgroups=stored, members=members, in_fleet=in_fleet)

    def get_tgroups(names=None, **kwargs):
        found = []
        for given in names:
            if not given.strip():
                return _resp(400, errors=[_err("Missing or invalid parameter.")])
            for pattern in given.split(","):
                found.extend(
                    group
                    for name, group in sorted(stored.items())
                    if fnmatch.fnmatchcase(name.lower(), pattern.strip().lower())
                    and group not in found
                )
        return _resp(items=found)

    blade.get_topology_groups.side_effect = get_tgroups
    return blade


def _writes(blade):
    """Names of the requests of a run that are not reads."""
    return [call[0] for call in blade.method_calls if call[0] in WRITES]


def _run_absent(blade, check_mode=False, too_old=False, **params):
    """Run one task with the name helpers of the collection.

    Returns the module and the stand-in for the login to the array.
    """
    module = _module(**params)
    module.check_mode = check_mode
    with patch(MOD + ".AnsibleModule", return_value=module), patch(
        MOD + ".get_system", return_value=blade
    ) as get_system, patch(MOD + ".LooseVersion") as loose_version, patch(
        MOD + ".HAS_PYPURECLIENT", True
    ):
        loose_version.return_value.__gt__ = Mock(return_value=too_old)
        try:
            main()
        except SystemExit:
            pass
    return module, get_system


class TestPurefbTgroupAbsent:
    """state=absent reports no change for what is not there and removes only
    what the task names"""

    GROUPS = ("tg1", "tg2", "app-stack", "child")
    MEMBERS = {
        "tg1": [_member(LOCAL, "remote-arrays")],
        "app-stack": [
            _member(LOCAL, "remote-arrays"),
            _member(PEER, "remote-arrays"),
            _member("child", "topology-groups"),
        ],
    }

    def _held(self):
        return _array(self.GROUPS, self.MEMBERS)

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("absent_unless_one_object_name", "drop_unless_one_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    def test_the_array_reads_a_list_and_a_pattern(self):
        """What the name check protects from: one read, several groups."""
        read = self._held().get_topology_groups
        assert [g.name for g in read(names=["tg1,tg2"]).items] == ["tg1", "tg2"]
        assert [g.name for g in read(names=["tg1,tg9"]).items] == ["tg1"]
        assert [g.name for g in read(names=["tg1,"]).items] == ["tg1"]
        assert [g.name for g in read(names=["tg*"]).items] == ["tg1", "tg2"]
        assert [g.name for g in read(names=["app-*"]).items] == ["app-stack"]
        assert [g.name for g in read(names=[" TG1 "]).items] == ["tg1"]
        assert read(names=["tg9"]).items == []
        assert read(names=["  "]).status_code == 400

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("members", [None, [LOCAL]])
    @pytest.mark.parametrize("name, reason", NO_NAMES)
    def test_name_of_no_group_ends_the_removal_unchanged(
        self, name, reason, members, check_mode
    ):
        blade = self._held()
        module, get_system = _run_absent(
            blade, check_mode=check_mode, state="absent", name=name, array=members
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
    def test_pattern_that_matches_one_group_removes_nothing(self, check_mode):
        """app-* names no group, although the array answers with one."""
        for members in (None, [LOCAL]):
            blade = self._held()
            module, get_system = _run_absent(
                blade,
                check_mode=check_mode,
                state="absent",
                name="app-*",
                array=members,
            )
            module.exit_json.assert_called_once_with(changed=False)
            module.warn.assert_called_once()
            assert blade.mock_calls == []

    def test_only_a_removing_task_is_settled_by_its_name(self):
        """state=present is not ended by the name alone: the array is asked."""
        blade = self._held()
        module, get_system = _run_absent(blade, check_mode=True, name="tg1,tg*")
        module.warn.assert_not_called()
        get_system.assert_called_once()
        blade.get_topology_groups.assert_called_once_with(names=["tg1,tg*"])

    @pytest.mark.parametrize("name", ["TG1", " tg1 ", " Tg1"])
    def test_group_is_deleted_under_the_name_it_is_stored_by(self, name):
        blade = self._held()
        module, _login = _run_absent(blade, state="absent", name=name)
        blade.delete_topology_groups.assert_called_once_with(names=["tg1"])
        assert _writes(blade) == ["delete_topology_groups"]
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_missing_group_is_unchanged_without_a_warning(self, check_mode):
        for members in (None, [LOCAL]):
            blade = self._held()
            module, _login = _run_absent(
                blade, check_mode=check_mode, state="absent", name="tg9", array=members
            )
            module.fail_json.assert_not_called()
            module.warn.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "array, tgroup, warnings",
        [
            (["fb-*"], None, 1),
            (["fb-a,fa-b"], None, 1),
            ([""], None, 1),
            (None, ["chi*", "child,"], 1),
            (["*"], ["*"], 2),
        ],
    )
    def test_members_of_no_name_never_delete_the_group(
        self, array, tgroup, warnings, check_mode
    ):
        """The task removes members. With no name left it removes nothing:
        it does not become the removal of the group."""
        blade = self._held()
        module, get_system = _run_absent(
            blade,
            check_mode=check_mode,
            state="absent",
            array=array,
            tgroup=tgroup,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert module.warn.call_count == warnings
        get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_member_entries_of_no_name_are_left_out(self):
        blade = self._held()
        module, _login = _run_absent(
            blade,
            state="absent",
            array=[LOCAL, "fa-*", "fa-b,fb-a"],
            tgroup=[" child "],
        )
        blade.delete_topology_groups_members.assert_called_once_with(
            topology_group_names=["app-stack"], member_names=[LOCAL, "child"]
        )
        assert _writes(blade) == ["delete_topology_groups_members"]
        module.warn.assert_called_once_with(
            "array entries left out, none is the name of one object: "
            "'fa-*', 'fa-b,fb-a' ({0}). Nothing was removed for them.".format(
                LIST_OR_PATTERN
            )
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_member_removal_check_mode_agrees_with_the_real_run(self):
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=True, state="absent", array=[LOCAL, "fa-*"]
        )
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("members", [None, [LOCAL]])
    def test_array_in_no_fleet_has_nothing_to_remove(self, members, check_mode):
        blade = _array(in_fleet=False)
        module, _login = _run_absent(
            blade, check_mode=check_mode, state="absent", array=members
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_topology_groups.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_fusion_has_nothing_to_remove(self, check_mode):
        blade = self._held()
        blade.get_fleets.return_value = _resp(404, errors=[_err("Not found")])
        module, _login = _run_absent(blade, check_mode=check_mode, state="absent")
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_topology_groups.assert_not_called()
        assert _writes(blade) == []

    def test_array_without_fusion_still_fails_other_states(self):
        blade = self._held()
        blade.get_fleets.return_value = _resp(404, errors=[_err("Not found")])
        module, _login = _run_absent(blade)
        assert module.fail_json.call_args[1]["msg"] == (
            "Fusion is not enabled on this system."
        )
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_of_the_fleet_still_fails_a_removal(self, check_mode):
        """The state is unknown, so the task does not report ok."""
        blade = self._held()
        blade.get_fleets.return_value = _resp(
            400, errors=[_err("Operation not permitted.")]
        )
        module, _login = _run_absent(blade, check_mode=check_mode, state="absent")
        assert module.fail_json.call_args[1]["msg"] == (
            "Failed to read fleet membership. Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("members", [None, [LOCAL]])
    def test_array_without_topology_groups_has_nothing_to_remove(
        self, members, check_mode
    ):
        """REST below 2.26 has no topology groups."""
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, too_old=True, state="absent", array=members
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_fleets.assert_not_called()
        blade.get_topology_groups.assert_not_called()
        assert _writes(blade) == []

    def test_array_without_topology_groups_still_fails_other_states(self):
        blade = self._held()
        module, _login = _run_absent(blade, too_old=True)
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "options",
        [
            {"parent": "ghost"},
            {"parent": "tg1"},
            {"parent": "tg2", "rename": "tg2"},
            {"rename": "tg2"},
        ],
    )
    def test_parent_and_rename_are_not_used_by_a_removal(self, options, check_mode):
        """A parent that is missing, or is the group itself, decides nothing."""
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, state="absent", name="tg1", **options
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_topology_groups.assert_called_once_with(names=["tg1"])
        if check_mode:
            assert _writes(blade) == []
        else:
            blade.delete_topology_groups.assert_called_once_with(names=["tg1"])
            assert _writes(blade) == ["delete_topology_groups"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "options",
        [
            {"parent": "ghost"},
            {"parent": "tg9"},
            {"parent": "tg2", "tgroup": ["tg2"]},
            {"tgroup": ["tg9"]},
        ],
    )
    def test_missing_group_is_unchanged_whatever_the_other_options(
        self, options, check_mode
    ):
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, state="absent", name="tg9", **options
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "options",
        [
            {"tgroup": ["app-stack"]},
            {"tgroup": ["child"], "parent": "child"},
            {"tgroup": ["child"], "parent": "ghost"},
        ],
    )
    def test_member_removal_does_not_check_what_only_an_addition_needs(
        self, options, check_mode
    ):
        """A group is never a member of itself, so that name removes nothing;
        a parent is not used."""
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, state="absent", **options
        )
        module.fail_json.assert_not_called()
        removed = [name for name in options["tgroup"] if name == "child"]
        module.exit_json.assert_called_once_with(changed=bool(removed))
        if removed and not check_mode:
            blade.delete_topology_groups_members.assert_called_once_with(
                topology_group_names=["app-stack"], member_names=["child"]
            )
        else:
            assert _writes(blade) == []
        blade.delete_topology_groups.assert_not_called()

    def test_other_states_still_check_the_parent(self):
        blade = self._held()
        module, _login = _run_absent(blade, name="tg1", parent="ghost")
        assert module.fail_json.call_args[1]["msg"] == (
            "Parent topology group ghost does not exist."
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("members", [None, ["child"]])
    @pytest.mark.parametrize(
        "fleets",
        [_resp(items=[]), _resp(404, errors=[_err("Not found")])],
    )
    def test_context_fails_a_removal_on_an_array_in_no_fleet(
        self, fleets, members, check_mode
    ):
        """The task is about another array, and no array is in the fleet of
        an array that has none: the failure is the one the collection has
        for a context that is not in the fleet, whatever is removed."""
        blade = self._held()
        blade.get_fleets.return_value = fleets
        module, _login = _run_absent(
            blade, check_mode=check_mode, state="absent", context="fb-b", tgroup=members
        )
        module.fail_json.assert_called_once_with(
            msg="Array fb-b named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        module.exit_json.assert_not_called()
        blade.get_topology_groups.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "array, tgroup, warning",
        [
            ([], None, "array is empty and names no member"),
            (None, [], "tgroup is empty and names no member"),
            ([], [], "array and tgroup are empty and name no member"),
        ],
    )
    def test_member_list_given_empty_never_deletes_the_group(
        self, array, tgroup, warning, check_mode
    ):
        """Left out, the member options make the task the removal of the
        group. Given empty they name no member: nothing is removed."""
        blade = self._held()
        module, get_system = _run_absent(
            blade,
            check_mode=check_mode,
            state="absent",
            name=" app-stack ",
            array=array,
            tgroup=tgroup,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            warning + ", so nothing is removed. To delete topology group "
            "app-stack leave array and tgroup out."
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_empty_member_list_next_to_a_named_member_removes_that_member(self):
        blade = self._held()
        module, _login = _run_absent(blade, state="absent", array=[], tgroup=["child"])
        blade.delete_topology_groups_members.assert_called_once_with(
            topology_group_names=["app-stack"], member_names=["child"]
        )
        assert _writes(blade) == ["delete_topology_groups_members"]
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_member_options_left_out_delete_the_group(self):
        blade = self._held()
        module, _login = _run_absent(blade, state="absent", name="tg2")
        blade.delete_topology_groups.assert_called_once_with(names=["tg2"])
        assert _writes(blade) == ["delete_topology_groups"]
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_member_list_given_empty_is_used_as_before_by_other_states(self):
        """state=present with an empty list adds nothing, as before."""
        blade = self._held()
        module, _login = _run_absent(blade, name="tg2", array=[], tgroup=[])
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []

    def test_context_keeps_the_message_of_other_states_on_an_array_in_no_fleet(self):
        blade = _array(in_fleet=False)
        module, _login = _run_absent(blade, context="fb-b")
        module.fail_json.assert_called_once_with(
            msg="Topology groups require the array to be a member of a fleet."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_context_fails_a_removal_on_an_array_without_topology_groups(
        self, check_mode
    ):
        """The array named in context cannot be asked through this array."""
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, too_old=True, state="absent", context="fb-b"
        )
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        module.exit_json.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("state", ["absent", "present"])
    def test_context_that_is_not_in_the_fleet_is_named(self, state, check_mode):
        blade = self._held()
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(400, errors=[_err(NOT_IN_FLEET)])
        module, _login = _run_absent(
            blade, check_mode=check_mode, state=state, context="fb-b"
        )
        assert module.fail_json.call_args[1]["msg"] == (
            "Array fb-b named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        module.exit_json.assert_not_called()
        assert _writes(blade) == []

    def test_every_request_of_a_removal_carries_the_context(self):
        for options in ({}, {"array": [LOCAL]}):
            blade = self._held()
            module, _login = _run_absent(
                blade, state="absent", context="fb-b", **options
            )
            module.exit_json.assert_called_once_with(changed=True)
            requests = [
                call
                for call in blade.method_calls
                if call[0] not in ("get_fleets", "get_versions")
            ]
            assert len(requests) == 3
            for request in requests:
                assert request[2]["context_names"] == ["fb-b"]

    def test_no_request_of_a_removal_carries_a_context_that_is_not_given(self):
        for options in ({}, {"array": [LOCAL]}):
            blade = self._held()
            module, _login = _run_absent(blade, state="absent", **options)
            module.exit_json.assert_called_once_with(changed=True)
            assert len(blade.method_calls) >= 4
            for request in blade.method_calls:
                assert "context_names" not in request[2]


NOT_NAMED = (
    "name {0} is not the name of one topology group, and the array answered "
    "with topology group {1}, which the task does not name. Nothing was "
    "changed. The array reads a comma as the separator of a list of names "
    "and * as a pattern."
)
NO_NEW_NAME = (
    "rename {0} is not the name of one topology group: the array reads a "
    "comma as the separator of a list of names and * as a pattern."
)
# What a task with state=present can change on an existing topology group
CHANGES = [
    {"rename": "new1"},
    {"parent": "root"},
    {"array": [PEER]},
    {"tgroup": ["child"]},
    {"rename": "new1", "parent": "root", "array": [PEER], "tgroup": ["child"]},
]


class TestPurefbTgroupPresentNamesOneGroup:
    """state=present renames, moves and fills the topology group the task
    names, never one the array answers a list or a pattern with"""

    GROUPS = ("tg1", "tg2", "app-stack", "child", "root")

    def _held(self):
        blade = _array(self.GROUPS, {"tg1": [_member(LOCAL, "remote-arrays")]})
        blade.get_remote_arrays.return_value = _resp(
            items=[_ref(name, "remote-arrays") for name in (LOCAL, PEER)]
        )
        return blade

    def test_module_runs_with_the_name_helper_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in ("one_object_name", "same_object_name"):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("change", CHANGES)
    @pytest.mark.parametrize(
        "name, answered",
        [
            ("tg*", "tg1"),
            ("tg1,tg2", "tg1"),
            ("tg1,tg9", "tg1"),
            ("tg9,tg1", "tg1"),
            ("tg*,", "tg1"),
            (",tg1*", "tg1"),
            ("app-*", "app-stack"),
            ("*", "app-stack"),
        ],
    )
    def test_group_the_task_does_not_name_is_not_changed(
        self, name, answered, change, check_mode
    ):
        blade = self._held()
        module, _login = _run_absent(blade, check_mode=check_mode, name=name, **change)
        module.fail_json.assert_called_once_with(msg=NOT_NAMED.format(name, answered))
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        # the group is read, and nothing after that is asked or sent
        blade.get_topology_groups.assert_called_once_with(names=[name])
        blade.get_topology_groups_members.assert_not_called()
        blade.get_remote_arrays.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["tg1,", ",tg1", " tg1 , ", "TG1,", ",,tg1,"])
    def test_one_name_beside_a_comma_is_the_group_of_that_name(self, name, check_mode):
        """The array drops an empty entry of a list of names, so the answer
        is the group the task names, and that group is changed."""
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, name=name, parent="root", array=[PEER]
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_topology_groups_members.assert_called_once_with(
            topology_group_names=["tg1"]
        )
        if check_mode:
            assert _writes(blade) == []
            return
        assert _writes(blade) == [
            "patch_topology_groups",
            "post_topology_groups_members",
        ]
        # every write goes to the group under the name it is stored by
        assert blade.patch_topology_groups.call_args[1]["names"] == ["tg1"]
        assert blade.post_topology_groups_members.call_args[1][
            "topology_group_names"
        ] == ["tg1"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["tg1,", ",tg1", "tg1,,"])
    def test_one_name_beside_a_comma_answered_with_another_group_fails(
        self, name, check_mode
    ):
        """Only the group stored under the one name the task holds is taken."""
        blade = self._held()
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(
            items=[_tgroup("tg2"), _tgroup("tg1")]
        )
        module, _login = _run_absent(
            blade, check_mode=check_mode, name=name, array=[PEER]
        )
        module.fail_json.assert_called_once_with(msg=NOT_NAMED.format(name, "tg2"))
        blade.get_topology_groups_members.assert_not_called()
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["", "  ", "tg1\ntg2", ",", " , "])
    def test_group_answered_for_a_name_no_group_has_is_not_changed(
        self, name, check_mode
    ):
        blade = self._held()
        blade.get_topology_groups.side_effect = None
        blade.get_topology_groups.return_value = _resp(items=[_tgroup("tg1")])
        module, _login = _run_absent(
            blade, check_mode=check_mode, name=name, array=[PEER]
        )
        module.fail_json.assert_called_once_with(msg=NOT_NAMED.format(name, "tg1"))
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["gone", "tg1"])
    @pytest.mark.parametrize("rename", ["tg*", "tg1,tg2", "tg2,", ",tg2", "*", "n,m"])
    def test_new_name_that_is_a_list_or_a_pattern_is_refused(
        self, rename, name, check_mode
    ):
        blade = self._held()
        module, get_system = _run_absent(
            blade, check_mode=check_mode, name=name, rename=rename, array=[PEER]
        )
        module.fail_json.assert_called_once_with(msg=NO_NEW_NAME.format(rename))
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("rename", ["tg*", "tg1,tg2"])
    def test_removal_does_not_look_at_the_new_name(self, rename):
        blade = self._held()
        module, _login = _run_absent(blade, state="absent", name="tg2", rename=rename)
        module.fail_json.assert_not_called()
        blade.delete_topology_groups.assert_called_once_with(names=["tg2"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("name", ["zz*", "new1,new2", "new1,"])
    def test_name_the_array_answers_with_no_group_is_created_as_given(self, name):
        blade = self._held()
        module, _login = _run_absent(blade, name=name, array=[PEER])
        module.fail_json.assert_not_called()
        blade.post_topology_groups.assert_called_once_with(names=[name])
        assert blade.post_topology_groups_members.call_args[1][
            "topology_group_names"
        ] == [name]
        assert _writes(blade) == [
            "post_topology_groups",
            "post_topology_groups_members",
        ]
        module.exit_json.assert_called_once_with(changed=True)
        # check mode predicts the same and sends nothing
        blade = self._held()
        module, _login = _run_absent(blade, check_mode=True, name=name, array=[PEER])
        assert _writes(blade) == []
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["tg1", "TG1", " tg1 "])
    def test_named_group_is_changed_under_the_name_it_is_stored_by(
        self, name, check_mode
    ):
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, name=name, rename="new1", array=[PEER]
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _writes(blade) == []
            return
        assert _writes(blade) == [
            "patch_topology_groups",
            "post_topology_groups_members",
        ]
        assert blade.patch_topology_groups.call_args[1]["names"] == ["tg1"]
        assert blade.post_topology_groups_members.call_args[1][
            "topology_group_names"
        ] == ["new1"]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_rename_of_an_earlier_run_is_found_under_the_new_name(self, check_mode):
        blade = self._held()
        module, _login = _run_absent(
            blade, check_mode=check_mode, name="gone", rename="tg2", array=[PEER]
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.patch_topology_groups.assert_not_called()
        if not check_mode:
            assert blade.post_topology_groups_members.call_args[1][
                "topology_group_names"
            ] == ["tg2"]
