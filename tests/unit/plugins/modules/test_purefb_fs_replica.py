# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for purefb_fs_replica module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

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

from plugins.module_utils.version import LooseVersion as RealLooseVersion
from plugins.modules.purefb_fs_replica import (
    main,
    get_local_rl,
    _remote_default_exports,
)

MODULE = "plugins.modules.purefb_fs_replica"


def _params(**overrides):
    params = {
        "name": "fs1",
        "target_fs": None,
        "target_array": None,
        "policy": None,
        "in_progress": False,
        "state": "present",
        "link_type": None,
        "replicate_now": False,
        "remote_default_exports": None,
    }
    params.update(overrides)
    return params


def _response(status=200, items=None):
    res = Mock()
    res.status_code = status
    res.items = items if items is not None else []
    return res


def _link(remote="arrayB", remote_fs="fs1", link_type="full-replica"):
    link = Mock()
    link.remote = Mock()
    link.remote.name = remote
    link.remote_file_system = Mock()
    link.remote_file_system.name = remote_fs
    link.link_type = link_type
    return link


def _connection(name="arrayB", address="10.0.0.2", status="connected"):
    conn = Mock()
    conn.remote = Mock()
    conn.remote.name = name
    conn.management_address = address
    conn.status = status
    return conn


def _module(params, check_mode=False):
    module = Mock()
    module.params = params
    module.check_mode = check_mode
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    return module


def _file_system(name="fs1", destroyed=False):
    """A file system as the array returns it: destroyed is always a boolean."""
    file_system = Mock()
    file_system.name = name
    file_system.destroyed = destroyed
    return file_system


def _policy(name="daily"):
    """A snapshot policy as the array returns it, under the name it has."""
    policy = Mock()
    policy.name = name
    return policy


def _blade(
    fs_exists=True,
    links=None,
    connections=None,
    policy_attached=False,
    destroyed=False,
    fs_name="fs1",
    policy_name="daily",
    attached_to=None,
):
    """A stand-in array. fs_name and policy_name are the names the array has
    for the file system and the policy, whatever the spelling of the task.
    attached_to names the arrays whose replica link has the policy."""
    blade = Mock()
    blade.get_file_systems.return_value = _response(
        items=[_file_system(fs_name, destroyed=destroyed)] if fs_exists else []
    )
    blade.get_file_system_replica_links.return_value = _response(items=links or [])
    blade.get_array_connections.return_value = _response(items=connections or [])
    blade.get_policies.return_value = _response(items=[_policy(policy_name)])
    blade.get_file_system_replica_links_policies.return_value = _response(
        items=[Mock()] if policy_attached else []
    )
    if attached_to is not None:
        blade.get_file_system_replica_links_policies.side_effect = lambda **kwargs: (
            _response(
                items=[Mock()] if kwargs["remote_names"][0] in attached_to else []
            )
        )
    for method in (
        "post_file_system_replica_links",
        "patch_file_system_replica_links",
        "delete_file_system_replica_links",
        "post_file_system_replica_links_policies",
        "delete_file_system_replica_links_policies",
    ):
        getattr(blade, method).return_value = _response()
    return blade


def _error_text(res, default="Unknown error"):
    """What get_error_message returns: the first message of an error response."""
    errors = getattr(res, "errors", None)
    if isinstance(errors, list) and errors:
        return errors[0].message
    return default


def _run_main(module, blade, api_version="2.30"):
    """Run main() with the module, SDK client and REST version patched in.

    Returns the stand-in of get_system, the login to the array.
    """
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", return_value=blade
    ) as login, patch(
        MODULE + ".get_rest_api_version", return_value=api_version
    ), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".HAS_PYPURECLIENT", True
    ), patch(
        MODULE + ".get_error_message", side_effect=_error_text
    ):
        with pytest.raises(SystemExit):
            main()
    return login


def _fail_msg(module):
    module.fail_json.assert_called_once()
    return module.fail_json.call_args.kwargs["msg"]


class TestRemoteDefaultExportsEncoding:
    def test_empty_list_becomes_quoted_empty_string(self):
        """[] must reach the array as the literal '""', not an empty parameter"""
        assert _remote_default_exports([]) == ['""']

    def test_protocols_are_normalised(self):
        assert _remote_default_exports(["smb", "nfs", "nfs"]) == ["nfs", "smb"]
        assert _remote_default_exports(["smb"]) == ["smb"]


class TestGetLocalRl:
    def test_returns_first_link_without_target_array(self):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params())
        blade = _blade(links=links)
        assert get_local_rl(module, blade) is links[0]

    def test_filters_by_target_array_name(self):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(target_array="arrayC"))
        blade = _blade(links=links)
        assert get_local_rl(module, blade) is links[1]
        blade.get_array_connections.assert_not_called()

    def test_resolves_target_array_management_address(self):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(target_array="10.0.0.3"))
        blade = _blade(
            links=links, connections=[_connection("arrayC", address="10.0.0.3")]
        )
        assert get_local_rl(module, blade) is links[1]

    def test_returns_none_when_target_array_has_no_link(self):
        module = _module(_params(target_array="arrayD"))
        blade = _blade(links=[_link("arrayB")])
        assert get_local_rl(module, blade) is None

    def test_returns_none_when_the_file_system_does_not_exist(self):
        """The array answers a missing file system with an error, not a list"""
        module = _module(_params())
        blade = _blade()
        blade.get_file_system_replica_links.return_value = _refused(
            400, "File system does not exist."
        )
        with patch(MODULE + ".get_error_message", side_effect=_error_text):
            assert get_local_rl(module, blade) is None
        module.fail_json.assert_not_called()

    def test_finds_the_link_in_another_letter_case(self):
        """The array matches the name of the remote array in any letter case"""
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(target_array="ARRAYC"))
        blade = _blade(links=links)
        assert get_local_rl(module, blade) is links[1]
        blade.get_array_connections.assert_not_called()


