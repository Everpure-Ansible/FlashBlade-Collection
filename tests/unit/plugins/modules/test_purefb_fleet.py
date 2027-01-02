# Copyright: (c) 2026, Everpure Ansible Team <pure-ansible-team@everpuredata.com>
# GNU General Public License v3.0+ (see COPYING.GPLv3 or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Unit tests for the purefb_fleet module."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import multiprocessing
import ctypes
from unittest.mock import Mock, call, patch, MagicMock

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
sys.modules["pypureclient.flasharray"] = MagicMock()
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

import pytest
from ansible.module_utils.compat.version import LooseVersion as RealLooseVersion

from plugins.modules.purefb_fleet import (
    main,
    _current_fleet_name,
    _get_fleet_members,
    _remote_array_name,
    _batch_entry,
    _batch_result_dict,
    _wait_for_join,
)

MODULE = "plugins.modules.purefb_fleet"


def _base_params(**overrides):
    params = {
        "name": None,
        "state": "present",
        "member_url": None,
        "member_api": None,
        "rename": None,
        "members": None,
        "member_username": None,
        "member_password": None,
        "validate_certificates": True,
        "wait": True,
        "timeout": 300,
        "member_name": None,
        "disable_warnings": False,
    }
    params.update(overrides)
    return params


def _response(items=None, status_code=200):
    response = Mock()
    response.status_code = status_code
    response.items = items or []
    response.errors = []
    return response


def _fleet(name="fleet1", is_local=True):
    fleet = Mock()
    fleet.name = name
    fleet.is_local = is_local
    return fleet


def _member(name, status="joined", is_local=False, status_details=None):
    member = Mock()
    member.member = Mock()
    member.member.name = name
    member.member.is_local = is_local
    member.status = status
    member.status_details = status_details
    return member


def _batch_result(address, name=None, status="joining", details=None, cert=None):
    result = Mock()
    result.management_address = address
    result.member = None
    if name:
        result.member = Mock()
        result.member.name = name
    result.status = status
    result.status_details = details
    result.certificate_details = cert
    return result


def _module(params, check_mode=False):
    module = Mock()
    module.exit_json = Mock(side_effect=SystemExit)
    module.fail_json = Mock(side_effect=SystemExit)
    module.params = params
    module.check_mode = check_mode
    # the values AnsibleModule masks in everything the module reports
    module.no_log_values = set()
    return module


def _run_main(params, blade, api_version="2.30", check_mode=False, time_values=None):
    """Run main() with the module, SDK session and version patched"""
    module = _module(params, check_mode)
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", return_value=blade
    ), patch(MODULE + ".get_rest_api_version", return_value=api_version), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".HAS_PYPURECLIENT", True
    ), patch(
        MODULE + ".time"
    ) as mock_time:
        if time_values:
            mock_time.time.side_effect = time_values
        else:
            mock_time.time.return_value = 0.0
        try:
            main()
        except SystemExit:
            pass
    return module


