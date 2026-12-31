# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the purefb_snap module (detach_policies / detach_all_policies)."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from contextlib import ExitStack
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

from ansible.module_utils.common.arg_spec import ArgumentSpecValidator

from plugins.modules.purefb_snap import (
    main,
    _attached_policy_names,
    detach_snapshot_policies,
)
from plugins.module_utils.version import LooseVersion as RealLooseVersion

MODULE = "plugins.modules.purefb_snap"


class ExitJson(Exception):
    """Raised by the mocked exit_json so main() stops like the real one."""


class FailJson(Exception):
    """Raised by the mocked fail_json so main() stops like the real one."""


def _module(**overrides):
    params = {
        "name": "fs",
        "suffix": "snap",
        "now": False,
        "target": None,
        "target_fs": None,
        "eradicate": False,
        "state": "present",
        "latest_replica": False,
        "context": "",
        "detach_policies": ["pol1"],
        "detach_all_policies": False,
        "keep_for": None,
    }
    params.update(overrides)
    module = Mock()
    module.check_mode = False
    module.params = params
    module.exit_json.side_effect = ExitJson
    module.fail_json.side_effect = FailJson
    return module


def _response(items=None, status_code=200):
    res = Mock()
    res.status_code = status_code
    res.items = items if items is not None else []
    return res


def _ref(name):
    """A policy reference; Mock(name=...) would set the mock's own name."""
    ref = Mock()
    ref.name = name
    return ref


def _snapshot(name="fs.snap", destroyed=False, policies=("pol1",)):
    """A snapshot as REST 2.12+ reports it: policies list plus policy."""
    snap = Mock()
    snap.name = name
    snap.destroyed = destroyed
    snap.created = 1
    snap.policies = [_ref(policy) for policy in policies]
    snap.policy = _ref(policies[0] if policies else None)
    return snap


def _filesystem(name="fs", destroyed=False):
    fsys = Mock()
    fsys.name = name
    fsys.destroyed = destroyed
    return fsys


def _blade(snapshots=None, delete_status=200):
    blade = Mock()
    blade.get_fleets.return_value = _response([])
    blade.get_file_system_snapshots.return_value = _response(snapshots or [])
    blade.delete_file_system_snapshots_policies.return_value = _response(
        [], delete_status
    )
    return blade


def _fail_msg(module):
    return module.fail_json.call_args.kwargs["msg"]


def _run_main(module, blade, filesystem=None, api_version="2.30", expect=ExitJson):
    """Run main() with its collaborators patched.

    main() always ends in exit_json or fail_json, which the mocked module
    turns into ExitJson / FailJson. Returns the patched AnsibleModule mock
    so tests can check the argument spec it was given. Its get_system
    attribute is the patched get_system.
    """
    if filesystem is None:
        filesystem = _filesystem()
    with ExitStack() as stack:
        ansible_module = stack.enter_context(
            patch(MODULE + ".AnsibleModule", return_value=module)
        )
        stack.enter_context(patch(MODULE + ".purefb_argument_spec", return_value={}))
        ansible_module.get_system = stack.enter_context(
            patch(MODULE + ".get_system", return_value=blade)
        )
        stack.enter_context(patch(MODULE + "._get_filesystem", return_value=filesystem))
        stack.enter_context(
            patch(MODULE + ".get_rest_api_version", return_value=api_version)
        )
        stack.enter_context(patch(MODULE + ".LooseVersion", RealLooseVersion))
        stack.enter_context(patch(MODULE + ".HAS_PYPURECLIENT", True))
        stack.enter_context(patch(MODULE + "._sdk_sends_keep_for", return_value=True))
        with pytest.raises(expect):
            main()
    return ansible_module