class TestCreate:
    @patch(MODULE + ".FileSystemReplicaLink")
    def test_create_minimal(self, mock_link_model):
        module = _module(_params(target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        mock_link_model.assert_called_once_with()
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["local_file_system_names"] == ["fs1"]
        assert kwargs["remote_file_system_names"] == ["fs1"]
        assert kwargs["remote_names"] == ["arrayB"]
        assert "remote_default_exports" not in kwargs
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".LocationReference")
    @patch(MODULE + ".FileSystemReplicaLink")
    def test_create_with_policy_and_link_type(self, mock_link_model, mock_location):
        module = _module(
            _params(
                target_array="arrayB",
                target_fs="fs1-dr",
                policy="daily",
                link_type="full-replica",
            )
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        mock_location.assert_called_once_with(name="daily")
        mock_link_model.assert_called_once_with(
            link_type="full-replica", policies=[mock_location.return_value]
        )
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["remote_file_system_names"] == ["fs1-dr"]
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".FileSystemReplicaLink")
    def test_create_partial_replica(self, mock_link_model):
        module = _module(_params(target_array="arrayB", link_type="partial-replica"))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        mock_link_model.assert_called_once_with(link_type="partial-replica")
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_empty_remote_default_exports(self):
        module = _module(_params(target_array="arrayB", remote_default_exports=[]))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["remote_default_exports"] == ['""']
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_remote_default_exports_protocols(self):
        module = _module(
            _params(target_array="arrayB", remote_default_exports=["smb", "nfs"])
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["remote_default_exports"] == ["nfs", "smb"]

    def test_create_by_management_address(self):
        module = _module(_params(target_array="10.0.0.2"))
        blade = _blade(connections=[_connection(address="10.0.0.2")])
        _run_main(module, blade)
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["remote_names"] == ["arrayB"]

    def test_create_check_mode(self):
        module = _module(
            _params(
                target_array="arrayB",
                link_type="partial-replica",
                remote_default_exports=[],
            ),
            check_mode=True,
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        blade.get_array_connections.assert_called_once()
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_check_mode_target_not_connected(self):
        """Check mode must refuse a disconnected target like the real run"""
        module = _module(_params(target_array="arrayB"), check_mode=True)
        blade = _blade(connections=[_connection(status="disconnected")])
        _run_main(module, blade)
        assert "not connected" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    def test_create_check_mode_unknown_target(self):
        """Check mode must refuse a target without an array connection"""
        module = _module(_params(target_array="arrayZ"), check_mode=True)
        blade = _blade(connections=[_connection("arrayB")])
        _run_main(module, blade)
        assert "not connected" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    def test_existing_link_ignores_remote_default_exports(self):
        """remote_default_exports is create-only: an existing link is left alone"""
        module = _module(_params(target_array="arrayB", remote_default_exports=[]))
        blade = _blade(links=[_link()])
        _run_main(module, blade)
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_create_requires_target_array(self):
        module = _module(_params())
        blade = _blade()
        _run_main(module, blade)
        assert "target_array is required" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()

    def test_create_target_not_connected(self):
        module = _module(_params(target_array="arrayB"))
        blade = _blade(connections=[_connection(status="disconnected")])
        _run_main(module, blade)
        assert "not connected" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()

    def test_create_api_error(self):
        module = _module(_params(target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        blade.post_file_system_replica_links.return_value = _response(status=400)
        _run_main(module, blade)
        assert "Failed to create filesystem replica link" in _fail_msg(module)

    def test_missing_local_filesystem(self):
        module = _module(_params(target_array="arrayB"))
        blade = _blade(fs_exists=False)
        _run_main(module, blade)
        assert "does not exist" in _fail_msg(module)


class TestVersionGates:
    def test_remote_default_exports_requires_2_25(self):
        module = _module(_params(target_array="arrayB", remote_default_exports=[]))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade, api_version="2.21")
        assert "remote_default_exports requires REST 2.25" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()

    def test_link_type_requires_2_17(self):
        module = _module(_params(target_array="arrayB", link_type="full-replica"))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade, api_version="2.16")
        assert "link_type requires REST 2.17" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()

    def test_replicate_now_requires_2_17(self):
        module = _module(_params(replicate_now=True))
        blade = _blade(links=[_link(link_type="partial-replica")])
        _run_main(module, blade, api_version="2.16")
        assert "replicate_now requires REST 2.17" in _fail_msg(module)
        blade.patch_file_system_replica_links.assert_not_called()

    def test_gates_pass_on_exact_versions(self):
        module = _module(
            _params(
                target_array="arrayB",
                link_type="partial-replica",
                remote_default_exports=["nfs"],
            )
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade, api_version="2.25")
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_requires_2_10(self):
        module = _module(_params(state="absent"))
        blade = _blade(links=[_link()])
        _run_main(module, blade, api_version="2.9")
        assert "requires REST 2.10" in _fail_msg(module)
        blade.delete_file_system_replica_links.assert_not_called()


class TestPartialReplicaGuards:
    def test_partial_replica_create_rejects_policy(self):
        module = _module(
            _params(target_array="arrayB", link_type="partial-replica", policy="d")
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        assert "cannot be attached to partial-replica" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()

    def test_existing_link_type_mismatch(self):
        module = _module(_params(target_array="arrayB", link_type="partial-replica"))
        blade = _blade(links=[_link(link_type="full-replica")])
        _run_main(module, blade)
        assert "link_type cannot be changed" in _fail_msg(module)

    def test_existing_link_type_match_is_a_noop(self):
        module = _module(_params(target_array="arrayB", link_type="full-replica"))
        blade = _blade(links=[_link(link_type="full-replica")])
        _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=False)

    def test_existing_partial_link_rejects_policy(self):
        module = _module(_params(policy="daily"))
        blade = _blade(links=[_link(link_type="partial-replica")])
        _run_main(module, blade)
        assert "partial-replica" in _fail_msg(module)
        blade.post_file_system_replica_links_policies.assert_not_called()

    def test_absent_partial_link_fails_with_guidance(self):
        module = _module(_params(state="absent"))
        blade = _blade(links=[_link(link_type="partial-replica", remote_fs="fs1-dr")])
        _run_main(module, blade)
        msg = _fail_msg(module)
        assert "cannot be deleted" in msg
        assert "fs1-dr" in msg
        blade.delete_file_system_replica_links.assert_not_called()

    def test_link_without_link_type_attribute_is_treated_as_full(self):
        """Arrays below REST 2.17 return links without link_type"""
        link = Mock(spec=["remote", "remote_file_system"])
        link.remote = Mock()
        link.remote.name = "arrayB"
        link.remote_file_system = Mock()
        link.remote_file_system.name = "fs1"
        module = _module(_params(state="absent"))
        blade = _blade(links=[link])
        _run_main(module, blade, api_version="2.16")
        blade.delete_file_system_replica_links.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)


class TestReplicateNow:
    def test_replicate_now_patches_partial_link(self):
        module = _module(_params(target_array="arrayB", replicate_now=True))
        blade = _blade(links=[_link(link_type="partial-replica")])
        _run_main(module, blade)
        blade.patch_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["fs1"],
            remote_names=["arrayB"],
            replicate_now=True,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_replicate_now_check_mode(self):
        module = _module(_params(replicate_now=True), check_mode=True)
        blade = _blade(links=[_link(link_type="partial-replica")])
        _run_main(module, blade)
        blade.patch_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_replicate_now_without_link_fails(self):
        module = _module(_params(target_array="arrayB", replicate_now=True))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        assert "requires an existing replica link" in _fail_msg(module)
        blade.post_file_system_replica_links.assert_not_called()

    def test_replicate_now_on_full_link_fails(self):
        module = _module(_params(replicate_now=True))
        blade = _blade(links=[_link(link_type="full-replica")])
        _run_main(module, blade)
        assert "only supported on partial-replica" in _fail_msg(module)
        blade.patch_file_system_replica_links.assert_not_called()

    def test_replicate_now_with_absent_fails(self):
        module = _module(_params(state="absent", replicate_now=True))
        blade = _blade(links=[_link(link_type="partial-replica")])
        _run_main(module, blade)
        assert "cannot be combined with state=absent" in _fail_msg(module)
        blade.delete_file_system_replica_links.assert_not_called()

    def test_replicate_now_api_error(self):
        module = _module(_params(replicate_now=True))
        blade = _blade(links=[_link(link_type="partial-replica")])
        blade.patch_file_system_replica_links.return_value = _response(status=400)
        _run_main(module, blade)
        assert "Failed to replicate" in _fail_msg(module)


class TestPoliciesAndDelete:
    def test_add_policy(self):
        module = _module(_params(policy="daily"))
        blade = _blade(links=[_link()])
        _run_main(module, blade)
        blade.post_file_system_replica_links_policies.assert_called_once_with(
            policy_names=["daily"],
            local_file_system_names=["fs1"],
            remote_names=["arrayB"],
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_add_policy_idempotent(self):
        module = _module(_params(policy="daily"))
        blade = _blade(links=[_link()], policy_attached=True)
        _run_main(module, blade)
        blade.post_file_system_replica_links_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_add_policy_unknown_policy(self):
        module = _module(_params(policy="nope"))
        blade = _blade(links=[_link()])
        blade.get_policies.return_value = _refused(400, "Policy does not exist.")
        _run_main(module, blade)
        assert _fail_msg(module) == "Selected policy nope does not exist."
        blade.post_file_system_replica_links_policies.assert_not_called()

    def test_remove_policy(self):
        module = _module(_params(policy="daily", state="absent"))
        blade = _blade(links=[_link()], policy_attached=True)
        _run_main(module, blade)
        blade.delete_file_system_replica_links_policies.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_link(self):
        module = _module(_params(state="absent", in_progress=True))
        blade = _blade(links=[_link(remote_fs="fs1-dr")])
        _run_main(module, blade)
        blade.delete_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["fs1"],
            remote_file_system_names=["fs1-dr"],
            remote_names=["arrayB"],
            cancel_in_progress_transfers=True,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_link_check_mode(self):
        module = _module(_params(state="absent"), check_mode=True)
        blade = _blade(links=[_link()])
        _run_main(module, blade)
        blade.delete_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_selects_link_by_target_array(self):
        links = [_link("arrayB"), _link("arrayC", remote_fs="fs1-c")]
        module = _module(_params(state="absent", target_array="arrayC"))
        blade = _blade(links=links)
        _run_main(module, blade)
        kwargs = blade.delete_file_system_replica_links.call_args.kwargs
        assert kwargs["remote_names"] == ["arrayC"]
        assert kwargs["remote_file_system_names"] == ["fs1-c"]

    def test_absent_without_link_is_a_noop(self):
        module = _module(_params(state="absent"))
        blade = _blade()
        _run_main(module, blade)
        blade.delete_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


def _refused(status=403, message="Operation not permitted."):
    """An SDK ErrorResponse: it carries errors and has no items attribute."""
    res = Mock(spec=["status_code", "errors"])
    res.status_code = status
    error = Mock()
    error.message = message
    res.errors = [error]
    return res


def _first_error(res):
    return res.errors[0].message


REALM_HINT = (
    "File system realm1::fs1 is in a realm; target_array takes a connected "
    "array, a remote realm is not supported as the target"
)
NOT_VISIBLE = "no array connection is visible to this identity"


class TestArrayConnectionsRead:
    """A refused read of the array connections is reported, not raised"""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_reports_refused_read(self, check_mode):
        module = _module(_params(target_array="arrayB"), check_mode=check_mode)
        blade = _blade()
        blade.get_array_connections.return_value = _refused()
        with patch(MODULE + ".get_error_message", side_effect=_first_error):
            _run_main(module, blade)
        assert _fail_msg(module) == (
            "Failed to read the array connections. Error: Operation not permitted."
        )
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    def test_management_address_lookup_reports_refused_read(self):
        """get_local_rl falls back to the connections for a management address"""
        module = _module(_params(target_array="10.0.0.3", state="absent"))
        blade = _blade(links=[_link("arrayB")])
        blade.get_array_connections.return_value = _refused()
        with patch(MODULE + ".get_error_message", side_effect=_first_error):
            with pytest.raises(SystemExit):
                get_local_rl(module, blade)
        assert _fail_msg(module) == (
            "Failed to read the array connections. Error: Operation not permitted."
        )

    def test_absent_with_refused_read_deletes_nothing(self):
        module = _module(_params(target_array="10.0.0.3", state="absent"))
        blade = _blade(links=[_link("arrayB")])
        blade.get_array_connections.return_value = _refused()
        _run_main(module, blade)
        assert "Failed to read the array connections" in _fail_msg(module)
        blade.delete_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()


class TestNotConnectedMessage:
    """The refusal says what the module looked for and what it cannot see"""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_administrator_sees_no_connection(self, check_mode):
        """The array answers 200 with no items to a realm-scoped administrator"""
        module = _module(
            _params(name="realm1::fs1", target_array="arrayB"),
            check_mode=check_mode,
        )
        blade = _blade(connections=[])
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Target array arrayB is not connected: " + NOT_VISIBLE + ". " + REALM_HINT
        )
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    def test_no_connection_array_level_file_system(self):
        module = _module(_params(target_array="arrayB"))
        blade = _blade(connections=[])
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Target array arrayB is not connected: " + NOT_VISIBLE
        )
        blade.post_file_system_replica_links.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_realm_file_system_target_is_a_remote_realm(self, check_mode):
        """target_array is resolved against the array connections only"""
        module = _module(
            _params(name="realm1::fs1", target_array="remote-realm"),
            check_mode=check_mode,
        )
        blade = _blade(connections=[_connection("arrayB")])
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Target array remote-realm is not connected. " + REALM_HINT
        )
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    def test_realm_file_system_target_disconnected(self):
        module = _module(_params(name="realm1::fs1", target_array="arrayB"))
        blade = _blade(connections=[_connection(status="disconnected")])
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Target array arrayB is not connected. " + REALM_HINT
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_level_message_is_unchanged(self, check_mode):
        module = _module(_params(target_array="arrayZ"), check_mode=check_mode)
        blade = _blade(connections=[_connection("arrayB")])
        _run_main(module, blade)
        assert _fail_msg(module) == "Target array arrayZ is not connected"
        blade.post_file_system_replica_links.assert_not_called()

    @pytest.mark.parametrize("name", ["fs1", "realm1::fs1"])
    def test_message_makes_no_claim_about_realm_administrators(self, name):
        """A realm-scoped administrator whose realm has a realm connection is
        shown the array connection, so the refusal says what was read and
        not who can read it."""
        module = _module(_params(name=name, target_array="arrayB"))
        blade = _blade(connections=[])
        _run_main(module, blade)
        message = _fail_msg(module)
        assert message.startswith(
            "Target array arrayB is not connected: no array connection is "
            "visible to this identity"
        )
        assert "realm-scoped administrator" not in message
        blade.post_file_system_replica_links.assert_not_called()

    def test_realm_administrator_shown_the_connection_without_addresses(self):
        """What the array shows a realm-scoped administrator whose realm has
        a realm connection: the array connection with its remote name and
        status and no address. The array is found by its name only."""
        shown = _connection("arrayB", address=None)
        module = _module(
            _params(name="realm1::fs1", target_array="ARRAYB"), check_mode=True
        )
        blade = _blade(connections=[shown])
        _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=True)

        module = _module(
            _params(name="realm1::fs1", target_array="10.0.0.2"), check_mode=True
        )
        blade = _blade(connections=[shown])
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Target array 10.0.0.2 is not connected. " + REALM_HINT
        )