class TestFleetHelpers:
    """Helper-function unit tests"""

    def test_current_fleet_name_returns_local_fleet(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        assert _current_fleet_name(module, blade) == "fleet1"

    def test_current_fleet_name_honours_matching_name(self):
        module = _module(_base_params(name="fleet1"))
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        assert _current_fleet_name(module, blade) == "fleet1"

    def test_current_fleet_name_fails_on_mismatch(self):
        module = _module(_base_params(name="other"))
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        try:
            _current_fleet_name(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "member of fleet fleet1" in module.fail_json.call_args[1]["msg"]

    def test_current_fleet_name_fails_without_fleet(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        try:
            _current_fleet_name(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "not a member of a fleet" in module.fail_json.call_args[1]["msg"]

    def test_current_fleet_name_fails_on_api_error(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_fleets.return_value = _response([], status_code=400)
        try:
            _current_fleet_name(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "Failed to read fleets" in module.fail_json.call_args[1]["msg"]

    def test_get_fleet_members_keys_by_name(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True), _member("array2", "joining")]
        )
        members = _get_fleet_members(module, blade)
        assert sorted(members) == ["array2", "local"]
        assert members["array2"].status == "joining"

    def test_get_fleet_members_fails_on_api_error(self):
        module = _module(_base_params())
        blade = Mock()
        blade.get_fleets_members.return_value = _response([], status_code=400)
        try:
            _get_fleet_members(module, blade)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "Failed to list fleet members" in module.fail_json.call_args[1]["msg"]

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_entry_uses_member_credentials(self, mock_post, mock_creds, mock_ref):
        module = _module(_base_params(member_username="dflt", member_password="dpw"))
        _batch_entry(
            module,
            {
                "management_address": "10.0.0.2",
                "name": "array2",
                "username": "admin",
                "password": "pw",
                "ca_certificate": None,
                "ca_certificate_group": None,
            },
        )
        mock_creds.assert_called_once_with(username="admin", password="pw")
        mock_ref.assert_not_called()
        kwargs = mock_post.call_args[1]
        assert kwargs["management_address"] == "10.0.0.2"
        assert "ca_certificate" not in kwargs
        assert "ca_certificate_group" not in kwargs

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_entry_defaults_credentials_and_ca_certificate(
        self, mock_post, mock_creds, mock_ref
    ):
        module = _module(_base_params(member_username="dflt", member_password="dpw"))
        _batch_entry(
            module,
            {
                "management_address": "10.0.0.2",
                "name": None,
                "username": None,
                "password": None,
                "ca_certificate": "ca1",
                "ca_certificate_group": None,
            },
        )
        mock_creds.assert_called_once_with(username="dflt", password="dpw")
        mock_ref.assert_called_once_with(name="ca1", resource_type="certificates")
        assert "ca_certificate" in mock_post.call_args[1]

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_entry_ca_certificate_group(self, mock_post, mock_creds, mock_ref):
        module = _module(_base_params())
        _batch_entry(
            module,
            {
                "management_address": "10.0.0.2",
                "name": None,
                "username": "admin",
                "password": "pw",
                "ca_certificate": None,
                "ca_certificate_group": "grp1",
            },
        )
        mock_ref.assert_called_once_with(
            name="grp1", resource_type="certificate-groups"
        )
        assert "ca_certificate_group" in mock_post.call_args[1]

    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_entry_fails_without_credentials(self, mock_post):
        module = _module(_base_params())
        try:
            _batch_entry(
                module,
                {
                    "management_address": "10.0.0.2",
                    "name": None,
                    "username": "admin",
                    "password": None,
                    "ca_certificate": None,
                    "ca_certificate_group": None,
                },
            )
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        assert "needs a username and password" in module.fail_json.call_args[1]["msg"]
        mock_post.assert_not_called()

    def test_batch_result_dict_flattens_member_and_certificate(self):
        cert = Mock()
        cert.issuer = "CN=ca"
        cert.subject = "CN=array2"
        cert.not_before = 1
        cert.not_after = 2
        info = _batch_result_dict(
            _batch_result("10.0.0.2", "array2", "joining", "sent", cert)
        )
        assert info == {
            "management_address": "10.0.0.2",
            "member": "array2",
            "status": "joining",
            "status_details": "sent",
            "certificate_details": {
                "issuer": "CN=ca",
                "subject": "CN=array2",
                "not_before": 1,
                "not_after": 2,
            },
        }

    def test_batch_result_dict_without_member(self):
        info = _batch_result_dict(
            _batch_result("10.0.0.2", None, "failed", "login failed")
        )
        assert info["member"] is None
        assert info["status"] == "failed"
        assert info["certificate_details"] is None

    @patch(MODULE + ".time")
    def test_wait_for_join_polls_until_joined(self, mock_time):
        mock_time.time.return_value = 0.0
        module = _module(_base_params(timeout=300))
        blade = Mock()
        blade.get_fleets_members.side_effect = [
            _response([_member("local", is_local=True), _member("array2", "joining")]),
            _response([_member("local", is_local=True), _member("array2", "joined")]),
        ]
        results = [
            {
                "management_address": "10.0.0.2",
                "member": "array2",
                "status": "joining",
                "status_details": None,
                "certificate_details": None,
            }
        ]
        out = _wait_for_join(module, blade, ["array2"], {"local"}, results)
        assert out[0]["status"] == "joined"
        assert blade.get_fleets_members.call_count == 2
        mock_time.sleep.assert_called_once_with(5)
        module.fail_json.assert_not_called()

    @patch(MODULE + ".time")
    def test_wait_for_join_times_out_with_details(self, mock_time):
        mock_time.time.side_effect = [0.0, 1000.0]
        module = _module(_base_params(timeout=300))
        blade = Mock()
        blade.get_fleets_members.return_value = _response(
            [_member("array2", "joining", status_details="waiting for target")]
        )
        results = [
            {
                "management_address": "10.0.0.2",
                "member": "array2",
                "status": "joining",
                "status_details": None,
                "certificate_details": None,
            }
        ]
        try:
            _wait_for_join(module, blade, ["array2"], {"local"}, results)
        except SystemExit:
            pass
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "Timed out after 300s" in msg
        assert "array2 (joining: waiting for target)" in msg
        assert module.fail_json.call_args[1]["members"] == results

    @patch(MODULE + ".time")
    def test_wait_for_join_tracks_unidentified_targets(self, mock_time):
        mock_time.time.return_value = 0.0
        module = _module(_base_params(timeout=300))
        blade = Mock()
        blade.get_fleets_members.side_effect = [
            _response([_member("mystery", "joining")]),
            _response([_member("mystery", "joined")]),
        ]
        results = [
            {
                "management_address": "10.0.0.9",
                "member": None,
                "status": "joining",
                "status_details": None,
                "certificate_details": None,
            }
        ]
        out = _wait_for_join(module, blade, [], {"local"}, results)
        assert blade.get_fleets_members.call_count == 2
        module.fail_json.assert_not_called()
        # the single new member is matched to the unnamed target
        assert out[0]["member"] == "mystery"
        assert out[0]["status"] == "joined"

    @patch(MODULE + ".time")
    def test_wait_for_join_ignores_members_already_joining_before(self, mock_time):
        mock_time.time.return_value = 0.0
        module = _module(_base_params(timeout=300))
        blade = Mock()
        blade.get_fleets_members.return_value = _response(
            [
                _member("local", is_local=True),
                _member("other", "joining"),
                _member("array2", "joined"),
            ]
        )
        results = [
            {
                "management_address": "10.0.0.2",
                "member": "array2",
                "status": "joining",
                "status_details": None,
                "certificate_details": None,
            },
            {
                "management_address": "10.0.0.9",
                "member": None,
                "status": "joining",
                "status_details": None,
                "certificate_details": None,
            },
        ]
        out = _wait_for_join(module, blade, ["array2"], {"local", "other"}, results)
        # "other" was joining before the request: not waited for, not matched
        assert blade.get_fleets_members.call_count == 1
        mock_time.sleep.assert_not_called()
        assert out[0]["status"] == "joined"
        assert out[1]["member"] is None
        assert out[1]["status"] == "joining"

    @patch(MODULE + ".time")
    def test_wait_for_join_leaves_ambiguous_targets_unmatched(self, mock_time):
        mock_time.time.return_value = 0.0
        module = _module(_base_params(timeout=300))
        blade = Mock()
        blade.get_fleets_members.return_value = _response(
            [_member("new1", "joined"), _member("new2", "joined")]
        )
        results = [
            {
                "management_address": "10.0.0.8",
                "member": None,
                "status": "joining",
                "status_details": None,
                "certificate_details": None,
            },
            {
                "management_address": "10.0.0.9",
                "member": None,
                "status": "joining",
                "status_details": None,
                "certificate_details": None,
            },
        ]
        out = _wait_for_join(module, blade, [], set(), results)
        module.fail_json.assert_not_called()
        assert [r["member"] for r in out] == [None, None]
        assert [r["status"] for r in out] == ["joining", "joining"]


class TestFleetBatchMain:
    """main() flows for members (batch join)"""

    def _members(self):
        return [
            {
                "management_address": "10.0.0.2",
                "name": "array2",
                "username": None,
                "password": None,
                "ca_certificate": None,
                "ca_certificate_group": None,
            },
            {
                "management_address": "10.0.0.3",
                "name": "array3",
                "username": None,
                "password": None,
                "ca_certificate": None,
                "ca_certificate_group": None,
            },
        ]

    @patch(MODULE + ".ReferenceWritable")
    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_two_targets_and_wait(self, mock_post, mock_creds, mock_ref):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        local = _member("local", is_local=True)
        blade.get_fleets_members.side_effect = [
            _response([local]),
            _response(
                [local, _member("array2", "joining"), _member("array3", "joined")]
            ),
            _response(
                [local, _member("array2", "joined"), _member("array3", "joined")]
            ),
        ]
        blade.post_fleets_members_batch.return_value = _response(
            [
                _batch_result("10.0.0.2", "array2", "joining"),
                _batch_result("10.0.0.3", "array3", "joining"),
            ]
        )
        module = _run_main(
            _base_params(
                name="fleet1",
                members=self._members(),
                member_username="admin",
                member_password="pw",
                validate_certificates=False,
            ),
            blade,
        )
        blade.post_fleets_members_batch.assert_called_once()
        kwargs = blade.post_fleets_members_batch.call_args[1]
        assert kwargs["fleet_names"] == ["fleet1"]
        assert kwargs["validate_target_certificates"] is False
        assert len(kwargs["fleet_member_batch_post"]) == 2
        assert mock_post.call_count == 2
        assert mock_creds.call_count == 2
        module.exit_json.assert_called_once()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert [m["status"] for m in result["members"]] == ["joined", "joined"]
        assert blade.get_fleets_members.call_count == 3

    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_skips_members_already_joined(self, mock_post, mock_creds):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [
                _member("local", is_local=True),
                _member("array2", "joined"),
                _member("array3", "joining"),
            ]
        )
        module = _run_main(
            _base_params(
                members=self._members(), member_username="admin", member_password="pw"
            ),
            blade,
        )
        blade.post_fleets_members_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, members=[])

    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_only_sends_missing_members(self, mock_post, mock_creds):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        local = _member("local", is_local=True)
        blade.get_fleets_members.side_effect = [
            _response([local, _member("array2", "joined")]),
            _response([local, _member("array2", "joined"), _member("array3")]),
        ]
        blade.post_fleets_members_batch.return_value = _response(
            [_batch_result("10.0.0.3", "array3", "joining")]
        )
        module = _run_main(
            _base_params(
                members=self._members(), member_username="admin", member_password="pw"
            ),
            blade,
        )
        kwargs = blade.post_fleets_members_batch.call_args[1]
        assert len(kwargs["fleet_member_batch_post"]) == 1
        assert mock_post.call_args[1]["management_address"] == "10.0.0.3"
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["members"][0]["member"] == "array3"
        assert result["members"][0]["status"] == "joined"

    def test_members_with_other_states_refused_before_any_call(self):
        for state in ["absent", "create"]:
            for check_mode in [False, True]:
                blade = Mock()
                blade.get_fleets.return_value = _response([_fleet("fleet1")])
                module = _run_main(
                    _base_params(
                        state=state,
                        members=self._members(),
                        member_username="admin",
                        member_password="pw",
                    ),
                    blade,
                    check_mode=check_mode,
                )
                module.fail_json.assert_called_once()
                msg = module.fail_json.call_args[1]["msg"]
                assert "members is only valid with state=present" in msg
                blade.get_fleets.assert_not_called()
                blade.delete_fleets.assert_not_called()
                blade.post_fleets_members_batch.assert_not_called()
                module.exit_json.assert_not_called()

    def test_batch_join_check_mode_without_credentials_fails(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True)]
        )
        module = _run_main(
            _base_params(members=self._members()), blade, check_mode=True
        )
        module.fail_json.assert_called_once()
        assert "needs a username and password" in module.fail_json.call_args[1]["msg"]
        blade.post_fleets_members_batch.assert_not_called()
        module.exit_json.assert_not_called()

    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_resolves_unnamed_target_after_wait(self, mock_post, mock_creds):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        local = _member("local", is_local=True)
        blade.get_fleets_members.side_effect = [
            _response([local]),
            _response([local, _member("mystery", "joined")]),
        ]
        blade.post_fleets_members_batch.return_value = _response(
            [_batch_result("10.0.0.2", None, "joining")]
        )
        module = _run_main(
            _base_params(
                members=self._members()[:1],
                member_username="admin",
                member_password="pw",
            ),
            blade,
        )
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert result["members"][0]["member"] == "mystery"
        assert result["members"][0]["status"] == "joined"

    def test_batch_join_check_mode_reports_targets(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True)]
        )
        module = _run_main(
            _base_params(
                members=self._members(), member_username="admin", member_password="pw"
            ),
            blade,
            check_mode=True,
        )
        blade.post_fleets_members_batch.assert_not_called()
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert [m["member"] for m in result["members"]] == ["array2", "array3"]
        assert [m["status"] for m in result["members"]] == [None, None]

    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_without_wait_returns_joining(self, mock_post, mock_creds):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True)]
        )
        blade.post_fleets_members_batch.return_value = _response(
            [
                _batch_result("10.0.0.2", "array2", "joining"),
                _batch_result("10.0.0.3", "array3", "joining"),
            ]
        )
        module = _run_main(
            _base_params(
                members=self._members(),
                member_username="admin",
                member_password="pw",
                wait=False,
            ),
            blade,
        )
        assert blade.get_fleets_members.call_count == 1
        result = module.exit_json.call_args[1]
        assert result["changed"] is True
        assert [m["status"] for m in result["members"]] == ["joining", "joining"]

    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_fails_when_a_target_fails(self, mock_post, mock_creds):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True)]
        )
        blade.post_fleets_members_batch.return_value = _response(
            [
                _batch_result("10.0.0.2", "array2", "joining"),
                _batch_result("10.0.0.3", None, "failed", "Authentication failed"),
            ]
        )
        module = _run_main(
            _base_params(
                members=self._members(), member_username="admin", member_password="pw"
            ),
            blade,
        )
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]["msg"]
        assert "1 of 2 targets failed to join fleet fleet1" in msg
        assert "10.0.0.3 (Authentication failed)" in msg
        assert len(module.fail_json.call_args[1]["members"]) == 2
        # no polling after a failure
        assert blade.get_fleets_members.call_count == 1

    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_fails_on_api_error(self, mock_post, mock_creds):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True)]
        )
        blade.post_fleets_members_batch.return_value = _response([], status_code=400)
        module = _run_main(
            _base_params(
                members=self._members(), member_username="admin", member_password="pw"
            ),
            blade,
        )
        module.fail_json.assert_called_once()
        assert (
            "Batch join to fleet fleet1 failed" in module.fail_json.call_args[1]["msg"]
        )

    def test_batch_join_requires_rest_2_27(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        module = _run_main(
            _base_params(
                members=self._members(), member_username="admin", member_password="pw"
            ),
            blade,
            api_version="2.26",
        )
        module.fail_json.assert_called_once()
        assert "REST API 2.27" in module.fail_json.call_args[1]["msg"]
        blade.get_fleets.assert_not_called()
        blade.post_fleets_members_batch.assert_not_called()

    def test_batch_join_fails_without_fleet(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        module = _run_main(
            _base_params(
                members=self._members(), member_username="admin", member_password="pw"
            ),
            blade,
        )
        module.fail_json.assert_called_once()
        assert "not a member of a fleet" in module.fail_json.call_args[1]["msg"]
        blade.post_fleets_members_batch.assert_not_called()

    @patch(MODULE + ".AuthenticationCredentials")
    @patch(MODULE + ".FleetMemberBatchPost")
    def test_batch_join_times_out(self, mock_post, mock_creds):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        local = _member("local", is_local=True)
        blade.get_fleets_members.side_effect = [
            _response([local]),
            _response([local, _member("array2", "joining")]),
        ]
        blade.post_fleets_members_batch.return_value = _response(
            [_batch_result("10.0.0.2", "array2", "joining")]
        )
        module = _run_main(
            _base_params(
                members=self._members()[:1],
                member_username="admin",
                member_password="pw",
                timeout=60,
            ),
            blade,
            time_values=[0.0, 100.0],
        )
        module.fail_json.assert_called_once()
        assert "Timed out after 60s" in module.fail_json.call_args[1]["msg"]


class TestFleetMemberNameMain:
    """main() flows for state=absent with member_name"""

    def test_member_name_with_other_states_refused_before_any_call(self):
        for state in ["present", "create"]:
            blade = Mock()
            blade.get_fleets.return_value = _response([_fleet("fleet1")])
            module = _run_main(_base_params(state=state, member_name=["array2"]), blade)
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "member_name is only valid with state=absent" in msg
            blade.get_fleets.assert_not_called()
            blade.delete_fleets_members.assert_not_called()
            blade.post_fleets_fleet_key.assert_not_called()
            module.exit_json.assert_not_called()

    def test_remove_joined_member_by_name(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        blade.delete_fleets_members.return_value = _response([])
        module = _run_main(_base_params(state="absent", member_name=["array2"]), blade)
        blade.delete_fleets_members.assert_called_once_with(member_names=["array2"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_joining_member_uses_unreachable(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True), _member("array2", "joining")]
        )
        blade.delete_fleets_members.return_value = _response([])
        module = _run_main(_base_params(state="absent", member_name=["array2"]), blade)
        blade.delete_fleets_members.assert_called_once_with(
            member_names=["array2"], unreachable=True
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_missing_member_is_idempotent(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True)]
        )
        module = _run_main(_base_params(state="absent", member_name=["array2"]), blade)
        blade.delete_fleets_members.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_remove_without_fleet_is_idempotent(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        blade.get_fleets_members.return_value = _response([])
        module = _run_main(_base_params(state="absent", member_name=["array2"]), blade)
        blade.delete_fleets_members.assert_not_called()
        blade.delete_fleets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_remove_member_check_mode(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        module = _run_main(
            _base_params(state="absent", member_name=["array2"]),
            blade,
            check_mode=True,
        )
        blade.delete_fleets_members.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_local_array_refused(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        module = _run_main(_base_params(state="absent", member_name=["local"]), blade)
        blade.delete_fleets_members.assert_not_called()
        module.fail_json.assert_called_once()
        assert "local is this array" in module.fail_json.call_args[1]["msg"]

    def test_remove_member_api_error(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        blade.delete_fleets_members.return_value = _response([], status_code=400)
        module = _run_main(_base_params(state="absent", member_name=["array2"]), blade)
        module.fail_json.assert_called_once()
        assert (
            "Failed to remove array2 from the fleet"
            in module.fail_json.call_args[1]["msg"]
        )

    def test_remove_two_members_mixed_states(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [
                _member("local", is_local=True),
                _member("array2", "joined"),
                _member("array3", "joining"),
            ]
        )
        blade.delete_fleets_members.return_value = _response([])
        module = _run_main(
            _base_params(state="absent", member_name=["array2", "array3", "array4"]),
            blade,
        )
        assert blade.delete_fleets_members.call_count == 2
        calls = blade.delete_fleets_members.call_args_list
        assert calls[0][1] == {"member_names": ["array2"]}
        assert calls[1][1] == {"member_names": ["array3"], "unreachable": True}
        module.exit_json.assert_called_once_with(changed=True)


class TestFleetDeleteMain:
    """main() flows for state=absent without member_url or member_name"""

    def test_delete_fleet(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.delete_fleets.return_value = _response([])
        module = _run_main(_base_params(state="absent", name="fleet1"), blade)
        blade.delete_fleets.assert_called_once_with(names=["fleet1"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_fleet_check_mode_does_not_delete(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        module = _run_main(
            _base_params(state="absent", name="fleet1"), blade, check_mode=True
        )
        blade.delete_fleets.assert_not_called()
        blade.delete_fleets_members.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_delete_fleet_api_error(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.delete_fleets.return_value = _response([], status_code=400)
        module = _run_main(_base_params(state="absent", name="fleet1"), blade)
        module.fail_json.assert_called_once()
        assert "Fleet fleet1 deletion failed" in module.fail_json.call_args[1]["msg"]

    def test_delete_without_fleet_is_idempotent(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        for check_mode in [False, True]:
            module = _run_main(
                _base_params(state="absent", name="fleet1"),
                blade,
                check_mode=check_mode,
            )
            blade.delete_fleets.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)


class TestFleetRenameMain:
    """main() flows for state=present with rename"""

    @patch(MODULE + ".FleetPatch")
    def test_rename_fleet_resolves_local_fleet(self, mock_patch):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.patch_fleets.return_value = _response([])
        module = _run_main(_base_params(rename="fleet2"), blade)
        mock_patch.assert_called_once_with(name="fleet2")
        blade.patch_fleets.assert_called_once_with(
            names=["fleet1"], fleet=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".FleetPatch")
    def test_rename_fleet_honours_matching_name(self, mock_patch):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.patch_fleets.return_value = _response([])
        module = _run_main(_base_params(name="fleet1", rename="fleet2"), blade)
        blade.patch_fleets.assert_called_once_with(
            names=["fleet1"], fleet=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    @patch(MODULE + ".FleetPatch")
    def test_rename_fleet_skips_remote_fleets(self, mock_patch):
        blade = Mock()
        blade.get_fleets.return_value = _response(
            [_fleet("remote", is_local=False), _fleet("fleet1")]
        )
        blade.patch_fleets.return_value = _response([])
        module = _run_main(_base_params(rename="fleet2"), blade)
        blade.patch_fleets.assert_called_once_with(
            names=["fleet1"], fleet=mock_patch.return_value
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_rename_fleet_same_name_is_idempotent(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        module = _run_main(_base_params(rename="fleet1"), blade)
        blade.patch_fleets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_rename_fleet_check_mode(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        module = _run_main(_base_params(rename="fleet2"), blade, check_mode=True)
        blade.patch_fleets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_rename_without_fleet_fails_cleanly(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        module = _run_main(_base_params(rename="fleet2"), blade)
        blade.patch_fleets.assert_not_called()
        module.fail_json.assert_called_once()
        assert "not a member of a fleet" in module.fail_json.call_args[1]["msg"]

    def test_rename_fleet_name_mismatch_fails(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        module = _run_main(_base_params(name="other", rename="fleet2"), blade)
        blade.patch_fleets.assert_not_called()
        module.fail_json.assert_called_once()
        assert "member of fleet fleet1" in module.fail_json.call_args[1]["msg"]

    def test_rename_fleet_read_error(self):
        blade = Mock()
        blade.get_fleets.return_value = _response([], status_code=400)
        module = _run_main(_base_params(rename="fleet2"), blade)
        blade.patch_fleets.assert_not_called()
        module.fail_json.assert_called_once()
        assert "Failed to read fleets" in module.fail_json.call_args[1]["msg"]

    @patch(MODULE + ".FleetPatch")
    def test_rename_fleet_api_error(self, mock_patch):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.patch_fleets.return_value = _response([], status_code=400)
        module = _run_main(_base_params(rename="fleet2"), blade)
        module.fail_json.assert_called_once()
        assert "Fleet rename failed" in module.fail_json.call_args[1]["msg"]


def _error_text(response, default="Unknown error"):
    """Stand-in for get_error_message: the first message of an error response"""
    errors = getattr(response, "errors", None)
    return errors[0].message if errors else default


def _error_response(message="Operation not permitted.", status_code=400):
    """A refused request as the SDK returns it: errors and no items attribute"""
    error = Mock(spec=["context", "message", "location_context"])
    error.context = None
    error.message = message
    error.location_context = None
    response = Mock(spec=["status_code", "errors", "headers"])
    response.status_code = status_code
    response.errors = [error]
    response.headers = None
    return response


def _array(name):
    array = Mock()
    array.name = name
    return array


def _fleet_key(value="fleet-key-1"):
    key = Mock()
    key.fleet_key = value
    return key


def _fleet_blade(members=None):
    """Local array that is in fleet1, with a fleet key ready to be issued"""
    blade = Mock()
    blade.get_fleets.return_value = _response([_fleet("fleet1")])
    blade.get_fleets_members.return_value = _response(
        members if members is not None else [_member("local", is_local=True)]
    )
    blade.post_fleets_fleet_key.return_value = _response([_fleet_key()])
    blade.delete_fleets_members.return_value = _response([])
    return blade


def _remote(name="array2", rest_version="2.42"):
    """Client of the array at member_url"""
    remote = Mock()
    remote.get_arrays.return_value = _response([_array(name)])
    remote.get_rest_version.return_value = rest_version
    remote.post_fleets_members.return_value = _response([])
    return remote


def _member_url_params(**overrides):
    params = _base_params(
        name="fleet1",
        member_url="array2.example.com",
        member_api="T-11111111-2222-3333-4444-555555555555",
    )
    params.update(overrides)
    return params


def _run_refused(params, blade, check_mode=False):
    """Run main() with the text of the array's answer passed through"""
    with patch(MODULE + ".get_error_message", _error_text):
        return _run_main(params, blade, check_mode=check_mode)


def _run_member_url(
    params,
    blade,
    remote,
    check_mode=False,
    remote_version="2.30",
    login_error=None,
    version_error=None,
):
    """Run main() for the member_url paths with the remote client patched.

    ``login_error`` is raised by the SDK client constructor instead of
    returning ``remote``; ``version_error`` is raised by the read of the
    REST version of ``remote``.
    """
    module = _module(params, check_mode)

    def _version(system):
        if system is remote and version_error is not None:
            raise version_error
        return remote_version if system is remote else "2.30"

    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", return_value=blade
    ), patch(MODULE + ".get_rest_api_version", side_effect=_version), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".HAS_PYPURECLIENT", True
    ), patch(
        MODULE + ".get_error_message", _error_text
    ), patch(
        MODULE + ".flashblade"
    ) as mock_fb, patch(
        MODULE + ".flasharray"
    ) as mock_fa:
        mock_fb.Client.return_value = remote
        mock_fa.Client.return_value = remote
        if login_error is not None:
            mock_fb.Client.side_effect = login_error
            mock_fa.Client.side_effect = login_error
        try:
            main()
        except SystemExit:
            pass
    return module, mock_fb, mock_fa


def _assert_no_write(blade):
    blade.post_fleets.assert_not_called()
    blade.patch_fleets.assert_not_called()
    blade.delete_fleets.assert_not_called()
    blade.delete_fleets_members.assert_not_called()
    blade.post_fleets_members_batch.assert_not_called()
    blade.post_fleets_fleet_key.assert_not_called()


class TestFleetRefusedRead:
    """A read of the fleets that the array refuses is reported, not raised"""

    def _cases(self):
        batch = [
            {
                "management_address": "10.0.0.2",
                "name": "array2",
                "username": "admin",
                "password": "secret",
                "ca_certificate": None,
                "ca_certificate_group": None,
            }
        ]
        return [
            _base_params(state="absent"),
            _base_params(state="absent", name="fleet1"),
            _base_params(state="create", name="fleet1"),
            _base_params(rename="fleet2"),
            _base_params(state="absent", member_name=["array2"]),
            _base_params(members=batch),
            _member_url_params(),
            _member_url_params(state="absent"),
        ]

    def test_refused_fleet_read_reports_the_array_message(self):
        for params in self._cases():
            for check_mode in [False, True]:
                blade = Mock()
                blade.get_fleets.return_value = _error_response()
                module = _run_refused(params, blade, check_mode=check_mode)
                module.fail_json.assert_called_once_with(
                    msg="Failed to read fleets. Error: Operation not permitted."
                )
                module.exit_json.assert_not_called()
                blade.get_fleets_members.assert_not_called()
                _assert_no_write(blade)

    def test_failed_fleet_read_reports_the_array_message(self):
        blade = Mock()
        blade.get_fleets.return_value = _error_response("Internal error", 500)
        module = _run_refused(_base_params(state="absent"), blade)
        module.fail_json.assert_called_once_with(
            msg="Failed to read fleets. Error: Internal error"
        )
        module.exit_json.assert_not_called()
        _assert_no_write(blade)

    def test_fleet_read_404_still_reports_fusion_not_enabled(self):
        for params in self._cases():
            if params["state"] == "absent":
                continue
            blade = Mock()
            blade.get_fleets.return_value = _error_response("Not found", 404)
            module = _run_refused(params, blade)
            module.fail_json.assert_called_once()
            assert "Fusion is not enabled" in module.fail_json.call_args[1]["msg"]
            module.exit_json.assert_not_called()
            _assert_no_write(blade)

    def test_remote_array_name_returns_name(self):
        module = _module(_member_url_params())
        assert _remote_array_name(module, _remote("array2")) == "array2"
        module.fail_json.assert_not_called()

    def test_remote_array_name_fails_on_refused_read(self):
        module = _module(_member_url_params())
        remote = _remote()
        remote.get_arrays.return_value = _error_response()
        with patch(MODULE + ".get_error_message", _error_text):
            try:
                _remote_array_name(module, remote)
            except SystemExit:
                pass
        module.fail_json.assert_called_once_with(
            msg="Failed to read the array name from array2.example.com. "
            "Error: Operation not permitted."
        )


class TestFleetMemberUrlAdd:
    """main() flows for state=present with member_url and member_api"""

    def test_add_member_check_mode_requests_no_fleet_key(self):
        blade = _fleet_blade()
        remote = _remote("array2")
        module, mock_fb, mock_fa = _run_member_url(
            _member_url_params(), blade, remote, check_mode=True
        )
        _assert_no_write(blade)
        remote.post_fleets_members.assert_not_called()
        mock_fb.Client.assert_called_once()
        mock_fa.Client.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_add_existing_member_requests_no_fleet_key(self):
        for check_mode in [False, True]:
            blade = _fleet_blade(
                [_member("local", is_local=True), _member("array2", "joined")]
            )
            remote = _remote("array2")
            module = _run_member_url(
                _member_url_params(), blade, remote, check_mode=check_mode
            )[0]
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)

    @patch(MODULE + ".FleetMemberPostMembers")
    def test_add_member_requests_key_after_the_reads_and_joins(self, mock_entry):
        blade = _fleet_blade()
        remote = _remote("array2")

        def _issue_key():
            assert remote.get_arrays.called
            assert blade.get_fleets_members.called
            return _response([_fleet_key("fleet-key-1")])

        blade.post_fleets_fleet_key.side_effect = _issue_key
        module = _run_member_url(_member_url_params(), blade, remote)[0]
        blade.post_fleets_fleet_key.assert_called_once_with()
        assert mock_entry.call_args[1]["key"] == "fleet-key-1"
        remote.post_fleets_members.assert_called_once()
        assert remote.post_fleets_members.call_args[1]["fleet_names"] == ["fleet1"]
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_add_flashblade_below_minimum_version_requests_no_fleet_key(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            remote = _remote("array2")
            module = _run_member_url(
                _member_url_params(),
                blade,
                remote,
                check_mode=check_mode,
                remote_version="2.16",
            )[0]
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "Remote FlashBlade must be a minimum of REST API 2.17" in msg
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            module.exit_json.assert_not_called()

    def test_add_flasharray_member_check_mode_requests_no_fleet_key(self):
        blade = _fleet_blade()
        remote = _remote("fa1")
        module, mock_fb, mock_fa = _run_member_url(
            _member_url_params(member_api="11111111-2222-3333-4444-555555555555"),
            blade,
            remote,
            check_mode=True,
        )
        mock_fa.Client.assert_called_once()
        mock_fb.Client.assert_not_called()
        _assert_no_write(blade)
        remote.post_fleets_members.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_add_flasharray_below_minimum_version_requests_no_fleet_key(self):
        blade = _fleet_blade()
        remote = _remote("fa1", rest_version="2.41")
        module = _run_member_url(
            _member_url_params(member_api="11111111-2222-3333-4444-555555555555"),
            blade,
            remote,
        )[0]
        module.fail_json.assert_called_once()
        assert "Purity//FA 6.8.5" in module.fail_json.call_args[1]["msg"]
        _assert_no_write(blade)
        remote.post_fleets_members.assert_not_called()

    def test_add_member_refused_member_list_reports_the_array_message(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            blade.get_fleets_members.return_value = _error_response()
            remote = _remote("array2")
            module = _run_member_url(
                _member_url_params(), blade, remote, check_mode=check_mode
            )[0]
            module.fail_json.assert_called_once_with(
                msg="Failed to list fleet members. Error: Operation not permitted."
            )
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            module.exit_json.assert_not_called()

    def test_add_member_refused_remote_read_reports_the_array_message(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            remote = _remote("array2")
            remote.get_arrays.return_value = _error_response()
            module = _run_member_url(
                _member_url_params(), blade, remote, check_mode=check_mode
            )[0]
            module.fail_json.assert_called_once_with(
                msg="Failed to read the array name from array2.example.com. "
                "Error: Operation not permitted."
            )
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            module.exit_json.assert_not_called()

    def test_add_member_refused_fleet_key(self):
        blade = _fleet_blade()
        blade.post_fleets_fleet_key.return_value = _error_response()
        remote = _remote("array2")
        module = _run_member_url(_member_url_params(), blade, remote)[0]
        module.fail_json.assert_called_once_with(
            msg="Fleet key generation failed. Error: Operation not permitted."
        )
        remote.post_fleets_members.assert_not_called()
        module.exit_json.assert_not_called()

    def test_add_member_refused_join(self):
        blade = _fleet_blade()
        remote = _remote("array2")
        remote.post_fleets_members.return_value = _error_response("Invalid fleet key.")
        module = _run_member_url(_member_url_params(), blade, remote)[0]
        blade.post_fleets_fleet_key.assert_called_once_with()
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[0][0]
        assert (
            msg == "Array array2 failed to join fleet fleet1. Error: Invalid fleet key."
        )
        module.exit_json.assert_not_called()

    def test_add_member_without_fleet_is_unchanged(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            blade.get_fleets.return_value = _response([])
            remote = _remote("array2")
            module, mock_fb, mock_fa = _run_member_url(
                _member_url_params(), blade, remote, check_mode=check_mode
            )
            mock_fb.Client.assert_not_called()
            mock_fa.Client.assert_not_called()
            _assert_no_write(blade)
            module.exit_json.assert_called_once_with(changed=False)


class TestFleetMemberUrlDelete:
    """main() flows for state=absent with member_url and member_api"""

    def _params(self):
        return _member_url_params(state="absent")

    def test_remove_member_refused_member_list_reports_the_array_message(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            blade.get_fleets_members.return_value = _error_response()
            remote = _remote("array2")
            module = _run_member_url(
                self._params(), blade, remote, check_mode=check_mode
            )[0]
            module.fail_json.assert_called_once_with(
                msg="Failed to list fleet members. Error: Operation not permitted."
            )
            _assert_no_write(blade)
            module.exit_json.assert_not_called()

    def test_remove_member_refused_remote_read_reports_the_array_message(self):
        for check_mode in [False, True]:
            blade = _fleet_blade(
                [_member("local", is_local=True), _member("array2", "joined")]
            )
            remote = _remote("array2")
            remote.get_arrays.return_value = _error_response()
            module = _run_member_url(
                self._params(), blade, remote, check_mode=check_mode
            )[0]
            module.fail_json.assert_called_once_with(
                msg="Failed to read the array name from array2.example.com. "
                "Error: Operation not permitted."
            )
            _assert_no_write(blade)
            module.exit_json.assert_not_called()

    def test_remove_joined_member(self):
        blade = _fleet_blade(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        module = _run_member_url(self._params(), blade, _remote("array2"))[0]
        blade.delete_fleets_members.assert_called_once_with(member_names=["array2"])
        blade.post_fleets_fleet_key.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_member_that_is_not_joined_uses_unreachable(self):
        blade = _fleet_blade(
            [_member("local", is_local=True), _member("array2", "joining")]
        )
        module = _run_member_url(self._params(), blade, _remote("array2"))[0]
        blade.delete_fleets_members.assert_called_once_with(
            member_names=["array2"], unreachable=True
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_member_check_mode(self):
        blade = _fleet_blade(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        module = _run_member_url(
            self._params(), blade, _remote("array2"), check_mode=True
        )[0]
        _assert_no_write(blade)
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_array_that_is_not_a_member_is_unchanged(self):
        blade = _fleet_blade()
        module = _run_member_url(self._params(), blade, _remote("array2"))[0]
        _assert_no_write(blade)
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_remove_member_api_error(self):
        blade = _fleet_blade(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        blade.delete_fleets_members.return_value = _error_response()
        module = _run_member_url(self._params(), blade, _remote("array2"))[0]
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[0][0]
        assert msg == (
            "Array array2.example.com failed to be removed from fleet. "
            "Error: Operation not permitted."
        )


FB_TOKEN = "T-11111111-2222-3333-4444-555555555555"
FA_TOKEN = "11111111-2222-3333-4444-555555555555"
LOGIN_ERROR = "Failed to retrieve session token with error: Unauthorized (401)"


class PureError(Exception):
    """The exception of the SDK: its text starts with the name of the class"""

    def __init__(self, reason=None):
        self.reason = reason
        super(PureError, self).__init__()

    def __str__(self):
        return "PureError: {0}".format(self.reason)


def _argument_spec():
    """The argument specification main() hands to AnsibleModule"""
    module = _module(_base_params(state="absent"))
    blade = Mock()
    blade.get_fleets.return_value = _response([])
    with patch(MODULE + ".purefb_argument_spec", return_value={}), patch(
        MODULE + ".AnsibleModule", return_value=module
    ) as mock_module, patch(MODULE + ".get_system", return_value=blade), patch(
        MODULE + ".get_rest_api_version", return_value="2.30"
    ), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".HAS_PYPURECLIENT", True
    ):
        try:
            main()
        except SystemExit:
            pass
    return mock_module.call_args[0][0]


def _member_url_cases():
    """(state, blade, remote, extra) for every way a member_url run can end"""
    joined = [_member("local", is_local=True), _member("array2", "joined")]
    no_fleet = _fleet_blade()
    no_fleet.get_fleets.return_value = _response([])
    no_list = _fleet_blade()
    no_list.get_fleets_members.return_value = _error_response()
    no_name = _remote("array2")
    no_name.get_arrays.return_value = _error_response()
    no_key = _fleet_blade()
    no_key.post_fleets_fleet_key.return_value = _error_response()
    no_join = _remote("array2")
    no_join.post_fleets_members.return_value = _error_response("Invalid fleet key.")
    no_removal = _fleet_blade(joined)
    no_removal.delete_fleets_members.return_value = _error_response()
    return [
        ("present", _fleet_blade(), _remote("array2"), {}),
        ("present", _fleet_blade(joined), _remote("array2"), {}),
        ("present", no_fleet, _remote("array2"), {}),
        (
            "present",
            _fleet_blade(),
            _remote("array2", rest_version="2.41"),
            {"remote_version": "2.16"},
        ),
        ("present", no_list, _remote("array2"), {}),
        ("present", _fleet_blade(), no_name, {}),
        ("present", no_key, _remote("array2"), {}),
        ("present", _fleet_blade(), no_join, {}),
        ("absent", _fleet_blade(joined), _remote("array2"), {}),
        ("absent", _fleet_blade(), _remote("array2"), {}),
        ("absent", no_fleet, _remote("array2"), {}),
        ("absent", no_removal, _remote("array2"), {}),
    ]


class TestFleetMemberApiHidden:
    """The API token of the array at member_url stays out of what the module reports"""

    def test_member_api_is_declared_no_log(self):
        spec = _argument_spec()
        assert spec["member_api"] == {"type": "str", "no_log": True}
        hidden = sorted(name for name, option in spec.items() if option.get("no_log"))
        assert hidden == ["member_api", "member_password"]

    def test_other_member_options_keep_their_declaration(self):
        spec = _argument_spec()
        assert spec["member_url"] == {"type": "str"}
        assert spec["member_username"] == {"type": "str"}
        assert spec["member_password"] == {"type": "str", "no_log": True}
        assert spec["members"]["options"]["password"] == {"type": "str", "no_log": True}

    def test_no_report_of_a_member_url_run_carries_the_token(self):
        for token in [FB_TOKEN, FA_TOKEN]:
            for check_mode in [False, True]:
                for state, blade, remote, extra in _member_url_cases():
                    module = _run_member_url(
                        _member_url_params(state=state, member_api=token),
                        blade,
                        remote,
                        check_mode=check_mode,
                        **extra
                    )[0]
                    assert module.exit_json.called or module.fail_json.called
                    assert token not in repr(module.mock_calls)

    def test_failed_login_to_the_member_is_reported_not_raised(self):
        joined = [_member("local", is_local=True), _member("array2", "joined")]
        for token in [FB_TOKEN, FA_TOKEN]:
            for state in ["present", "absent"]:
                for check_mode in [False, True]:
                    blade = _fleet_blade(joined if state == "absent" else None)
                    remote = _remote("array2")
                    module, mock_fb, mock_fa = _run_member_url(
                        _member_url_params(state=state, member_api=token),
                        blade,
                        remote,
                        check_mode=check_mode,
                        login_error=PureError(LOGIN_ERROR),
                    )
                    module.fail_json.assert_called_once_with(
                        msg="Failed to connect to remote array array2.example.com. "
                        "Error: PureError: " + LOGIN_ERROR
                    )
                    module.exit_json.assert_not_called()
                    assert mock_fb.Client.call_count + mock_fa.Client.call_count == 1
                    assert token not in repr(module.mock_calls)
                    remote.get_arrays.assert_not_called()
                    remote.post_fleets_members.assert_not_called()
                    blade.get_fleets_members.assert_not_called()
                    _assert_no_write(blade)

    def test_login_to_the_member_uses_member_url_and_member_api(self):
        for token, flashblade_member in [(FB_TOKEN, True), (FA_TOKEN, False)]:
            blade = _fleet_blade()
            module, mock_fb, mock_fa = _run_member_url(
                _member_url_params(member_api=token),
                blade,
                _remote("array2"),
                check_mode=True,
            )
            used, unused = (
                (mock_fb, mock_fa) if flashblade_member else (mock_fa, mock_fb)
            )
            used.Client.assert_called_once()
            assert sorted(used.Client.call_args[1]) == [
                "api_token",
                "target",
                "user_agent",
            ]
            assert used.Client.call_args[1]["target"] == "array2.example.com"
            assert used.Client.call_args[1]["api_token"] == token
            unused.Client.assert_not_called()
            module.exit_json.assert_called_once_with(changed=True)

    def test_member_api_is_masked_without_the_whitespace_around_it(self):
        for token in [FB_TOKEN, FA_TOKEN]:
            for given in [token, token + "\n", token + "\r\n", "  " + token + "\t"]:
                for state in ["present", "absent"]:
                    module = _run_member_url(
                        _member_url_params(state=state, member_api=given),
                        _fleet_blade(),
                        _remote("array2"),
                        check_mode=True,
                    )[0]
                    assert module.no_log_values == {given, token}

    def test_every_part_of_a_member_api_with_whitespace_inside_is_masked(self):
        given = FB_TOKEN + "\n" + FA_TOKEN + "\n"
        module = _run_member_url(
            _member_url_params(member_api=given),
            _fleet_blade(),
            _remote("array2"),
            check_mode=True,
        )[0]
        assert module.no_log_values == {given, FB_TOKEN, FA_TOKEN}

    def test_no_value_is_masked_for_an_absent_or_empty_member_api(self):
        for member_api in [None, ""]:
            blade = Mock()
            blade.get_fleets.return_value = _response([])
            module = _run_main(
                _base_params(
                    state="absent",
                    member_url=None if member_api is None else "array2.example.com",
                    member_api=member_api,
                ),
                blade,
            )
            assert module.no_log_values == set()
            module.exit_json.assert_called_once_with(changed=False)

    def test_login_error_that_prints_the_token_is_covered_by_the_masking(self):
        # the text http.client raises for a header value that ends in a newline
        for token in [FB_TOKEN, FA_TOKEN]:
            error = "Invalid header value b'{0}\\n'".format(token)
            module = _run_member_url(
                _member_url_params(member_api=token + "\n"),
                _fleet_blade(),
                _remote("array2"),
                login_error=ValueError(error),
            )[0]
            module.fail_json.assert_called_once_with(
                msg="Failed to connect to remote array array2.example.com. "
                "Error: " + error
            )
            # AnsibleModule replaces each of these values in that message
            assert token in module.no_log_values


CONNECTION_ERROR = (
    "HTTPSConnectionPool(host='array2.example.com', port=443): Max retries "
    "exceeded with url: /api/2.30/arrays (Caused by ProtocolError('Connection "
    "aborted.', RemoteDisconnected('Remote end closed connection without "
    "response')))"
)
CONNECTION_FAILURE = (
    "Failed to connect to remote array array2.example.com. Error: " + CONNECTION_ERROR
)


class TestFleetKeyHidden:
    """The fleet key stays out of what the module reports"""

    def _blade(self, key):
        blade = _fleet_blade()
        blade.post_fleets_fleet_key.return_value = _response([_fleet_key(key)])
        return blade

    def test_fleet_key_is_masked_once_it_is_obtained(self):
        for token in [FB_TOKEN, FA_TOKEN]:
            for key in ["fleet-key-1", "fleet-key-1\n", " fleet-key-1\t"]:
                remote = _remote("array2")
                module = _run_member_url(
                    _member_url_params(member_api=token), self._blade(key), remote
                )[0]
                assert module.no_log_values == {token, key, "fleet-key-1"}
                remote.post_fleets_members.assert_called_once()
                module.exit_json.assert_called_once_with(changed=True)

    def test_no_fleet_key_is_masked_when_none_is_requested(self):
        joined = [_member("local", is_local=True), _member("array2", "joined")]
        for blade, check_mode in [
            (_fleet_blade(), True),
            (_fleet_blade(joined), False),
        ]:
            module = _run_member_url(
                _member_url_params(member_api=FB_TOKEN),
                blade,
                _remote("array2"),
                check_mode=check_mode,
            )[0]
            assert module.no_log_values == {FB_TOKEN}
            blade.post_fleets_fleet_key.assert_not_called()

    def test_refused_join_that_repeats_the_fleet_key_is_covered_by_the_masking(self):
        for key in ["fleet-key-1", "fleet-key-1\n"]:
            remote = _remote("array2")
            remote.post_fleets_members.return_value = _error_response(
                "Fleet key fleet-key-1 is not valid."
            )
            module = _run_member_url(_member_url_params(), self._blade(key), remote)[0]
            module.fail_json.assert_called_once_with(
                "Array array2 failed to join fleet fleet1. "
                "Error: Fleet key fleet-key-1 is not valid."
            )
            # AnsibleModule replaces each of these values in that message
            assert "fleet-key-1" in module.no_log_values
            module.exit_json.assert_not_called()

    def test_join_that_raises_is_reported_not_raised(self):
        for token in [FB_TOKEN, FA_TOKEN]:
            remote = _remote("array2")
            remote.post_fleets_members.side_effect = Exception(CONNECTION_ERROR)
            module = _run_member_url(
                _member_url_params(member_api=token), self._blade("fleet-key-1"), remote
            )[0]
            module.fail_json.assert_called_once_with(msg=CONNECTION_FAILURE)
            assert "fleet-key-1" in module.no_log_values
            module.exit_json.assert_not_called()

    def test_join_body_that_raises_with_the_fleet_key_is_reported_not_raised(self):
        error = "1 validation error for FleetMemberPostMembers: key 'fleet-key-1'"
        remote = _remote("array2")
        with patch(MODULE + ".FleetMemberPostMembers", side_effect=ValueError(error)):
            module = _run_member_url(
                _member_url_params(), self._blade("fleet-key-1\n"), remote
            )[0]
        module.fail_json.assert_called_once_with(
            msg="Failed to connect to remote array array2.example.com. Error: " + error
        )
        assert "fleet-key-1" in module.no_log_values
        remote.post_fleets_members.assert_not_called()
        module.exit_json.assert_not_called()


class TestFleetMemberUrlConnection:
    """A request to the array at member_url that raises is reported, not raised"""

    def test_read_of_the_remote_name_that_raises_is_reported(self):
        joined = [_member("local", is_local=True), _member("array2", "joined")]
        for token in [FB_TOKEN, FA_TOKEN]:
            for state in ["present", "absent"]:
                for check_mode in [False, True]:
                    blade = _fleet_blade(joined if state == "absent" else None)
                    remote = _remote("array2")
                    remote.get_arrays.side_effect = Exception(CONNECTION_ERROR)
                    module = _run_member_url(
                        _member_url_params(state=state, member_api=token),
                        blade,
                        remote,
                        check_mode=check_mode,
                    )[0]
                    module.fail_json.assert_called_once_with(msg=CONNECTION_FAILURE)
                    module.exit_json.assert_not_called()
                    assert module.no_log_values == {token}
                    remote.post_fleets_members.assert_not_called()
                    blade.get_fleets_members.assert_not_called()
                    _assert_no_write(blade)

    def test_read_of_the_remote_rest_version_that_raises_is_reported(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            remote = _remote("array2")
            module = _run_member_url(
                _member_url_params(member_api=FB_TOKEN),
                blade,
                remote,
                check_mode=check_mode,
                version_error=Exception(CONNECTION_ERROR),
            )[0]
            module.fail_json.assert_called_once_with(msg=CONNECTION_FAILURE)
            module.exit_json.assert_not_called()
            remote.get_arrays.assert_not_called()
            _assert_no_write(blade)

    def test_remote_array_name_fails_on_a_read_that_raises(self):
        module = _module(_member_url_params())
        remote = _remote()
        remote.get_arrays.side_effect = Exception(CONNECTION_ERROR)
        try:
            _remote_array_name(module, remote)
        except SystemExit:
            pass
        module.fail_json.assert_called_once_with(msg=CONNECTION_FAILURE)


class TestFleetMemberUrlFleetName:
    """The array at member_url is told the name of the fleet to join"""

    def test_add_member_without_name_joins_the_fleet_of_this_array(self):
        for token in [FB_TOKEN, FA_TOKEN]:
            blade = _fleet_blade()
            remote = _remote("array2")
            module = _run_member_url(
                _member_url_params(name=None, member_api=token), blade, remote
            )[0]
            blade.post_fleets_fleet_key.assert_called_once_with()
            remote.post_fleets_members.assert_called_once()
            assert remote.post_fleets_members.call_args[1]["fleet_names"] == ["fleet1"]
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=True)

    def test_add_member_without_name_skips_the_fleets_of_other_arrays(self):
        blade = _fleet_blade()
        blade.get_fleets.return_value = _response(
            [_fleet("fleet9", is_local=False), _fleet("fleet1")]
        )
        remote = _remote("array2")
        module = _run_member_url(_member_url_params(name=None), blade, remote)[0]
        assert remote.post_fleets_members.call_args[1]["fleet_names"] == ["fleet1"]
        module.exit_json.assert_called_once_with(changed=True)

    def test_add_member_without_name_check_mode_sends_nothing(self):
        blade = _fleet_blade()
        remote = _remote("array2")
        module = _run_member_url(
            _member_url_params(name=None), blade, remote, check_mode=True
        )[0]
        _assert_no_write(blade)
        remote.post_fleets_members.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_add_existing_member_without_name_is_unchanged(self):
        for check_mode in [False, True]:
            blade = _fleet_blade(
                [_member("local", is_local=True), _member("array2", "joined")]
            )
            remote = _remote("array2")
            module = _run_member_url(
                _member_url_params(name=None), blade, remote, check_mode=check_mode
            )[0]
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)

    def test_refused_join_without_name_names_the_fleet(self):
        blade = _fleet_blade()
        remote = _remote("array2")
        remote.post_fleets_members.return_value = _error_response("Invalid fleet key.")
        module = _run_member_url(_member_url_params(name=None), blade, remote)[0]
        module.fail_json.assert_called_once_with(
            "Array array2 failed to join fleet fleet1. Error: Invalid fleet key."
        )
        module.exit_json.assert_not_called()

    def test_add_member_without_name_refused_fleet_read_requests_no_fleet_key(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            blade.get_fleets.side_effect = [
                _response([_fleet("fleet1")]),
                _error_response(),
            ]
            remote = _remote("array2")
            module, mock_fb, mock_fa = _run_member_url(
                _member_url_params(name=None), blade, remote, check_mode=check_mode
            )
            module.fail_json.assert_called_once_with(
                msg="Failed to read fleets. Error: Operation not permitted."
            )
            # the fleet is resolved before the array at member_url is contacted
            mock_fb.Client.assert_not_called()
            mock_fa.Client.assert_not_called()
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            module.exit_json.assert_not_called()

    def test_add_member_without_name_and_without_own_fleet_fails(self):
        for check_mode in [False, True]:
            blade = _fleet_blade()
            blade.get_fleets.return_value = _response(
                [_fleet("fleet9", is_local=False)]
            )
            remote = _remote("array2")
            module, mock_fb, mock_fa = _run_member_url(
                _member_url_params(name=None), blade, remote, check_mode=check_mode
            )
            module.fail_json.assert_called_once()
            msg = module.fail_json.call_args[1]["msg"]
            assert "This array is not a member of a fleet" in msg
            mock_fb.Client.assert_not_called()
            mock_fa.Client.assert_not_called()
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            module.exit_json.assert_not_called()

    def test_add_member_with_name_sends_the_name_as_given(self):
        for name in ["fleet1", "FLEET1", " fleet1 "]:
            blade = _fleet_blade()
            remote = _remote("array2")
            module = _run_member_url(_member_url_params(name=name), blade, remote)[0]
            # the fleets are read once, by main(); a given name is compared
            # with that answer and not looked up again
            blade.get_fleets.assert_called_once_with()
            blade.post_fleets_fleet_key.assert_called_once_with()
            assert remote.post_fleets_members.call_args[1]["fleet_names"] == [name]
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fleet1,", ",fleet1", " FLEET1 , ", "fleet1,,"])
    def test_add_member_with_one_name_beside_a_comma_joins_that_fleet(
        self, name, check_mode
    ):
        """The array drops an empty entry of a list of names, so the name
        holds the fleet of this array and no other: sent as it is given."""
        blade = _fleet_blade()
        remote = _remote("array2")
        module = _run_member_url(
            _member_url_params(name=name), blade, remote, check_mode=check_mode
        )[0]
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)
        blade.get_fleets.assert_called_once_with()
        if check_mode:
            _assert_no_write(blade)
            remote.post_fleets_members.assert_not_called()
            return
        blade.post_fleets_fleet_key.assert_called_once_with()
        assert remote.post_fleets_members.call_args[1]["fleet_names"] == [name]

    def test_add_member_with_an_empty_name_joins_the_fleet_of_this_array(self):
        blade = _fleet_blade()
        remote = _remote("array2")
        module = _run_member_url(_member_url_params(name=""), blade, remote)[0]
        assert blade.get_fleets.call_count == 2
        assert remote.post_fleets_members.call_args[1]["fleet_names"] == ["fleet1"]
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("token", ["fb", "fa"])
    @pytest.mark.parametrize(
        "name",
        [
            "other",
            "fleet",
            "fleet11",
            "other,",
            "fleet1,fleet2",
            "other,fleet1",
            "fleet1,fleet1",
            "fleet*",
            "fleet1*,",
            "*",
            " ",
            ",",
        ],
    )
    def test_add_member_to_a_fleet_this_array_is_not_in_fails(
        self, name, token, check_mode
    ):
        blade = _fleet_blade()
        remote = _remote("array2")
        module, mock_fb, mock_fa = _run_member_url(
            _member_url_params(
                name=name, member_api=FB_TOKEN if token == "fb" else FA_TOKEN
            ),
            blade,
            remote,
            check_mode=check_mode,
        )
        module.fail_json.assert_called_once_with(
            msg="Fleet {0} not found. This array is a member of fleet "
            "fleet1.".format(name)
        )
        # decided from the fleets main() read, before the array at member_url
        # is contacted and before a fleet key is created
        assert blade.mock_calls == [call.get_fleets()]
        mock_fb.Client.assert_not_called()
        mock_fa.Client.assert_not_called()
        assert remote.mock_calls == []
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_add_member_that_joined_already_to_another_fleet_fails(self, check_mode):
        blade = _fleet_blade(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        remote = _remote("array2")
        module, mock_fb, mock_fa = _run_member_url(
            _member_url_params(name="other"), blade, remote, check_mode=check_mode
        )
        module.fail_json.assert_called_once_with(
            msg="Fleet other not found. This array is a member of fleet fleet1."
        )
        mock_fb.Client.assert_not_called()
        assert blade.mock_calls == [call.get_fleets()]

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_add_member_with_the_name_of_a_fleet_of_another_array_fails(
        self, check_mode
    ):
        for fleets, message in [
            (
                [_fleet("fleet9", is_local=False), _fleet("fleet1")],
                "Fleet fleet9 not found. This array is a member of fleet fleet1.",
            ),
            (
                [_fleet("fleet9", is_local=False)],
                "This array is not a member of a fleet. "
                "Create one with state=create first.",
            ),
        ]:
            blade = _fleet_blade()
            blade.get_fleets.return_value = _response(fleets)
            remote = _remote("array2")
            module, mock_fb, mock_fa = _run_member_url(
                _member_url_params(name="fleet9"), blade, remote, check_mode=check_mode
            )
            module.fail_json.assert_called_once_with(msg=message)
            assert blade.mock_calls == [call.get_fleets()]
            mock_fb.Client.assert_not_called()
            mock_fa.Client.assert_not_called()
            module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fleet1", "FLEET1", " fleet1 "])
    def test_add_existing_member_with_name_is_unchanged(self, name, check_mode):
        blade = _fleet_blade(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        remote = _remote("array2")
        module = _run_member_url(
            _member_url_params(name=name), blade, remote, check_mode=check_mode
        )[0]
        blade.get_fleets.assert_called_once_with()
        _assert_no_write(blade)
        remote.post_fleets_members.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    @pytest.mark.parametrize("name", ["fleet1", "FLEET1"])
    def test_add_member_with_name_check_mode_sends_nothing(self, name):
        blade = _fleet_blade()
        remote = _remote("array2")
        module = _run_member_url(
            _member_url_params(name=name), blade, remote, check_mode=True
        )[0]
        _assert_no_write(blade)
        remote.post_fleets_members.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_member_without_name_sends_no_fleet_name(self):
        blade = _fleet_blade(
            [_member("local", is_local=True), _member("array2", "joined")]
        )
        module = _run_member_url(
            _member_url_params(name=None, state="absent"), blade, _remote("array2")
        )[0]
        blade.get_fleets.assert_called_once_with()
        blade.delete_fleets_members.assert_called_once_with(member_names=["array2"])
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)


class TestFleetMemberLetterCase:
    """member_name finds a member whatever the letter case of the name given"""

    def _blade(self, status="joined"):
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        blade.get_fleets_members.return_value = _response(
            [_member("Local1", is_local=True), _member("Array2", status)]
        )
        blade.delete_fleets_members.return_value = _response([])
        return blade

    def test_remove_by_name_in_another_letter_case(self):
        for given in ["array2", "ARRAY2", "Array2"]:
            blade = self._blade()
            module = _run_main(_base_params(state="absent", member_name=[given]), blade)
            # the request carries the name as the fleet lists it
            blade.delete_fleets_members.assert_called_once_with(member_names=["Array2"])
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=True)

    def test_remove_by_name_in_another_letter_case_check_mode(self):
        blade = self._blade()
        module = _run_main(
            _base_params(state="absent", member_name=["ARRAY2"]),
            blade,
            check_mode=True,
        )
        blade.delete_fleets_members.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_by_name_in_another_letter_case_not_joined(self):
        blade = self._blade("joining")
        module = _run_main(_base_params(state="absent", member_name=["array2"]), blade)
        blade.delete_fleets_members.assert_called_once_with(
            member_names=["Array2"], unreachable=True
        )
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_this_array_in_another_letter_case_is_refused(self):
        for check_mode in [False, True]:
            blade = self._blade()
            module = _run_main(
                _base_params(state="absent", member_name=["LOCAL1"]),
                blade,
                check_mode=check_mode,
            )
            blade.delete_fleets_members.assert_not_called()
            module.fail_json.assert_called_once()
            assert "LOCAL1 is this array" in module.fail_json.call_args[1]["msg"]
            module.exit_json.assert_not_called()

    def test_member_named_twice_is_removed_once(self):
        for given in [["ARRAY2", "array2"], ["Array2", "Array2"]]:
            blade = self._blade()
            module = _run_main(_base_params(state="absent", member_name=given), blade)
            blade.delete_fleets_members.assert_called_once_with(member_names=["Array2"])
            module.exit_json.assert_called_once_with(changed=True)

    def test_exact_spelling_wins_between_members_that_differ_in_letter_case(self):
        for given in ["array2", "ARRAY2"]:
            blade = self._blade()
            blade.get_fleets_members.return_value = _response(
                [
                    _member("Local1", is_local=True),
                    _member("array2", "joined"),
                    _member("ARRAY2", "joined"),
                ]
            )
            module = _run_main(_base_params(state="absent", member_name=[given]), blade)
            blade.delete_fleets_members.assert_called_once_with(member_names=[given])
            module.exit_json.assert_called_once_with(changed=True)

    def test_refused_removal_names_the_member_as_listed(self):
        blade = self._blade()
        blade.delete_fleets_members.return_value = _error_response()
        module = _run_refused(
            _base_params(state="absent", member_name=["ARRAY2"]), blade
        )
        module.fail_json.assert_called_once_with(
            msg="Failed to remove Array2 from the fleet. "
            "Error: Operation not permitted."
        )
        module.exit_json.assert_not_called()

    def test_name_that_is_no_member_in_any_letter_case_is_unchanged(self):
        for check_mode in [False, True]:
            blade = self._blade()
            module = _run_main(
                _base_params(state="absent", member_name=["array3", "Array"]),
                blade,
                check_mode=check_mode,
            )
            blade.delete_fleets_members.assert_not_called()
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)

    def test_name_that_matches_several_members_in_another_letter_case_fails(self):
        for check_mode in [False, True]:
            blade = self._blade()
            blade.get_fleets_members.return_value = _response(
                [
                    _member("Local1", is_local=True),
                    _member("array2", "joined"),
                    _member("ARRAY2", "joined"),
                ]
            )
            module = _run_main(
                _base_params(state="absent", member_name=["Array2"]),
                blade,
                check_mode=check_mode,
            )
            # no member is picked on a guess
            blade.delete_fleets_members.assert_not_called()
            module.fail_json.assert_called_once_with(
                msg="Array2 matches more than one fleet member (ARRAY2, array2). "
                "Give the name as the fleet lists it."
            )
            module.exit_json.assert_not_called()

    def test_this_array_named_after_another_member_removes_nothing(self):
        for names in [["Array2", "Local1"], ["ARRAY2", "local1"]]:
            for check_mode in [False, True]:
                blade = self._blade()
                module = _run_main(
                    _base_params(state="absent", member_name=names),
                    blade,
                    check_mode=check_mode,
                )
                # the refusal is decided before the first member is removed
                blade.delete_fleets_members.assert_not_called()
                module.fail_json.assert_called_once()
                msg = module.fail_json.call_args[1]["msg"]
                assert "{0} is this array".format(names[1]) in msg
                module.exit_json.assert_not_called()

    def test_ambiguous_name_after_another_member_removes_nothing(self):
        blade = self._blade()
        blade.get_fleets_members.return_value = _response(
            [
                _member("Local1", is_local=True),
                _member("Array2", "joined"),
                _member("array3", "joined"),
                _member("ARRAY3", "joined"),
            ]
        )
        module = _run_main(
            _base_params(state="absent", member_name=["array2", "Array3"]), blade
        )
        blade.delete_fleets_members.assert_not_called()
        module.fail_json.assert_called_once()
        assert "matches more than one fleet member" in (
            module.fail_json.call_args[1]["msg"]
        )
        module.exit_json.assert_not_called()

    def test_members_are_removed_in_the_order_they_are_named(self):
        blade = self._blade()
        blade.get_fleets_members.return_value = _response(
            [
                _member("Local1", is_local=True),
                _member("Array2", "joined"),
                _member("Array3", "joining"),
            ]
        )
        module = _run_main(
            _base_params(state="absent", member_name=["ARRAY3", "array2", "array3"]),
            blade,
        )
        calls = blade.delete_fleets_members.call_args_list
        assert [call[1] for call in calls] == [
            {"member_names": ["Array3"], "unreachable": True},
            {"member_names": ["Array2"]},
        ]
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_remove_by_member_url_compares_the_exact_name_of_the_array(self):
        # the name is read from the array at member_url, not typed, so only
        # the member listed under exactly that name is that array
        for check_mode in [False, True]:
            for reported in ["ARRAY2", "array2"]:
                blade = self._blade()
                module = _run_member_url(
                    _member_url_params(state="absent"),
                    blade,
                    _remote(reported),
                    check_mode=check_mode,
                )[0]
                blade.delete_fleets_members.assert_not_called()
                module.fail_json.assert_not_called()
                module.exit_json.assert_called_once_with(changed=False)

    def test_remove_by_member_url_never_removes_a_member_of_a_similar_name(self):
        for check_mode in [False, True]:
            # an array that is no member, named like this array or like
            # two other members in another letter case
            for reported in ["LOCAL1", "Array2"]:
                blade = self._blade()
                blade.get_fleets_members.return_value = _response(
                    [
                        _member("Local1", is_local=True),
                        _member("array2", "joined"),
                        _member("ARRAY2", "joined"),
                    ]
                )
                module = _run_member_url(
                    _member_url_params(state="absent"),
                    blade,
                    _remote(reported),
                    check_mode=check_mode,
                )[0]
                blade.delete_fleets_members.assert_not_called()
                module.fail_json.assert_not_called()
                module.exit_json.assert_called_once_with(changed=False)

    def test_remove_by_member_url_exact_name(self):
        for status, extra in [("joined", {}), ("joining", {"unreachable": True})]:
            blade = self._blade(status)
            module = _run_member_url(
                _member_url_params(state="absent"), blade, _remote("Array2")
            )[0]
            blade.delete_fleets_members.assert_called_once_with(
                member_names=["Array2"], **extra
            )
            module.fail_json.assert_not_called()
            module.exit_json.assert_called_once_with(changed=True)


class TestFleetKeyAnswer:
    """An answer to the fleet key request that holds no key is a failure"""

    def test_answer_without_an_item_is_reported_not_raised(self):
        for token in [FB_TOKEN, FA_TOKEN]:
            blade = _fleet_blade()
            blade.post_fleets_fleet_key.return_value = _response([])
            remote = _remote("array2")
            module = _run_member_url(
                _member_url_params(member_api=token), blade, remote
            )[0]
            blade.post_fleets_fleet_key.assert_called_once_with()
            module.fail_json.assert_called_once_with(
                msg="Fleet key generation failed. The array returned no fleet key."
            )
            remote.post_fleets_members.assert_not_called()
            module.exit_json.assert_not_called()
            assert module.no_log_values == {token}

    def test_item_without_a_key_is_reported_and_nothing_joins(self):
        for key in [None, ""]:
            blade = _fleet_blade()
            blade.post_fleets_fleet_key.return_value = _response([_fleet_key(key)])
            remote = _remote("array2")
            module = _run_member_url(_member_url_params(), blade, remote)[0]
            module.fail_json.assert_called_once_with(
                msg="Fleet key generation failed. The array returned no fleet key."
            )
            remote.post_fleets_members.assert_not_called()
            module.exit_json.assert_not_called()

    @patch(MODULE + ".FleetMemberPostMembers")
    def test_first_key_of_the_answer_is_used(self, mock_entry):
        blade = _fleet_blade()
        blade.post_fleets_fleet_key.return_value = _response(
            [_fleet_key("fleet-key-1"), _fleet_key("fleet-key-2")]
        )
        remote = _remote("array2")
        module = _run_member_url(_member_url_params(), blade, remote)[0]
        assert mock_entry.call_args[1]["key"] == "fleet-key-1"
        remote.post_fleets_members.assert_called_once()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_no_fleet_key_is_requested_in_check_mode(self):
        blade = _fleet_blade()
        blade.post_fleets_fleet_key.return_value = _response([])
        module = _run_member_url(
            _member_url_params(), blade, _remote("array2"), check_mode=True
        )[0]
        blade.post_fleets_fleet_key.assert_not_called()
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)


LIST_OR_PATTERN = "the array reads a comma as a separator of names and * as a pattern"
NO_NAMES = [
    ("fleet1,fleet2", LIST_OR_PATTERN),
    ("fleet1,", LIST_OR_PATTERN),
    (",fleet1", LIST_OR_PATTERN),
    ("fleet*", LIST_OR_PATTERN),
    ("*", LIST_OR_PATTERN),
    ("", "it is empty"),
    ("  ", "it is empty"),
    ("fleet1\nfleet2", "it holds a control character"),
]


def _run_absent(params, blade, check_mode=False, api_version="2.30"):
    """Run main() with the name helpers of the collection.

    Returns the module, the stand-in for the login to this array and the
    stand-ins for the SDK clients the module logs in to member_url with.
    """
    module = _module(params, check_mode)
    with patch(MODULE + ".AnsibleModule", return_value=module), patch(
        MODULE + ".get_system", return_value=blade
    ) as get_system, patch(
        MODULE + ".get_rest_api_version", return_value=api_version
    ), patch(
        MODULE + ".LooseVersion", RealLooseVersion
    ), patch(
        MODULE + ".HAS_PYPURECLIENT", True
    ), patch(
        MODULE + ".get_error_message", _error_text
    ), patch(
        MODULE + ".flashblade"
    ) as mock_fb, patch(
        MODULE + ".flasharray"
    ) as mock_fa:
        try:
            main()
        except SystemExit:
            pass
    return module, get_system, (mock_fb.Client, mock_fa.Client)


def _absent_cases():
    """Every form of a task that removes: the fleet, members by name, a
    member by its address."""
    return [
        _base_params(state="absent", name="fleet1"),
        _base_params(state="absent"),
        _base_params(state="absent", name="fleet1", member_name=["array2"]),
        _member_url_params(state="absent"),
    ]


class TestFleetAbsent:
    """state=absent reports no change for what is not there and removes only
    what the task names"""

    def _blade(self):
        return _fleet_blade(
            [
                _member("local", is_local=True),
                _member("array2"),
                _member("array3", "joining"),
            ]
        )

    def test_module_runs_with_the_name_helpers_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        for helper in (
            "absent_unless_one_object_name",
            "drop_unless_one_object_name",
            "same_object_name",
        ):
            assert getattr(sys.modules[MODULE], helper) is getattr(real_common, helper)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name, reason", NO_NAMES)
    def test_name_of_no_fleet_ends_the_deletion_unchanged(
        self, name, reason, check_mode
    ):
        blade = self._blade()
        module, get_system, _clients = _run_absent(
            _base_params(state="absent", name=name), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            "name {0!r} is not the name of one object: {1}. "
            "Nothing was removed.".format(name, reason)
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("state", ["present", "create"])
    def test_only_a_removing_task_is_settled_by_its_name(self, state):
        blade = self._blade()
        module, get_system, _clients = _run_absent(
            _base_params(state=state, name="fleet1,fleet*", rename="fleet2"),
            blade,
            check_mode=True,
        )
        module.warn.assert_not_called()
        get_system.assert_called_once()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "members",
        [
            {"member_name": ["array2"]},
            {"member_name": ["array2", "array3"]},
            {
                "member_url": "array2.example.com",
                "member_api": "T-11111111-2222-3333-4444-555555555555",
            },
        ],
    )
    @pytest.mark.parametrize("name, reason", NO_NAMES)
    def test_name_of_no_fleet_ends_a_member_removal_unchanged(
        self, name, reason, members, check_mode
    ):
        """The fleet is named exactly when its members are removed, too."""
        blade = self._blade()
        module, get_system, clients = _run_absent(
            _base_params(state="absent", name=name, **members),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            "name {0!r} is not the name of one object: {1}. "
            "Nothing was removed.".format(name, reason)
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []
        for client in clients:
            client.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "members",
        [
            {"member_name": ["array2"]},
            {"member_name": ["array2", "array3"]},
            {"member_name": ["local"]},
            {
                "member_url": "array2.example.com",
                "member_api": "T-11111111-2222-3333-4444-555555555555",
            },
        ],
    )
    @pytest.mark.parametrize("name", ["fleet2", "fleet", "fleet11"])
    def test_member_of_a_fleet_of_another_name_is_not_removed(
        self, name, members, check_mode
    ):
        """An array is in one fleet. The fleet the task names is not there,
        and neither is a member of it: no member of this fleet is removed."""
        blade = self._blade()
        module, _login, clients = _run_absent(
            _base_params(state="absent", name=name, **members),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        blade.get_fleets_members.assert_not_called()
        _assert_no_write(blade)
        for client in clients:
            client.assert_not_called()

    @pytest.mark.parametrize("name", [None, "fleet1", "FLEET1", " fleet1 "])
    def test_member_of_the_fleet_the_task_names_is_removed(self, name):
        """Without a name the task is about the fleet of this array."""
        blade = self._blade()
        module, _login, _clients = _run_absent(
            _base_params(state="absent", name=name, member_name=["array2"]),
            blade,
        )
        module.warn.assert_not_called()
        blade.delete_fleets_members.assert_called_once_with(member_names=["array2"])
        blade.delete_fleets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("name", [None, "fleet1", "FLEET1", "fleet2"])
    def test_member_at_an_address_is_removed_from_the_fleet_the_task_names(self, name):
        blade = self._blade()
        module, _fb, _fa = _run_member_url(
            _member_url_params(state="absent", name=name), blade, _remote("array2")
        )
        module.fail_json.assert_not_called()
        if name == "fleet2":
            _assert_no_write(blade)
            module.exit_json.assert_called_once_with(changed=False)
        else:
            blade.delete_fleets_members.assert_called_once_with(member_names=["array2"])
            module.exit_json.assert_called_once_with(changed=True)
        blade.delete_fleets.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", [None, "fleet1", "fleet2"])
    @pytest.mark.parametrize(
        "option, members",
        [
            ("member_name", {"member_name": []}),
            (
                "member_url",
                {
                    "member_url": "",
                    "member_api": "T-11111111-2222-3333-4444-555555555555",
                },
            ),
            (
                "member_url",
                {
                    "member_url": "  ",
                    "member_api": "T-11111111-2222-3333-4444-555555555555",
                },
            ),
        ],
    )
    def test_member_option_given_empty_never_deletes_the_fleet(
        self, option, members, name, check_mode
    ):
        """Left out, the member options make the task the deletion of the
        fleet. Given empty they name no member: nothing is removed."""
        blade = self._blade()
        module, get_system, clients = _run_absent(
            _base_params(state="absent", name=name, **members),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once_with(
            "{0} is empty and names no member, so nothing is removed. "
            "To delete the fleet leave {0} out.".format(option)
        )
        get_system.assert_not_called()
        assert blade.mock_calls == []
        for client in clients:
            client.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "create"])
    def test_member_option_given_empty_is_used_as_before_by_other_states(self, state):
        blade = self._blade()
        module, get_system, _clients = _run_absent(
            _base_params(state=state, name="fleet1", member_name=[]),
            blade,
            check_mode=True,
        )
        module.warn.assert_not_called()
        get_system.assert_called_once()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_member_removal_is_unchanged_on_an_array_in_no_fleet(self, check_mode):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        for members in (
            {"member_name": ["array2"]},
            {
                "member_url": "array2.example.com",
                "member_api": "T-11111111-2222-3333-4444-555555555555",
            },
        ):
            for name in (None, "fleet1"):
                module, _login, clients = _run_absent(
                    _base_params(state="absent", name=name, **members),
                    blade,
                    check_mode=check_mode,
                )
                module.fail_json.assert_not_called()
                module.warn.assert_not_called()
                module.exit_json.assert_called_once_with(changed=False)
                blade.get_fleets_members.assert_not_called()
                _assert_no_write(blade)
                for client in clients:
                    client.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize("name", ["fleet2", "fleet", "fleet11"])
    def test_fleet_of_another_name_is_not_deleted(self, name, check_mode):
        """The fleet the task names is not there: nothing is deleted."""
        blade = self._blade()
        module, _login, _clients = _run_absent(
            _base_params(state="absent", name=name), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.warn.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        _assert_no_write(blade)

    @pytest.mark.parametrize("name", ["FLEET1", " fleet1 ", " Fleet1"])
    def test_fleet_is_deleted_under_the_name_it_is_stored_by(self, name):
        blade = self._blade()
        blade.delete_fleets.return_value = _response([])
        module, _login, _clients = _run_absent(
            _base_params(state="absent", name=name), blade
        )
        blade.delete_fleets.assert_called_once_with(names=["fleet1"])
        module.exit_json.assert_called_once_with(changed=True)

    def test_refused_deletion_names_the_fleet_as_stored(self):
        blade = self._blade()
        blade.delete_fleets.return_value = _error_response(
            "Fleet has more than one member."
        )
        module, _login, _clients = _run_absent(
            _base_params(state="absent", name="FLEET1"), blade
        )
        module.fail_json.assert_called_once_with(
            msg="Fleet fleet1 deletion failed. Error: Fleet has more than one member."
        )
        module.exit_json.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_deletion_without_a_name_fails_before_any_write(self, check_mode):
        """Nothing in the task says which fleet to delete."""
        blade = self._blade()
        module, _login, _clients = _run_absent(
            _base_params(state="absent"), blade, check_mode=check_mode
        )
        module.fail_json.assert_called_once_with(
            msg="name is required to delete the fleet. "
            "This array is a member of fleet fleet1."
        )
        module.exit_json.assert_not_called()
        _assert_no_write(blade)

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_deletion_without_a_name_is_unchanged_without_a_fleet(self, check_mode):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        module, _login, _clients = _run_absent(
            _base_params(state="absent"), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        _assert_no_write(blade)

    def test_member_entries_of_no_name_are_left_out(self):
        blade = self._blade()
        module, _login, _clients = _run_absent(
            _base_params(
                state="absent",
                member_name=["array2", "array*", "array3,array2", " array3 "],
            ),
            blade,
        )
        calls = blade.delete_fleets_members.call_args_list
        assert [call[1] for call in calls] == [
            {"member_names": ["array2"]},
            {"member_names": ["array3"], "unreachable": True},
        ]
        blade.delete_fleets.assert_not_called()
        module.warn.assert_called_once_with(
            "member_name entries left out, none is the name of one object: "
            "'array*', 'array3,array2' ({0}). Nothing was removed for them.".format(
                LIST_OR_PATTERN
            )
        )
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [True, False])
    @pytest.mark.parametrize(
        "member_name", [["*"], ["array*"], ["array2,array3"], ["array2,"], ["", " "]]
    )
    def test_member_names_of_no_name_never_delete_the_fleet(
        self, member_name, check_mode
    ):
        """The task removes members. With no name left it removes nothing:
        it does not become the deletion of the fleet."""
        blade = self._blade()
        module, get_system, _clients = _run_absent(
            _base_params(state="absent", name="fleet1", member_name=member_name),
            blade,
            check_mode=check_mode,
        )
        module.fail_json.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)
        module.warn.assert_called_once()
        get_system.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_fusion_has_nothing_to_remove(self, check_mode):
        for params in _absent_cases():
            blade = Mock()
            blade.get_fleets.return_value = _error_response("Not found", 404)
            module, _login, clients = _run_absent(params, blade, check_mode=check_mode)
            module.fail_json.assert_not_called()
            module.warn.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            blade.get_fleets_members.assert_not_called()
            _assert_no_write(blade)
            for client in clients:
                client.assert_not_called()

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_array_without_fleets_has_nothing_to_remove(self, check_mode):
        """REST below 2.17 has no fleets."""
        for params in _absent_cases():
            blade = self._blade()
            module, _login, clients = _run_absent(
                params, blade, check_mode=check_mode, api_version="2.16"
            )
            module.fail_json.assert_not_called()
            module.warn.assert_not_called()
            module.exit_json.assert_called_once_with(changed=False)
            assert blade.mock_calls == []
            for client in clients:
                client.assert_not_called()

    @pytest.mark.parametrize("state", ["present", "create"])
    def test_array_without_fleets_still_fails_other_states(self, state):
        blade = self._blade()
        module, _login, _clients = _run_absent(
            _base_params(state=state, name="fleet1"), blade, api_version="2.16"
        )
        module.fail_json.assert_called_once_with(
            msg="FlashBlade REST version not supported. Minimum version required: 2.17"
        )
        module.exit_json.assert_not_called()
        assert blade.mock_calls == []

    @pytest.mark.parametrize("check_mode", [True, False])
    def test_refused_read_of_the_fleets_still_fails_a_removal(self, check_mode):
        """The state is unknown, so the task does not report ok."""
        for params in _absent_cases():
            blade = Mock()
            blade.get_fleets.return_value = _error_response()
            module, _login, clients = _run_absent(params, blade, check_mode=check_mode)
            module.fail_json.assert_called_once_with(
                msg="Failed to read fleets. Error: Operation not permitted."
            )
            module.exit_json.assert_not_called()
            _assert_no_write(blade)


class TestFleetCreateName:
    """state=create creates the fleet under the name of the task"""

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", [None, "", "  "])
    def test_create_without_a_name_fails_and_sends_nothing(self, name, check_mode):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        module = _run_main(
            _base_params(state="create", name=name), blade, check_mode=check_mode
        )
        module.fail_json.assert_called_once_with(
            msg="name is required to create a fleet."
        )
        module.exit_json.assert_not_called()
        blade.post_fleets.assert_not_called()
        assert [
            call[0] for call in blade.method_calls if not call[0].startswith("get_")
        ] == []

    @pytest.mark.parametrize("check_mode", [False, True])
    def test_create_with_a_name_is_sent_as_before(self, check_mode):
        blade = Mock()
        blade.get_fleets.return_value = _response([])
        blade.post_fleets.return_value = _response()
        module = _run_main(
            _base_params(state="create", name="fleet1"), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        if check_mode:
            blade.post_fleets.assert_not_called()
        else:
            blade.post_fleets.assert_called_once_with(names=["fleet1"])
        module.exit_json.assert_called_once_with(changed=True)

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("name", [None, "", "fleet1", "fleet2"])
    def test_create_on_an_array_in_a_fleet_is_unchanged_whatever_the_name(
        self, name, check_mode
    ):
        """Nothing is created there, so no name is needed, as before."""
        blade = Mock()
        blade.get_fleets.return_value = _response([_fleet("fleet1")])
        module = _run_main(
            _base_params(state="create", name=name), blade, check_mode=check_mode
        )
        module.fail_json.assert_not_called()
        blade.post_fleets.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)


def _batch_entries(*names):
    """Entries of members; the address of an entry ends in its position"""
    return [
        {
            "management_address": "10.0.0.{0}".format(index + 2),
            "name": name,
            "username": None,
            "password": None,
            "ca_certificate": None,
            "ca_certificate_group": None,
        }
        for index, name in enumerate(names)
    ]


def _run_batch(listed, names, check_mode=False):
    """Run a batch join against a fleet that lists I(listed) and return the
    module, the client and the addresses that were sent"""
    blade = Mock()
    blade.get_fleets.return_value = _response([_fleet("fleet1")])
    blade.get_fleets_members.return_value = _response(
        [_member("local", is_local=True)] + list(listed)
    )
    blade.post_fleets_members_batch.return_value = _response([])
    with patch(MODULE + ".AuthenticationCredentials"), patch(
        MODULE + ".FleetMemberBatchPost", side_effect=lambda **fields: fields
    ):
        module = _run_main(
            _base_params(
                members=_batch_entries(*names),
                member_username="admin",
                member_password="pw",
                wait=False,
            ),
            blade,
            check_mode=check_mode,
        )
    sent = []
    if blade.post_fleets_members_batch.called:
        sent = [
            entry["management_address"]
            for entry in blade.post_fleets_members_batch.call_args[1][
                "fleet_member_batch_post"
            ]
        ]
    return module, blade, sent


class TestFleetBatchLetterCase:
    """The fleet compares names without regard to letter case and lists a
    member in the spelling it stores: a batch join finds a member in
    whatever letter case the task names it."""

    def test_module_compares_names_with_the_helper_of_the_collection(self):
        real_common = sys.modules["plugins.module_utils.common"]
        assert sys.modules[MODULE].same_object_name is real_common.same_object_name

    @pytest.mark.parametrize("check_mode", [False, True])
    @pytest.mark.parametrize("status", ["joined", "joining"])
    @pytest.mark.parametrize("name", ["ARRAY2", "array2", " Array2 ", "aRRAY2"])
    def test_member_in_another_letter_case_is_not_added_again(
        self, name, status, check_mode
    ):
        module, blade, sent = _run_batch(
            [_member("Array2", status)], [name], check_mode
        )
        module.fail_json.assert_not_called()
        blade.post_fleets_members_batch.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False, members=[])

    @pytest.mark.parametrize("name", ["Array2", "ARRAY2"])
    def test_only_the_member_that_is_listed_is_left_out(self, name):
        module, blade, sent = _run_batch(
            [_member("Array2")], [name, "array3", "ARRAY4"]
        )
        assert sent == ["10.0.0.3", "10.0.0.4"]
        assert module.exit_json.call_args[1]["changed"] is True

    @pytest.mark.parametrize("name", ["Array2", "ARRAY2"])
    def test_member_that_has_not_joined_is_sent_in_any_letter_case(self, name):
        module, blade, sent = _run_batch([_member("Array2", "failed")], [name])
        assert sent == ["10.0.0.2"]

    @pytest.mark.parametrize("name", ["array22", "array", "Array2,", "Arr*", "array3"])
    def test_another_name_is_not_taken_for_the_member(self, name):
        module, blade, sent = _run_batch([_member("Array2")], [name])
        assert sent == ["10.0.0.2"]

    def test_entry_without_a_name_is_sent_as_before(self):
        module, blade, sent = _run_batch([_member("Array2")], [None])
        assert sent == ["10.0.0.2"]

    def test_member_listed_as_the_name_is_given_decides(self):
        """The member spelled as the task names it is the one of the task,
        whatever another member in another letter case reports."""
        listed = [_member("Array2", "failed"), _member("ARRAY2", "joined")]
        module, blade, sent = _run_batch(listed, ["Array2"])
        assert sent == ["10.0.0.2"]
        module, blade, sent = _run_batch(listed, ["ARRAY2"])
        assert sent == []
        module, blade, sent = _run_batch(listed, ["array2"])
        assert sent == []

    def test_second_run_in_another_letter_case_is_unchanged(self):
        """The member list of a second run holds the stored spelling."""
        module, blade, sent = _run_batch([], ["array2", "array3"])
        assert sent == ["10.0.0.2", "10.0.0.3"]
        module, blade, sent = _run_batch(
            [_member("Array2"), _member("Array3", "joining")], ["array2", "array3"]
        )
        assert sent == []
        module.exit_json.assert_called_once_with(changed=False, members=[])