class TestAttachedPolicyNames:
    """_attached_policy_names reads policies, falling back to policy"""

    def test_reads_policies_in_order_without_duplicates(self):
        snap = _snapshot(policies=("pol1", "pol2"))
        snap.policies.append(_ref("pol1"))
        assert _attached_policy_names(snap) == ["pol1", "pol2"]

    def test_skips_unnamed_policy_references(self):
        snap = _snapshot(policies=("pol1",))
        snap.policies.append(_ref(None))
        assert _attached_policy_names(snap) == ["pol1"]

    def test_falls_back_to_policy_when_policies_is_empty(self):
        snap = _snapshot(policies=())
        snap.policy = _ref("pol1")
        assert _attached_policy_names(snap) == ["pol1"]

    def test_falls_back_to_policy_when_policies_is_absent(self):
        """REST versions before 2.12 only report the single policy"""
        snap = _snapshot()
        del snap.policies
        snap.policy = _ref("pol1")
        assert _attached_policy_names(snap) == ["pol1"]

    def test_returns_empty_list_when_nothing_is_attached(self):
        snap = _snapshot(policies=())
        assert _attached_policy_names(snap) == []
        del snap.policies
        snap.policy = None
        assert _attached_policy_names(snap) == []


class TestDetachSnapshotPolicies:
    """detach_snapshot_policies called directly"""

    @patch(MODULE + ".LooseVersion", RealLooseVersion)
    @patch(MODULE + ".get_rest_api_version", Mock(return_value="2.30"))
    def test_sends_only_attached_policies_once_each(self):
        """Every attached policy in the request order, one DELETE each"""
        module = _module(detach_policies=["pol2", "pol1", "pol2", "other"])
        module.params["suffix_given"] = True
        blade = _blade()
        with pytest.raises(ExitJson):
            detach_snapshot_policies(
                module, blade, _snapshot(policies=("pol1", "pol2"))
            )
        assert blade.delete_file_system_snapshots_policies.call_args_list == [
            call(member_names=["fs.snap"], policy_names=["pol2"]),
            call(member_names=["fs.snap"], policy_names=["pol1"]),
        ]
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".LooseVersion", RealLooseVersion)
    @patch(MODULE + ".get_rest_api_version", Mock(return_value="2.30"))
    def test_fails_when_both_options_are_set(self):
        """Checked in the module so an explicit false is not a conflict"""
        module = _module(detach_policies=["pol1"], detach_all_policies=True)
        module.params["suffix_given"] = True
        blade = _blade()
        with pytest.raises(FailJson):
            detach_snapshot_policies(module, blade, _snapshot())
        assert "mutually exclusive" in _fail_msg(module)
        blade.delete_file_system_snapshots_policies.assert_not_called()


