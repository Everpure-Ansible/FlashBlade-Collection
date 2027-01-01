# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_eviction_policy module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import fnmatch
import importlib
import itertools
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

from plugins.modules.purefb_eviction_policy import (
    main,
    _context_kwargs,
    _get_members,
    _get_policy,
    _keep_size_bytes,
)

MOD = "plugins.modules.purefb_eviction_policy"
GIB = 1073741824
# human_to_bytes lives in the mocked module_utils, so tests supply a fixed table.
SIZES = {"100G": 100 * GIB, "200G": 200 * GIB, "bad": 0}


def _fake_human_to_bytes(value):
    return SIZES.get(value, 0)


@pytest.fixture(autouse=True)
def fleet_helper():
    """Run the module with context_not_in_fleet() itself.

    module_utils is a stand-in here, and a stand-in for this helper would
    answer every refused read as an array that is not in the fleet.
    """
    common = importlib.import_module("plugins.module_utils.common")
    with patch(MOD + ".context_not_in_fleet", common.context_not_in_fleet):
        yield


def _base_params(**overrides):
    params = {
        "name": "edge_cache",
        "state": "present",
        "enabled": None,
        "keep_size": None,
        "rename": None,
        "file_systems": None,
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


def _response(status_code=200, items=None):
    res = Mock()
    res.status_code = status_code
    res.items = items if items is not None else []
    res.errors = []
    return res


_POLICY_IDS = itertools.count(1)


def _policy(name="edge_cache", enabled=True, keep_size=100 * GIB):
    policy = Mock(spec=["id", "name", "enabled", "keep_size", "is_local", "realms"])
    # Every policy has its own id, whatever it is called.
    policy.id = "policy-{0}".format(next(_POLICY_IDS))
    policy.name = name
    policy.enabled = enabled
    policy.keep_size = keep_size
    policy.is_local = True
    # The array reports the realm of a realm::policy name, and an empty list
    # for a policy that is not in a realm.
    policy.realms = []
    if "::" in name:
        realm = Mock(spec=["name"])
        realm.name = name.split("::", 1)[0]
        policy.realms = [realm]
    return policy


def _member(policy_name, fs_name):
    item = Mock(spec=["policy", "member"])
    item.policy = Mock(spec=["name"])
    item.policy.name = policy_name
    item.member = Mock(spec=["name"])
    item.member.name = fs_name
    return item


def _policies_by_name(existing, missing_status=200):
    """Side effect for get_data_eviction_policies that filters on names.

    C(missing_status) is the status of a lookup that matches nothing: 200
    is an empty list, 400 is the array's own answer for a name that does
    not exist. Names are matched without regard to case, as the array
    matches them, and come back as the policy carries them.
    """

    def _get(names=None, **kwargs):
        wanted = [name.lower() for name in names or []]
        items = [p for p in existing if p.name.lower() in wanted]
        if not items and missing_status != 200:
            return _response(status_code=missing_status)
        return _response(items=items)

    return _get


def _swap_policies(blade, policies, missing_status=200):
    """Side effect for a write that makes later lookups see C(policies)."""

    def _write(**kwargs):
        blade.get_data_eviction_policies.side_effect = _policies_by_name(
            policies, missing_status
        )
        return _response()

    return _write


def _blade(existing=None, members=None, missing_status=200):
    """Return a blade mock holding C(existing) policies with C(members) attached."""
    blade = Mock()
    blade.get_data_eviction_policies.side_effect = _policies_by_name(
        existing or [], missing_status
    )
    blade.get_data_eviction_policies_file_systems.return_value = _response(
        items=members or []
    )
    blade.post_data_eviction_policies.return_value = _response()
    blade.patch_data_eviction_policies.return_value = _response()
    blade.delete_data_eviction_policies.return_value = _response()
    blade.post_data_eviction_policies_file_systems.return_value = _response()
    blade.delete_data_eviction_policies_file_systems.return_value = _response()
    return blade


def _run_main(
    params, blade, check_mode=False, old_api=False, sdk=True, error="array says no"
):
    """Run main() against a prepared blade mock.

    C(error) is what get_error_message returns for any failed response.
    Returns (module, DataEvictionPolicyPost mock, DataEvictionPolicy mock).
    """
    module = _module(params, check_mode)
    with patch(MOD + ".HAS_PYPURECLIENT", sdk), patch(
        MOD + ".AnsibleModule", return_value=module
    ), patch(MOD + ".get_system", return_value=blade), patch(
        MOD + ".LooseVersion"
    ) as mock_loose_version, patch(
        MOD + ".DataEvictionPolicyPost"
    ) as mock_post_model, patch(
        MOD + ".DataEvictionPolicy"
    ) as mock_patch_model, patch(
        MOD + ".human_to_bytes", side_effect=_fake_human_to_bytes
    ), patch(
        MOD + ".get_error_message", return_value=error
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=old_api)
        try:
            main()
        except SystemExit:
            pass
    return module, mock_post_model, mock_patch_model


class TestPurefbEvictionPolicy:
    """Test cases for purefb_eviction_policy module"""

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

    def test_keep_size_bytes_none_when_unset(self):
        """_keep_size_bytes returns None when keep_size is not given"""
        module = _module(_base_params())
        assert _keep_size_bytes(module) is None

    def test_keep_size_bytes_plain_integer(self):
        """_keep_size_bytes treats a plain integer as bytes"""
        module = _module(_base_params(keep_size="1073741824"))
        with patch(MOD + ".human_to_bytes") as mock_h2b:
            assert _keep_size_bytes(module) == GIB
        mock_h2b.assert_not_called()

    def test_keep_size_bytes_human_size(self):
        """_keep_size_bytes converts a human size through human_to_bytes"""
        module = _module(_base_params(keep_size="100G"))
        with patch(MOD + ".human_to_bytes", side_effect=_fake_human_to_bytes) as h2b:
            assert _keep_size_bytes(module) == 100 * GIB
        h2b.assert_called_once_with("100G")

    def test_keep_size_bytes_invalid_fails(self):
        """_keep_size_bytes fails on a size human_to_bytes cannot parse"""
        module = _module(_base_params(keep_size="bad"))
        with patch(MOD + ".human_to_bytes", side_effect=_fake_human_to_bytes):
            try:
                _keep_size_bytes(module)
            except SystemExit:
                pass
        module.fail_json.assert_called_once()
        assert "not a valid size" in module.fail_json.call_args[1]["msg"]

    def test_get_policy_returns_first_item(self):
        """_get_policy returns the matching policy"""
        module = Mock()
        module.params = {"context": ""}
        policy = _policy()
        blade = _blade([policy])
        assert _get_policy(module, blade, "edge_cache") is policy
        blade.get_data_eviction_policies.assert_called_once_with(names=["edge_cache"])

    def test_get_policy_returns_none_when_missing(self):
        """_get_policy returns None when nothing matches"""
        module = Mock()
        module.params = {"context": ""}
        assert _get_policy(module, _blade([]), "edge_cache") is None

    def test_get_policy_returns_none_when_array_says_missing(self):
        """_get_policy reads the array's not-found answer as None"""
        module = _module(_base_params())
        blade = Mock()
        blade.get_data_eviction_policies.return_value = _response(status_code=400)
        with patch(
            MOD + ".get_error_message",
            return_value="Data eviction policy does not exist.",
        ):
            assert _get_policy(module, blade, "edge_cache") is None
        module.fail_json.assert_not_called()

    def test_get_policy_fails_on_other_error(self):
        """_get_policy fails on any error other than the not-found answer"""
        module = _module(_base_params())
        blade = Mock()
        blade.get_data_eviction_policies.return_value = _response(status_code=500)
        with patch(MOD + ".get_error_message", return_value="Internal error"):
            try:
                _get_policy(module, blade, "edge_cache")
            except SystemExit:
                pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read data eviction policy edge_cache" in msg
        assert "Internal error" in msg

    def test_get_policy_passes_context(self):
        """_get_policy passes context_names when a context is set"""
        module = Mock()
        module.params = {"context": "peer1"}
        blade = _blade([])
        _get_policy(module, blade, "edge_cache")
        blade.get_data_eviction_policies.assert_called_once_with(
            names=["edge_cache"], context_names=["peer1"]
        )

    def test_get_members_returns_sorted_names(self):
        """_get_members returns the attached file system names sorted"""
        module = _module(_base_params())
        blade = _blade(
            members=[_member("edge_cache", "fs_b"), _member("edge_cache", "fs_a")]
        )
        assert _get_members(module, blade) == ["fs_a", "fs_b"]
        blade.get_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=["edge_cache"]
        )

    def test_get_members_fails_on_error(self):
        """_get_members surfaces a members read failure"""
        module = _module(_base_params())
        blade = Mock()
        blade.get_data_eviction_policies_file_systems.return_value = _response(
            status_code=400
        )
        with patch(MOD + ".get_error_message", return_value="boom"):
            try:
                _get_members(module, blade)
            except SystemExit:
                pass
        module.fail_json.assert_called_once()
        assert "Failed to list file systems" in module.fail_json.call_args[1]["msg"]

    # ---------------- create ----------------

    def test_main_creates_policy(self):
        """Create posts keep_size only and returns the new policy"""
        created = _policy()
        blade = _blade([])
        blade.post_data_eviction_policies.side_effect = _swap_policies(blade, [created])

        module, post_model, patch_model = _run_main(
            _base_params(keep_size="100G"), blade
        )

        post_model.assert_called_once_with(keep_size=100 * GIB)
        call_kwargs = blade.post_data_eviction_policies.call_args[1]
        assert call_kwargs["names"] == ["edge_cache"]
        assert call_kwargs["policy"] is post_model.return_value
        patch_model.assert_not_called()
        blade.post_data_eviction_policies_file_systems.assert_not_called()
        module.exit_json.assert_called_once()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"] == {
            "name": "edge_cache",
            "enabled": True,
            "keep_size": 100 * GIB,
            "file_systems": [],
            "realms": [],
        }

    def test_main_create_passes_enabled(self):
        """Create forwards an explicit enabled flag"""
        blade = _blade([])
        module, post_model, _patch_model = _run_main(
            _base_params(keep_size="100G", enabled=False), blade
        )
        post_model.assert_called_once_with(keep_size=100 * GIB, enabled=False)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_requires_keep_size(self):
        """Create without keep_size fails before any write"""
        blade = _blade([])
        module, _post_model, _patch_model = _run_main(_base_params(), blade)
        module.fail_json.assert_called_once()
        assert "keep_size is required" in module.fail_json.call_args[1]["msg"]
        blade.post_data_eviction_policies.assert_not_called()

    def test_main_create_check_mode_skips_post(self):
        """Create in check mode reports changed without a POST"""
        blade = _blade([])
        module, post_model, _patch_model = _run_main(
            _base_params(keep_size="100G"), blade, check_mode=True
        )
        blade.post_data_eviction_policies.assert_not_called()
        post_model.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"] == {}

    def test_main_create_fails_on_api_error(self):
        """Create surfaces the array error"""
        blade = _blade([])
        blade.post_data_eviction_policies.return_value = _response(status_code=400)
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="100G"), blade
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to create data eviction policy edge_cache" in msg
        assert "array says no" in msg

    def test_main_create_attaches_file_systems(self):
        """Create attaches each requested file system after the POST"""
        blade = _blade([])
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="100G", file_systems=["fs_b", "fs_a"]), blade
        )
        calls = blade.post_data_eviction_policies_file_systems.call_args_list
        assert [c[1]["member_names"] for c in calls] == [["fs_a"], ["fs_b"]]
        assert all(c[1]["policy_names"] == ["edge_cache"] for c in calls)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_create_attach_refused_surfaces_array_error(self):
        """A refused attach fails with the array's message and a created note"""
        blade = _blade([])
        blade.post_data_eviction_policies_file_systems.return_value = _response(
            status_code=400
        )
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="100G", file_systems=["plain_fs"]), blade
        )
        blade.post_data_eviction_policies.assert_called_once()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to attach data eviction policy edge_cache" in msg
        assert "plain_fs" in msg
        assert "array says no" in msg
        assert "The policy was created" in msg

    # ---------------- update ----------------

    def test_main_updates_keep_size(self):
        """A different keep_size is patched"""
        blade = _blade([_policy()])
        module, post_model, patch_model = _run_main(
            _base_params(keep_size="200G"), blade
        )
        patch_model.assert_called_once_with(keep_size=200 * GIB)
        call_kwargs = blade.patch_data_eviction_policies.call_args[1]
        assert call_kwargs["names"] == ["edge_cache"]
        assert call_kwargs["policy"] is patch_model.return_value
        post_model.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_updates_enabled(self):
        """Disabling an enabled policy is patched"""
        blade = _blade([_policy()])
        module, _post_model, patch_model = _run_main(_base_params(enabled=False), blade)
        patch_model.assert_called_once_with(enabled=False)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_idempotent_rerun(self):
        """Matching settings and members produce no writes"""
        blade = _blade([_policy()], members=[_member("edge_cache", "fs_a")])
        module, post_model, patch_model = _run_main(
            _base_params(keep_size="100G", enabled=True, file_systems=["fs_a"]),
            blade,
        )
        post_model.assert_not_called()
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        blade.post_data_eviction_policies_file_systems.assert_not_called()
        blade.delete_data_eviction_policies_file_systems.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["file_systems"] == ["fs_a"]

    def test_main_update_check_mode_skips_patch(self):
        """Update in check mode reports changed without a PATCH"""
        blade = _blade([_policy()])
        module, _post_model, patch_model = _run_main(
            _base_params(keep_size="200G"), blade, check_mode=True
        )
        blade.patch_data_eviction_policies.assert_not_called()
        patch_model.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["keep_size"] == 100 * GIB

    def test_main_update_fails_on_api_error(self):
        """Update surfaces the array error"""
        blade = _blade([_policy()])
        blade.patch_data_eviction_policies.return_value = _response(status_code=400)
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="200G"), blade
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to update data eviction policy edge_cache" in msg
        assert "array says no" in msg

    def test_main_update_invalid_keep_size_fails_before_patch(self):
        """An unparsable keep_size fails without a PATCH"""
        blade = _blade([_policy()])
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="bad"), blade
        )
        module.fail_json.assert_called_once()
        assert "not a valid size" in module.fail_json.call_args[1]["msg"]
        blade.patch_data_eviction_policies.assert_not_called()

    def test_main_update_invalid_keep_size_fails_before_member_writes(self):
        """A bad keep_size with file_systems fails before any member call"""
        blade = _blade([_policy()], members=[_member("edge_cache", "fs_a")])
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="bad", file_systems=["fs_b"]), blade
        )
        module.fail_json.assert_called_once()
        assert "not a valid size" in module.fail_json.call_args[1]["msg"]
        blade.get_data_eviction_policies_file_systems.assert_not_called()
        blade.post_data_eviction_policies_file_systems.assert_not_called()
        blade.delete_data_eviction_policies_file_systems.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()

    # ---------------- rename ----------------

    def test_main_renames_policy(self):
        """Rename patches the name and reports under the new name"""
        old = _policy()
        new = _policy(name="site_b")
        blade = _blade([old])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(blade, [new])
        module, _post_model, patch_model = _run_main(
            _base_params(rename="site_b"), blade
        )
        patch_model.assert_called_once_with(name="site_b")
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            "edge_cache"
        ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "site_b"
        assert blade.get_data_eviction_policies_file_systems.call_args[1] == {
            "policy_names": ["site_b"]
        }

    def test_main_rename_already_applied_is_idempotent(self):
        """A rename whose target already exists is a no-op"""
        blade = _blade([_policy(name="site_b")])
        module, _post_model, patch_model = _run_main(
            _base_params(rename="site_b"), blade
        )
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        blade.post_data_eviction_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["name"] == "site_b"

    def test_main_rename_missing_policy_fails(self):
        """Renaming a policy that exists under neither name fails"""
        blade = _blade([])
        module, _post_model, _patch_model = _run_main(
            _base_params(rename="site_b"), blade
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        # Playbooks match on "does not exist" in this failure, so it stays.
        assert (
            "Cannot rename data eviction policy edge_cache: policy does not exist"
        ) in msg
        assert "neither does a policy named site_b" in msg
        blade.post_data_eviction_policies.assert_not_called()

    # ---------------- members ----------------

    def test_main_reconciles_members(self):
        """Missing file systems are attached and extras detached"""
        blade = _blade(
            [_policy()],
            members=[_member("edge_cache", "fs_a"), _member("edge_cache", "fs_b")],
        )
        module, _post_model, patch_model = _run_main(
            _base_params(file_systems=["fs_b", "fs_c"]), blade
        )
        attach = blade.post_data_eviction_policies_file_systems
        detach = blade.delete_data_eviction_policies_file_systems
        attach.assert_called_once_with(
            policy_names=["edge_cache"], member_names=["fs_c"]
        )
        detach.assert_called_once_with(
            policy_names=["edge_cache"], member_names=["fs_a"]
        )
        patch_model.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_empty_file_systems_detaches_all(self):
        """An empty list detaches every member"""
        blade = _blade(
            [_policy()],
            members=[_member("edge_cache", "fs_a"), _member("edge_cache", "fs_b")],
        )
        module, _post_model, _patch_model = _run_main(
            _base_params(file_systems=[]), blade
        )
        detach = blade.delete_data_eviction_policies_file_systems
        assert [c[1]["member_names"] for c in detach.call_args_list] == [
            ["fs_a"],
            ["fs_b"],
        ]
        blade.post_data_eviction_policies_file_systems.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_members_check_mode_skips_writes(self):
        """Member reconciliation in check mode reports changed without writes"""
        blade = _blade([_policy()], members=[_member("edge_cache", "fs_a")])
        module, _post_model, _patch_model = _run_main(
            _base_params(file_systems=["fs_b"]), blade, check_mode=True
        )
        blade.post_data_eviction_policies_file_systems.assert_not_called()
        blade.delete_data_eviction_policies_file_systems.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["file_systems"] == ["fs_a"]

    def test_main_attach_refused_on_update(self):
        """A refused attach on update surfaces the array's message"""
        blade = _blade([_policy()])
        blade.post_data_eviction_policies_file_systems.return_value = _response(
            status_code=400
        )
        module, _post_model, _patch_model = _run_main(
            _base_params(file_systems=["plain_fs"]), blade
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to attach data eviction policy edge_cache" in msg
        assert "array says no" in msg
        assert "The policy was created" not in msg

    # ---------------- delete ----------------

    def test_main_deletes_policy(self):
        """Delete detaches members first, then deletes the policy"""
        blade = _blade([_policy()], members=[_member("edge_cache", "fs_a")])
        module, _post_model, _patch_model = _run_main(
            _base_params(state="absent"), blade
        )
        blade.delete_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=["edge_cache"], member_names=["fs_a"]
        )
        blade.delete_data_eviction_policies.assert_called_once_with(
            names=["edge_cache"]
        )
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert "policy" not in result

    def test_main_delete_check_mode_skips_delete(self):
        """Delete in check mode reports changed without a DELETE"""
        blade = _blade([_policy()])
        module, _post_model, _patch_model = _run_main(
            _base_params(state="absent"), blade, check_mode=True
        )
        blade.delete_data_eviction_policies.assert_not_called()
        blade.get_data_eviction_policies_file_systems.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_delete_absent_policy_is_idempotent(self):
        """Deleting a missing policy reports no change"""
        blade = _blade([])
        module, _post_model, _patch_model = _run_main(
            _base_params(state="absent"), blade
        )
        blade.delete_data_eviction_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    def test_main_delete_fails_on_api_error(self):
        """Delete surfaces the array error and notes detached members"""
        blade = _blade([_policy()], members=[_member("edge_cache", "fs_a")])
        blade.delete_data_eviction_policies.return_value = _response(status_code=400)
        module, _post_model, _patch_model = _run_main(
            _base_params(state="absent"), blade
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to delete data eviction policy edge_cache" in msg
        assert "array says no" in msg
        assert "already been detached" in msg

    # ---------------- policy read errors ----------------

    def test_main_absent_fails_on_read_error(self):
        """A failed policy read with state=absent fails instead of reporting ok"""
        blade = _blade([])
        blade.get_data_eviction_policies.side_effect = None
        blade.get_data_eviction_policies.return_value = _response(status_code=500)
        module, _post_model, _patch_model = _run_main(
            _base_params(state="absent"), blade
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read data eviction policy edge_cache" in msg
        assert "array says no" in msg
        module.exit_json.assert_not_called()
        blade.delete_data_eviction_policies.assert_not_called()

    def test_main_present_fails_on_read_error_before_create(self):
        """A failed policy read with state=present fails without a POST"""
        blade = _blade([])
        blade.get_data_eviction_policies.side_effect = None
        blade.get_data_eviction_policies.return_value = _response(status_code=500)
        module, post_model, _patch_model = _run_main(
            _base_params(keep_size="100G"), blade
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to read data eviction policy edge_cache" in msg
        blade.post_data_eviction_policies.assert_not_called()
        post_model.assert_not_called()

    def test_main_not_found_answer_creates_policy(self):
        """The array's 400 not-found answer reads as absent and leads to a create"""
        created = _policy()
        blade = _blade([])
        blade.get_data_eviction_policies.side_effect = None
        blade.get_data_eviction_policies.return_value = _response(status_code=400)
        blade.post_data_eviction_policies.side_effect = _swap_policies(blade, [created])
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="100G"),
            blade,
            error="Data eviction policy does not exist.",
        )
        module.fail_json.assert_not_called()
        blade.post_data_eviction_policies.assert_called_once()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "edge_cache"

    def test_main_absent_not_found_answer_is_idempotent(self):
        """The array's 400 not-found answer with state=absent reports no change"""
        blade = _blade([])
        blade.get_data_eviction_policies.side_effect = None
        blade.get_data_eviction_policies.return_value = _response(status_code=400)
        module, _post_model, _patch_model = _run_main(
            _base_params(state="absent"),
            blade,
            error="Data eviction policy does not exist.",
        )
        module.fail_json.assert_not_called()
        blade.delete_data_eviction_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- gates and context ----------------

    def test_main_fails_on_unsupported_api_version(self):
        """An array below REST 2.21 is refused before any read or write"""
        blade = _blade([])
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="100G"), blade, old_api=True
        )
        module.fail_json.assert_called_once()
        assert "REST version not supported" in module.fail_json.call_args[1]["msg"]
        assert "2.21" in module.fail_json.call_args[1]["msg"]
        blade.get_data_eviction_policies.assert_not_called()
        blade.post_data_eviction_policies.assert_not_called()

    def test_main_fails_without_sdk(self):
        """Missing py-pure-client fails early"""
        blade = _blade([])
        module, _post_model, _patch_model = _run_main(
            _base_params(keep_size="100G"), blade, sdk=False
        )
        module.fail_json.assert_called_once()
        assert "py-pure-client" in module.fail_json.call_args[1]["msg"]
        blade.get_data_eviction_policies.assert_not_called()

    def test_main_passes_context_to_every_call(self):
        """A fleet context is forwarded as context_names on reads and writes"""
        blade = _blade([_policy()], members=[_member("edge_cache", "fs_a")])
        _run_main(
            _base_params(keep_size="200G", file_systems=[], context="peer1"), blade
        )
        for call in blade.get_data_eviction_policies.call_args_list:
            assert call[1]["context_names"] == ["peer1"]
        assert blade.get_data_eviction_policies_file_systems.call_args[1][
            "context_names"
        ] == ["peer1"]
        assert blade.delete_data_eviction_policies_file_systems.call_args[1][
            "context_names"
        ] == ["peer1"]
        assert blade.patch_data_eviction_policies.call_args[1]["context_names"] == [
            "peer1"
        ]