class TestDocumentedVisibilityAndInProgress:
    """The documentation says what was seen on an array and no more"""

    @staticmethod
    def _documentation():
        return " ".join(sys.modules[MODULE].DOCUMENTATION.split())

    def test_description_does_not_say_connections_are_never_shown(self):
        text = self._documentation()
        assert "not visible to a realm-scoped administrator" not in text
        assert (
            "A realm-scoped administrator whose realm has a realm connection is "
            "shown the array connection" in text
        )
        assert "without its addresses" in text

    def test_in_progress_says_the_array_can_ask_for_it(self):
        assert (
            "The array can refuse to delete a replica link that has replicated "
            "unless this is set, also when no transfer is shown as in progress."
            in self._documentation()
        )


class TestRealmNames:
    """realm::name is passed to the array as given, for name and policy"""

    @patch(MODULE + ".LocationReference")
    @patch(MODULE + ".FileSystemReplicaLink")
    def test_create_sends_qualified_names(self, mock_link_model, mock_location):
        module = _module(
            _params(name="realm1::fs1", target_array="arrayB", policy="realm1::daily")
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        blade.get_file_systems.assert_called_once_with(names=["realm1::fs1"])
        blade.get_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["realm1::fs1"]
        )
        blade.get_policies.assert_called_once_with(names=["realm1::daily"])
        mock_location.assert_called_once_with(name="realm1::daily")
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["local_file_system_names"] == ["realm1::fs1"]
        # target_fs defaults to name as given, realm included
        assert kwargs["remote_file_system_names"] == ["realm1::fs1"]
        assert kwargs["remote_names"] == ["arrayB"]
        module.exit_json.assert_called_once_with(changed=True)

    def test_create_with_target_fs(self):
        module = _module(
            _params(name="realm1::fs1", target_array="arrayB", target_fs="fs1")
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["local_file_system_names"] == ["realm1::fs1"]
        assert kwargs["remote_file_system_names"] == ["fs1"]

    def test_create_check_mode_sends_nothing(self):
        module = _module(
            _params(name="realm1::fs1", target_array="arrayB"), check_mode=True
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_missing_realm_file_system(self):
        """The array answers a missing name of any scope with an error"""
        module = _module(_params(name="realm1::fs1", target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        blade.get_file_systems.return_value = _refused(
            400, "File system does not exist."
        )
        blade.get_file_system_replica_links.return_value = _refused(
            400, "File system does not exist."
        )
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Selected local filesystem realm1::fs1 does not exist."
        )
        blade.get_array_connections.assert_not_called()

    def test_add_policy_to_link_with_a_remote_realm(self):
        module = _module(_params(name="realm1::fs1", policy="realm1::daily"))
        blade = _blade(links=[_link(remote="remote-realm")])
        _run_main(module, blade)
        blade.get_file_system_replica_links_policies.assert_called_once_with(
            local_file_system_names=["realm1::fs1"],
            policy_names=["realm1::daily"],
            remote_names=["remote-realm"],
        )
        blade.post_file_system_replica_links_policies.assert_called_once_with(
            policy_names=["realm1::daily"],
            local_file_system_names=["realm1::fs1"],
            remote_names=["remote-realm"],
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_add_policy_idempotent(self):
        module = _module(_params(name="realm1::fs1", policy="realm1::daily"))
        blade = _blade(links=[_link(remote="remote-realm")], policy_attached=True)
        _run_main(module, blade)
        blade.post_file_system_replica_links_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_existing_link_is_selected_by_remote_name(self):
        """An existing link is found by the name of its remote, array or realm"""
        links = [_link("arrayB"), _link("remote-realm", remote_fs="fs1")]
        module = _module(
            _params(name="realm1::fs1", target_array="remote-realm", state="absent")
        )
        blade = _blade(links=links, fs_name="realm1::fs1")
        _run_main(module, blade)
        blade.get_array_connections.assert_not_called()
        blade.delete_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["realm1::fs1"],
            remote_file_system_names=["fs1"],
            remote_names=["remote-realm"],
            cancel_in_progress_transfers=False,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_without_link_is_a_noop(self):
        module = _module(
            _params(name="realm1::fs1", target_array="arrayB", state="absent")
        )
        blade = _blade(connections=[])
        _run_main(module, blade)
        blade.get_array_connections.assert_not_called()
        blade.delete_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


class TestTargetArrayLetterCase:
    """The array matches the name of a connected array in any letter case"""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_create_uses_the_name_the_array_has(self, check_mode):
        module = _module(_params(target_array="ARRAYB"), check_mode=check_mode)
        blade = _blade(connections=[_connection("arrayB")])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            blade.post_file_system_replica_links.assert_not_called()
        else:
            kwargs = blade.post_file_system_replica_links.call_args.kwargs
            assert kwargs["remote_names"] == ["arrayB"]

    def test_existing_link_is_not_created_again(self):
        module = _module(_params(target_array="ARRAYB"))
        blade = _blade(links=[_link("arrayB")], connections=[_connection("arrayB")])
        _run_main(module, blade)
        blade.get_array_connections.assert_not_called()
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_delete_selects_the_link(self):
        links = [_link("arrayB"), _link("arrayC", remote_fs="fs1-c")]
        module = _module(_params(state="absent", target_array="ArrayC"))
        blade = _blade(links=links)
        _run_main(module, blade)
        blade.delete_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["fs1"],
            remote_file_system_names=["fs1-c"],
            remote_names=["arrayC"],
            cancel_in_progress_transfers=False,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_another_array_is_still_not_connected(self):
        module = _module(_params(target_array="ARRAYZ"))
        blade = _blade(connections=[_connection("arrayB")])
        _run_main(module, blade)
        assert _fail_msg(module) == "Target array ARRAYZ is not connected"
        blade.post_file_system_replica_links.assert_not_called()


ONE_NAME = "{0} {1} is not one name: the array reads * as a pattern and a comma as a separator of names."


class TestOneNamePerOption:
    """A pattern or a list is refused before anything is read. A task that
    removes is settled without a failure, see TestAbsentNamesOfNoObject."""

    @pytest.mark.parametrize(
        "option,value",
        [
            ("name", "fs*"),
            ("name", "fs1,fs2"),
            ("name", "realm1::*"),
            ("target_array", "array*"),
            ("target_array", "arrayB,arrayC"),
            ("target_fs", "fs1,fs2"),
            ("policy", "dai*"),
            ("policy", "daily,weekly"),
        ],
    )
    def test_pattern_or_list_is_refused(self, option, value):
        params = _params(target_array="arrayB")
        params[option] = value
        module = _module(params, check_mode=True)
        blade = _blade(links=[_link()], connections=[_connection()])
        _run_main(module, blade)
        assert _fail_msg(module) == ONE_NAME.format(option, value)
        assert blade.mock_calls == []
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("name", ["", "   "])
    def test_empty_name_is_refused(self, name):
        module = _module(_params(name=name, target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "name is empty; it takes the name of one file system."
        )
        assert blade.mock_calls == []

    def test_blanks_around_names_are_dropped(self):
        """The array ignores blanks around a name; target_array is compared here"""
        module = _module(
            _params(
                name=" fs1 ",
                target_array=" arrayB ",
                target_fs=" fs1-dr ",
                policy=" daily ",
            )
        )
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        blade.get_file_systems.assert_called_once_with(names=["fs1"])
        blade.get_policies.assert_called_once_with(names=["daily"])
        kwargs = blade.post_file_system_replica_links.call_args.kwargs
        assert kwargs["local_file_system_names"] == ["fs1"]
        assert kwargs["remote_file_system_names"] == ["fs1-dr"]
        assert kwargs["remote_names"] == ["arrayB"]
        module.exit_json.assert_called_once_with(changed=True)


class TestRefusedReads:
    """Only "does not exist" means absent; any other answer is reported"""

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_file_system_read(self, state):
        module = _module(_params(target_array="arrayB", state=state))
        blade = _blade(links=[_link()], connections=[_connection()])
        blade.get_file_systems.return_value = _refused()
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Failed to read file system fs1. Error: Operation not permitted."
        )
        blade.get_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    def test_missing_file_system_reads_no_link(self):
        module = _module(_params(target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        blade.get_file_systems.return_value = _refused(
            400, "File system does not exist."
        )
        _run_main(module, blade)
        assert _fail_msg(module) == "Selected local filesystem fs1 does not exist."
        blade.get_file_system_replica_links.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_replica_link_read(self, state):
        module = _module(_params(target_array="arrayB", state=state))
        blade = _blade(connections=[_connection()])
        blade.get_file_system_replica_links.return_value = _refused()
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Failed to read the replica links of file system fs1. "
            "Error: Operation not permitted."
        )
        blade.post_file_system_replica_links.assert_not_called()
        blade.delete_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_link_policy_read(self, state):
        module = _module(_params(policy="daily", state=state))
        blade = _blade(links=[_link()], policy_attached=True)
        blade.get_file_system_replica_links_policies.return_value = _refused()
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Failed to read the policies of the replica link from fs1 to arrayB. "
            "Error: Operation not permitted."
        )
        blade.post_file_system_replica_links_policies.assert_not_called()
        blade.delete_file_system_replica_links_policies.assert_not_called()
        module.exit_json.assert_not_called()

    def test_link_policy_that_does_not_exist_is_not_attached(self):
        module = _module(_params(policy="daily", state="absent"))
        blade = _blade(links=[_link()])
        blade.get_file_system_replica_links_policies.return_value = _refused(
            400, "Policy does not exist."
        )
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        blade.delete_file_system_replica_links_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_policy_read(self, state):
        module = _module(_params(policy="daily", state=state))
        blade = _blade(links=[_link()], policy_attached=True)
        blade.get_policies.return_value = _refused()
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Failed to read policy daily. Error: Operation not permitted."
        )
        blade.post_file_system_replica_links_policies.assert_not_called()
        blade.delete_file_system_replica_links_policies.assert_not_called()

    def test_policy_answered_without_items_does_not_exist(self):
        module = _module(_params(policy="daily"))
        blade = _blade(links=[_link()])
        blade.get_policies.return_value = _response()
        _run_main(module, blade)
        assert _fail_msg(module) == "Selected policy daily does not exist."
        blade.post_file_system_replica_links_policies.assert_not_called()


# Every status but the three the module takes as connected for a new link
NOT_CONNECTED = ["incompatible", "disconnected", None]
ANY_STATUS = ["connected", "partially_connected", "connecting"] + NOT_CONNECTED


class TestLinkByManagementAddress:
    """An existing link is found by the management address of its array
    whatever the status of the array connection"""

    @pytest.mark.parametrize("status", ANY_STATUS)
    def test_link_is_found_whatever_the_status(self, status):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(target_array="10.0.0.3"))
        blade = _blade(
            links=links,
            connections=[
                _connection("arrayB", address="10.0.0.2"),
                _connection("arrayC", address="10.0.0.3", status=status),
            ],
        )
        assert get_local_rl(module, blade) is links[1]
        blade.get_array_connections.assert_called_once_with()

    @pytest.mark.parametrize("status", NOT_CONNECTED)
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_absent_deletes_the_link(self, check_mode, status):
        module = _module(
            _params(target_array="10.0.0.2", state="absent", in_progress=True),
            check_mode=check_mode,
        )
        blade = _blade(
            links=[_link(remote_fs="fs1-dr")],
            connections=[_connection(address="10.0.0.2", status=status)],
        )
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            blade.delete_file_system_replica_links.assert_not_called()
        else:
            blade.delete_file_system_replica_links.assert_called_once_with(
                local_file_system_names=["fs1"],
                remote_file_system_names=["fs1-dr"],
                remote_names=["arrayB"],
                cancel_in_progress_transfers=True,
            )

    @pytest.mark.parametrize("status", NOT_CONNECTED)
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_present_is_no_change(self, check_mode, status):
        """The link is there: nothing is created and nothing is refused"""
        module = _module(_params(target_array="10.0.0.2"), check_mode=check_mode)
        blade = _blade(
            links=[_link()],
            connections=[_connection(address="10.0.0.2", status=status)],
        )
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("state", ["present", "absent"])
    def test_policy_change_reaches_the_link(self, state):
        module = _module(_params(target_array="10.0.0.2", policy="daily", state=state))
        blade = _blade(
            links=[_link()],
            connections=[_connection(address="10.0.0.2", status="incompatible")],
            policy_attached=state == "absent",
        )
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        changes = (
            blade.post_file_system_replica_links_policies
            if state == "present"
            else blade.delete_file_system_replica_links_policies
        )
        changes.assert_called_once_with(
            policy_names=["daily"],
            local_file_system_names=["fs1"],
            remote_names=["arrayB"],
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_address_in_another_letter_case(self):
        links = [_link("arrayB")]
        module = _module(_params(target_array="FB2.EXAMPLE.COM"))
        blade = _blade(
            links=links,
            connections=[_connection(address="fb2.example.com", status="incompatible")],
        )
        assert get_local_rl(module, blade) is links[0]

    def test_link_of_another_array_is_not_taken(self):
        """The address names arrayC, which has no link from this file system"""
        module = _module(_params(target_array="10.0.0.3", state="absent"))
        blade = _blade(
            links=[_link("arrayB")],
            connections=[
                _connection("arrayB", address="10.0.0.2"),
                _connection("arrayC", address="10.0.0.3", status="incompatible"),
            ],
        )
        _run_main(module, blade)
        blade.delete_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("address", [None, "", "10.0.0.2"])
    def test_address_of_no_connection(self, address):
        """A connection made from the other array carries no management address"""
        module = _module(_params(target_array="10.0.0.9", state="absent"))
        blade = _blade(
            links=[_link("arrayB")], connections=[_connection(address=address)]
        )
        _run_main(module, blade)
        blade.delete_file_system_replica_links.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("status", NOT_CONNECTED)
    @pytest.mark.parametrize("check_mode", [True, False])
    def test_new_link_still_needs_a_connected_array(self, check_mode, status):
        """Without a link the address is that of an array that is not connected"""
        module = _module(_params(target_array="10.0.0.2"), check_mode=check_mode)
        blade = _blade(connections=[_connection(address="10.0.0.2", status=status)])
        _run_main(module, blade)
        assert _fail_msg(module) == "Target array 10.0.0.2 is not connected"
        blade.post_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    def test_link_named_by_its_array_reads_no_connection(self):
        module = _module(_params(target_array="arrayB", state="absent"))
        blade = _blade(
            links=[_link()], connections=[_connection(status="incompatible")]
        )
        _run_main(module, blade)
        blade.get_array_connections.assert_not_called()
        blade.delete_file_system_replica_links.assert_called_once()
        module.exit_json.assert_called_once_with(changed=True)


DESTROYED_PRESENT = (
    "File system fs1 is destroyed and the array does not show the replica "
    "links of a destroyed file system. Recover the file system to manage its "
    "replica link."
)


class TestDestroyedFileSystem:
    """The array answers the link read of a destroyed file system with 200 and
    no items, whether or not the file system has a replica link"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "extra",
        [
            {},
            {"target_array": "10.0.0.2"},
            {"policy": "daily"},
            {"link_type": "partial-replica", "remote_default_exports": []},
            {"replicate_now": True},
        ],
    )
    def test_present_is_refused(self, extra, check_mode):
        params = _params(target_array="arrayB")
        params.update(extra)
        module = _module(params, check_mode=check_mode)
        blade = _blade(destroyed=True, connections=[_connection()])
        _run_main(module, blade)
        assert _fail_msg(module) == DESTROYED_PRESENT
        blade.get_array_connections.assert_not_called()
        blade.post_file_system_replica_links.assert_not_called()
        blade.patch_file_system_replica_links.assert_not_called()
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("extra", [{}, {"policy": "daily"}])
    def test_absent_is_no_change(self, extra, check_mode):
        """No link is shown: nothing is sent, refused or warned about"""
        params = _params(target_array="arrayB", state="absent")
        params.update(extra)
        module = _module(params, check_mode=check_mode)
        blade = _blade(destroyed=True, connections=[_connection()])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        blade.delete_file_system_replica_links.assert_not_called()
        blade.delete_file_system_replica_links_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_file_system_that_is_not_destroyed_gets_its_link(self, check_mode):
        module = _module(_params(target_array="arrayB"), check_mode=check_mode)
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.post_file_system_replica_links.called is not check_mode

    def test_absent_without_link_does_not_warn(self):
        module = _module(_params(target_array="arrayB", state="absent"))
        blade = _blade()
        _run_main(module, blade)
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_recovered_file_system_whose_link_is_not_shown_yet(self):
        """For some seconds after a recover the array still shows no link; it
        answers the create of the link that is there with its own refusal"""
        module = _module(_params(target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        blade.post_file_system_replica_links.return_value = _refused(
            400, "Current filesystem replica link already exists."
        )
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Failed to create filesystem replica link for fs1. Error: "
            "Current filesystem replica link already exists."
        )
        module.exit_json.assert_not_called()

    def test_file_system_without_the_destroyed_field(self):
        file_system = Mock(spec=["name"])
        file_system.name = "fs1"
        module = _module(_params(target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        blade.get_file_systems.return_value = _response(items=[file_system])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("state,changed", [("present", False), ("absent", True)])
    def test_link_the_array_does_show_is_acted_on(self, state, changed):
        """Nothing is refused where the array returns the link"""
        module = _module(_params(target_array="arrayB", state=state))
        blade = _blade(destroyed=True, links=[_link()])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        assert blade.delete_file_system_replica_links.called is changed
        module.exit_json.assert_called_once_with(changed=changed)


NO_NAME = (
    "{0} {1!r} is not the name of one object: the array reads a comma as a "
    "separator of names and * as a pattern. Nothing was removed."
)
EMPTY_NAME = (
    "{0} {1!r} is not the name of one object: it is empty. Nothing was removed."
)
SEVERAL_LINKS = (
    "File system fs1 has replica links to more than one array (arrayB, arrayC). "
    "Name the array of the replica link to manage with the target_array "
    "parameter."
)
EMPTY_POLICY = (
    "policy is an empty string, which is not the name of a policy, so nothing "
    "is removed. To delete the replica link of file system fs1 leave policy out."
)
WRITES = (
    "post_file_system_replica_links",
    "patch_file_system_replica_links",
    "delete_file_system_replica_links",
    "post_file_system_replica_links_policies",
    "delete_file_system_replica_links_policies",
)


def _written(blade):
    """Names of the changing requests a run sent."""
    return [call[0] for call in blade.method_calls if call[0] in WRITES]


class TestAbsentNamesOfNoObject:
    """state=absent with a name that no object can have reports no change,
    with one warning, before the array is contacted"""

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        helper = "absent_unless_one_object_name"
        assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("option", ["name", "target_array", "policy"])
    @pytest.mark.parametrize("value", ["fs1,fs2", "fs1,", ",fs1", "fs1*", "*"])
    def test_list_or_pattern_ends_the_removal_unchanged(
        self, value, option, check_mode
    ):
        params = _params(target_array="arrayB", state="absent")
        params[option] = value
        module = _module(params, check_mode=check_mode)
        blade = _blade(links=[_link()], policy_attached=True)
        login = _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(NO_NAME.format(option, value))
        login.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "option,value",
        [("name", ""), ("name", "  "), ("target_array", "  ")],
    )
    def test_empty_name_ends_the_removal_unchanged(self, option, value, check_mode):
        params = _params(target_array="arrayB", state="absent")
        params[option] = value
        module = _module(params, check_mode=check_mode)
        blade = _blade(links=[_link()], policy_attached=True)
        login = _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(EMPTY_NAME.format(option, value))
        login.assert_not_called()
        assert blade.mock_calls == []

    def test_name_with_a_line_break_ends_the_removal_unchanged(self):
        module = _module(_params(name="fs1\nfs2", state="absent"))
        blade = _blade(links=[_link()])
        login = _run_main(module, blade)
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        assert "it holds a control character" in module.warn.call_args[0][0]
        login.assert_not_called()
        assert blade.mock_calls == []

    def test_empty_target_array_is_not_given(self):
        """An empty string is an option that is not given, as before: the
        only replica link of the file system is removed"""
        module = _module(_params(target_array="", state="absent"))
        blade = _blade(links=[_link()])
        _run_main(module, blade)
        module.warn.assert_not_called()
        blade.delete_file_system_replica_links.assert_called_once()
        blade.delete_file_system_replica_links_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target_array", [None, "", "arrayB"])
    @pytest.mark.parametrize("policy", ["", "  ", "\t"])
    def test_empty_policy_ends_the_removal_and_keeps_the_link(
        self, policy, target_array, check_mode
    ):
        """An empty policy is not the name of a policy and is never read as
        no policy: it was, and the replica link itself was deleted"""
        module = _module(
            _params(
                name=" fs1 ", policy=policy, target_array=target_array, state="absent"
            ),
            check_mode=check_mode,
        )
        blade = _blade(links=[_link()], policy_attached=True)
        login = _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, msg=EMPTY_POLICY)
        module.warn.assert_called_once_with(EMPTY_POLICY)
        login.assert_not_called()
        assert blade.mock_calls == []

    def test_policy_left_out_still_removes_the_link(self):
        module = _module(_params(target_array="arrayB", state="absent"))
        blade = _blade(links=[_link()], policy_attached=True)
        _run_main(module, blade)
        module.warn.assert_not_called()
        blade.delete_file_system_replica_links.assert_called_once()
        blade.delete_file_system_replica_links_policies.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_name_that_is_no_name_is_said_before_an_empty_policy(self):
        module = _module(_params(name="fs*", policy="", state="absent"))
        blade = _blade(links=[_link()])
        _run_main(module, blade)
        module.warn.assert_called_once_with(NO_NAME.format("name", "fs*"))
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("policy", ["", "  "])
    def test_empty_policy_of_a_task_that_adds_is_not_given_as_before(
        self, policy, check_mode
    ):
        """state=present: an empty policy is no policy; nothing is attached
        to the link that is there"""
        module = _module(
            _params(target_array="arrayB", policy=policy), check_mode=check_mode
        )
        blade = _blade(links=[_link()])
        _run_main(module, blade)
        module.warn.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_policies.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize(
        "option,value", [("name", "fs1,fs*"), ("name", ""), ("policy", "dai*")]
    )
    def test_only_a_removing_task_is_settled_by_its_name(self, option, value):
        params = _params(target_array="arrayB")
        params[option] = value
        module = _module(params, check_mode=True)
        blade = _blade(links=[_link()], connections=[_connection()])
        _run_main(module, blade)
        module.warn.assert_not_called()
        module.exit_json.assert_not_called()
        module.fail_json.assert_called_once()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target_fs", ["fs1,fs2", "fs*", "  "])
    def test_target_fs_is_not_used_by_a_removal(self, target_fs, check_mode):
        """A removal names the link by its file system and its array"""
        module = _module(
            _params(target_array="arrayB", target_fs=target_fs, state="absent"),
            check_mode=check_mode,
        )
        blade = _blade(links=[_link(remote_fs="fs1-dr")])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _written(blade) == []
        else:
            blade.delete_file_system_replica_links.assert_called_once_with(
                local_file_system_names=["fs1"],
                remote_file_system_names=["fs1-dr"],
                remote_names=["arrayB"],
                cancel_in_progress_transfers=False,
            )


class TestAbsentOfWhatIsNotThere:
    """state=absent reports no change, without a warning, for a file system,
    a replica link or a policy that is not there"""

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("extra", [{}, {"policy": "daily"}])
    @pytest.mark.parametrize("answer", ["error", "empty"])
    def test_missing_file_system_is_no_change(self, answer, extra, check_mode):
        """The array answers a missing name with an error, or with no item"""
        params = _params(target_array="arrayB", state="absent")
        params.update(extra)
        module = _module(params, check_mode=check_mode)
        blade = _blade(fs_exists=False)
        if answer == "error":
            blade.get_file_systems.return_value = _refused(
                400, "File system does not exist."
            )
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_file_systems.assert_called_once_with(names=["fs1"])
        blade.get_file_system_replica_links.assert_not_called()
        assert _written(blade) == []

    def test_missing_file_system_still_fails_a_task_that_creates(self):
        module = _module(_params(target_array="arrayB"))
        blade = _blade(fs_exists=False)
        _run_main(module, blade)
        assert _fail_msg(module) == "Selected local filesystem fs1 does not exist."

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("answer", ["error", "empty"])
    def test_missing_policy_is_no_change(self, answer, check_mode):
        module = _module(_params(policy="nope", state="absent"), check_mode=check_mode)
        blade = _blade(links=[_link()], policy_attached=True)
        if answer == "error":
            blade.get_policies.return_value = _refused(400, "Policy does not exist.")
        else:
            blade.get_policies.return_value = _response()
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_policies.assert_called_once_with(names=["nope"])
        blade.get_file_system_replica_links_policies.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target", [None, "arrayB"])
    def test_policy_and_a_partial_replica_link_is_no_change(self, target, check_mode):
        """A partial-replica link carries no policy, so there is none to remove"""
        module = _module(
            _params(policy="daily", target_array=target, state="absent"),
            check_mode=check_mode,
        )
        blade = _blade(links=[_link(link_type="partial-replica")])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_without_a_link_is_no_change(self, check_mode):
        module = _module(
            _params(policy="daily", target_array="arrayC", state="absent"),
            check_mode=check_mode,
        )
        blade = _blade(links=[_link("arrayB")], policy_attached=True)
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_policies.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_that_is_not_attached_is_no_change(self, check_mode):
        module = _module(_params(policy="daily", state="absent"), check_mode=check_mode)
        blade = _blade(links=[_link()])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "extra",
        [
            {"link_type": "partial-replica"},
            {"link_type": "full-replica"},
            {"remote_default_exports": []},
            {"link_type": "partial-replica", "remote_default_exports": ["nfs"]},
        ],
    )
    def test_options_of_a_new_link_are_not_judged(self, extra, check_mode):
        """A removal uses neither link_type nor remote_default_exports:
        neither the version of the array nor the type of the link fails it"""
        params = _params(target_array="arrayB", state="absent")
        params.update(extra)
        module = _module(params, check_mode=check_mode)
        blade = _blade(links=[_link(link_type="full-replica")])
        _run_main(module, blade, api_version="2.16")
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.delete_file_system_replica_links.called is not check_mode

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_link_type_does_not_stop_the_removal_of_a_policy(self, check_mode):
        module = _module(
            _params(policy="daily", link_type="partial-replica", state="absent"),
            check_mode=check_mode,
        )
        blade = _blade(links=[_link(link_type="full-replica")], policy_attached=True)
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert blade.delete_file_system_replica_links_policies.called is not check_mode
        blade.delete_file_system_replica_links.assert_not_called()

    @pytest.mark.parametrize("extra", [{}, {"name": "fs1,fs2"}, {"name": "nofs"}])
    def test_replicate_now_with_absent_fails_before_the_login(self, extra):
        """The task asks for two things that exclude each other"""
        params = _params(state="absent", replicate_now=True)
        params.update(extra)
        module = _module(params)
        blade = _blade(fs_exists=False)
        login = _run_main(module, blade)
        assert _fail_msg(module) == "replicate_now cannot be combined with state=absent"
        module.warn.assert_not_called()
        login.assert_not_called()
        assert blade.mock_calls == []


class TestAbsentRemovesOnlyTheLinkOfTheTask:
    """A file system can have replica links to several arrays. state=absent
    without target_array removes the only link, or the policy from it, and
    nothing where the file system has several links"""

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_several_links_and_no_target_array_fail(self, check_mode):
        """The first link the array lists was deleted"""
        links = [_link("arrayB"), _link("arrayC", remote_fs="fs1-c")]
        module = _module(_params(state="absent"), check_mode=check_mode)
        blade = _blade(links=links)
        _run_main(module, blade)
        assert _fail_msg(module) == SEVERAL_LINKS
        module.exit_json.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_the_only_link_is_removed_as_before(self, check_mode):
        module = _module(_params(state="absent"), check_mode=check_mode)
        blade = _blade(links=[_link("arrayC", remote_fs="fs1-c")])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _written(blade) == []
        else:
            blade.delete_file_system_replica_links.assert_called_once_with(
                local_file_system_names=["fs1"],
                remote_file_system_names=["fs1-c"],
                remote_names=["arrayC"],
                cancel_in_progress_transfers=False,
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_target_array_without_a_link_removes_none_of_several(self, check_mode):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(
            _params(target_array="arrayD", state="absent"), check_mode=check_mode
        )
        blade = _blade(links=links)
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_on_several_links_and_no_target_array_fails(self, check_mode):
        """The policy was removed from the first link the array lists"""
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(policy="daily", state="absent"), check_mode=check_mode)
        blade = _blade(links=links, attached_to=["arrayB", "arrayC"])
        _run_main(module, blade)
        assert _fail_msg(module) == SEVERAL_LINKS
        module.exit_json.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("attached_to", [["arrayB"], ["arrayC"]])
    def test_policy_on_one_of_several_links_and_no_target_array_fails(
        self, attached_to, check_mode
    ):
        """Nothing in the task picks the link to take the policy from, so
        it is taken from none: not from the first link the array lists, and
        not from the only link that has it"""
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(policy="daily", state="absent"), check_mode=check_mode)
        blade = _blade(links=links, attached_to=attached_to)
        _run_main(module, blade)
        assert _fail_msg(module) == SEVERAL_LINKS
        module.exit_json.assert_not_called()
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_on_the_only_link_is_removed_without_target_array(self, check_mode):
        module = _module(_params(policy="daily", state="absent"), check_mode=check_mode)
        blade = _blade(links=[_link("arrayC")], attached_to=["arrayC"])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _written(blade) == []
        else:
            blade.delete_file_system_replica_links_policies.assert_called_once_with(
                policy_names=["daily"],
                local_file_system_names=["fs1"],
                remote_names=["arrayC"],
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("target_array", ["arrayC", "ARRAYC"])
    def test_policy_on_one_of_several_links_is_removed_with_target_array(
        self, target_array, check_mode
    ):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(
            _params(policy="daily", target_array=target_array, state="absent"),
            check_mode=check_mode,
        )
        blade = _blade(links=links, attached_to=["arrayC"])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _written(blade) == []
        else:
            blade.delete_file_system_replica_links_policies.assert_called_once_with(
                policy_names=["daily"],
                local_file_system_names=["fs1"],
                remote_names=["arrayC"],
            )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_missing_policy_and_several_links_is_no_change(self, check_mode):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(policy="daily", state="absent"), check_mode=check_mode)
        blade = _blade(links=links, attached_to=["arrayB"])
        blade.get_policies.return_value = _response(items=[])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_on_none_of_several_links_is_no_change(self, check_mode):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(policy="daily", state="absent"), check_mode=check_mode)
        blade = _blade(links=links, attached_to=[])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    def test_policy_is_removed_from_the_link_target_array_names(self):
        links = [_link("arrayB"), _link("arrayC")]
        module = _module(_params(policy="daily", target_array="arrayB", state="absent"))
        blade = _blade(links=links, attached_to=["arrayB", "arrayC"])
        _run_main(module, blade)
        blade.delete_file_system_replica_links_policies.assert_called_once_with(
            policy_names=["daily"],
            local_file_system_names=["fs1"],
            remote_names=["arrayB"],
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_a_partial_replica_link_next_to_the_link_with_the_policy(self):
        """Only a link that can carry a policy is asked for it; the file
        system still has two links and the task names neither"""
        links = [_link("arrayB", link_type="partial-replica"), _link("arrayC")]
        module = _module(_params(policy="daily", state="absent"))
        blade = _blade(links=links, attached_to=["arrayC"])
        _run_main(module, blade)
        blade.get_file_system_replica_links_policies.assert_called_once_with(
            local_file_system_names=["fs1"],
            policy_names=["daily"],
            remote_names=["arrayC"],
        )
        assert _fail_msg(module) == SEVERAL_LINKS
        assert _written(blade) == []

    def test_a_partial_replica_link_next_to_the_link_target_array_names(self):
        links = [_link("arrayB", link_type="partial-replica"), _link("arrayC")]
        module = _module(_params(policy="daily", target_array="arrayC", state="absent"))
        blade = _blade(links=links, attached_to=["arrayC"])
        _run_main(module, blade)
        blade.delete_file_system_replica_links_policies.assert_called_once_with(
            policy_names=["daily"],
            local_file_system_names=["fs1"],
            remote_names=["arrayC"],
        )
        module.exit_json.assert_called_once_with(changed=True)


class TestPresentNamesTheLinkOfTheTask:
    """A task that adds a policy to a replica link, or replicates one now,
    acts on the link it names. Where the file system has several links and
    target_array names none, nothing picks one: the task fails, in check
    mode as well, as a removing task does, and nothing is changed."""

    LINKS = ("arrayB", "arrayC")

    @classmethod
    def _links(cls, link_type="full-replica"):
        return [_link(remote, link_type=link_type) for remote in cls.LINKS]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "attached_to, reads", [([], 1), (["arrayB"], 2), (["arrayC"], 1)]
    )
    @pytest.mark.parametrize("extra", [{}, {"link_type": "full-replica"}])
    def test_policy_and_several_links_fails_without_target_array(
        self, extra, attached_to, reads, check_mode
    ):
        """The policy used to be added to the first link the array listed,
        and a policy on the first link alone used to be no change."""
        module = _module(_params(policy="daily", **extra), check_mode=check_mode)
        blade = _blade(links=self._links(), attached_to=attached_to)
        _run_main(module, blade)
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == SEVERAL_LINKS
        assert _written(blade) == []
        # the links are asked for the policy until one is found without it
        assert [request[0] for request in blade.method_calls] == [
            "get_file_systems",
            "get_file_system_replica_links",
        ] + ["get_file_system_replica_links_policies"] * reads

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("extra", [{}, {"link_type": "full-replica"}])
    def test_policy_that_is_on_every_link_is_no_change(self, extra, check_mode):
        """Unchanged result: nothing is to be added, whichever link is meant,
        as a policy that is on no link is no change for a removal."""
        module = _module(_params(policy="daily", **extra), check_mode=check_mode)
        blade = _blade(links=self._links(), attached_to=list(self.LINKS))
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []
        asked = [
            request[2]["remote_names"]
            for request in blade.method_calls
            if request[0] == "get_file_system_replica_links_policies"
        ]
        # every link once, then the link the task goes on with, as before
        assert asked == [["arrayB"], ["arrayC"], ["arrayB"]]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_policy_on_every_link_does_not_settle_replicate_now(self, check_mode):
        """To replicate now changes a link, so the task names it."""
        module = _module(
            _params(policy="daily", replicate_now=True), check_mode=check_mode
        )
        blade = _blade(links=self._links(), attached_to=list(self.LINKS))
        _run_main(module, blade)
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == SEVERAL_LINKS
        assert _written(blade) == []
        blade.get_file_system_replica_links_policies.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_replicate_now_and_several_links_fails_without_target_array(
        self, check_mode
    ):
        """The first link the array listed used to be replicated."""
        module = _module(_params(replicate_now=True), check_mode=check_mode)
        blade = _blade(links=self._links("partial-replica"))
        _run_main(module, blade)
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == SEVERAL_LINKS
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "target, remote",
        [
            ("arrayB", "arrayB"),
            ("arrayC", "arrayC"),
            ("ARRAYC", "arrayC"),
            (" arrayC ", "arrayC"),
            ("10.0.0.3", "arrayC"),
        ],
    )
    def test_policy_is_added_to_the_link_target_array_names(
        self, target, remote, check_mode
    ):
        """Unchanged: with target_array the task names its link."""
        module = _module(
            _params(policy="daily", target_array=target), check_mode=check_mode
        )
        blade = _blade(
            links=self._links(),
            connections=[_connection("arrayC", address="10.0.0.3")],
            attached_to=[name for name in self.LINKS if name != remote],
        )
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _written(blade) == []
            return
        assert _written(blade) == ["post_file_system_replica_links_policies"]
        blade.post_file_system_replica_links_policies.assert_called_once_with(
            policy_names=["daily"],
            local_file_system_names=["fs1"],
            remote_names=[remote],
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_link_target_array_names_is_replicated_now(self, check_mode):
        """Unchanged: with target_array the task names its link."""
        module = _module(
            _params(replicate_now=True, target_array="arrayC"), check_mode=check_mode
        )
        blade = _blade(links=self._links("partial-replica"))
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        if check_mode:
            assert _written(blade) == []
            return
        blade.patch_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["fs1"],
            remote_names=["arrayC"],
            replicate_now=True,
        )

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "options, link_type",
        [
            ({"policy": "daily"}, "full-replica"),
            ({"replicate_now": True}, "partial-replica"),
        ],
    )
    def test_only_link_is_the_link_of_a_task_without_target_array(
        self, options, link_type, check_mode
    ):
        """Unchanged: one link needs no target_array."""
        module = _module(_params(**options), check_mode=check_mode)
        blade = _blade(links=[_link("arrayB", link_type=link_type)])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        assert len(_written(blade)) == (0 if check_mode else 1)
        for request in blade.method_calls:
            if request[0] in WRITES:
                assert request[2]["remote_names"] == ["arrayB"]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "options", [{}, {"link_type": "full-replica"}, {"target_fs": "fs1-dr"}]
    )
    def test_task_that_changes_no_link_is_unchanged_as_before(
        self, options, check_mode
    ):
        """Unchanged: a task that adds no policy and does not replicate
        writes nothing, whatever the number of links."""
        module = _module(_params(**options), check_mode=check_mode)
        blade = _blade(links=self._links())
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refusals_of_the_task_alone_still_come_first(self, check_mode):
        module = _module(
            _params(policy="daily", link_type="partial-replica"), check_mode=check_mode
        )
        blade = _blade(links=self._links())
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Policies cannot be attached to partial-replica links"
        )
        blade.get_file_system_replica_links.assert_not_called()

    def test_target_array_documents_the_case(self):
        text = " ".join(sys.modules[MODULE].DOCUMENTATION.split())
        assert (
            "Required with I(state=present) to add I(policy) to a replica link, "
            "or to use I(replicate_now), for a file system that has replica "
            "links to more than one array." in text
        )
        assert "A I(policy) that is on every one of them already is no change." in text


class TestAbsentRemovesUnderTheStoredNames:
    """The array finds a name in any letter case and with blanks around it;
    what is removed is named as the array returned it"""

    def test_link_is_removed_under_the_name_of_the_file_system(self):
        module = _module(_params(name=" FS1 ", target_array="ARRAYB", state="absent"))
        blade = _blade(links=[_link("arrayB", remote_fs="fs1-dr")], fs_name="fs1")
        _run_main(module, blade)
        blade.get_file_systems.assert_called_once_with(names=["FS1"])
        blade.delete_file_system_replica_links.assert_called_once_with(
            local_file_system_names=["fs1"],
            remote_file_system_names=["fs1-dr"],
            remote_names=["arrayB"],
            cancel_in_progress_transfers=False,
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_policy_is_removed_under_the_names_of_file_system_and_policy(self):
        module = _module(_params(name="FS1", policy=" Daily ", state="absent"))
        blade = _blade(
            links=[_link("arrayB")],
            policy_attached=True,
            fs_name="fs1",
            policy_name="daily",
        )
        _run_main(module, blade)
        blade.get_policies.assert_called_once_with(names=["Daily"])
        blade.delete_file_system_replica_links_policies.assert_called_once_with(
            policy_names=["daily"],
            local_file_system_names=["fs1"],
            remote_names=["arrayB"],
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_refused_removal_is_reported(self):
        """The array refuses the removal itself: the task fails"""
        module = _module(_params(state="absent"))
        blade = _blade(links=[_link()])
        blade.delete_file_system_replica_links.return_value = _refused(
            400, "Replica link is in use."
        )
        _run_main(module, blade)
        assert _fail_msg(module) == (
            "Failed to delete replica link from fs1 to arrayB:fs1. Error: "
            "Replica link is in use."
        )


class TestLinkTypeNamesTheLinkOfTheTask:
    """link_type is compared with the replica link the task names. Where the
    file system has several links, target_array names none and one of them
    has another type, nothing picks the link: the task fails, in check mode
    as well, as for a policy, and nothing is written. A type that every
    link has is the type of the link whichever is meant."""

    FULL = "full-replica"
    PARTIAL = "partial-replica"
    READS = ["get_file_systems", "get_file_system_replica_links"]

    @classmethod
    def _links(cls, first, second):
        return [_link("arrayB", link_type=first), _link("arrayC", link_type=second)]

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "first, second",
        [(FULL, PARTIAL), (PARTIAL, FULL)],
    )
    @pytest.mark.parametrize(
        "options",
        [
            {"link_type": FULL},
            {"link_type": PARTIAL},
            {"link_type": FULL, "target_fs": "fs1-dr"},
            {"link_type": PARTIAL, "remote_default_exports": ["nfs"]},
            {"link_type": FULL, "target_array": ""},
        ],
    )
    def test_type_of_one_of_several_links_fails_without_target_array(
        self, options, first, second, check_mode
    ):
        """The first link the array listed used to decide: the task was no
        change or failed for a link it did not name."""
        module = _module(_params(**options), check_mode=check_mode)
        blade = _blade(links=self._links(first, second))
        _run_main(module, blade)
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == SEVERAL_LINKS
        assert _written(blade) == []
        assert [request[0] for request in blade.method_calls] == self.READS

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("link_type, held", [(PARTIAL, FULL), (FULL, PARTIAL)])
    def test_type_of_none_of_several_links_fails_without_target_array(
        self, link_type, held, check_mode
    ):
        """The failure used to name the first link the array listed."""
        module = _module(_params(link_type=link_type), check_mode=check_mode)
        blade = _blade(links=self._links(held, held))
        _run_main(module, blade)
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == SEVERAL_LINKS
        assert _written(blade) == []
        assert [request[0] for request in blade.method_calls] == self.READS

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("attached_to", [[], ["arrayB"], ["arrayB", "arrayC"]])
    def test_other_type_comes_before_the_policy(self, attached_to, check_mode):
        """No link is asked for the policy once the type does not pick one."""
        module = _module(
            _params(link_type=self.FULL, policy="daily"), check_mode=check_mode
        )
        blade = _blade(
            links=self._links(self.FULL, self.PARTIAL), attached_to=attached_to
        )
        _run_main(module, blade)
        module.exit_json.assert_not_called()
        assert _fail_msg(module) == SEVERAL_LINKS
        assert _written(blade) == []
        blade.get_file_system_replica_links_policies.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("link_type", [FULL, PARTIAL])
    def test_type_of_every_link_is_no_change(self, link_type, check_mode):
        """Unchanged: the answer is the same whichever link is meant."""
        module = _module(_params(link_type=link_type), check_mode=check_mode)
        blade = _blade(links=self._links(link_type, link_type))
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert [request[0] for request in blade.method_calls] == self.READS

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("first, second", [(FULL, None), (None, FULL), (None, "")])
    def test_link_without_a_type_is_not_compared(self, first, second, check_mode):
        """Unchanged: a type the array does not return is not compared."""
        module = _module(_params(link_type=self.FULL), check_mode=check_mode)
        blade = _blade(links=self._links(first, second))
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "target, link_type, refused",
        [
            ("arrayB", FULL, None),
            ("arrayC", PARTIAL, None),
            ("ARRAYC", PARTIAL, None),
            ("10.0.0.3", PARTIAL, None),
            ("arrayB", PARTIAL, ("arrayB", FULL)),
            ("arrayC", FULL, ("arrayC", PARTIAL)),
            (" arrayC ", FULL, ("arrayC", PARTIAL)),
        ],
    )
    def test_type_is_compared_with_the_link_target_array_names(
        self, target, link_type, refused, check_mode
    ):
        """Unchanged: with target_array the task names its link."""
        module = _module(
            _params(link_type=link_type, target_array=target), check_mode=check_mode
        )
        blade = _blade(
            links=self._links(self.FULL, self.PARTIAL),
            connections=[_connection("arrayC", address="10.0.0.3")],
        )
        _run_main(module, blade)
        assert _written(blade) == []
        if refused:
            module.exit_json.assert_not_called()
            assert _fail_msg(module) == (
                "Replica link from fs1 to {0} is {1}; link_type cannot be "
                "changed".format(*refused)
            )
            return
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "held, link_type, refused",
        [(FULL, FULL, False), (PARTIAL, PARTIAL, False), (FULL, PARTIAL, True)],
    )
    def test_only_link_is_compared_without_target_array(
        self, held, link_type, refused, check_mode
    ):
        """Unchanged: one link needs no target_array."""
        module = _module(_params(link_type=link_type), check_mode=check_mode)
        blade = _blade(links=[_link("arrayB", link_type=held)])
        _run_main(module, blade)
        assert _written(blade) == []
        if refused:
            assert _fail_msg(module) == (
                "Replica link from fs1 to arrayB is full-replica; link_type "
                "cannot be changed"
            )
            return
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_task_without_link_type_goes_on_with_links_of_two_types(self, check_mode):
        """Unchanged: nothing is compared for a task without link_type."""
        module = _module(_params(), check_mode=check_mode)
        blade = _blade(links=self._links(self.FULL, self.PARTIAL))
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_removing_task_does_not_use_link_type(self, check_mode):
        """Unchanged: a policy that is on none of the links is no change."""
        module = _module(
            _params(link_type=self.PARTIAL, policy="daily", state="absent"),
            check_mode=check_mode,
        )
        blade = _blade(links=self._links(self.FULL, self.FULL), attached_to=[])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        assert _written(blade) == []

    def test_new_link_is_created_with_its_type_as_before(self):
        """Unchanged: a file system without a link has nothing to compare."""
        module = _module(_params(link_type=self.PARTIAL, target_array="arrayB"))
        blade = _blade(connections=[_connection()])
        _run_main(module, blade)
        module.fail_json.assert_not_called()
        assert _written(blade) == ["post_file_system_replica_links"]
        module.exit_json.assert_called_once_with(changed=True)

    def test_options_document_the_case(self):
        text = " ".join(sys.modules[MODULE].DOCUMENTATION.split())
        assert (
            "Required with I(state=present) and I(link_type) for such a file "
            "system as well, because I(link_type) is compared with the replica "
            "link the task names. Without it the task fails, unless every one "
            "of the replica links has that type." in text
        )
        assert (
            "For a file system that has replica links to more than one array "
            "the link is the one I(target_array) names." in text
        )