class TestPurefbSnapDetach:
    """detach_policies / detach_all_policies through main()"""

    def test_argument_spec(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        ansible_module = _run_main(module, blade)
        spec = ansible_module.call_args.args[0]
        assert spec["detach_policies"] == {"type": "list", "elements": "str"}
        assert spec["detach_all_policies"] == {"type": "bool", "default": False}
        assert "mutually_exclusive" not in ansible_module.call_args.kwargs
        assert ansible_module.call_args.kwargs["supports_check_mode"] is True

    def test_explicit_false_detach_all_policies_passes_validation(self):
        """A play that writes detach_all_policies: false next to detach_policies
        must pass Ansible's argument validation, which counts supplied keys"""
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        ansible_module = _run_main(module, blade)
        spec = ansible_module.call_args.args[0]
        rules = {
            key: value
            for key, value in ansible_module.call_args.kwargs.items()
            if key != "supports_check_mode"
        }
        result = ArgumentSpecValidator(spec, **rules).validate(
            {
                "name": "fs",
                "suffix": "snap",
                "detach_policies": ["pol1"],
                "detach_all_policies": False,
            }
        )
        assert list(result.error_messages) == []

    def test_main_fails_when_both_options_are_set(self):
        module = _module(detach_policies=["pol1"], detach_all_policies=True)
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, expect=FailJson)
        assert "mutually exclusive" in _fail_msg(module)
        blade.delete_file_system_snapshots_policies.assert_not_called()

    def test_detach_policies_sends_delete_for_attached_policy(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_policies_unchanged_when_policy_not_attached(self):
        """A rerun after a detach finds nothing attached and sends nothing"""
        module = _module()
        blade = _blade(snapshots=[_snapshot(policies=())])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_detach_policies_empty_list_is_a_noop(self):
        module = _module(detach_policies=[])
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_detach_policies_empty_list_does_not_create_a_missing_snapshot(self):
        """An empty list still names a policy snapshot, it is not a create"""
        module = _module(detach_policies=[])
        blade = _blade(snapshots=[])
        _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=False)
        blade.post_file_system_snapshots.assert_not_called()

    def test_detach_policies_unchanged_when_other_policy_attached(self):
        module = _module(detach_policies=["pol2"])
        blade = _blade(snapshots=[_snapshot(policies=("pol1",))])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_detach_policies_sends_only_the_attached_subset(self):
        module = _module(detach_policies=["pol1", "pol3"])
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "pol2"))])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_policies_matches_realm_policies_on_full_name(self):
        module = _module(detach_policies=["pol1"])
        blade = _blade(snapshots=[_snapshot(policies=("realm1::pol1",))])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

        module = _module(detach_policies=["realm1::pol1"])
        blade = _blade(snapshots=[_snapshot(policies=("realm1::pol1",))])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["realm1::pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "given, attached",
        [
            ("POL1", "pol1"),
            ("pol1", "Pol1"),
            ("Pol1", "POL1"),
            ("REALM1::pol1", "realm1::Pol1"),
        ],
    )
    def test_detach_policies_matches_whatever_the_letter_case(
        self, given, attached, check_mode
    ):
        """The array finds a policy whatever the letter case of its name;
        the name is sent as the snapshot reports it"""
        module = _module(detach_policies=[given])
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(policies=(attached,))])
        _run_main(module, blade)
        if check_mode:
            blade.delete_file_system_snapshots_policies.assert_not_called()
        else:
            blade.delete_file_system_snapshots_policies.assert_called_once_with(
                member_names=["fs.snap"], policy_names=[attached]
            )
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_policies_in_another_letter_case_keeps_the_request_order(self):
        module = _module(detach_policies=["POL2", "other", "Pol1"])
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "Pol2", "pol3"))])
        _run_main(module, blade)
        assert blade.delete_file_system_snapshots_policies.call_args_list == [
            call(member_names=["fs.snap"], policy_names=["Pol2"]),
            call(member_names=["fs.snap"], policy_names=["pol1"]),
        ]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize(
        "given", [["pol1", "POL1"], ["POL1", "pol1"], ["Pol1", "POL1", "pol1"]]
    )
    def test_detach_policies_sends_one_policy_once_however_it_is_written(self, given):
        module = _module(detach_policies=given)
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "pol2"))])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("given", ["POL1", "REALM2::POL1", "realm1::pol"])
    def test_detach_policies_in_another_letter_case_still_needs_the_full_name(
        self, given
    ):
        """The letter case is all that is ignored: another realm, no realm
        or part of a name is another policy"""
        module = _module(detach_policies=[given])
        blade = _blade(snapshots=[_snapshot(policies=("realm1::pol1",))])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_detach_policies_in_another_letter_case_is_unchanged_on_a_rerun(self):
        module = _module(detach_policies=["POL1"])
        blade = _blade(snapshots=[_snapshot(policies=())])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_detach_policies_in_another_letter_case_before_rest_2_12(self):
        """Older arrays report only policy; the stored name is sent"""
        module = _module(detach_policies=["POL1"])
        snap = _snapshot()
        del snap.policies
        snap.policy = _ref("Pol1")
        blade = _blade(snapshots=[snap])
        _run_main(module, blade, api_version="2.10")
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["Pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_names_the_stored_policy_when_the_array_refuses_it(self):
        module = _module(detach_policies=["POL1"])
        blade = _blade(snapshots=[_snapshot(policies=("Pol1",))], delete_status=400)
        _run_main(module, blade, expect=FailJson)
        assert _fail_msg(module).startswith(
            "Failed to detach policy Pol1 from snapshot fs.snap."
        )

    def test_detach_all_policies_sends_every_attached_policy(self):
        module = _module(detach_policies=None, detach_all_policies=True)
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "pol2"))])
        _run_main(module, blade)
        assert blade.delete_file_system_snapshots_policies.call_args_list == [
            call(member_names=["fs.snap"], policy_names=["pol1"]),
            call(member_names=["fs.snap"], policy_names=["pol2"]),
        ]
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_stops_at_the_first_refusal(self):
        """The refused policy is named; earlier detaches stay, later ones wait"""
        module = _module(detach_policies=None, detach_all_policies=True)
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "pol2", "pol3"))])
        blade.delete_file_system_snapshots_policies.side_effect = [
            _response([], 200),
            _response([], 400),
        ]
        _run_main(module, blade, expect=FailJson)
        assert _fail_msg(module).startswith(
            "Failed to detach policy pol2 from snapshot fs.snap."
        )
        assert blade.delete_file_system_snapshots_policies.call_count == 2

    def test_detach_all_policies_unchanged_when_nothing_attached(self):
        module = _module(detach_policies=None, detach_all_policies=True)
        blade = _blade(snapshots=[_snapshot(policies=())])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_detach_uses_policy_reference_before_rest_2_12(self):
        """Older arrays report only policy; the detach still works"""
        module = _module()
        snap = _snapshot()
        del snap.policies
        snap.policy = _ref("pol1")
        blade = _blade(snapshots=[snap])
        _run_main(module, blade, api_version="2.10")
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_check_mode_sends_nothing_but_reports_change(self):
        module = _module()
        module.check_mode = True
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_passes_context_from_rest_2_17(self):
        module = _module(context="member1")
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade)
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=["fs.snap"], context_names=["member1"]
        )
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"], context_names=["member1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_ignores_context_before_rest_2_17(self):
        """The context names the array itself: its requests take none."""
        module = _module(context="member1")
        blade = _blade(snapshots=[_snapshot()])
        array = Mock()
        array.name = "member1"
        blade.get_arrays.return_value = _response([array])
        _run_main(module, blade, api_version="2.16")
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=["fs.snap"]
        )
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"]
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "options",
        [
            {"detach_policies": ["pol1"]},
            {"detach_policies": ["pol1", "pol2"]},
            {"detach_policies": None, "detach_all_policies": True},
        ],
    )
    def test_detach_from_a_missing_snapshot_is_unchanged(self, options, check_mode):
        """A snapshot that does not exist has no policy to detach"""
        module = _module(**options)
        module.check_mode = check_mode
        blade = _blade(snapshots=[])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_detach_from_a_snapshot_of_a_missing_filesystem_is_unchanged(
        self, check_mode
    ):
        module = _module()
        module.check_mode = check_mode
        blade = _blade(snapshots=[])
        # False: the read of the filesystem finds none
        _run_main(module, blade, filesystem=False)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()

    def test_detach_fails_when_snapshot_destroyed(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot(destroyed=True)])
        _run_main(module, blade, expect=FailJson)
        assert "Snapshot fs.snap is destroyed" in _fail_msg(module)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("state", ["absent", "restore", "copy"])
    @pytest.mark.parametrize("name", ["fs", "f*", ""])
    def test_detach_fails_without_state_present(self, state, name):
        """The task alone decides it: nothing is read"""
        module = _module(state=state, name=name, target_fs="fs-copy")
        blade = _blade(snapshots=[_snapshot()])
        ansible_module = _run_main(module, blade, expect=FailJson)
        assert "require state=present" in _fail_msg(module)
        module.warn.assert_not_called()
        ansible_module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("name", ["fs", "f*"])
    def test_detach_fails_without_suffix(self, name):
        """A generated suffix never names a policy snapshot"""
        module = _module(suffix=None, name=name)
        blade = _blade(snapshots=[_snapshot()])
        ansible_module = _run_main(module, blade, expect=FailJson)
        assert "suffix is required" in _fail_msg(module)
        ansible_module.get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_both_options_fail_before_anything_is_read(self):
        module = _module(detach_policies=["pol1"], detach_all_policies=True, name="f*")
        blade = _blade(snapshots=[_snapshot()])
        ansible_module = _run_main(module, blade, expect=FailJson)
        assert "mutually exclusive" in _fail_msg(module)
        ansible_module.get_system.assert_not_called()
        assert blade.mock_calls == []

    def test_detach_fails_on_api_error(self):
        module = _module()
        blade = _blade(snapshots=[_snapshot()], delete_status=400)
        _run_main(module, blade, expect=FailJson)
        assert _fail_msg(module).startswith(
            "Failed to detach policy pol1 from snapshot fs.snap."
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    @pytest.mark.parametrize(
        "options",
        [
            {"detach_policies": ["pol1"]},
            {"detach_policies": None, "detach_all_policies": True},
        ],
    )
    def test_detach_reports_the_snapshot_when_owning_filesystem_is_destroyed(
        self, options, name, check_mode
    ):
        """A destroyed filesystem does not change what a detach reports: the
        snapshot the array destroyed with it"""
        module = _module(name=name, **options)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(name + ".snap", destroyed=True)])
        _run_main(
            module,
            blade,
            filesystem=_filesystem(name=name, destroyed=True),
            expect=FailJson,
        )
        assert _fail_msg(module) == (
            "Snapshot {0}.snap is destroyed. Recover it before detaching "
            "policies.".format(name)
        )
        blade.delete_file_system_snapshots_policies.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    def test_detach_reports_a_missing_snapshot_when_owning_filesystem_is_destroyed(
        self, name, check_mode
    ):
        module = _module(name=name)
        module.check_mode = check_mode
        blade = _blade(snapshots=[])
        _run_main(module, blade, filesystem=_filesystem(name=name, destroyed=True))
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        blade.post_file_system_snapshots.assert_not_called()

    def test_detach_works_when_owning_filesystem_is_destroyed(self):
        """The snapshot is the member, not its filesystem"""
        module = _module()
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, filesystem=_filesystem(destroyed=True))
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    def test_present_without_detach_options_fails_when_filesystem_is_destroyed(
        self, name, check_mode
    ):
        """Without a detach option the task is about the snapshot itself"""
        module = _module(name=name, detach_policies=None)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(name + ".snap", destroyed=True)])
        _run_main(
            module,
            blade,
            filesystem=_filesystem(name=name, destroyed=True),
            expect=FailJson,
        )
        assert _fail_msg(module) == (
            "Filesystem {0} is destroyed. A snapshot cannot be created or "
            "changed until the filesystem is recovered.".format(name)
        )
        blade.get_file_system_snapshots.assert_not_called()
        blade.delete_file_system_snapshots_policies.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        module.exit_json.assert_not_called()

    def test_present_without_detach_options_is_unchanged(self):
        """Existing behaviour: state=present on an existing snapshot is a no-op"""
        module = _module(detach_policies=None)
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade)
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_present_without_detach_options_still_creates(self):
        """Existing behaviour: a missing snapshot is created"""
        module = _module(detach_policies=None)
        blade = _blade(snapshots=[])
        blade.get_array_connections.return_value = _response([])
        blade.post_file_system_snapshots.return_value = _response([])
        _run_main(module, blade)
        blade.post_file_system_snapshots.assert_called_once()
        blade.delete_file_system_snapshots_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)