REALM_POLICY = "tenant1::edge_cache"
# What the array answers when the named policy does not exist, in a realm
# or outside one.
NOT_FOUND = "Data eviction policy does not exist."


def _realm_blade(existing=None, members=None):
    """A blade that answers a missing policy as the array does, with a 400."""
    return _blade(existing, members, missing_status=400)


def _run_realm(params, blade, check_mode=False):
    """Run main() with the array's not-found message for a failed lookup."""
    return _run_main(params, blade, check_mode=check_mode, error=NOT_FOUND)


def _lookups(blade):
    """Names of every policy lookup, in the order they were made."""
    calls = blade.get_data_eviction_policies.call_args_list
    return [call[1]["names"] for call in calls]


class TestPurefbEvictionPolicyRealms:
    """Policies in a realm, named realm::policy, next to array-level ones"""

    # ---------------- result ----------------

    def test_main_reports_the_realm_of_a_realm_policy(self):
        """The result carries the realms the array reports for the policy"""
        blade = _realm_blade([_policy(name=REALM_POLICY), _policy()])
        module, _post_model, patch_model = _run_realm(
            _base_params(name=REALM_POLICY, keep_size="100G"), blade
        )
        patch_model.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"] == {
            "name": REALM_POLICY,
            "enabled": True,
            "keep_size": 100 * GIB,
            "file_systems": [],
            "realms": ["tenant1"],
        }

    def test_main_reports_no_realms_when_the_array_reports_none(self):
        """A policy object without a realms attribute reports an empty list"""
        policy = Mock(spec=["name", "enabled", "keep_size"])
        policy.name = "edge_cache"
        policy.enabled = True
        policy.keep_size = 100 * GIB
        blade = _realm_blade([policy])
        module, _post_model, _patch_model = _run_realm(_base_params(), blade)
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["realms"] == []

    # ---------------- create, update, delete ----------------

    def test_main_creates_policy_in_a_realm(self):
        """Create in a realm posts the qualified names and reports the realm"""
        created = _policy(name=REALM_POLICY)
        blade = _realm_blade([_policy()])
        blade.post_data_eviction_policies.side_effect = _swap_policies(
            blade, [created, _policy()], missing_status=400
        )
        module, post_model, _patch_model = _run_realm(
            _base_params(
                name=REALM_POLICY, keep_size="100G", file_systems=["tenant1::fs_a"]
            ),
            blade,
        )
        post_model.assert_called_once_with(keep_size=100 * GIB)
        assert blade.post_data_eviction_policies.call_args[1]["names"] == [REALM_POLICY]
        blade.post_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[REALM_POLICY], member_names=["tenant1::fs_a"]
        )
        module.fail_json.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == REALM_POLICY
        assert result["policy"]["realms"] == ["tenant1"]

    def test_main_updates_the_realm_policy_not_its_array_level_twin(self):
        """Settings go to the realm policy; the same leaf name outside stays"""
        blade = _realm_blade([_policy(name=REALM_POLICY), _policy()])
        module, _post_model, patch_model = _run_realm(
            _base_params(name=REALM_POLICY, keep_size="200G", enabled=False), blade
        )
        patch_model.assert_called_once_with(enabled=False, keep_size=200 * GIB)
        blade.patch_data_eviction_policies.assert_called_once()
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            REALM_POLICY
        ]
        assert ["edge_cache"] not in _lookups(blade)
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_deletes_the_realm_policy_not_its_array_level_twin(self):
        """Delete addresses the realm policy by its qualified name only"""
        blade = _realm_blade([_policy(name=REALM_POLICY), _policy()])
        module, _post_model, _patch_model = _run_realm(
            _base_params(name=REALM_POLICY, state="absent"), blade
        )
        blade.delete_data_eviction_policies.assert_called_once_with(
            names=[REALM_POLICY]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_absent_realm_policy_is_unchanged(self):
        """state=absent for a missing realm policy leaves the twin alone"""
        blade = _realm_blade([_policy()])
        module, _post_model, _patch_model = _run_realm(
            _base_params(name=REALM_POLICY, state="absent"), blade
        )
        blade.delete_data_eviction_policies.assert_not_called()
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False
        assert _lookups(blade) == [[REALM_POLICY]]

    # ---------------- rename ----------------

    def test_main_bare_rename_stays_in_the_realm(self):
        """A bare new name for a realm policy is a name in that realm"""
        old = _policy(name=REALM_POLICY)
        new = _policy(name="tenant1::site_b")
        blade = _realm_blade([old])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(
            blade, [new], missing_status=400
        )
        module, _post_model, patch_model = _run_realm(
            _base_params(name=REALM_POLICY, rename="site_b"), blade
        )
        patch_model.assert_called_once_with(name="tenant1::site_b")
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            REALM_POLICY
        ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "tenant1::site_b"
        assert blade.get_data_eviction_policies_file_systems.call_args[1] == {
            "policy_names": ["tenant1::site_b"]
        }

    def test_main_bare_rename_check_mode_sends_nothing(self):
        """A bare rename in check mode reports changed without a PATCH"""
        blade = _realm_blade([_policy(name=REALM_POLICY), _policy(name="site_b")])
        module, _post_model, patch_model = _run_realm(
            _base_params(name=REALM_POLICY, rename="site_b"), blade, check_mode=True
        )
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        assert ["site_b"] not in _lookups(blade)
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == REALM_POLICY
        assert result["policy"]["realms"] == ["tenant1"]

    def test_main_qualified_rename_in_the_same_realm(self):
        """A new name qualified with the realm of the policy is sent as given"""
        old = _policy(name=REALM_POLICY)
        new = _policy(name="tenant1::site_b")
        blade = _realm_blade([old])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(
            blade, [new], missing_status=400
        )
        module, _post_model, patch_model = _run_realm(
            _base_params(name=REALM_POLICY, rename="tenant1::site_b"), blade
        )
        patch_model.assert_called_once_with(name="tenant1::site_b")
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "tenant1::site_b"
        assert result["policy"]["realms"] == ["tenant1"]

    def test_main_bare_rename_to_the_same_leaf_is_a_noop(self):
        """The bare leaf name of the realm policy itself is not a rename"""
        blade = _realm_blade([_policy(name=REALM_POLICY), _policy()])
        module, _post_model, patch_model = _run_realm(
            _base_params(name=REALM_POLICY, rename="edge_cache"), blade
        )
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["name"] == REALM_POLICY

    def test_main_rename_refused_by_the_array_is_relayed(self):
        """The array's refusal of a new name is relayed with its message"""
        blade = _blade([_policy(name=REALM_POLICY), _policy(name="site_b")])
        blade.patch_data_eviction_policies.return_value = _response(status_code=400)
        module, _post_model, patch_model = _run_main(
            _base_params(name=REALM_POLICY, rename="site_b"),
            blade,
            error="Policy already exists.",
        )
        patch_model.assert_called_once_with(name="tenant1::site_b")
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Failed to update data eviction policy tenant1::edge_cache" in msg
        assert "Policy already exists." in msg
        module.exit_json.assert_not_called()

    def test_main_rename_and_members_of_a_realm_policy(self):
        """Members are reconciled under the old name, then the PATCH renames"""
        old = _policy(name=REALM_POLICY)
        new = _policy(name="tenant1::site_b")
        blade = _realm_blade([old])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(
            blade, [new], missing_status=400
        )
        module, _post_model, patch_model = _run_realm(
            _base_params(
                name=REALM_POLICY, rename="site_b", file_systems=["tenant1::fs_a"]
            ),
            blade,
        )
        blade.post_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[REALM_POLICY], member_names=["tenant1::fs_a"]
        )
        patch_model.assert_called_once_with(name="tenant1::site_b")
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            REALM_POLICY
        ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "tenant1::site_b"

    # ---------------- rename already applied ----------------

    def test_main_bare_rename_already_applied_is_idempotent(self):
        """The already-applied lookup uses the realm-qualified new name"""
        blade = _realm_blade([_policy(name="tenant1::site_b")])
        module, _post_model, patch_model = _run_realm(
            _base_params(name=REALM_POLICY, rename="site_b"), blade
        )
        assert _lookups(blade)[:2] == [[REALM_POLICY], ["tenant1::site_b"]]
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        blade.post_data_eviction_policies.assert_not_called()
        module.fail_json.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["name"] == "tenant1::site_b"

    def test_main_already_applied_rename_manages_the_realm_policy(self):
        """With the new leaf name in both scopes only the realm policy changes"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy(name="site_b"), _policy("tenant1::site_b")])
            module, _post_model, patch_model = _run_realm(
                _base_params(name="tenant1::gone", rename="site_b", keep_size="200G"),
                blade,
                check_mode=check_mode,
            )
            assert ["site_b"] not in _lookups(blade)
            assert _lookups(blade)[:2] == [["tenant1::gone"], ["tenant1::site_b"]]
            module.fail_json.assert_not_called()
            result = module.exit_json.call_args[1]
            assert result["changed"] is True
            assert result["policy"]["name"] == "tenant1::site_b"
            assert result["policy"]["realms"] == ["tenant1"]
            if check_mode:
                blade.patch_data_eviction_policies.assert_not_called()
                continue
            patch_model.assert_called_once_with(keep_size=200 * GIB)
            blade.patch_data_eviction_policies.assert_called_once()
            assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
                "tenant1::site_b"
            ]

    def test_main_bare_rename_fallback_ignores_array_level_policy(self):
        """A policy with the new leaf name outside the realm is never the fallback"""
        for check_mode in (False, True):
            blade = _realm_blade(
                [_policy(name="site_b"), _policy(name="tenant2::site_b")]
            )
            module, _post_model, patch_model = _run_realm(
                _base_params(
                    name="tenant1::gone",
                    rename="site_b",
                    keep_size="200G",
                    enabled=False,
                ),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert (
                "Cannot rename data eviction policy tenant1::gone: policy does "
                "not exist, and neither does a policy named tenant1::site_b."
            ) in msg
            module.exit_json.assert_not_called()
            assert _lookups(blade) == [["tenant1::gone"], ["tenant1::site_b"]]
            patch_model.assert_not_called()
            blade.patch_data_eviction_policies.assert_not_called()
            blade.post_data_eviction_policies.assert_not_called()

    def test_main_rename_into_a_realm_is_refused(self):
        """A realm on the new name of an array-level policy fails before any read"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy(name="tenant1::site_b")])
            module, _post_model, patch_model = _run_realm(
                _base_params(name="gone", rename="tenant1::site_b", keep_size="200G"),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "Cannot rename data eviction policy gone to tenant1::site_b" in msg
            assert "cannot move a policy into or out of a realm" in msg
            module.exit_json.assert_not_called()
            blade.get_data_eviction_policies.assert_not_called()
            patch_model.assert_not_called()
            blade.patch_data_eviction_policies.assert_not_called()

    def test_main_rename_into_another_realm_is_refused(self):
        """A new name in another realm fails before any read; absent ignores it"""
        params = dict(name=REALM_POLICY, rename="tenant2::site_b")
        for check_mode in (False, True):
            blade = _realm_blade(
                [_policy(name=REALM_POLICY), _policy(name="tenant2::site_b")]
            )
            module, _post_model, patch_model = _run_realm(
                _base_params(**params), blade, check_mode=check_mode
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "cannot move a policy into or out of a realm" in msg
            module.exit_json.assert_not_called()
            blade.get_data_eviction_policies.assert_not_called()
            patch_model.assert_not_called()
            blade.patch_data_eviction_policies.assert_not_called()

        # rename is not used by state=absent, so it never blocks a delete
        blade = _realm_blade([_policy(name=REALM_POLICY)])
        module, _post_model, _patch_model = _run_realm(
            _base_params(state="absent", **params), blade
        )
        module.fail_json.assert_not_called()
        blade.delete_data_eviction_policies.assert_called_once_with(
            names=[REALM_POLICY]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_realm_in_another_case_is_not_refused(self):
        """A realm spelled in another case is the same realm

        The new name is sent with the realm as name spells it: the array
        refuses a new name whose realm is spelled in another way than the
        name the policy is addressed by.
        """
        blade = _realm_blade([_policy(name=REALM_POLICY)])
        module, _post_model, patch_model = _run_realm(
            _base_params(
                name=REALM_POLICY,
                rename="TENANT1::site_b",
                file_systems=["Tenant1::fs_a"],
            ),
            blade,
        )
        module.fail_json.assert_not_called()
        blade.post_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[REALM_POLICY], member_names=["Tenant1::fs_a"]
        )
        patch_model.assert_called_once_with(name="tenant1::site_b")
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            REALM_POLICY
        ]
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_fallback_with_the_realm_in_another_case(self):
        """An already-applied rename is found whatever the case of the realm"""
        blade = _realm_blade([_policy(name="tenant1::site_b")])
        module, _post_model, patch_model = _run_realm(
            _base_params(name="tenant1::gone", rename="TENANT1::site_b"), blade
        )
        assert _lookups(blade)[:2] == [["tenant1::gone"], ["tenant1::site_b"]]
        module.fail_json.assert_not_called()
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["name"] == "tenant1::site_b"

    # ---------------- array-level policies are unchanged ----------------

    def test_main_array_level_fallback_ignores_a_realm_policy(self):
        """An array-level rename already applied manages the array-level policy"""
        blade = _realm_blade([_policy(name="site_b"), _policy("tenant1::site_b")])
        module, _post_model, patch_model = _run_realm(
            _base_params(name="gone", rename="site_b", keep_size="200G"), blade
        )
        assert _lookups(blade)[:2] == [["gone"], ["site_b"]]
        assert ["tenant1::site_b"] not in _lookups(blade)
        patch_model.assert_called_once_with(keep_size=200 * GIB)
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == ["site_b"]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "site_b"

    def test_main_array_level_bare_rename_is_sent_as_given(self):
        """A bare new name for an array-level policy gets no realm"""
        old = _policy()
        new = _policy(name="site_b")
        blade = _realm_blade([old, _policy("tenant1::site_b")])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(
            blade, [new, _policy("tenant1::site_b")], missing_status=400
        )
        module, _post_model, patch_model = _run_realm(
            _base_params(rename="site_b"), blade
        )
        patch_model.assert_called_once_with(name="site_b")
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            "edge_cache"
        ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "site_b"

    def test_main_array_level_members_keep_their_names(self):
        """Members of an array-level policy are reported and matched as given"""
        blade = _realm_blade([_policy()], members=[_member("edge_cache", "fs_a")])
        module, _post_model, _patch_model = _run_realm(
            _base_params(file_systems=["fs_a"]), blade
        )
        blade.post_data_eviction_policies_file_systems.assert_not_called()
        blade.delete_data_eviction_policies_file_systems.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["file_systems"] == ["fs_a"]

    # ---------------- file systems ----------------

    def test_main_realm_policy_refuses_a_bare_file_system(self):
        """A bare file system on a realm policy fails before any read or write"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy(name=REALM_POLICY)])
            module, _post_model, _patch_model = _run_realm(
                _base_params(
                    name=REALM_POLICY, file_systems=["tenant1::fs_a", "project_data"]
                ),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "File system project_data is not in realm tenant1" in msg
            assert "tenant1::<file system>" in msg
            module.exit_json.assert_not_called()
            blade.get_data_eviction_policies.assert_not_called()
            blade.post_data_eviction_policies_file_systems.assert_not_called()
            blade.delete_data_eviction_policies_file_systems.assert_not_called()

    def test_main_realm_policy_refuses_a_file_system_of_another_realm(self):
        """A file system of another realm fails before any read or write"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy(name=REALM_POLICY)])
            module, _post_model, _patch_model = _run_realm(
                _base_params(name=REALM_POLICY, file_systems=["tenant2::fs_a"]),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "File system tenant2::fs_a is not in realm tenant1" in msg
            module.exit_json.assert_not_called()
            blade.get_data_eviction_policies.assert_not_called()
            blade.post_data_eviction_policies_file_systems.assert_not_called()

    def test_main_array_level_policy_refuses_a_realm_file_system(self):
        """A realm file system on an array-level policy fails before any read"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy()])
            module, _post_model, _patch_model = _run_realm(
                _base_params(file_systems=["fs_a", "tenant1::fs_b"]),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "File system tenant1::fs_b is in a realm" in msg
            assert "edge_cache is not in a realm" in msg
            module.exit_json.assert_not_called()
            blade.get_data_eviction_policies.assert_not_called()
            blade.post_data_eviction_policies_file_systems.assert_not_called()

    def test_main_realm_create_refuses_a_bare_file_system_before_the_post(self):
        """Create with a bare file system fails without creating the policy"""
        for check_mode in (False, True):
            blade = _realm_blade([])
            module, post_model, _patch_model = _run_realm(
                _base_params(
                    name=REALM_POLICY, keep_size="100G", file_systems=["project_data"]
                ),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "File system project_data is not in realm tenant1" in msg
            module.exit_json.assert_not_called()
            post_model.assert_not_called()
            blade.post_data_eviction_policies.assert_not_called()
            blade.post_data_eviction_policies_file_systems.assert_not_called()

    def test_main_realm_policy_attaches_a_file_system_of_its_realm(self):
        """A file system of the same realm is attached under its qualified name"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy(name=REALM_POLICY)])
            module, _post_model, patch_model = _run_realm(
                _base_params(name=REALM_POLICY, file_systems=["tenant1::fs_a"]),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_not_called()
            patch_model.assert_not_called()
            blade.delete_data_eviction_policies_file_systems.assert_not_called()
            result = module.exit_json.call_args[1]
            assert result["changed"] is True
            assert result["policy"]["realms"] == ["tenant1"]
            attach = blade.post_data_eviction_policies_file_systems
            if check_mode:
                attach.assert_not_called()
            else:
                attach.assert_called_once_with(
                    policy_names=[REALM_POLICY], member_names=["tenant1::fs_a"]
                )

    def test_main_empty_file_systems_is_accepted_in_any_scope(self):
        """An empty list names no file system, so it is never refused"""
        for name in (REALM_POLICY, "edge_cache"):
            blade = _realm_blade([_policy(name=name)])
            module, _post_model, _patch_model = _run_realm(
                _base_params(name=name, file_systems=[]), blade
            )
            module.fail_json.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- members as the array reports them ----------------

    def test_get_members_qualifies_bare_names_of_a_realm_policy(self):
        """Members reported without the realm prefix get the policy's realm"""
        module = _module(_base_params(name=REALM_POLICY))
        blade = _realm_blade(
            members=[
                _member("edge_cache", "fs_b"),
                _member(REALM_POLICY, "tenant1::fs_a"),
            ]
        )
        assert _get_members(module, blade) == ["tenant1::fs_a", "tenant1::fs_b"]
        blade.get_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[REALM_POLICY]
        )

    def test_main_realm_members_are_idempotent_in_either_form(self):
        """A rerun is unchanged whether members come back as realm::fs or fs"""
        for reported in ("fs_a", "tenant1::fs_a"):
            blade = _realm_blade(
                [_policy(name=REALM_POLICY)], members=[_member(REALM_POLICY, reported)]
            )
            module, _post_model, patch_model = _run_realm(
                _base_params(
                    name=REALM_POLICY, keep_size="100G", file_systems=["tenant1::fs_a"]
                ),
                blade,
            )
            patch_model.assert_not_called()
            blade.post_data_eviction_policies_file_systems.assert_not_called()
            blade.delete_data_eviction_policies_file_systems.assert_not_called()
            result = module.exit_json.call_args[1]
            assert result["changed"] is False
            assert result["policy"]["file_systems"] == ["tenant1::fs_a"]
            assert result["policy"]["realms"] == ["tenant1"]

    def test_main_realm_reconcile_uses_qualified_names(self):
        """Attach and detach address realm members by their qualified names"""
        blade = _realm_blade(
            [_policy(name=REALM_POLICY)],
            members=[_member("edge_cache", "fs_a"), _member("edge_cache", "fs_b")],
        )
        module, _post_model, _patch_model = _run_realm(
            _base_params(
                name=REALM_POLICY, file_systems=["tenant1::fs_b", "tenant1::fs_c"]
            ),
            blade,
        )
        blade.post_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[REALM_POLICY], member_names=["tenant1::fs_c"]
        )
        blade.delete_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[REALM_POLICY], member_names=["tenant1::fs_a"]
        )
        assert module.exit_json.call_args[1]["changed"] is True

    def test_main_realm_delete_detaches_by_qualified_name(self):
        """Delete detaches realm members by their qualified names first"""
        blade = _realm_blade(
            [_policy(name=REALM_POLICY)], members=[_member("edge_cache", "fs_a")]
        )
        module, _post_model, _patch_model = _run_realm(
            _base_params(name=REALM_POLICY, state="absent"), blade
        )
        blade.delete_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[REALM_POLICY], member_names=["tenant1::fs_a"]
        )
        blade.delete_data_eviction_policies.assert_called_once_with(
            names=[REALM_POLICY]
        )
        assert module.exit_json.call_args[1]["changed"] is True