class TestPurefbSnapDetachKeepFor:
    """keep_for next to a detach is not used: a detach creates no snapshot"""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_detach_does_not_send_keep_for(self, check_mode):
        module = _module(keep_for=3600)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade, api_version="2.31")
        blade.post_file_system_snapshots.assert_not_called()
        blade.patch_file_system_snapshots.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_detach_does_not_create_a_missing_snapshot(self):
        module = _module(detach_policies=None, detach_all_policies=True, keep_for=3600)
        blade = _blade(snapshots=[])
        _run_main(module, blade, api_version="2.31")
        module.exit_json.assert_called_once_with(changed=False)
        blade.post_file_system_snapshots.assert_not_called()

    @pytest.mark.parametrize("keep_for", [3600, 0, -1])
    @pytest.mark.parametrize("exists", [True, False])
    def test_detach_does_not_look_at_keep_for(self, keep_for, exists):
        """Not its value and not the REST version it needs: a detach creates
        no snapshot"""
        module = _module(keep_for=keep_for)
        blade = _blade(snapshots=[_snapshot()] if exists else [])
        _run_main(module, blade, api_version="2.30")
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=exists)
        blade.post_file_system_snapshots.assert_not_called()

    def test_keep_for_needs_rest_2_31_without_a_detach(self):
        module = _module(detach_policies=None, keep_for=3600)
        blade = _blade(snapshots=[])
        _run_main(module, blade, api_version="2.30", expect=FailJson)
        assert _fail_msg(module) == "Minimum FlashBlade REST version for keep_for: 2.31"
        assert blade.mock_calls == []