class TestPurefbEvictionPolicyNames:
    """New names that are taken, and names given in another case"""

    # ---------------- the new name is taken ----------------

    def test_main_rename_to_a_name_another_realm_policy_has_is_refused(self):
        """A new name another policy of the realm has fails before any write"""
        for check_mode in (False, True):
            blade = _realm_blade(
                [_policy(name=REALM_POLICY), _policy(name="tenant1::site_b")]
            )
            module, _post_model, patch_model = _run_realm(
                _base_params(
                    name=REALM_POLICY,
                    rename="site_b",
                    keep_size="200G",
                    file_systems=["tenant1::fs_a"],
                ),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert (
                "Cannot rename data eviction policy tenant1::edge_cache to "
                "tenant1::site_b"
            ) in msg
            assert "a data eviction policy named tenant1::site_b already exists" in msg
            module.exit_json.assert_not_called()
            assert _lookups(blade) == [[REALM_POLICY], ["tenant1::site_b"]]
            patch_model.assert_not_called()
            blade.patch_data_eviction_policies.assert_not_called()
            blade.get_data_eviction_policies_file_systems.assert_not_called()
            blade.post_data_eviction_policies_file_systems.assert_not_called()

    def test_main_array_level_rename_to_a_taken_name_is_refused(self):
        """A new name another array-level policy has fails before any write"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy(), _policy(name="site_b")])
            module, _post_model, patch_model = _run_realm(
                _base_params(rename="site_b", enabled=False),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "Cannot rename data eviction policy edge_cache to site_b" in msg
            assert "already exists" in msg
            module.exit_json.assert_not_called()
            assert _lookups(blade) == [["edge_cache"], ["site_b"]]
            patch_model.assert_not_called()
            blade.patch_data_eviction_policies.assert_not_called()

    def test_main_rename_to_a_leaf_only_the_other_scope_has_is_sent(self):
        """A policy of the other scope with the new leaf name does not block"""
        old = _policy()
        twin = _policy(name="tenant1::site_b")
        blade = _realm_blade([old, twin])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(
            blade, [_policy(name="site_b"), twin], missing_status=400
        )
        module, _post_model, patch_model = _run_realm(
            _base_params(rename="site_b"), blade
        )
        module.fail_json.assert_not_called()
        assert ["tenant1::site_b"] not in _lookups(blade)
        patch_model.assert_called_once_with(name="site_b")
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "site_b"

    def test_main_rename_that_only_changes_the_case_is_sent_once(self):
        """The policy itself under the new name is not a taken name"""
        old = _policy(name=REALM_POLICY)
        blade = _realm_blade([old])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(
            blade, [_policy(name="tenant1::EDGE_CACHE")], missing_status=400
        )
        params = dict(name=REALM_POLICY, rename="tenant1::EDGE_CACHE")
        module, _post_model, patch_model = _run_realm(_base_params(**params), blade)
        module.fail_json.assert_not_called()
        patch_model.assert_called_once_with(name="tenant1::EDGE_CACHE")
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "tenant1::EDGE_CACHE"

        # the same task again: the old name still finds the policy
        blade.patch_data_eviction_policies.reset_mock()
        module, _post_model, patch_model = _run_realm(_base_params(**params), blade)
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- the realm in another case ----------------

    def test_main_name_with_the_realm_in_another_case_renames_once(self):
        """The new name carries the realm as name spells it, and only once"""
        blade = _realm_blade([_policy(name=REALM_POLICY)])
        blade.patch_data_eviction_policies.side_effect = _swap_policies(
            blade, [_policy(name="tenant1::site_b")], missing_status=400
        )
        params = dict(name="TENANT1::edge_cache", rename="site_b")
        module, _post_model, patch_model = _run_realm(_base_params(**params), blade)
        patch_model.assert_called_once_with(name="TENANT1::site_b")
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            "TENANT1::edge_cache"
        ]
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["policy"]["name"] == "tenant1::site_b"

        # the same task again: found under the new name, nothing is sent
        blade.patch_data_eviction_policies.reset_mock()
        for check_mode in (False, True):
            module, _post_model, patch_model = _run_realm(
                _base_params(**params), blade, check_mode=check_mode
            )
            module.fail_json.assert_not_called()
            patch_model.assert_not_called()
            blade.patch_data_eviction_policies.assert_not_called()
            result = module.exit_json.call_args[1]
            assert result["changed"] is False
            assert result["policy"]["name"] == "tenant1::site_b"

    def test_main_new_name_with_only_the_realm_in_another_case_is_a_noop(self):
        """The name the policy has, with the realm in another case, is no rename"""
        for check_mode in (False, True):
            blade = _realm_blade([_policy(name="tenant1::site_b")])
            module, _post_model, patch_model = _run_realm(
                _base_params(name="tenant1::site_b", rename="TENANT1::site_b"),
                blade,
                check_mode=check_mode,
            )
            module.fail_json.assert_not_called()
            patch_model.assert_not_called()
            blade.patch_data_eviction_policies.assert_not_called()
            assert _lookups(blade)[0] == ["tenant1::site_b"]
            assert module.exit_json.call_args[1]["changed"] is False

    def test_main_realm_policy_reported_under_its_bare_name_is_not_renamed(self):
        """Only the part after the realm decides whether a rename is needed"""
        bare = _policy(name="site_b")

        def _get(names=None, **kwargs):
            if names == ["tenant1::site_b"]:
                return _response(items=[bare])
            return _response(status_code=400)

        blade = _realm_blade()
        blade.get_data_eviction_policies.side_effect = _get
        module, _post_model, patch_model = _run_realm(
            _base_params(name="tenant1::gone", rename="site_b"), blade
        )
        module.fail_json.assert_not_called()
        patch_model.assert_not_called()
        blade.patch_data_eviction_policies.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is False

    # ---------------- file systems in another case ----------------

    def test_main_file_system_in_another_case_is_the_attached_one(self):
        """A member listed in another case is neither attached nor detached"""
        cases = (
            (REALM_POLICY, "tenant1::fs_a", "TENANT1::FS_A"),
            ("edge_cache", "fs_a", "FS_A"),
        )
        for name, attached, listed in cases:
            for check_mode in (False, True):
                blade = _realm_blade(
                    [_policy(name=name)], members=[_member(name, attached)]
                )
                module, _post_model, _patch_model = _run_realm(
                    _base_params(name=name, file_systems=[listed]),
                    blade,
                    check_mode=check_mode,
                )
                module.fail_json.assert_not_called()
                blade.post_data_eviction_policies_file_systems.assert_not_called()
                blade.delete_data_eviction_policies_file_systems.assert_not_called()
                result = module.exit_json.call_args[1]
                assert result["changed"] is False
                assert result["policy"]["file_systems"] == [attached]

    def test_main_reconcile_matches_members_without_case(self):
        """Only members missing or surplus whatever their case are written"""
        blade = _realm_blade(
            [_policy()],
            members=[_member("edge_cache", "fs_a"), _member("edge_cache", "fs_b")],
        )
        module, _post_model, _patch_model = _run_realm(
            _base_params(file_systems=["FS_A", "fs_c"]), blade
        )
        blade.post_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=["edge_cache"], member_names=["fs_c"]
        )
        blade.delete_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=["edge_cache"], member_names=["fs_b"]
        )
        assert module.exit_json.call_args[1]["changed"] is True


# ---------------- a task that removes reports ok for what is not there ----------------

NOT_IN_FLEET = "Cannot find array in fleet"
NO_PARAMETER = "Missing or invalid parameter."
LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
EMPTY = "it is empty"
CONTROL = "it holds a control character"
# A name that no policy can have, the option the warning names and why.
NO_POLICY_NAMES = [
    ("edge_cache,site_b", "name", LIST_OR_PATTERN),
    ("edge_cache,", "name", LIST_OR_PATTERN),
    (",edge_cache", "name", LIST_OR_PATTERN),
    ("edge*", "name", LIST_OR_PATTERN),
    ("*", "name", LIST_OR_PATTERN),
    ("tenant1::edge*", "name", LIST_OR_PATTERN),
    ("tenant1::edge_cache,tenant1::site_b", "name", LIST_OR_PATTERN),
    ("", "name", EMPTY),
    ("   ", "name", EMPTY),
    ("edge_cache\nsite_b", "name", CONTROL),
]
# A name that passes as a whole although its realm or its policy is empty.
NO_POLICY_PARTS = [
    ("::edge_cache", "realm of name", "", EMPTY),
    (" ::edge_cache", "realm of name", " ", EMPTY),
    ("tenant1::", "policy of name", "", EMPTY),
    ("tenant1::  ", "policy of name", "  ", EMPTY),
]


def _warning_text(option, value, reason):
    """The warning of the collection for a value that is no name"""
    return "{0} {1!r} is not the name of one object: {2}. Nothing was removed.".format(
        option, value, reason
    )


def _refusal(message, status_code=400):
    """An answer of the array that is not 200: errors and no items"""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status_code
    error = Mock(spec=["message", "context"])
    error.message = message
    error.context = None
    res.errors = [error]
    return res


def _array_message(response, default="Unknown error"):
    """What get_error_message() returns for an answer of the stand-in array"""
    errors = getattr(response, "errors", None)
    return errors[0].message if errors else default


def _array(existing=None, members=None, fleet=("array1",)):
    """A blade that reads names as the array does.

    A read takes a comma as the separator of a list of names, ignoring an
    empty entry, and * as a pattern; it ignores letter case and the blanks
    around a name and returns each policy under its stored name. A name
    that matches nothing is answered with 400, an empty name with the
    answer for a missing parameter and a context that is not in the fleet
    with the answer for that.
    """
    existing = list(existing or [])
    blade = _blade(existing, members)

    def _get(names=None, **kwargs):
        context = kwargs.get("context_names")
        if context and context[0] not in fleet:
            return _refusal(NOT_IN_FLEET)
        wanted = [name.strip().lower() for name in ",".join(names).split(",")]
        wanted = [name for name in wanted if name]
        if not wanted:
            return _refusal(NO_PARAMETER)
        items = [
            policy
            for policy in existing
            if [name for name in wanted if fnmatch.fnmatchcase(policy.name, name)]
        ]
        if not items:
            return _refusal(NOT_FOUND)
        return _response(items=items)

    blade.get_data_eviction_policies.side_effect = _get
    return blade


def _run_array(params, blade, check_mode=False, old_api=False):
    """Run main() with the messages of the stand-in array.

    Returns the module and the get_system() stand-in.
    """
    module = _module(params, check_mode)
    with patch(MOD + ".HAS_PYPURECLIENT", True), patch(
        MOD + ".AnsibleModule", return_value=module
    ), patch(MOD + ".get_system", return_value=blade) as get_system, patch(
        MOD + ".LooseVersion"
    ) as mock_loose_version, patch(
        MOD + ".DataEvictionPolicyPost"
    ), patch(
        MOD + ".DataEvictionPolicy"
    ), patch(
        MOD + ".human_to_bytes", side_effect=_fake_human_to_bytes
    ), patch(
        MOD + ".get_error_message", _array_message
    ):
        mock_loose_version.return_value.__gt__ = Mock(return_value=old_api)
        try:
            main()
        except SystemExit:
            pass
    return module, get_system


def _writes(blade):
    """The names of the requests of a run that are no read"""
    return [call[0] for call in blade.mock_calls if not call[0].startswith("get_")]


class TestPurefbEvictionPolicyAbsent:
    """state=absent reports ok for a policy that is not, or cannot be, there"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MOD], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, option, reason", NO_POLICY_NAMES)
    def test_name_of_no_policy_ends_the_delete_unchanged(
        self, name, option, reason, check_mode
    ):
        blade = _array(
            [_policy(), _policy(name="site_b"), _policy(name="tenant1::edge_cache")],
            members=[_member("edge_cache", "fs_a")],
        )
        module, get_system = _run_array(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_warning_text(option, name, reason))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, option, value, reason", NO_POLICY_PARTS)
    def test_realm_or_policy_of_no_name_ends_the_delete_unchanged(
        self, name, option, value, reason, check_mode
    ):
        blade = _array([_policy(), _policy(name="tenant1::edge_cache")])
        module, get_system = _run_array(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(_warning_text(option, value, reason))
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["edge*", "edge_cache,", "*"])
    def test_pattern_or_list_that_matches_one_policy_deletes_nothing(
        self, name, check_mode
    ):
        """The read would answer with the one policy; it is not asked"""
        blade = _array([_policy()], members=[_member("edge_cache", "fs_a")])
        module, _get_system = _run_array(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )
        assert module.exit_json.call_args[1]["changed"] is False
        assert _writes(blade) == []

    @pytest.mark.parametrize("name", ["edge_cache,", ",edge_cache", "", "tenant1::"])
    def test_only_a_delete_is_settled_by_its_name(self, name):
        """state=present sends such a name to the array, as before. A list of
        names and a pattern are refused for it, see
        TestPurefbEvictionPolicyFileSystemsOfOnePolicy."""
        blade = _array([_policy(), _policy(name="site_b")])
        module, get_system = _run_array(
            _base_params(name=name, keep_size="100G"), blade, check_mode=True
        )
        module.warn.assert_not_called()
        get_system.assert_called_once()
        assert blade.get_data_eviction_policies.call_args_list[0][1] == {
            "names": [name]
        }

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "name", ["site_b", "tenant1::site_b", "tenant2::edge_cache"]
    )
    def test_missing_policy_or_realm_is_unchanged_without_a_warning(
        self, name, check_mode
    ):
        blade = _array([_policy(), _policy(name="tenant1::edge_cache")])
        module, _get_system = _run_array(
            _base_params(name=name, state="absent"), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _writes(blade) == []

    @pytest.mark.parametrize(
        "name, stored",
        [
            ("EDGE_CACHE", "edge_cache"),
            ("  edge_cache ", "edge_cache"),
            (" Tenant1::Edge_Cache ", "tenant1::edge_cache"),
        ],
    )
    def test_policy_is_deleted_under_its_stored_name(self, name, stored):
        """Another letter case and blanks around the name are the same policy"""
        blade = _array(
            [_policy(), _policy(name="tenant1::edge_cache")],
            members=[_member(stored, "fs_a")],
        )
        member = "tenant1::fs_a" if "::" in stored else "fs_a"
        module, _get_system = _run_array(_base_params(name=name, state="absent"), blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.get_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[stored]
        )
        blade.delete_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=[stored], member_names=[member]
        )
        blade.delete_data_eviction_policies.assert_called_once_with(names=[stored])
        module.exit_json.assert_called_once_with(changed=True)

    def test_stored_name_is_not_read_in_check_mode(self):
        blade = _array([_policy()], members=[_member("edge_cache", "fs_a")])
        module, _get_system = _run_array(
            _base_params(name=" EDGE_CACHE ", state="absent"), blade, check_mode=True
        )
        module.exit_json.assert_called_once_with(changed=True)
        assert _writes(blade) == []
        blade.get_data_eviction_policies_file_systems.assert_not_called()

    def test_policy_returned_under_another_form_is_deleted_under_the_task_name(self):
        """A realm policy the array reports under its bare name is not
        deleted under that name, which an array-level policy can have"""
        bare = _policy(name="edge_cache")
        blade = _array([_policy(name="other")])
        blade.get_data_eviction_policies.side_effect = None
        blade.get_data_eviction_policies.return_value = _response(items=[bare])
        module, _get_system = _run_array(
            _base_params(name=" tenant1::edge_cache ", state="absent"), blade
        )
        module.fail_json.assert_not_called()
        blade.get_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=["tenant1::edge_cache"]
        )
        blade.delete_data_eviction_policies.assert_called_once_with(
            names=["tenant1::edge_cache"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_data_eviction_policies_is_unchanged(self, check_mode):
        """An array older than REST 2.21 holds no such policy to delete"""
        blade = _array([])
        module, get_system = _run_array(
            _base_params(state="absent"), blade, check_mode=check_mode, old_api=True
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        get_system.assert_called_once()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_data_eviction_policies_cannot_answer_for_a_context(
        self, check_mode
    ):
        """The policy of the task is one of another array, which may hold it"""
        blade = _array([])
        module, _get_system = _run_array(
            _base_params(state="absent", context="array1"),
            blade,
            check_mode=check_mode,
            old_api=True,
        )
        module.exit_json.assert_not_called()
        module.warn.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="FlashBlade REST version not supported. Minimum version required: 2.21"
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_name_of_no_policy_is_settled_before_the_context_is_looked_at(
        self, check_mode
    ):
        blade = _array([])
        module, get_system = _run_array(
            _base_params(name="edge*", state="absent", context="array1"),
            blade,
            check_mode=check_mode,
            old_api=True,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            _warning_text("name", "edge*", LIST_OR_PATTERN)
        )
        get_system.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_data_eviction_policies_still_refuses_a_create(
        self, check_mode
    ):
        blade = _array([])
        module, _get_system = _run_array(
            _base_params(keep_size="100G"), blade, check_mode=check_mode, old_api=True
        )
        module.exit_json.assert_not_called()
        assert module.fail_json.call_args[1]["msg"] == (
            "FlashBlade REST version not supported. Minimum version required: 2.21"
        )
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "task", [{"state": "absent"}, {"keep_size": "100G"}], ids=["absent", "present"]
    )
    def test_context_that_is_not_in_the_fleet_fails(self, task, check_mode):
        blade = _array([_policy()])
        module, _get_system = _run_array(
            _base_params(context="array9", **task), blade, check_mode=check_mode
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Array array9 named in context is not in the fleet. "
            "Error: Cannot find array in fleet"
        )
        assert _writes(blade) == []

    def test_context_that_is_in_the_fleet_reaches_every_request(self):
        blade = _array([_policy()], members=[_member("edge_cache", "fs_a")])
        module, _get_system = _run_array(
            _base_params(context="array1", state="absent"), blade
        )
        module.fail_json.assert_not_called()
        blade.delete_data_eviction_policies_file_systems.assert_called_once_with(
            policy_names=["edge_cache"],
            member_names=["fs_a"],
            context_names=["array1"],
        )
        blade.delete_data_eviction_policies.assert_called_once_with(
            names=["edge_cache"], context_names=["array1"]
        )

    @pytest.mark.parametrize("context", ["", "array1"])
    def test_any_other_refused_read_is_still_a_failure(self, context):
        """What the array holds is not known, so the delete cannot say absent"""
        blade = _array([_policy()])
        blade.get_data_eviction_policies.side_effect = None
        blade.get_data_eviction_policies.return_value = _refusal(
            "Operation not permitted.", 403
        )
        module, _get_system = _run_array(
            _base_params(context=context, state="absent"), blade
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg="Failed to read data eviction policy edge_cache. "
            "Error: Operation not permitted."
        )
        assert _writes(blade) == []


# ---------------- every request goes to the array of the context ----------------


def _request_contexts(blade):
    """The context of every request of a run, None for a request without one"""
    return [kwargs.get("context_names") for _name, _args, kwargs in blade.mock_calls]


def _every_request_runs(context):
    """Run tasks that between them send every request of the module.

    Returns the blades of the runs: a new policy with a file system, a
    policy that is changed, renamed and reconciled, and a deleted policy.
    """
    blades = []
    for task, existing in [
        ({"keep_size": "100G", "file_systems": ["fs_a"]}, []),
        (
            {"keep_size": "200G", "rename": "site_b", "file_systems": ["fs_c"]},
            [_policy()],
        ),
        ({"state": "absent"}, [_policy()]),
    ]:
        blade = _array(
            existing,
            members=[_member("edge_cache", "fs_a")] if existing else [],
            fleet=("array1",),
        )
        module, _get_system = _run_array(_base_params(context=context, **task), blade)
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        blades.append(blade)
    return blades


class TestPurefbEvictionPolicyContext:
    """A task with a context sends every request to the array it names"""

    def test_every_request_carries_the_context(self):
        sent = set()
        for blade in _every_request_runs("array1"):
            contexts = _request_contexts(blade)
            assert contexts == [["array1"]] * len(contexts)
            sent.update(name for name, _args, _kwargs in blade.mock_calls)

        # no request of the module is left out
        assert sent == {
            "get_data_eviction_policies",
            "get_data_eviction_policies_file_systems",
            "post_data_eviction_policies",
            "patch_data_eviction_policies",
            "delete_data_eviction_policies",
            "post_data_eviction_policies_file_systems",
            "delete_data_eviction_policies_file_systems",
        }

    def test_no_request_carries_a_context_without_one(self):
        for blade in _every_request_runs(""):
            contexts = _request_contexts(blade)
            assert len(contexts) >= 3
            assert contexts == [None] * len(contexts)


# ---------------- file systems are attached to and detached from one policy ----------------

SEVERAL_POLICIES = (
    "Cannot attach or detach the file systems of data eviction policy {0}: "
    "{1} is not the name of one policy. The array reads a comma as a "
    "separator of names and * as a pattern, and file_systems is the list of "
    "the file systems of one policy."
)
ONE_POLICY = (
    "Cannot create or change data eviction policy {0}: {1} is not the name of "
    "one policy. The array reads a comma as a separator of names and * as a "
    "pattern, and a task manages one policy."
)
# What a task without file_systems can ask of a policy.
TASKS_WITHOUT_FILE_SYSTEMS = [
    {},
    {"enabled": False},
    {"keep_size": "200G"},
    {"rename": "site_c"},
]
NO_FILE_SYSTEM = (
    "file_systems entry '{0}' is not the name of a file system: {1}. Data "
    "eviction policy {2} is attached to file systems by their names."
)
# Names the array reads as more than one policy.
SEVERAL_NAMES = [
    "edge_cache,site_b",
    " edge_cache , site_b ",
    "edge_cache,,site_b",
    "site_b,edge_cache,",
    "edge*",
    "*",
    "edge_cache,site*",
    "tenant1::edge_cache,tenant1::site_b",
    "tenant1::edge*",
]
# One name with a comma at either end, which the array reads as that name.
ONE_NAME_AND_A_COMMA = ["edge_cache,", ",edge_cache", " edge_cache , "]
# An entry of file_systems that is no name of a file system, and why.
NO_FILE_SYSTEMS = [
    ("fs*", "the array reads * as a pattern"),
    ("*", "the array reads * as a pattern"),
    ("fs_a,fs*", "the array reads * as a pattern"),
    ("", "it is empty"),
    ("   ", "it is empty"),
    (",", "it is empty"),
    (" , ", "it is empty"),
    ("fs_a\nfs_b", "it holds a control character"),
]


def _members_array(policies):
    """A blade that reads policies and their file systems as the array does.

    policies maps the name of each policy to the file systems it is
    attached to. Both reads take a comma as the separator of a list of
    names and * as a pattern, so a read for such a name answers with the
    file systems of every policy it stands for.
    """
    blade = _array([_policy(name=name) for name in policies])

    def _get_members(policy_names=None, **kwargs):
        wanted = [name.strip().lower() for name in ",".join(policy_names).split(",")]
        return _response(
            items=[
                _member(name, fs_name)
                for name in policies
                if [item for item in wanted if item and fnmatch.fnmatchcase(name, item)]
                for fs_name in policies[name]
            ]
        )

    blade.get_data_eviction_policies_file_systems.side_effect = _get_members
    return blade


def _two_policies():
    return _members_array({"edge_cache": ["fs_a", "fs_b"], "site_b": ["fs_c"]})


def _attached(blade):
    """The file systems a run attached the policy to, with the policy named"""
    return [
        (kwargs["policy_names"], kwargs["member_names"])
        for _args, kwargs in blade.post_data_eviction_policies_file_systems.call_args_list
    ]


def _detached(blade):
    """The file systems a run detached the policy from, with the policy named"""
    return [
        (kwargs["policy_names"], kwargs["member_names"])
        for _args, kwargs in blade.delete_data_eviction_policies_file_systems.call_args_list
    ]


class TestPurefbEvictionPolicyFileSystemsOfOnePolicy:
    """A task with file_systems names one policy and file systems by name.

    The file systems are attached and detached under the name of the task.
    A name the array reads as a list of names or as a pattern stands for
    other policies as well, whose file systems the task does not list, so
    such a task fails before the array is contacted, in check mode too.
    """

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("file_systems", [[], ["fs_a"], ["fs_new"]])
    @pytest.mark.parametrize("name", SEVERAL_NAMES)
    def test_name_that_stands_for_several_policies_fails_before_the_array(
        self, name, file_systems, check_mode
    ):
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(name=name, file_systems=file_systems),
            blade,
            check_mode=check_mode,
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=SEVERAL_POLICIES.format(name, "name")
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["edge_cache", "gone"])
    @pytest.mark.parametrize("rename", ["edge_cache,site_b", "site*", "*"])
    def test_new_name_that_stands_for_several_policies_fails_before_the_array(
        self, rename, name, check_mode
    ):
        """The new name is the name the file systems are attached under
        once the rename has been applied"""
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(name=name, rename=rename, file_systems=[]),
            blade,
            check_mode=check_mode,
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=SEVERAL_POLICIES.format(rename, "rename")
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", TASKS_WITHOUT_FILE_SYSTEMS)
    @pytest.mark.parametrize("name", SEVERAL_NAMES)
    def test_such_a_name_without_file_systems_fails_before_the_array(
        self, name, task, check_mode
    ):
        """A read of such a name answers with every policy it stands for. The
        first would be taken for the policy of the task and the change sent
        under the name as given."""
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(name=name, **task), blade, check_mode=check_mode
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(msg=ONE_POLICY.format(name, "name"))
        module.warn.assert_not_called()
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["edge_cache", "gone"])
    @pytest.mark.parametrize("rename", ["edge_cache,site_b", "site*", "*"])
    def test_such_a_new_name_without_file_systems_fails_before_the_array(
        self, rename, name, check_mode
    ):
        """The new name is read to see whether the rename has been applied,
        and is the name the policy is managed under once it has"""
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(name=name, rename=rename), blade, check_mode=check_mode
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=ONE_POLICY.format(rename, "rename")
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("name", ["edge*", "edge_cache,site_b"])
    def test_read_of_such_a_name_answers_with_a_policy_the_task_does_not_name(
        self, name
    ):
        """What the refusal keeps a task from: the array answers the read
        with the policies the name stands for, the first of them first"""
        blade = _two_policies()
        res = blade.get_data_eviction_policies(names=[name])
        assert res.status_code == 200
        assert res.items[0].name == "edge_cache"

    @pytest.mark.parametrize("name", ONE_NAME_AND_A_COMMA)
    def test_one_name_with_a_comma_at_either_end_changes_the_policy_as_before(
        self, name
    ):
        """Unchanged: such a name stands for one policy, and the change is
        sent under the name as given"""
        blade = _two_policies()
        module, get_system = _run_array(_base_params(name=name, enabled=False), blade)
        get_system.assert_called_once()
        module.fail_json.assert_not_called()
        blade.patch_data_eviction_policies.assert_called_once()
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [name]
        assert _attached(blade) == []
        assert _detached(blade) == []

    @pytest.mark.parametrize("rename", ["site_c,", ",site_c"])
    def test_new_name_with_a_comma_at_either_end_is_sent_as_before(self, rename):
        """Unchanged: such a new name goes to the array"""
        blade = _two_policies()
        module, get_system = _run_array(_base_params(rename=rename), blade)
        get_system.assert_called_once()
        module.fail_json.assert_not_called()
        blade.patch_data_eviction_policies.assert_called_once()
        assert blade.patch_data_eviction_policies.call_args[1]["names"] == [
            "edge_cache"
        ]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("task", TASKS_WITHOUT_FILE_SYSTEMS)
    def test_one_name_without_file_systems_is_not_refused(self, task, check_mode):
        """Unchanged: the name of one policy reaches the array"""
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(**task), blade, check_mode=check_mode
        )
        get_system.assert_called_once()
        module.fail_json.assert_not_called()
        assert blade.get_data_eviction_policies.call_args_list[0][1] == {
            "names": ["edge_cache"]
        }

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["edge*", "edge_cache,site_b", "*"])
    def test_removing_task_for_such_a_name_still_ends_unchanged(self, name, check_mode):
        """Unchanged: only a task that creates or changes is refused"""
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(state="absent", name=name), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        get_system.assert_not_called()

    @pytest.mark.parametrize("name", ONE_NAME_AND_A_COMMA)
    def test_one_name_with_a_comma_at_either_end_is_sent_as_before(self, name):
        """Unchanged: such a name stands for one policy"""
        blade = _two_policies()
        module, _get_system = _run_array(
            _base_params(name=name, file_systems=["fs_a", "fs_new"]), blade
        )
        module.fail_json.assert_not_called()
        assert _attached(blade) == [([name], ["fs_new"])]
        assert _detached(blade) == [([name], ["fs_b"])]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removing_task_does_not_read_file_systems(self, check_mode):
        """Unchanged: a delete does not use the list"""
        blade = _two_policies()
        module, _get_system = _run_array(
            _base_params(state="absent", file_systems=["*", ""]),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.delete_data_eviction_policies.call_count == (
            0 if check_mode else 1
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removing_task_for_several_names_still_ends_unchanged(self, check_mode):
        """Unchanged: no policy has such a name, so there is none to delete"""
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(state="absent", name="edge_cache,site_b", file_systems=[]),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        get_system.assert_not_called()

    # ---------------- the entries of file_systems ----------------

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "file_systems",
        [
            [" fs_a ", "fs_b"],
            ["fs_a", "fs_b  "],
            ["fs_a,fs_b"],
            ["fs_a, fs_b"],
            ["fs_a,", ",fs_b"],
            [" FS_A ,", "fs_b", "fs_a"],
        ],
    )
    def test_attached_file_system_is_found_under_every_form_of_its_name(
        self, file_systems, check_mode
    ):
        """An attached file system is not attached again and then detached"""
        blade = _two_policies()
        module, _get_system = _run_array(
            _base_params(file_systems=file_systems), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["file_systems"] == ["fs_a", "fs_b"]

    @pytest.mark.parametrize(
        "file_systems, attached, detached",
        [
            ([" fs_a ", " fs_new "], ["fs_new"], ["fs_b"]),
            (["fs_a,fs_new"], ["fs_new"], ["fs_b"]),
            (["fs_b,", "fs_x, fs_y"], ["fs_x", "fs_y"], ["fs_a"]),
            ([" fs_new"], ["fs_new"], ["fs_a", "fs_b"]),
        ],
    )
    def test_file_systems_are_attached_and_detached_by_their_names(
        self, file_systems, attached, detached
    ):
        for check_mode in (True, False):
            blade = _two_policies()
            module, _get_system = _run_array(
                _base_params(file_systems=file_systems), blade, check_mode=check_mode
            )
            module.fail_json.assert_not_called()
            assert module.exit_json.call_args[1]["changed"] is True
            if check_mode:
                assert _writes(blade) == []
                continue
            assert _attached(blade) == [(["edge_cache"], [name]) for name in attached]
            assert _detached(blade) == [(["edge_cache"], [name]) for name in detached]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("others", [[], ["fs_a"], ["fs_a", "fs_b"]])
    @pytest.mark.parametrize("entry, reason", NO_FILE_SYSTEMS)
    def test_entry_that_is_no_file_system_fails_before_the_array(
        self, entry, reason, others, check_mode
    ):
        """Such an entry is never dropped: a list that holds nothing else
        would then detach the policy from every file system"""
        blade = _two_policies()
        module, get_system = _run_array(
            _base_params(file_systems=others + [entry]), blade, check_mode=check_mode
        )
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once_with(
            msg=NO_FILE_SYSTEM.format(entry, reason, "edge_cache")
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_empty_list_still_detaches_every_file_system(self, check_mode):
        """Unchanged: an empty list is what the option documents for it"""
        blade = _two_policies()
        module, _get_system = _run_array(
            _base_params(file_systems=[]), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert _attached(blade) == []
        assert _detached(blade) == (
            []
            if check_mode
            else [(["edge_cache"], ["fs_a"]), (["edge_cache"], ["fs_b"])]
        )

    def test_new_policy_is_attached_to_the_names_of_the_entries(self):
        blade = _two_policies()
        module, _get_system = _run_array(
            _base_params(
                name="new_cache",
                keep_size="100G",
                file_systems=[" fs_x ", "fs_y,fs_z", "fs_x"],
            ),
            blade,
        )
        module.fail_json.assert_not_called()
        blade.post_data_eviction_policies.assert_called_once()
        assert _attached(blade) == [
            (["new_cache"], [name]) for name in ("fs_x", "fs_y", "fs_z")
        ]
        assert _detached(blade) == []

    def test_names_of_an_entry_are_each_held_to_the_realm_of_the_policy(self):
        blade = _members_array({REALM_POLICY: ["tenant1::fs_a"]})
        module, _get_system = _run_array(
            _base_params(
                name=REALM_POLICY, file_systems=["tenant1::fs_a, tenant1::fs_b"]
            ),
            blade,
        )
        module.fail_json.assert_not_called()
        assert _attached(blade) == [([REALM_POLICY], ["tenant1::fs_b"])]
        assert _detached(blade) == []

        blade = _members_array({REALM_POLICY: ["tenant1::fs_a"]})
        module, _get_system = _run_array(
            _base_params(name=REALM_POLICY, file_systems=["tenant1::fs_a,fs_b"]),
            blade,
        )
        module.exit_json.assert_not_called()
        assert "File system fs_b is not in realm tenant1" in (
            module.fail_json.call_args[1]["msg"]
        )
        assert _writes(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "file_systems",
        [
            ["tenant1:: fs_a", "tenant1::fs_b"],
            ["tenant1 ::fs_a", "tenant1::fs_b"],
            [" tenant1 :: fs_a , tenant1 ::fs_b "],
            ["TENANT1 :: FS_A", "tenant1::fs_b"],
        ],
    )
    def test_attached_file_system_of_a_realm_is_found_with_blanks_in_its_name(
        self, file_systems, check_mode
    ):
        """The realm and the name after it are each taken without the blanks
        around them, so the file system is not attached again and detached"""
        blade = _members_array({REALM_POLICY: ["tenant1::fs_a", "tenant1::fs_b"]})
        module, _get_system = _run_array(
            _base_params(name=REALM_POLICY, file_systems=file_systems),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        assert _writes(blade) == []
        result = module.exit_json.call_args[1]
        assert result["changed"] is False
        assert result["policy"]["file_systems"] == ["tenant1::fs_a", "tenant1::fs_b"]

    def test_file_system_of_a_realm_is_attached_under_its_name_without_blanks(self):
        blade = _members_array({REALM_POLICY: ["tenant1::fs_a", "tenant1::fs_b"]})
        module, _get_system = _run_array(
            _base_params(
                name=REALM_POLICY,
                file_systems=["tenant1:: fs_a", "tenant1 :: fs_new"],
            ),
            blade,
        )
        module.fail_json.assert_not_called()
        assert module.exit_json.call_args[1]["changed"] is True
        assert _attached(blade) == [([REALM_POLICY], ["tenant1::fs_new"])]
        assert _detached(blade) == [([REALM_POLICY], ["tenant1::fs_b"])]

    @pytest.mark.parametrize(
        "name, entry",
        [
            (REALM_POLICY, "tenant1::"),
            (REALM_POLICY, "tenant1::  "),
            ("edge_cache", "::fs_new"),
            ("edge_cache", " :: fs_new"),
        ],
    )
    def test_entry_with_an_empty_part_is_sent_as_before(self, name, entry):
        """Unchanged: such an entry is left to the array, as it is given
        apart from the blanks around it"""
        blade = _members_array({name: []})
        module, _get_system = _run_array(
            _base_params(name=name, file_systems=[entry]), blade
        )
        module.fail_json.assert_not_called()
        assert _attached(blade) == [([name], [entry.strip()])]
        assert _detached(blade) == []