class TestPurefbSnapDetachNames:
    """A detach removes something: names that are no names detach nothing"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "option, value",
        [
            ("name", "fs,fs2"),
            ("name", "fs,"),
            ("name", "f*"),
            ("name", "*"),
            ("name", ""),
            ("name", "  "),
            ("name", "realm1::f*"),
            ("suffix", "snap,snap2"),
            ("suffix", "snap,"),
            ("suffix", "sna*"),
            ("suffix", "*"),
            ("suffix", ""),
            ("suffix", "  "),
        ],
    )
    @pytest.mark.parametrize(
        "options",
        [
            {"detach_policies": ["pol1"]},
            {"detach_policies": []},
            {"detach_policies": None, "detach_all_policies": True},
        ],
    )
    def test_name_of_no_snapshot_ends_the_detach_unchanged(
        self, options, option, value, check_mode
    ):
        params = dict(options)
        params[option] = value
        module = _module(**params)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot()])
        ansible_module = _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        warning = module.warn.call_args[0][0]
        assert "is not the name of one object" in warning
        assert warning.endswith("Nothing was removed.")
        ansible_module.get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("target_fs", ["fs-c*", "a,b"])
    def test_target_fs_is_not_looked_at(self, target_fs):
        module = _module(target_fs=target_fs)
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_entries_that_are_no_names_are_left_out(self, check_mode):
        """The other policies are detached and one warning shows the rest"""
        module = _module(detach_policies=["pol2", "p*", "pol1,pol2", "", " pol1 "])
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "pol2", "pol3"))])
        _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=True)
        module.warn.assert_called_once()
        warning = module.warn.call_args[0][0]
        assert warning.startswith("detach_policies entries left out")
        for entry in ("'p*'", "'pol1,pol2'", "''"):
            assert entry in warning
        if check_mode:
            blade.delete_file_system_snapshots_policies.assert_not_called()
        else:
            assert blade.delete_file_system_snapshots_policies.call_args_list == [
                call(member_names=["fs.snap"], policy_names=["pol2"]),
                call(member_names=["fs.snap"], policy_names=["pol1"]),
            ]

    @pytest.mark.parametrize("entries", [["p*"], ["*"], ["pol1,pol2"], ["pol1,"], [""]])
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_only_entries_that_are_no_names_detach_nothing(self, entries, check_mode):
        """Also a pattern or a list that an attached policy would match"""
        module = _module(detach_policies=entries)
        module.check_mode = check_mode
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "pol2"))])
        _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        blade.delete_file_system_snapshots_policies.assert_not_called()

    def test_names_of_policies_draw_no_warning(self):
        module = _module(detach_policies=["pol1", "realm1::pol2", "nosuch"])
        blade = _blade(snapshots=[_snapshot(policies=("pol1", "realm1::pol2"))])
        _run_main(module, blade)
        module.warn.assert_not_called()
        assert blade.delete_file_system_snapshots_policies.call_count == 2

    @pytest.mark.parametrize("suffix", ["SNAP", " snap ", "Snap"])
    def test_snapshot_is_detached_under_the_name_the_array_has(self, suffix):
        module = _module(suffix=suffix)
        blade = _blade(snapshots=[_snapshot()])
        _run_main(module, blade)
        blade.get_file_system_snapshots.assert_called_once_with(
            names_or_owner_names=["fs." + suffix.strip()]
        )
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["fs.snap"], policy_names=["pol1"]
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_snapshot_named_in_another_form_keeps_the_name_of_the_task(self):
        module = _module(name="realm1::fs")
        blade = _blade(snapshots=[_snapshot("fs.snap")])
        _run_main(module, blade, filesystem=_filesystem(name="realm1::fs"))
        blade.delete_file_system_snapshots_policies.assert_called_once_with(
            member_names=["realm1::fs.snap"], policy_names=["pol1"]
        )
